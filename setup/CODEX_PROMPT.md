# ELN MCP Project Context

The authoritative durable context document is now [CONTEXT.md](../CONTEXT.md).

Use `CONTEXT.md` as the first file to read in future sessions. This file remains a short compatibility note.

## Current Key Facts

- The project is a read-only HTTP MCP bridge to eLabFTW.
- The recommended deployment mode is `MCP_AUTH_MODE=user_token_passthrough`.
- In that mode, each Codex user supplies `ELN_MCP_BEARER_TOKEN` locally and only accesses their own ELN account.
- The hosted Codex client setup now depends on:
  - `ELN_MCP_SERVER_URL`
  - `ELN_MCP_BEARER_TOKEN`
- Preferred local start command: `python -m server.main`
- Preferred ASGI deployment target: `uvicorn server.main:app`

## Primary Files

- `server/main.py`
- `server/auth.py`
- `server/eln_api.py`
- `config/config.toml`
- `setup/.env.example`
- `tests/test_client.py`

## Reminder

If setup, auth, deployment, or TLS behavior changes, update `CONTEXT.md` so future sessions inherit the right architecture.
