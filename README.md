# fastmcp-gateway-mcp

FastMCP Gateway management as an MCP server, wrapping the
[Gateway REST API](https://horizon.prefect.io/api/v0/docs). There is no
official management MCP, so this is one, meant to run as a hosted server on
the Gateway itself: managing the Gateway from inside the Gateway.

## Surface

Full power, at the owner's request: read tools (`auth_probe`, `whoami`,
`list_organizations`, `list_projects`, `list_deployments`,
`deployment_logs`, `list_versions`, `gateway_get`), write tools
(`create_project`, `create_deployment`, `rollback_deployment`,
`set_secret`), destructive tools (`delete_project` with slug confirmation,
`delete_secret`), and `gateway_request` for any other endpoint under `/me`
and `/organizations`, secrets included. Callers should get the owner's
approval before destructive calls; every call lands in the Gateway logs.

## Authenticate

No shared secret lives in the deployment. Two layers, both from the Gateway:

1. Keep **FastMCP Gateway Authentication** enabled on this server, so MCP
   clients sign in with Gateway OAuth and only organization members with
   server access can call tools.
2. Link a delegated auth source, **Access → Authentication → Delegated
   authentication → Link auth source → per-user API key**, with one header:
   `Authorization: Bearer {token}`. Each user stores their own `fmcp_` API
   key there; it stays encrypted in the Gateway credential store.

On every call the Gateway removes the inbound Gateway Authorization header
and injects the caller's own key before this code runs. Tools read that
header and call the REST API as the caller, never as a shared owner.
Sharing this server does not lend anyone your access.

The `fmcp_` key carries no scope of its own: it inherits its owner's
organization role, and these tools expose that power in full. Only share
this server with people and agents you would hand the key itself.

## Run

```bash
uv sync
uv run fastmcp run fastmcp.json --transport http
```

Locally there is no delegated header, so tools answer with the setup error
above. `auth_probe` is the smoke test once deployed: it confirms the header
arrived (presence, `fmcp_` prefix, length) without ever returning it.

## Deploy

Deploy as a hosted server on
[FastMCP Gateway](https://docs.horizon.prefect.io/), then do the two auth
steps above. `server.py` also exports `app`, an ASGI app answering at
`/mcp` with a 401 challenge, for hosts without their own OAuth layer.
