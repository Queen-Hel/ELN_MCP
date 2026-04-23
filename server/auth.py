"""Authentication utilities for MCP server."""

import os
from dataclasses import dataclass
from secrets import compare_digest
from typing import Optional

from server.logging_config import get_logger
from server.security import fingerprint_secret

logger = get_logger()

SHARED_TOKEN_MODE = "shared_token"
USER_TOKEN_PASSTHROUGH_MODE = "user_token_passthrough"
SUPPORTED_AUTH_MODES = {SHARED_TOKEN_MODE, USER_TOKEN_PASSTHROUGH_MODE}


def _infer_auth_mode(configured_mode: Optional[str]) -> str:
    """Infer the authentication mode from configuration and deployment shape."""
    if configured_mode:
        normalized = configured_mode.strip().lower()
        if normalized not in SUPPORTED_AUTH_MODES:
            raise ValueError(
                f"Unsupported MCP_AUTH_MODE '{configured_mode}'. "
                f"Use one of: {', '.join(sorted(SUPPORTED_AUTH_MODES))}"
            )
        return normalized

    # Backward compatibility for single-user/local deployments.
    if os.getenv("ELN_API_TOKEN"):
        return SHARED_TOKEN_MODE

    # Hosted/multi-user deployments should default to per-user passthrough.
    return USER_TOKEN_PASSTHROUGH_MODE


@dataclass(frozen=True)
class AuthContext:
    """Request-scoped authentication context."""

    bearer_token: str
    mode: str
    subject: str

    @property
    def upstream_api_token(self) -> Optional[str]:
        """Return the ELN API token to use for this request, if provided by the caller."""
        if self.mode == USER_TOKEN_PASSTHROUGH_MODE:
            return self.bearer_token
        return None


class BearerTokenAuth:
    """Handler for Bearer token authentication."""
    
    def __init__(
        self,
        expected_token: Optional[str] = None,
        auth_mode: Optional[str] = None,
    ):
        """
        Initialize Bearer token authentication.
        
        Args:
            expected_token: Expected shared Bearer token for shared_token mode
            auth_mode: Authentication mode override (falls back to MCP_AUTH_MODE env var)
        """
        self.mode = _infer_auth_mode(auth_mode or os.getenv("MCP_AUTH_MODE"))
        self.expected_token = expected_token or os.getenv("MCP_SERVER_TOKEN")

        if self.mode == SHARED_TOKEN_MODE and not self.expected_token:
            raise ValueError(
                "MCP_SERVER_TOKEN must be set when MCP_AUTH_MODE=shared_token"
            )

    def authenticate(self, auth_header: Optional[str]) -> Optional[AuthContext]:
        """
        Authenticate a request from the Authorization header.
        
        Args:
            auth_header: Authorization header value (e.g., "Bearer <token>")
            
        Returns:
            AuthContext if token is valid, otherwise None
        """
        token = self._extract_bearer_token(auth_header)
        if not token:
            return None

        if self.mode == USER_TOKEN_PASSTHROUGH_MODE:
            return AuthContext(
                bearer_token=token,
                mode=self.mode,
                subject=f"user:{fingerprint_secret(token)}",
            )

        if compare_digest(token, self.expected_token or ""):
            return AuthContext(
                bearer_token=token,
                mode=self.mode,
                subject="shared-service-token",
            )

        logger.warning("Authentication failed: invalid shared bearer token")
        return None

    @staticmethod
    def _extract_bearer_token(auth_header: Optional[str]) -> Optional[str]:
        """
        Parse the bearer token from an Authorization header.
        
        Args:
            auth_header: Authorization header value
            
        Returns:
            Token string or None
        """
        if not auth_header:
            logger.warning("Missing Authorization header")
            return None

        if not isinstance(auth_header, str):
            logger.warning("Authorization header is not a string")
            return None

        parts = auth_header.strip().split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            logger.warning("Invalid Authorization header format")
            return None

        token = parts[1].strip()
        if not token:
            logger.warning("Bearer token is empty")
            return None

        return token


def get_token_from_request(headers: dict) -> Optional[str]:
    """
    Extract token from request headers.
    
    Args:
        headers: Request headers dictionary
        
    Returns:
        Token string or None
    """
    auth_header = headers.get("Authorization") or headers.get("authorization")
    
    if not auth_header:
        return None
    
    parts = auth_header.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    
    return None


def require_auth(auth_handler: BearerTokenAuth, auth_header: Optional[str]) -> bool:
    """
    Enforce authentication requirement.
    
    Args:
        auth_handler: BearerTokenAuth instance
        auth_header: Authorization header value
        
    Returns:
        True if authenticated, False otherwise
    """
    if not auth_handler.authenticate(auth_header):
        logger.warning("Authentication check failed")
        return False
    
    logger.debug("Authentication successful")
    return True
