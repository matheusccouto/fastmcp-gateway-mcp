# fastmcp-gateway-mcp

## Commands

- `uv run fastmcp inspect fastmcp.json`: list the exposed tools without calling the API.
- `uv run pytest`: tests, no network.
- `uvx ruff check .` and `uvx ruff format --check .`
- `uvx ty check`

## Rules

- Read-only until a write tool is deliberately added, one at a time,
  reversible ones first. Never expose secret or API-key endpoints.
- Never log, return, or store the delegated Authorization header. The
  `fmcp_` key has no scope; the tool surface is the brake.

## References

Fetch these before guessing at an API; each is what the tool itself publishes.

- FastMCP: <https://gofastmcp.com/llms.txt>
- FastMCP Gateway: <https://docs.horizon.prefect.io/llms.txt>
- Gateway REST API: <https://horizon.prefect.io/api/v0/docs>
- uv: <https://docs.astral.sh/uv/llms.txt>
- ruff: <https://docs.astral.sh/ruff/llms.txt>
- ty: <https://docs.astral.sh/ty/llms.txt>
