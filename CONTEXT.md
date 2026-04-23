# CONTEXT

This is the authoritative project context document for future interactions.

## Purpose

The project provides a small HTTP MCP bridge between Codex and an eLabFTW instance. It remains intentionally read-only and currently supports only:

- `search_entries`
- `get_entry`

## Current Architecture

As of April 23, 2026, the recommended deployment model is now:

- a centrally hosted FastAPI MCP server
- Codex clients connect to that server over HTTP(S)
- each Codex user provides their own bearer token locally
- in the recommended mode, that bearer token is passed through to eLabFTW as that user's ELN API token

This is controlled by:

- `MCP_AUTH_MODE=user_token_passthrough`

In that mode:

- the server authenticates all `/mcp/*` routes via the `Authorization` header
- the request token becomes the upstream ELN identity for that request
- the ELN client is request-scoped rather than global
- users are limited to whatever their own eLabFTW account can access

The older single-user compatibility mode still exists:

- `MCP_AUTH_MODE=shared_token`
- requires `MCP_SERVER_TOKEN`
- uses shared `ELN_API_TOKEN`

That mode should not be used when per-user account isolation is required.

## Current Status

As of April 23, 2026:

- the MCP server is operational
- authenticated MCP access works
- `/mcp/info` is now authenticated
- the server is package-ready for `python -m server.main` and `uvicorn server.main:app`
- Docker scaffolding now exists via `Dockerfile` and `.dockerignore`
- the upstream ELN has been validated against a live eLabFTW v2 API environment

## Code Map

- `server/main.py`
  FastAPI app, environment loading, request-scoped auth and ELN client wiring
- `server/auth.py`
  Bearer auth parsing and mode selection
- `server/eln_api.py`
  eLabFTW API wrapper, TLS handling, ELN client config loading
- `server/security.py`
  Response filtering, validation, safe logging, secret fingerprinting
- `server/tools.py`
  MCP tool metadata for `search_entries` and `get_entry`
- `server/logging_config.py`
  Logging setup
- `config/config.toml`
  Codex MCP client template using env vars for URL and bearer token
- `tests/test_client.py`
  Manual smoke-test client
- `setup/.env.example`
  Deployment-oriented server env template
- `Dockerfile`
  Basic container image definition

## Runtime Contract

Primary server environment variables:

- `MCP_SERVER_HOST`
- `MCP_SERVER_PORT`
- `MCP_PUBLIC_BASE_URL`
- `MCP_AUTH_MODE`
- `MCP_SERVER_TOKEN` only for `shared_token` mode
- `ELN_BASE_URL`
- `ELN_API_TOKEN` only for `shared_token` mode
- `ELN_REQUEST_TIMEOUT`
- `ELN_CA_BUNDLE`
- `ELN_TLS_DISABLE_HOSTNAME_CHECK`
- `LOG_LEVEL`
- `LOG_FILE`

Per-user Codex client environment variables:

- `ELN_MCP_SERVER_URL`
- `ELN_MCP_BEARER_TOKEN`

HTTP routes:

- public: `/`, `/health`
- authenticated: `/mcp/info`, `/mcp/tools`, `/mcp/health`, `/mcp/search_entries`, `/mcp/get_entry`

## Security And Data Boundaries

Current expectations:

- no write operations
- no secret values returned to clients
- no raw tokens logged
- request logs may include a short non-reversible fingerprint of the calling secret
- no shared upstream ELN identity in the recommended hosted mode

Allowed entry fields today:

- `id`
- `entry_type`
- `title`
- `date`
- `created_at`
- `updated_at`
- `author`
- `summary`
- `tags`
- `status`
- `revision`
- `content_preview`

Validation rules worth preserving unless requirements change:

- query max length: 500
- entry ID max length: 100
- queries reject several special characters
- entry IDs only allow letters, numbers, `_`, `-`, `.`, and `:`

## Important Implementation Notes

- Preferred local start command: `python -m server.main`
- Preferred deployment import target: `uvicorn server.main:app`
- `server/main.py` still contains a bootstrap path guard so direct script execution keeps working if needed
- `server/tools.py` now exposes metadata only; HTTP routes execute the actual ELN calls
- In `user_token_passthrough` mode, the server should start without `ELN_API_TOKEN`
- In `shared_token` mode, both `MCP_SERVER_TOKEN` and `ELN_API_TOKEN` are required
- eLabFTW authentication still expects the raw API key in the upstream `Authorization` header, not `Bearer <token>`

## TLS Context

The repo supports both strict TLS and a pinned-certificate compatibility mode for environments where the ELN certificate does not match the public hostname.

Do not store environment-specific certificate identities or internal hostnames in the repo. Keep those details in local deployment notes instead.

If strict TLS is not ready in a target environment, the current fallback remains:

- set `ELN_CA_BUNDLE` to a locally provided PEM/CRT file
- set `ELN_TLS_DISABLE_HOSTNAME_CHECK=true` only when that pinned certificate still has a hostname mismatch

Verification helper:

```powershell
.\venv\Scripts\python.exe setup/check_eln_tls.py
```

Current expected result in this environment:

- `Current config probe: OK`
- `Strict TLS probe: FAIL`

## Preferred First Places To Look

For behavior changes:

- start with `server/main.py`
- then inspect `server/auth.py` and `server/eln_api.py`

For connection issues:

- check `setup/.env`
- check `config/config.toml`
- run `python tests/test_client.py`

## Working Rule For Future Sessions

When continuing work in this repository:

1. read `CONTEXT.md` first
2. treat `CONTEXT.md` as the primary durable context document
3. update `CONTEXT.md` when major architectural, security, or operational facts change
