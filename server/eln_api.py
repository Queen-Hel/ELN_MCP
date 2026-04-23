"""ELN API client for secure communication with an eLabFTW-backed ELN."""

import html
import os
import re
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import requests
from requests.adapters import HTTPAdapter
from urllib3.poolmanager import PoolManager

from server.logging_config import get_logger
from server.security import (
    filter_entry_fields,
    validate_query,
    validate_entry_id,
    sanitize_error_message,
    log_tool_call,
)

logger = get_logger()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
API_PREFIX = "/api/v2"
ENTITY_ROUTE_ALIASES = {
    "experiment": "experiments",
    "experiments": "experiments",
    "item": "items",
    "items": "items",
}
ENTITY_LABELS = {
    "experiments": "experiment",
    "items": "item",
}
DEFAULT_ELN_TIMEOUT_SECONDS = 30


class ELNTLSAdapter(HTTPAdapter):
    """Requests adapter that supports custom TLS settings for internal ELN servers."""

    def __init__(
        self,
        ssl_context: ssl.SSLContext,
        assert_hostname: Optional[bool] = None,
        **kwargs,
    ):
        self.ssl_context = ssl_context
        self.assert_hostname = assert_hostname
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["ssl_context"] = self.ssl_context
        if self.assert_hostname is not None:
            pool_kwargs["assert_hostname"] = self.assert_hostname
        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs,
        )

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        proxy_kwargs["ssl_context"] = self.ssl_context
        if self.assert_hostname is not None:
            proxy_kwargs["assert_hostname"] = self.assert_hostname
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def _parse_bool_env(value: Optional[str], default: bool = False) -> bool:
    """Parse a boolean-ish environment variable value."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int_env(value: Optional[str], default: int, minimum: int = 1) -> int:
    """Parse an integer environment variable with a safe fallback."""
    if value is None:
        return default

    try:
        parsed = int(value)
    except ValueError:
        logger.warning(
            "Invalid integer value '%s'; using default %s",
            value,
            default,
        )
        return default

    return max(parsed, minimum)


def _resolve_optional_path(path_value: Optional[str]) -> Optional[str]:
    """Resolve an optional filesystem path relative to the project root."""
    if not path_value:
        return None

    candidate = Path(path_value).expanduser()
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()

    if not candidate.exists():
        raise ValueError(f"Configured certificate path does not exist: {candidate}")

    return str(candidate)


def _normalize_api_base_url(base_url: str) -> str:
    """Accept either the ELN root URL or an explicit /api/v2 URL."""
    normalized = base_url.rstrip("/")
    if normalized.endswith(API_PREFIX):
        return normalized
    return f"{normalized}{API_PREFIX}"


def _build_author(entity: Dict[str, Any]) -> Optional[str]:
    """Extract a single author string from the eLabFTW entity payload."""
    if entity.get("fullname"):
        return entity["fullname"]

    name_parts = [entity.get("firstname"), entity.get("lastname")]
    author = " ".join(part for part in name_parts if part)
    return author or None


def _strip_html(text: Optional[str]) -> str:
    """Collapse HTML content to a plain-text preview."""
    if not text:
        return ""

    plain_text = re.sub(r"<[^>]+>", " ", text)
    plain_text = html.unescape(plain_text)
    plain_text = re.sub(r"\s+", " ", plain_text).strip()
    return plain_text


def _truncate(text: str, max_length: int) -> str:
    """Trim long strings while keeping them readable in tool output."""
    if len(text) <= max_length:
        return text
    return text[: max_length - 3].rstrip() + "..."


def _parse_tags(raw_tags: Any) -> List[str]:
    """Normalize the eLabFTW tag format to a simple list of strings."""
    if raw_tags is None:
        return []
    if isinstance(raw_tags, list):
        return [str(tag).strip() for tag in raw_tags if str(tag).strip()]
    if isinstance(raw_tags, str):
        return [tag.strip() for tag in raw_tags.split("|") if tag.strip()]
    return [str(raw_tags).strip()]


def _build_entry_id(entity_route: str, entity_id: Any) -> str:
    """Build the typed entry ID returned to MCP clients."""
    return f"{ENTITY_LABELS[entity_route]}:{entity_id}"


def _build_tls_adapter(ca_bundle_path: str, disable_hostname_check: bool) -> ELNTLSAdapter:
    """Create a TLS adapter for internal certificates or explicit certificate pinning."""
    ssl_context = ssl.create_default_context(cafile=ca_bundle_path)
    if disable_hostname_check:
        ssl_context.check_hostname = False
    return ELNTLSAdapter(
        ssl_context=ssl_context,
        assert_hostname=False if disable_hostname_check else None,
    )


def _describe_tls_mode(
    ca_bundle_path: Optional[str],
    disable_hostname_check: bool,
) -> str:
    """Return a stable description of the current TLS verification mode."""
    if ca_bundle_path and disable_hostname_check:
        return "compatibility_pinned_ca_bundle_no_hostname_check"
    if ca_bundle_path:
        return "strict_pinned_ca_bundle"
    return "strict_system_trust"


@dataclass(frozen=True)
class ELNClientConfig:
    """Static ELN client settings shared across requests."""

    base_url: str
    timeout: int = DEFAULT_ELN_TIMEOUT_SECONDS
    ca_bundle_path: Optional[str] = None
    disable_hostname_check: bool = False
    default_api_token: Optional[str] = None

    @property
    def tls_mode(self) -> str:
        """Describe the configured TLS behavior."""
        return _describe_tls_mode(self.ca_bundle_path, self.disable_hostname_check)


class ELNAPIClient:
    """Client for communicating with the eLabFTW REST API."""

    def __init__(
        self,
        base_url: str,
        api_token: str,
        timeout: int = 30,
        ca_bundle_path: Optional[str] = None,
        disable_hostname_check: bool = False,
    ):
        """
        Initialize ELN API client.

        Args:
            base_url: ELN base URL or explicit API base URL
            api_token: ELN API key
            timeout: Request timeout in seconds
            ca_bundle_path: Optional PEM/CRT file for trusted ELN certificates
            disable_hostname_check: Use only with a pinned internal certificate

        Raises:
            ValueError: If required settings are missing or invalid
        """
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url must be a non-empty string")

        if not api_token or not isinstance(api_token, str):
            raise ValueError("api_token must be a non-empty string")

        if disable_hostname_check and not ca_bundle_path:
            raise ValueError(
                "ELN_TLS_DISABLE_HOSTNAME_CHECK requires ELN_CA_BUNDLE to be set"
            )

        self.base_url = _normalize_api_base_url(base_url)
        self.api_token = api_token
        self.timeout = timeout
        self.ca_bundle_path = ca_bundle_path
        self.disable_hostname_check = disable_hostname_check
        self.tls_mode = _describe_tls_mode(ca_bundle_path, disable_hostname_check)
        self.tls_warning = None
        self.session = requests.Session()

        self.session.headers.update({
            "Authorization": self.api_token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "ELN-MCP-Server/1.0",
        })

        if ca_bundle_path:
            if disable_hostname_check:
                adapter = _build_tls_adapter(ca_bundle_path, disable_hostname_check=True)
                self.session.mount("https://", adapter)
            else:
                self.session.verify = ca_bundle_path

        verify_description: Union[bool, str]
        if ca_bundle_path:
            verify_description = ca_bundle_path
        else:
            verify_description = True

        logger.info(f"ELN API client initialized for: {self.base_url}")
        logger.info(
            "ELN TLS verification configured: ca_bundle=%s hostname_check=%s",
            verify_description,
            not disable_hostname_check,
        )
        if self.disable_hostname_check:
            self.tls_warning = (
                "Temporary TLS compatibility mode is enabled because the ELN "
                "certificate does not match the configured hostname. Replace "
                "the ELN server certificate with one that includes the ELN "
                "hostname, then set ELN_TLS_DISABLE_HOSTNAME_CHECK=false."
            )
            logger.warning(self.tls_warning)

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """
        Make HTTP request to ELN API with error handling.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint (without base URL)
            params: Query parameters
            json_data: JSON body data

        Returns:
            Parsed JSON response

        Raises:
            Exception: For network or API errors
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"

        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                json=json_data,
                timeout=self.timeout,
            )

            log_tool_call("_make_request", {
                "method": method,
                "endpoint": endpoint,
                "status_code": response.status_code,
            })

            response_text = response.text.strip()
            lowered_text = response_text.lower()

            if response.status_code == 401:
                raise PermissionError("Authentication failed with ELN API")
            if response.status_code == 403:
                raise PermissionError("Access denied by ELN API")
            if response.status_code == 404:
                raise FileNotFoundError("Resource not found in ELN")
            if response.status_code == 400 and "api key" in lowered_text:
                raise PermissionError("Authentication failed with ELN API")
            if response.status_code >= 400:
                logger.error(f"API error {response.status_code}: {response_text[:100]}")
                raise Exception(f"ELN API error: {response.status_code}")

            return response.json()

        except requests.exceptions.Timeout:
            logger.error(f"Request timeout to {endpoint}")
            raise TimeoutError("ELN API request timed out")
        except requests.exceptions.SSLError as e:
            logger.error(f"TLS verification failed: {str(e)[:120]}")
            raise ConnectionError(
                "TLS verification failed while connecting to ELN API"
            )
        except requests.exceptions.ConnectionError as e:
            logger.error(f"Connection error: {str(e)[:100]}")
            raise ConnectionError("Cannot connect to ELN API")
        except ValueError:
            logger.error("Invalid JSON response")
            raise ValueError("Invalid response from ELN API")

    def _normalize_entity(self, entity: Dict[str, Any], entity_route: str) -> Dict[str, Any]:
        """Project a raw eLabFTW entity into the MCP server's safe entry shape."""
        preview_text = _strip_html(entity.get("body") or entity.get("body_html"))

        normalized = {
            "id": _build_entry_id(entity_route, entity.get("id")),
            "entry_type": ENTITY_LABELS[entity_route],
            "title": entity.get("title"),
            "date": entity.get("date"),
            "created_at": entity.get("created_at"),
            "updated_at": entity.get("modified_at"),
            "author": _build_author(entity),
            "summary": _truncate(preview_text, 240) if preview_text else None,
            "tags": _parse_tags(entity.get("tags")),
            "status": entity.get("status_title") or entity.get("status"),
            "content_preview": _truncate(preview_text, 800) if preview_text else None,
        }

        compact = {
            key: value
            for key, value in normalized.items()
            if value not in (None, "", [], {})
        }
        return filter_entry_fields(compact)

    def _search_entity_type(self, entity_route: str, query: str, limit: int) -> List[Dict[str, Any]]:
        """Search a single eLabFTW entity type and normalize the results."""
        result = self._make_request(
            method="GET",
            endpoint=f"/{entity_route}",
            params={"q": query, "limit": limit},
        )

        if not isinstance(result, list):
            raise ValueError("Unexpected response from ELN API")

        return [
            self._normalize_entity(entry, entity_route)
            for entry in result
            if isinstance(entry, dict)
        ]

    def _resolve_entry_candidates(self, entry_id: str) -> List[Tuple[str, int]]:
        """Resolve the typed MCP entry ID to one or more eLabFTW routes."""
        if not validate_entry_id(entry_id):
            raise ValueError("Invalid entry ID format")

        raw_entry_id = entry_id.strip()
        if ":" in raw_entry_id:
            prefix, numeric_id = raw_entry_id.split(":", 1)
            entity_route = ENTITY_ROUTE_ALIASES.get(prefix.lower())
            if not entity_route or not numeric_id.isdigit():
                raise ValueError(
                    "Entry ID must use the format experiment:<id> or item:<id>"
                )
            return [(entity_route, int(numeric_id))]

        if raw_entry_id.isdigit():
            numeric_id = int(raw_entry_id)
            return [("experiments", numeric_id), ("items", numeric_id)]

        raise ValueError("Entry ID must use the format experiment:<id> or item:<id>")

    def get_info(self) -> Dict[str, Any]:
        """Return eLabFTW instance metadata for health reporting."""
        result = self._make_request(method="GET", endpoint="/info")
        if not isinstance(result, dict):
            raise ValueError("Unexpected response from ELN API")
        return result

    def check_connection(self) -> Dict[str, Any]:
        """Check whether the upstream ELN API is reachable and authenticated."""
        try:
            info = self.get_info()
            return {
                "eln_connected": True,
                "elabftw_version": info.get("elabftw_version"),
                "tls_mode": self.tls_mode,
                "tls_warning": self.tls_warning,
            }
        except Exception as e:
            logger.warning(f"ELN connectivity check failed: {str(e)[:120]}")
            return {
                "eln_connected": False,
                "error": sanitize_error_message(e),
                "tls_mode": self.tls_mode,
                "tls_warning": self.tls_warning,
            }

    def search_entries(self, query: str, limit: int = 50) -> Dict[str, Any]:
        """
        Search experiments and items in the ELN.

        Args:
            query: Search query string
            limit: Maximum combined results to return

        Returns:
            Dictionary with normalized search results

        Raises:
            ValueError: If query is invalid
            Exception: For API errors
        """
        if not validate_query(query):
            raise ValueError("Invalid search query")

        if not isinstance(limit, int) or limit < 1 or limit > 1000:
            limit = min(limit, 1000) if limit > 0 else 50

        log_tool_call("search_entries", {"query": query, "limit": limit})

        try:
            experiment_entries = self._search_entity_type("experiments", query, limit)
            item_entries = self._search_entity_type("items", query, limit)

            entries = experiment_entries + item_entries
            entries.sort(
                key=lambda entry: (
                    entry.get("updated_at")
                    or entry.get("created_at")
                    or entry.get("date")
                    or ""
                ),
                reverse=True,
            )

            limited_entries = entries[:limit]

            logger.info(f"Search completed: {len(limited_entries)} results")
            return {
                "entries": limited_entries,
                "returned": len(limited_entries),
                "source_counts": {
                    "experiments": len(experiment_entries),
                    "items": len(item_entries),
                },
            }

        except Exception as e:
            logger.error(f"Search failed: {str(e)[:100]}")
            raise

    def get_entry(self, entry_id: str) -> Dict[str, Any]:
        """
        Retrieve a specific experiment or item from the ELN.

        Args:
            entry_id: Typed entry ID (for example experiment:1494)

        Returns:
            Normalized entry data

        Raises:
            ValueError: If entry_id is invalid or ambiguous
            FileNotFoundError: If entry not found
            Exception: For API errors
        """
        candidates = self._resolve_entry_candidates(entry_id)
        matches: List[Dict[str, Any]] = []

        log_tool_call("get_entry", {"entry_id": entry_id})

        try:
            for entity_route, numeric_id in candidates:
                try:
                    result = self._make_request(
                        method="GET",
                        endpoint=f"/{entity_route}/{numeric_id}",
                    )
                except FileNotFoundError:
                    continue

                if not isinstance(result, dict):
                    raise ValueError("Unexpected response from ELN API")

                matches.append({
                    "entry": self._normalize_entity(result, entity_route),
                })

            if not matches:
                logger.warning(f"Entry not found: {entry_id}")
                raise FileNotFoundError("Entry not found")

            if len(matches) > 1:
                raise ValueError(
                    "Entry ID is ambiguous. Use experiment:<id> or item:<id>."
                )

            logger.info(f"Entry retrieved: {entry_id}")
            return matches[0]

        except FileNotFoundError:
            raise
        except Exception as e:
            logger.error(f"Get entry failed: {str(e)[:100]}")
            raise

    def close(self):
        """Close the session."""
        if self.session:
            self.session.close()
            logger.info("ELN API client session closed")


