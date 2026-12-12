"""FastMCP Gateway management as an MCP server.

The Gateway has no official management MCP, so this server wraps its REST
API (https://horizon.prefect.io/api/v0). It is meant to run as a hosted
server on the Gateway itself, managing the Gateway from inside the Gateway.

Auth, with no shared secret in the deployment:

1. Keep FastMCP Gateway Authentication enabled on this server, so MCP
   clients sign in with Gateway OAuth and only organization members with
   server access can call tools.
2. Link a delegated auth source of type "per-user API key" with one header,
   ``Authorization: Bearer {token}``. Each user stores their own ``fmcp_``
   API key there; it stays encrypted in the Gateway credential store.
3. On every call the Gateway removes the inbound Gateway Authorization
   header and injects the caller's own key before this code runs. Tools
   read that header and call the REST API as the caller, never as a shared
   owner. Sharing this server does not lend anyone your access.

The ``fmcp_`` key carries no scope of its own: it inherits its owner's
organization role, and these tools expose that power in full, writes and
deletes included, at the owner's explicit request. The remaining brakes
are confirmation parameters on destructive named tools and the Gateway's
own request logs. Callers should still get the owner's approval in chat
before destructive calls.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import httpx2
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

API = "https://horizon.prefect.io/api/v0"
TIMEOUT = 30

NO_DELEGATED_HEADER = (
    "No delegated Authorization header. Link a per-user API key "
    "auth source (Authorization: Bearer {token}) to this server, "
    "and store your own fmcp_ key in it."
)
ONLY_PATHS = "Only /me and /organizations... paths are allowed."
OUTSIDE_API = "Path must stay inside the Gateway API."
UNSUPPORTED_METHOD = "Unsupported method: {method}"
SLUG_MISMATCH = (
    "confirm_slug {confirm!r} does not match project slug {slug!r}. "
    "Nothing was deleted."
)

mcp = FastMCP("fastmcp-gateway")


def authorization() -> str:
    """Return the delegated Authorization header, or explain what is missing."""
    headers = get_http_headers(include_all=True)
    auth = headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise ValueError(NO_DELEGATED_HEADER)
    return auth


def check_path(path: str) -> str:
    """Allow any path under /me and /organizations, nothing outside the API."""
    if not (path == "/me" or path.startswith(("/me/", "/organizations"))):
        raise ValueError(ONLY_PATHS)
    if ".." in path or "://" in path:
        raise ValueError(OUTSIDE_API)
    return path


# Kept for the read tools and older tests.
check_read_path = check_path


async def request(
    method: str, path: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call one Gateway REST API path as the calling user."""
    check_path(path)
    async with httpx2.AsyncClient(timeout=TIMEOUT) as http:
        response = await http.request(
            method,
            API + path,
            json=body,
            headers={"Authorization": authorization(), "Accept": "application/json"},
        )
    try:
        payload: Any = response.json()
    except ValueError:
        payload = response.text[:2000]
    return {"status": response.status_code, "body": payload}


async def get(path: str) -> dict[str, Any]:
    """GET one Gateway REST API path as the calling user."""
    return await request("GET", path)


@mcp.tool
def auth_probe() -> dict[str, Any]:
    """Check that delegated auth arrived, without ever returning the credential."""
    token = authorization().removeprefix("Bearer ").strip()
    return {
        "authorization_present": True,
        "scheme": "Bearer",
        "looks_like_fmcp_key": token.startswith("fmcp_"),
        # Length only: enough to spot truncation, useless as a credential.
        "token_length": len(token),
    }


@mcp.tool
async def whoami() -> dict[str, Any]:
    """Return the authenticated actor: who the delegated key belongs to."""
    return await get("/me")


@mcp.tool
async def list_organizations() -> dict[str, Any]:
    """List the organizations the calling user belongs to."""
    return await get("/me/organizations")


@mcp.tool
async def list_projects(organization_id: str) -> dict[str, Any]:
    """List the MCP servers (projects) in an organization."""
    return await get(f"/organizations/{organization_id}/projects")


@mcp.tool
async def list_deployments(organization_id: str, project_id: str) -> dict[str, Any]:
    """List a project's deployments, newest first as the API returns them."""
    return await get(
        f"/organizations/{organization_id}/projects/{project_id}/deployments"
    )


