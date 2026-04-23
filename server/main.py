"""
Main MCP Server for ELN Integration.

This is a FastAPI-based MCP server that provides read-only access to an
eLabFTW-backed Electronic Laboratory Notebook over secure HTTP.
"""

if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Generator, Optional

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from server.auth import AuthContext, BearerTokenAuth, SHARED_TOKEN_MODE
from server.eln_api import ELNAPIClient, ELNClientConfig, create_eln_client, load_eln_client_config
from server.logging_config import get_logger, setup_logging
from server.security import create_safe_response, log_tool_call
from server.tools import get_tools

ENV_FILE = Path(__file__).resolve().parent.parent / "setup" / ".env"
load_dotenv(ENV_FILE, override=False)

logger = get_logger()
eln_client_config: Optional[ELNClientConfig] = None
auth_handler: Optional[BearerTokenAuth] = None
public_base_url: Optional[str] = None


def _parse_log_level(value: Optional[str]) -> int:
    """Parse the configured log level from the environment."""
    if not value:
        return logging.INFO

    normalized = value.strip().upper()
    return getattr(logging, normalized, logging.INFO)


def _normalize_base_url(value: Optional[str]) -> Optional[str]:
    """Normalize an optional externally visible base URL."""
    if not value:
        return None
    return value.rstrip("/")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan context manager for startup/shutdown."""
    global logger, eln_client_config, auth_handler, public_base_url

    logger = setup_logging(
        log_file=os.getenv("LOG_FILE"),
        level=_parse_log_level(os.getenv("LOG_LEVEL")),
    )
    logger.info("=" * 60)
    logger.info("ELN MCP Server starting...")
    logger.info("=" * 60)

    auth_handler = BearerTokenAuth()
    eln_client_config = load_eln_client_config(
        require_api_token=auth_handler.mode == SHARED_TOKEN_MODE
    )
    public_base_url = _normalize_base_url(os.getenv("MCP_PUBLIC_BASE_URL"))

    logger.info("MCP authentication mode: %s", auth_handler.mode)
    logger.info(
        "ELN upstream identity mode: %s",
        "shared_service_account"
        if auth_handler.mode == SHARED_TOKEN_MODE
        else "per_user_bearer_passthrough",
    )
    logger.info("ELN API base URL configured successfully")
    logger.info("ELN TLS mode: %s", eln_client_config.tls_mode)
    if public_base_url:
        logger.info("Public base URL configured: %s", public_base_url)

    yield

    logger.info("Shutting down...")
    logger.info("ELN MCP Server stopped")


app = FastAPI(
    title="ELN MCP Server",
    description="Secure read-only access to Electronic Laboratory Notebook",
    version="1.1.0",
    lifespan=lifespan,
)


def get_auth_context(authorization: Optional[str] = Header(None)) -> AuthContext:
    """
    Extract and validate Bearer token from the request header.

    Raises:
        HTTPException: If authorization fails

    Returns:
        Request-scoped authentication context
    """
    if not auth_handler:
        logger.error("Auth handler not initialized")
        raise HTTPException(status_code=500, detail="Server not ready")

    auth_context = auth_handler.authenticate(authorization)
    if not auth_context:
        log_tool_call("authentication_check", {"status": "failed"})
        raise HTTPException(status_code=401, detail="Unauthorized")

    log_tool_call(
        "authentication_check",
        {
            "status": "success",
            "mode": auth_context.mode,
            "subject": auth_context.subject,
        },
    )
    return auth_context


def get_eln_client(
    auth_context: AuthContext = Depends(get_auth_context),
) -> Generator[ELNAPIClient, None, None]:
    """Create a request-scoped ELN API client."""
    if not eln_client_config:
        logger.error("ELN client config not initialized")
        raise HTTPException(status_code=500, detail="Server not ready")

    request_token = auth_context.upstream_api_token or eln_client_config.default_api_token
    if not request_token:
        logger.error("No ELN API token available for request subject %s", auth_context.subject)
        raise HTTPException(status_code=500, detail="ELN client not initialized")

    try:
        client = create_eln_client(api_token=request_token, config=eln_client_config)
    except ValueError as exc:
        logger.error("Failed to initialize ELN client: %s", str(exc)[:120])
        raise HTTPException(status_code=500, detail="ELN client not initialized")

    try:
        yield client
    finally:
        client.close()


@app.get("/health", tags=["Health"])
async def health_check():
    """Health check endpoint (no authentication required)."""
    return {
        "status": "ok",
        "service": "eln-mcp-server",
        "version": "1.1.0",
        "public_base_url": public_base_url,
    }


@app.get("/mcp/health", tags=["Health"])
async def mcp_health(
    auth_context: AuthContext = Depends(get_auth_context),
    eln_client: ELNAPIClient = Depends(get_eln_client),
):
    """MCP health check endpoint (requires authentication)."""
    connection_status = eln_client.check_connection()

    return {
        "status": "ok" if connection_status["eln_connected"] else "degraded",
        "eln_connected": connection_status["eln_connected"],
        "authentication": "bearer",
        "auth_mode": auth_context.mode,
        "identity_scope": "per_user"
        if auth_context.mode != SHARED_TOKEN_MODE
        else "shared_service_account",
        "eln_version": connection_status.get("elabftw_version"),
        "tls_mode": connection_status.get("tls_mode"),
        "tls_warning": connection_status.get("tls_warning"),
        "error": connection_status.get("error"),
    }


@app.post("/mcp/search_entries", tags=["Tools"])
async def search_entries(
    request: Request,
    auth_context: AuthContext = Depends(get_auth_context),
    eln_client: ELNAPIClient = Depends(get_eln_client),
):
    """
    Search for entries in the ELN.

    Request body:
    {
        "query": "search term",
        "limit": 50
    }
    """
    try:
        body = await request.json()
    except Exception as exc:
        logger.warning("Invalid JSON in request: %s", str(exc)[:50])
        raise HTTPException(status_code=400, detail="Invalid JSON")

    query = body.get("query", "")
    limit = body.get("limit", 50)

    if not query:
        raise HTTPException(status_code=400, detail="query parameter is required")

    try:
        log_tool_call(
            "search_entries",
            {
                "query": query,
                "limit": limit,
                "subject": auth_context.subject,
            },
        )
        result = eln_client.search_entries(query, limit)

        return create_safe_response(
            success=True,
            data=result,
        )
    except ValueError as exc:
        logger.warning("search_entries validation: %s", str(exc)[:100])
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError:
        logger.warning("search_entries authorization failed for subject %s", auth_context.subject)
        raise HTTPException(status_code=401, detail="Unauthorized")
    except Exception as exc:
        logger.error("search_entries error: %s", str(exc)[:100])
        raise HTTPException(
            status_code=500,
            detail="Error searching entries",
        )


@app.post("/mcp/get_entry", tags=["Tools"])
async def get_entry(
    request: Request,
    auth_context: AuthContext = Depends(get_auth_context),
    eln_client: ELNAPIClient = Depends(get_eln_client),
):
    """
    Retrieve a specific entry from the ELN.

    Request body:
    {
        "entry_id": "entry-123"
    }
    """
    try:
        body = await request.json()
    except Exception as exc:
        logger.warning("Invalid JSON in request: %s", str(exc)[:50])
        raise HTTPException(status_code=400, detail="Invalid JSON")

    entry_id = body.get("entry_id", "")

    if not entry_id:
        raise HTTPException(status_code=400, detail="entry_id parameter is required")

    try:
        log_tool_call(
            "get_entry",
            {
                "entry_id": entry_id,
                "subject": auth_context.subject,
            },
        )
        result = eln_client.get_entry(entry_id)

        return create_safe_response(
            success=True,
            data=result,
        )
    except ValueError as exc:
        logger.warning("get_entry validation: %s", str(exc)[:100])
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        logger.info("Entry not found for subject %s", auth_context.subject)
        raise HTTPException(status_code=404, detail="Entry not found")
    except PermissionError:
        logger.warning("get_entry authorization failed for subject %s", auth_context.subject)
        raise HTTPException(status_code=401, detail="Unauthorized")
    except Exception as exc:
        logger.error("get_entry error: %s", str(exc)[:100])
        raise HTTPException(
            status_code=500,
            detail="Error retrieving entry",
        )


@app.get("/mcp/tools", tags=["MCP"])
async def list_tools(auth_context: AuthContext = Depends(get_auth_context)):
    """
    List available MCP tools.

    Returns tool definitions that the MCP client can use.
    """
    tools = get_tools()

    formatted_tools = [
        {
            "name": tool["name"],
            "description": tool["description"],
            "inputSchema": tool["inputSchema"],
        }
        for tool in tools
    ]

    return {
        "tools": formatted_tools,
        "auth_mode": auth_context.mode,
    }


@app.get("/mcp/info", tags=["MCP"])
async def server_info(auth_context: AuthContext = Depends(get_auth_context)):
    """Get MCP server information."""
    return {
        "name": "eln-mcp-server",
        "version": "1.1.0",
        "description": "Secure read-only access to eLabFTW experiments and items",
        "capabilities": {
            "tools": ["search_entries", "get_entry"],
            "authentication": "bearer",
            "read_only": True,
            "backend": "elabftw_api_v2",
        },
        "authentication": {
            "type": "bearer",
            "mode": auth_context.mode,
            "client_token_env_var": "ELN_MCP_BEARER_TOKEN",
        },
        "deployment": {
            "public_base_url": public_base_url,
            "client_server_url_env_var": "ELN_MCP_SERVER_URL",
        },
        "upstream": {
            "identity_mode": "shared_service_token"
            if auth_context.mode == SHARED_TOKEN_MODE
            else "per_user_bearer_passthrough",
            "tls_mode": eln_client_config.tls_mode if eln_client_config else None,
        },
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Handle HTTP exceptions with safe error messages."""
    logger.warning("HTTP %s: %s", exc.status_code, exc.detail)

    detail = exc.detail
    if exc.status_code == 401:
        detail = "Unauthorized"
    elif exc.status_code == 403:
        detail = "Forbidden"
    elif exc.status_code >= 500:
        detail = "Internal server error"

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": detail,
            "status_code": exc.status_code,
        },
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handle unexpected exceptions."""
    logger.error("Unhandled exception: %s: %s", type(exc).__name__, str(exc)[:100])

    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "status_code": 500,
        },
    )


@app.get("/", tags=["Info"])
async def root():
    """API root endpoint."""
    return {
        "service": "ELN MCP Server",
        "version": "1.1.0",
        "endpoints": {
            "health": "/health",
            "mcp_health": "/mcp/health",
            "mcp_info": "/mcp/info",
            "mcp_tools": "/mcp/tools",
            "search": "/mcp/search_entries",
            "get_entry": "/mcp/get_entry",
        },
        "client_configuration": {
            "server_url_env_var": "ELN_MCP_SERVER_URL",
            "bearer_token_env_var": "ELN_MCP_BEARER_TOKEN",
        },
        "deployment": {
            "public_base_url": public_base_url,
        },
        "docs": "/docs",
    }


def main():
    """Run the MCP server."""
    host = os.getenv("MCP_SERVER_HOST", "127.0.0.1")
    port = int(os.getenv("MCP_SERVER_PORT", "8000"))

    logger_startup = setup_logging(
        log_file=os.getenv("LOG_FILE"),
        level=_parse_log_level(os.getenv("LOG_LEVEL")),
    )
    logger_startup.info("Starting server on %s:%s", host, port)
    logger_startup.info("Press Ctrl+C to stop")

    uvicorn.run(
        "server.main:app",
        host=host,
        port=port,
        log_level=os.getenv("UVICORN_LOG_LEVEL", "info"),
        access_log=False,
    )


if __name__ == "__main__":
    main()
