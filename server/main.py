"""
Main MCP server for ELN integration.

This service exposes both authenticated helper endpoints and a proper
streamable HTTP MCP transport at POST /mcp so Codex can discover tools and
invoke them through the standard MCP initialize/tools flow.
"""

if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Generator, Optional

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from server.auth import AuthContext, BearerTokenAuth, SHARED_TOKEN_MODE
from server.eln_api import ELNAPIClient, ELNClientConfig, create_eln_client, load_eln_client_config
from server.logging_config import get_logger, setup_logging
from server.security import create_safe_response, log_tool_call
from server.tools import get_tools

ENV_FILE = Path(__file__).resolve().parent.parent / "setup" / ".env"
load_dotenv(ENV_FILE, override=False)

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_VERSION = "1.2.0"

logger = get_logger()
eln_client_config: Optional[ELNClientConfig] = None
auth_handler: Optional[BearerTokenAuth] = None
public_base_url: Optional[str] = None


@dataclass(frozen=True)
class SessionState:
    """Track MCP session ownership and initialization state."""

    subject: str
    initialized: bool = False


class SessionStore:
    """In-memory session tracking for streamable HTTP MCP clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, SessionState] = {}

    def create(self, subject: str) -> str:
        session_id = str(uuid.uuid4())
        with self._lock:
            self._sessions[session_id] = SessionState(subject=subject, initialized=False)
        return session_id

    def get(self, session_id: Optional[str]) -> Optional[SessionState]:
        if not session_id:
            return None
        with self._lock:
            return self._sessions.get(session_id)

    def mark_initialized(self, session_id: str) -> None:
        with self._lock:
            existing = self._sessions.get(session_id)
            if not existing:
                raise KeyError(session_id)
            self._sessions[session_id] = SessionState(
                subject=existing.subject,
                initialized=True,
            )

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)


sessions = SessionStore()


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


def _server_info() -> Dict[str, Any]:
    """Return the stable MCP server identity payload."""
    return {
        "name": "eln-mcp-server",
        "version": SERVER_VERSION,
    }


def _send_sse_message(
    request_id: Any,
    *,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[Dict[str, Any]] = None,
    session_id: Optional[str] = None,
) -> Response:
    """Build an SSE response carrying one JSON-RPC MCP message."""
    payload: Dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": request_id,
    }
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result or {}

    body = f"event: message\ndata: {json.dumps(payload, ensure_ascii=True)}\n\n"
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id

    return Response(
        content=body,
        media_type="text/event-stream",
        headers=headers,
        status_code=status.HTTP_200_OK,
    )


def _get_session_for_request(request: Request, auth_context: AuthContext) -> str:
    """Validate the MCP session header for non-initialize MCP calls."""
    session_id = request.headers.get("Mcp-Session-Id")
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=400, detail="Missing or invalid Mcp-Session-Id")
    if session.subject != auth_context.subject:
        raise HTTPException(status_code=400, detail="Mcp-Session-Id does not match caller")
    return session_id


def _run_tool(
    tool_name: str,
    arguments: Dict[str, Any],
    auth_context: AuthContext,
) -> Dict[str, Any]:
    """Execute a single MCP tool call and return MCP-compatible content."""
    if not eln_client_config:
        raise HTTPException(status_code=500, detail="Server not ready")

    request_token = auth_context.upstream_api_token or eln_client_config.default_api_token
    if not request_token:
        raise HTTPException(status_code=500, detail="ELN client not initialized")

    client = create_eln_client(api_token=request_token, config=eln_client_config)
    try:
        if tool_name == "search_entries":
            query = arguments.get("query")
            limit = arguments.get("limit", 50)
            structured = client.search_entries(query=query, limit=limit)
            text = f"Found {structured['returned']} ELN entries."
        elif tool_name == "get_entry":
            entry_id = arguments.get("entry_id")
            structured = client.get_entry(entry_id=entry_id)
            text = f"Retrieved ELN entry {entry_id}."
        else:
            raise ValueError(f"Unknown tool: {tool_name}")

        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": structured,
        }
    finally:
        client.close()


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
    version=SERVER_VERSION,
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
        "version": SERVER_VERSION,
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
    Legacy helper endpoint for searching the ELN.

    The canonical MCP path is POST /mcp with method=tools/call.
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
    Legacy helper endpoint for retrieving an ELN entry.

    The canonical MCP path is POST /mcp with method=tools/call.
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
    return {
        "tools": get_tools(),
        "auth_mode": auth_context.mode,
    }


@app.get("/mcp/info", tags=["MCP"])
async def server_info(auth_context: AuthContext = Depends(get_auth_context)):
    """Get MCP server information."""
    return {
        **_server_info(),
        "description": "Secure read-only access to eLabFTW experiments and items",
        "transport": "streamable-http-sse",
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


@app.get("/mcp", tags=["MCP"])
async def mcp_transport_info(auth_context: AuthContext = Depends(get_auth_context)):
    """Human-readable MCP transport hint for browsers and probes."""
    return {
        **_server_info(),
        "transport": "streamable-http-sse",
        "usage": "Send JSON-RPC requests to POST /mcp with Authorization: Bearer <token>.",
    }


@app.post("/mcp", tags=["MCP"])
async def mcp_transport(
    request: Request,
    auth_context: AuthContext = Depends(get_auth_context),
):
    """Handle streamable HTTP MCP requests."""
    try:
        body = await request.json()
    except Exception as exc:
        logger.warning("Invalid JSON payload: %s", str(exc)[:80])
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON payload must be an object")

    method = body.get("method")
    request_id = body.get("id")

    if method == "initialize":
        session_id = sessions.create(auth_context.subject)
        result = {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {
                "tools": {
                    "listChanged": False,
                }
            },
            "serverInfo": _server_info(),
        }
        return _send_sse_message(request_id, result=result, session_id=session_id)

    session_id = _get_session_for_request(request, auth_context)

    if method == "notifications/initialized":
        sessions.mark_initialized(session_id)
        return Response(
            status_code=status.HTTP_202_ACCEPTED,
            headers={"Mcp-Session-Id": session_id},
        )

    if method == "ping":
        return _send_sse_message(request_id, result={}, session_id=session_id)

    if method == "tools/list":
        return _send_sse_message(
            request_id,
            result={"tools": get_tools()},
            session_id=session_id,
        )

    if method == "tools/call":
        params = body.get("params") or {}
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}

        try:
            result = _run_tool(tool_name, arguments, auth_context)
            return _send_sse_message(request_id, result=result, session_id=session_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Tool call failed for %s", tool_name)
            return _send_sse_message(
                request_id,
                result={
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
                session_id=session_id,
            )

    return _send_sse_message(
        request_id,
        error={"code": -32601, "message": f"Method not found: {method}"},
        session_id=session_id,
    )


@app.delete("/mcp", tags=["MCP"])
async def delete_mcp_session(
    request: Request,
    auth_context: AuthContext = Depends(get_auth_context),
):
    """Allow MCP clients to close a session explicitly."""
    session_id = _get_session_for_request(request, auth_context)
    sessions.delete(session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
        "version": SERVER_VERSION,
        "endpoints": {
            "health": "/health",
            "mcp_transport": "/mcp",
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