def create_eln_client(
    base_url: Optional[str] = None,
    api_token: Optional[str] = None,
    config: Optional[ELNClientConfig] = None,
) -> ELNAPIClient:
    """
    Factory function to create an ELN API client with environment variable fallback.

    Args:
        base_url: ELN base URL (falls back to ELN_BASE_URL env var)
        api_token: ELN API token (falls back to ELN_API_TOKEN env var)
        config: Preloaded ELN client configuration

    Returns:
        ELNAPIClient instance

    Raises:
        ValueError: If required settings are missing
    """
    config = config or load_eln_client_config(require_api_token=api_token is None)
    base_url = base_url or config.base_url
    api_token = api_token or config.default_api_token

    if not api_token:
        raise ValueError("ELN API token not provided for this request")

    return ELNAPIClient(
        base_url=base_url,
        api_token=api_token,
        timeout=config.timeout,
        ca_bundle_path=config.ca_bundle_path,
        disable_hostname_check=config.disable_hostname_check,
    )


def load_eln_client_config(require_api_token: bool = True) -> ELNClientConfig:
    """
    Load ELN client configuration from the environment.

    Args:
        require_api_token: Whether a shared/default ELN token must exist

    Returns:
        ELNClientConfig instance

    Raises:
        ValueError: If required settings are missing
    """
    base_url = os.getenv("ELN_BASE_URL")
    default_api_token = os.getenv("ELN_API_TOKEN")
    ca_bundle_path = _resolve_optional_path(os.getenv("ELN_CA_BUNDLE"))
    disable_hostname_check = _parse_bool_env(
        os.getenv("ELN_TLS_DISABLE_HOSTNAME_CHECK"),
        default=False,
    )
    timeout = _parse_int_env(
        os.getenv("ELN_REQUEST_TIMEOUT"),
        default=DEFAULT_ELN_TIMEOUT_SECONDS,
        minimum=1,
    )

    if not base_url:
        raise ValueError("ELN_BASE_URL not provided and not set in environment")
    if require_api_token and not default_api_token:
        raise ValueError("ELN_API_TOKEN not provided and not set in environment")

    return ELNClientConfig(
        base_url=base_url,
        timeout=timeout,
        ca_bundle_path=ca_bundle_path,
        disable_hostname_check=disable_hostname_check,
        default_api_token=default_api_token,
    )
