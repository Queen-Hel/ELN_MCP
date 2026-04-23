# ELN MCP Server User Guide

This guide covers the recommended hosted deployment model, local validation, and Codex onboarding for new users.

## 1. Deployment Model

Use `MCP_AUTH_MODE=user_token_passthrough` for the hosted server.

In that mode:

- the server still requires `Authorization: Bearer ...` on all `/mcp/*` routes
- each user's bearer token is treated as that user's ELN API token
- the server creates a request-scoped ELN client for each call
- users stay limited to whatever their own ELN account can access

Do not use `shared_token` mode if the requirement is "every user should only access their own account."

## 2. Server Configuration

Create `setup/.env` from `setup/.env.example` and set:

```env
MCP_SERVER_HOST=0.0.0.0
MCP_SERVER_PORT=8000
MCP_PUBLIC_BASE_URL=https://eln-mcp.your-company.example
MCP_AUTH_MODE=user_token_passthrough
ELN_BASE_URL=https://your-eln-system.example.com
ELN_REQUEST_TIMEOUT=30
ELN_CA_BUNDLE=setup/certs/your-eln-certificate.pem
ELN_TLS_DISABLE_HOSTNAME_CHECK=false
LOG_LEVEL=INFO
```

Important notes:

- `ELN_API_TOKEN` should be left unset in the recommended hosted mode.
- `MCP_SERVER_TOKEN` is only needed for the legacy `shared_token` mode.
- `MCP_PUBLIC_BASE_URL` is optional but useful for documentation and health output once the hosted URL exists.
- certificate files under `setup/certs/` should stay local and should not be committed

## 3. Start the Server

Run from the project root:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r setup/requirements.txt
python -m server.main
```

The app is also ready for:

```powershell
uvicorn server.main:app --host 0.0.0.0 --port 8000
```

## 4. Verify the Server

Public health:

```powershell
Invoke-WebRequest -Uri "http://localhost:8000/health" | Select-Object -ExpandProperty Content
```

Each authenticated request should use a real user token:

```powershell
$token = "that_users_personal_elabftw_api_token"
$headers = @{ "Authorization" = "Bearer $token" }
Invoke-WebRequest -Uri "http://localhost:8000/mcp/info" -Headers $headers | Select-Object -ExpandProperty Content
```

Tool list:

```powershell
Invoke-WebRequest -Uri "http://localhost:8000/mcp/tools" -Headers $headers | Select-Object -ExpandProperty Content
```

Search:

```powershell
$headers = @{
    "Authorization" = "Bearer $token"
    "Content-Type" = "application/json"
}
$body = @{
    query = "protein assay"
    limit = 10
} | ConvertTo-Json

Invoke-WebRequest -Uri "http://localhost:8000/mcp/search_entries" `
    -Method POST `
    -Headers $headers `
    -Body $body | Select-Object -ExpandProperty Content
```

Get one entry:

```powershell
$body = @{
    entry_id = "experiment:1494"
} | ConvertTo-Json

Invoke-WebRequest -Uri "http://localhost:8000/mcp/get_entry" `
    -Method POST `
    -Headers $headers `
    -Body $body | Select-Object -ExpandProperty Content
```

Smoke-test script:

```powershell
python tests/test_client.py
```

## 5. Onboard a New Codex User

Every user needs two local environment variables on their own machine:

```powershell
[Environment]::SetEnvironmentVariable("ELN_MCP_SERVER_URL", "https://eln-mcp.your-company.example", "User")
[Environment]::SetEnvironmentVariable("ELN_MCP_BEARER_TOKEN", "that_users_personal_elabftw_api_token", "User")
```

Then:

1. Restart VS Code.
2. Copy `config/config.toml` to `.codex/config.toml`.
3. Do not replace the env var placeholders in the file.

That gives each user the same hosted MCP URL but a different ELN identity.

## 6. Docker

The repository now includes `Dockerfile` and `.dockerignore`.

Example:

```powershell
docker build -t eln-mcp .
docker run --rm -p 8000:8000 --env-file setup/.env eln-mcp
```

For Docker or reverse-proxy deployments:

- keep `MCP_SERVER_HOST=0.0.0.0`
- terminate TLS at the proxy or load balancer if needed
- restrict network access to the MCP server as appropriate for your environment

## 7. Route Summary

Public:

- `GET /`
- `GET /health`

Authenticated:

- `GET /mcp/info`
- `GET /mcp/tools`
- `GET /mcp/health`
- `POST /mcp/search_entries`
- `POST /mcp/get_entry`

## 8. Troubleshooting

`401 Unauthorized` from `/mcp/*`:

- confirm the request really includes `Authorization: Bearer <token>`
- confirm the token is being sent from `ELN_MCP_BEARER_TOKEN`

Authenticated MCP route returns degraded ELN health:

- confirm the user's ELN token is valid
- confirm `ELN_BASE_URL` is correct
- confirm the ELN API is reachable from the server

TLS issues:

- confirm `ELN_CA_BUNDLE` points to the right certificate file
- only set `ELN_TLS_DISABLE_HOSTNAME_CHECK=true` when using a pinned internal certificate that still has a hostname mismatch

Codex cannot connect:

- confirm `ELN_MCP_SERVER_URL` points to the hosted server
- confirm `.codex/config.toml` matches `config/config.toml`
- restart VS Code after changing environment variables