@mcp.tool
async def deployment_logs(
    organization_id: str, project_id: str, deployment_id: str
) -> dict[str, Any]:
    """Read a deployment's runtime logs."""
    return await get(
        f"/organizations/{organization_id}/projects/{project_id}"
        f"/deployments/{deployment_id}/logs"
    )


@mcp.tool
async def list_versions(organization_id: str, project_id: str) -> dict[str, Any]:
    """List a project's versions (builds)."""
    return await get(f"/organizations/{organization_id}/projects/{project_id}/versions")


@mcp.tool
async def gateway_get(path: str) -> dict[str, Any]:
    """GET any read-only Gateway REST API path, as the calling user.

    Example paths (see https://horizon.prefect.io/api/v0/docs):
      /me/organizations
      /organizations/{organizationId}/projects
      /organizations/{organizationId}/projects/{projectId}/targets
    """
    return await get(path)


@mcp.tool
async def gateway_request(
    method: str, path: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call any Gateway REST API endpoint, as the calling user.

    Full power: GET, POST, PUT, PATCH and DELETE under /me and
    /organizations, including secrets. See
    https://horizon.prefect.io/api/v0/docs for routes and schemas.
    Get the owner's approval before destructive calls.
    """
    method = method.upper()
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        raise ValueError(UNSUPPORTED_METHOD.format(method=method))
    return await request(method, path, body)


@mcp.tool
async def create_project(organization_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Create a project (MCP server) in an organization. Body per API docs."""
    return await request("POST", f"/organizations/{organization_id}/projects", body)


@mcp.tool
async def delete_project(
    organization_id: str, project_id: str, confirm_slug: str
) -> dict[str, Any]:
    """Delete a project permanently. confirm_slug must match its slug."""
    current = await get(f"/organizations/{organization_id}/projects/{project_id}")
    slug = (current.get("body") or {}).get("slug")
    if slug != confirm_slug:
        raise ValueError(SLUG_MISMATCH.format(confirm=confirm_slug, slug=slug))
    return await request(
        "DELETE", f"/organizations/{organization_id}/projects/{project_id}"
    )


@mcp.tool
async def create_deployment(
    organization_id: str, project_id: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Create a deployment for a project. Body per API docs."""
    return await request(
        "POST",
        f"/organizations/{organization_id}/projects/{project_id}/deployments",
        body,
    )


@mcp.tool
async def rollback_deployment(
    organization_id: str, project_id: str, deployment_id: str
) -> dict[str, Any]:
    """Roll back to a previous deployment."""
    return await request(
        "POST",
        f"/organizations/{organization_id}/projects/{project_id}"
        f"/deployments/{deployment_id}/rollback",
    )


@mcp.tool
async def set_secret(
    organization_id: str,
    project_id: str,
    environment: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    """Create or update environment secrets for a project. Body per API docs."""
    return await request(
        "POST",
        f"/organizations/{organization_id}/projects/{project_id}"
        f"/environments/{environment}/secrets",
        body,
    )


@mcp.tool
async def delete_secret(
    organization_id: str, project_id: str, environment: str, key_name: str
) -> dict[str, Any]:
    """Delete one environment secret from a project."""
    return await request(
        "DELETE",
        f"/organizations/{organization_id}/projects/{project_id}"
        f"/environments/{environment}/secrets/{key_name}",
    )


class RequireAuth:
    """Answer 401 on /mcp for every method when the request has no credentials.

    Only used by hosts without their own OAuth layer. On FastMCP Gateway the
    Gateway challenges callers itself, before this code runs.
    """

    def __init__(self, inner: ASGIApp) -> None:
        """Keep the app to fall through to."""
        self.inner = inner

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Return the challenge, or hand the request over."""
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            names = {name.lower() for name, _ in scope["headers"]}
            if b"authorization" not in names:
                public = os.environ.get("PUBLIC_URL", "https://login.invalid")
                challenge = (
                    f'Bearer realm="FastMCP", resource_metadata='
                    f'"{public}/.well-known/oauth-protected-resource/mcp"'
                )
                body = b'{"error":"invalid_request"}'
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"www-authenticate", challenge.encode()),
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.inner(scope, receive, send)


app = RequireAuth(mcp.http_app(stateless_http=True))

if __name__ == "__main__":
    mcp.run()  # transport comes from FASTMCP_TRANSPORT; the Gateway injects http
