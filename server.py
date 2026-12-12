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
organization role. The brake is therefore the tool surface, not the key.
This first version is read-only on purpose: no writes, no deletes, and no
secret endpoints. Write tools should land one at a time, reversible ones
first (rollback, redeploy, env var).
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
ONLY_READ_PATHS = "Only /me and /organizations... read paths are allowed."
SECRETS_HIDDEN = "Secret and API-key endpoints are intentionally not exposed."
OUTSIDE_API = "Path must stay inside the Gateway API."

mcp = FastMCP("fastmcp-gateway")


def authorization() -> str:
    """Return the delegated Authorization header, or explain what is missing."""
    headers = get_http_headers(include_all=True)
    auth = headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise ValueError(NO_DELEGATED_HEADER)
    return auth


def check_read_path(path: str) -> str:
    """Allow only read paths under /me and /organizations, never secrets."""
    if not (path == "/me" or path.startswith(("/me/", "/organizations"))):
        raise ValueError(ONLY_READ_PATHS)
    lowered = path.lower()
    if "secret" in lowered or "reveal" in lowered or "api-key" in lowered:
        raise ValueError(SECRETS_HIDDEN)
    if ".." in path or "://" in path:
        raise ValueError(OUTSIDE_API)
    return path


async def get(path: str) -> dict[str, Any]:
    """GET one Gateway REST API path as the calling user."""
    check_read_path(path)
    async with httpx2.AsyncClient(timeout=TIMEOUT) as http:
        response = await http.get(
            API + path,
            headers={"Authorization": authorization(), "Accept": "application/json"},
        )
    try:
        body: Any = response.json()
    except ValueError:
        body = response.text[:2000]
    return {"status": response.status_code, "body": body}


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

    Secret and API-key endpoints are blocked on purpose.
    """
    return await get(path)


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
