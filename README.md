# ELN MCP Server

Read-only MCP bridge from Codex to an eLabFTW-backed Electronic Laboratory Notebook.

The project now supports two authentication models:

- Recommended: `user_token_passthrough`
  Each Codex user sends their own bearer token, and that same token is used for the upstream ELN request. This is the mode to use for a hosted multi-user deployment because each user stays inside their own ELN account.
- Legacy: `shared_token`
  The server validates one shared bearer token and uses one shared `ELN_API_TOKEN` upstream. This is only suitable for local or single-user setups.

## Recommended Hosted Setup

1. Create `setup/.env` from [setup/.env.example](setup/.env.example).
2. Configure the server with at least:

```env
MCP_SERVER_HOST=0.0.0.0
MCP_SERVER_PORT=8000
MCP_PUBLIC_BASE_URL=https://eln-mcp.your-company.example
MCP_AUTH_MODE=user_token_passthrough
ELN_BASE_URL=https://your-eln-system.example.com
```

3. If your ELN uses an internal or self-signed certificate, also set:

```env
ELN_CA_BUNDLE=setup/certs/your-eln-certificate.pem
ELN_TLS_DISABLE_HOSTNAME_CHECK=false
```

Keep certificate files local to the deployment machine. They are not meant to be committed to GitHub.

4. Start the server:

```powershell
python -m server.main
```

5. On each Codex user's machine, set:

```powershell
[Environment]::SetEnvironmentVariable("ELN_MCP_SERVER_URL", "https://eln-mcp.your-company.example", "User")
[Environment]::SetEnvironmentVariable("ELN_MCP_BEARER_TOKEN", "that_users_personal_elabftw_api_token", "User")
```

6. Copy [config/config.toml](config/config.toml) to `.codex/config.toml`.

That flow makes the server URL reusable while keeping ELN access scoped to the individual user's own token.

## Local Development

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r setup/requirements.txt
Copy-Item setup\.env.example setup\.env
python -m server.main
python tests/test_client.py
```

`tests/test_client.py` now reads:

- `ELN_MCP_SERVER_URL`
- `ELN_MCP_BEARER_TOKEN`

with a fallback to `http://localhost:8000` for the server URL.

## Docker Readiness

A basic [Dockerfile](Dockerfile) and [.dockerignore](.dockerignore) are included.

Example:

```powershell
docker build -t eln-mcp .
docker run --rm -p 8000:8000 --env-file setup/.env eln-mcp
```

For containers, keep `MCP_SERVER_HOST=0.0.0.0`.

## Configure Codex

The Codex template now expects environment variables instead of hard-coded localhost values:

- `ELN_MCP_SERVER_URL`
- `ELN_MCP_BEARER_TOKEN`

See [config/config.toml](config/config.toml).

## Notes

- Public routes: `/`, `/health`
- MCP transport route: `POST /mcp`
- Authenticated helper routes: `/mcp`, `/mcp/info`, `/mcp/tools`, `/mcp/health`
- Legacy authenticated helper routes retained for compatibility: `/mcp/search_entries`, `/mcp/get_entry`
- The server remains strictly read-only.
- `/mcp/info` now requires authentication.
- The supported local start command is `python -m server.main`.
- The recommended deployment command for ASGI servers is `uvicorn server.main:app`.

## MCP Transport

The server now behaves as a real streamable HTTP MCP endpoint.

Typical flow:

1. `POST /mcp` with JSON-RPC `initialize`
2. Read `Mcp-Session-Id` from the response headers
3. `POST /mcp` with `notifications/initialized`
4. `POST /mcp` with `tools/list` or `tools/call`

The ELN tools remain:

- `search_entries`
- `get_entry`

## Documentation

- [USER_GUIDE.md](USER_GUIDE.md)
- [CONTEXT.md](CONTEXT.md)
- [setup/CODEX_PROMPT.md](setup/CODEX_PROMPT.md)
