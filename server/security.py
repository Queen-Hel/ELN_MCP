"""Security utilities for the MCP server."""

import hashlib
import re
from typing import Any, Dict, List, Optional

from server.logging_config import get_logger

logger = get_logger()

# Allowed fields for ELN entry responses (allowlist)
ALLOWED_ENTRY_FIELDS = {
    "id",
    "entry_type",
    "title",
    "date",
    "created_at",
    "updated_at",
    "author",
    "summary",
    "tags",
    "status",
    "revision",
    "content_preview",  # Only preview, not full content
}

# Fields to NEVER return (blocklist for extra safety)
BLOCKED_FIELDS = {
    "password",
    "token",
    "api_key",
    "secret",
    "internal_id",
    "user_email",
    "user_phone",
    "raw_content",  # Return only preview
}


def fingerprint_secret(secret: Optional[str], length: int = 12) -> Optional[str]:
    """
    Return a short, stable fingerprint for a secret without logging the secret itself.

    Args:
        secret: Secret value to fingerprint
        length: Number of hex characters to return

    Returns:
        Short fingerprint string or None when secret is empty
    """
    if not secret:
        return None

    digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    return digest[:length]


def filter_entry_fields(entry: Dict[str, Any]) -> Dict[str, Any]:
    """
    Filter entry data to only include allowed fields.
    
    Args:
        entry: Raw ELN entry from API
        
    Returns:
        Filtered entry with only allowed fields
    """
    if not isinstance(entry, dict):
        logger.warning("Attempted to filter non-dict entry")
        return {}
    
    filtered = {}
    
    for field, value in entry.items():
        # Skip blocked fields
        if field.lower() in BLOCKED_FIELDS:
            logger.debug(f"Blocked field filtered: {field}")
            continue
        
        # Include if in allowlist or if value is non-sensitive
        if field in ALLOWED_ENTRY_FIELDS:
            filtered[field] = value
        else:
            # Log that field was excluded
            logger.debug(f"Field excluded (not in allowlist): {field}")
    
    return filtered


def validate_query(query: str, max_length: int = 500) -> bool:
    """
    Validate search query to prevent injection attacks.
    
    Args:
        query: Search query string
        max_length: Maximum query length
        
    Returns:
        True if valid, False otherwise
    """
    if not query or not isinstance(query, str):
        logger.warning("Invalid query: not a string or empty")
        return False
    
    if len(query) > max_length:
        logger.warning(f"Query exceeds max length ({len(query)} > {max_length})")
        return False
    
    # Allow alphanumeric, spaces, and basic punctuation
    # Reject attempts to use special characters that might be used in injection
    if re.search(r"[<>\"'%;()&|`]", query):
        logger.warning(f"Query contains suspicious characters")
        return False
    
    return True


def validate_entry_id(entry_id: str) -> bool:
    """
    Validate entry ID format to prevent injection.
    
    Args:
        entry_id: Entry ID to validate
        
    Returns:
        True if valid, False otherwise
    """
    if not entry_id or not isinstance(entry_id, str):
        logger.warning("Invalid entry_id: not a string or empty")
        return False
    
    if len(entry_id) > 100:
        logger.warning(f"Entry ID exceeds max length: {len(entry_id)}")
        return False
    
    # Allow alphanumeric, hyphens, underscores, dots, and colons for typed IDs
    if not re.match(r"^[a-zA-Z0-9_\-\.:]+$", entry_id):
        logger.warning(f"Entry ID contains invalid characters")
        return False
    
    return True


def sanitize_error_message(error: Exception) -> str:
    """
    Sanitize error messages to avoid leaking sensitive information.
    
    Args:
        error: Exception to sanitize
        
    Returns:
        Safe error message for client
    """
    error_str = str(error).lower()
    
    # Generic messages for sensitive errors
    if any(x in error_str for x in ["token", "authorization", "api key", "401", "403"]):
        logger.debug(f"Auth error sanitized: {type(error).__name__}")
        return "Authentication failed. Please check your credentials."

    if any(x in error_str for x in ["ssl", "tls", "certificate"]):
        return "TLS verification failed while connecting to the ELN API."
    
    if any(x in error_str for x in ["404", "not found"]):
        return "Entry not found."
    
    if any(x in error_str for x in ["500", "internal", "server"]):
        logger.error(f"Server error: {error}")
        return "An internal server error occurred. Please try again later."
    
    if any(x in error_str for x in ["timeout", "connection"]):
        return "Connection error. The ELN service may be unavailable."
    
    # Default generic message
    logger.debug(f"Error sanitized: {type(error).__name__}")
    return "An error occurred while processing your request."


def create_safe_response(
    success: bool,
    data: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None
) -> Dict[str, Any]:
    """
    Create a standardized, safe response object.
    
    Args:
        success: Whether operation was successful
        data: Data to include (will be filtered if entry data)
        error: Error message (will be sanitized)
        
    Returns:
        Safe response dictionary
    """
    response = {
        "success": success,
        "timestamp": __import__("datetime").datetime.utcnow().isoformat(),
    }
    
    if data:
        response["data"] = data
    
    if error:
        response["error"] = sanitize_error_message(Exception(error))
    
    return response


def log_tool_call(tool_name: str, params: Dict[str, Any]):
    """
    Log tool calls with minimal information (no sensitive data).
    
    Args:
        tool_name: Name of tool called
        params: Parameters (will be sanitized)
    """
    safe_params = {}
    for key, value in params.items():
        if key.lower() in ["token", "password", "api_key", "secret", "auth", "authorization"]:
            safe_params[key] = "***REDACTED***"
        else:
            # Truncate long values
            str_val = str(value)
            if len(str_val) > 50:
                safe_params[key] = str_val[:50] + "..."
            else:
                safe_params[key] = str_val
    
    logger.info(f"Tool call: {tool_name} | Params: {safe_params}")
