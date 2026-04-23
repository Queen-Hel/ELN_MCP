"""Check whether the ELN can be reached with strict TLS verification."""

from __future__ import annotations

import os
import ssl
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.poolmanager import PoolManager


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "setup" / ".env")
API_PREFIX = "/api/v2"


class TLSAdapter(HTTPAdapter):
    """Requests adapter for a pinned certificate with hostname checks disabled."""

    def __init__(self, ssl_context: ssl.SSLContext, **kwargs):
        self.ssl_context = ssl_context
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["ssl_context"] = self.ssl_context
        pool_kwargs["assert_hostname"] = False
        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs,
        )

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        proxy_kwargs["ssl_context"] = self.ssl_context
        proxy_kwargs["assert_hostname"] = False
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def parse_bool(value: str | None, default: bool = False) -> bool:
    """Parse a boolean-ish environment variable value."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def normalize_api_base_url(base_url: str) -> str:
    """Accept either the ELN root URL or an explicit /api/v2 URL."""
    normalized = base_url.rstrip("/")
    if normalized.endswith(API_PREFIX):
        return normalized
    return f"{normalized}{API_PREFIX}"


def resolve_optional_path(path_value: str | None) -> str | None:
    """Resolve an optional path relative to the repo root."""
    if not path_value:
        return None

    candidate = Path(path_value).expanduser()
    if not candidate.is_absolute():
        candidate = (ROOT / candidate).resolve()
    return str(candidate)


def describe_tls_mode(ca_bundle_path: str | None, disable_hostname_check: bool) -> str:
    """Return a stable description of the active TLS mode."""
    if ca_bundle_path and disable_hostname_check:
        return "compatibility_pinned_ca_bundle_no_hostname_check"
    if ca_bundle_path:
        return "strict_pinned_ca_bundle"
    return "strict_system_trust"


def create_current_mode_session(
    ca_bundle_path: str | None,
    disable_hostname_check: bool,
) -> requests.Session:
    """Build a session that matches the current ELN client configuration."""
    session = requests.Session()
    if ca_bundle_path:
        if disable_hostname_check:
            ssl_context = ssl.create_default_context(cafile=ca_bundle_path)
            ssl_context.check_hostname = False
            session.mount("https://", TLSAdapter(ssl_context))
        else:
            session.verify = ca_bundle_path
    return session


def create_strict_session(ca_bundle_path: str | None) -> requests.Session:
    """Build a session that enforces hostname verification."""
    session = requests.Session()
    if ca_bundle_path:
        session.verify = ca_bundle_path
    return session


def probe_info_endpoint(
    session: requests.Session,
    api_base_url: str,
    api_token: str,
) -> tuple[bool, str]:
    """Probe the eLabFTW info endpoint and return a compact status."""
    response = session.get(
        f"{api_base_url}/info",
        headers={
            "Authorization": api_token,
            "Accept": "application/json",
        },
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    version = payload.get("elabftw_version")
    return True, f"HTTP {response.status_code}, elabftw_version={version}"


def inspect_certificate(hostname: str, port: int) -> dict:
    """Read the leaf certificate subject and SAN values from the ELN host."""
    pem_text = ssl.get_server_certificate((hostname, port))
    temp_path = Path(tempfile.gettempdir()) / "eln_tls_check.pem"
    temp_path.write_text(pem_text, encoding="utf-8")
    decoded = ssl._ssl._test_decode_cert(str(temp_path))
    try:
        temp_path.unlink()
    except OSError:
        pass

    return {
        "subject": decoded.get("subject"),
        "issuer": decoded.get("issuer"),
        "subject_alt_name": decoded.get("subjectAltName"),
    }


def main() -> int:
    """Run the TLS migration check."""
    base_url = os.getenv("ELN_BASE_URL")
    api_token = os.getenv("ELN_API_TOKEN")
    ca_bundle_path = resolve_optional_path(os.getenv("ELN_CA_BUNDLE"))
    disable_hostname_check = parse_bool(
        os.getenv("ELN_TLS_DISABLE_HOSTNAME_CHECK"),
        default=False,
    )

    if not base_url or not api_token:
        print("ELN_BASE_URL and ELN_API_TOKEN must be set in setup/.env.")
        return 2

    api_base_url = normalize_api_base_url(base_url)
    parsed = urlparse(api_base_url)
    hostname = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    print(f"ELN API base URL: {api_base_url}")
    print(
        "Current TLS mode: "
        + describe_tls_mode(ca_bundle_path, disable_hostname_check)
    )
    if ca_bundle_path:
        print(f"Configured CA bundle: {ca_bundle_path}")
    print()

    try:
        cert_info = inspect_certificate(hostname, port)
        print("Remote certificate:")
        print(f"  subject: {cert_info['subject']}")
        print(f"  issuer: {cert_info['issuer']}")
        print(f"  subjectAltName: {cert_info['subject_alt_name']}")
        print()
    except Exception as exc:
        print(f"Could not inspect remote certificate: {type(exc).__name__}: {exc}")
        print()

    current_session = create_current_mode_session(ca_bundle_path, disable_hostname_check)
    strict_session = create_strict_session(ca_bundle_path)

    current_ok = False
    strict_ok = False

    try:
        current_ok, message = probe_info_endpoint(current_session, api_base_url, api_token)
        print(f"Current config probe: OK ({message})")
    except Exception as exc:
        print(f"Current config probe: FAIL ({type(exc).__name__}: {exc})")

    try:
        strict_ok, message = probe_info_endpoint(strict_session, api_base_url, api_token)
        print(f"Strict TLS probe: OK ({message})")
    except Exception as exc:
        print(f"Strict TLS probe: FAIL ({type(exc).__name__}: {exc})")

    print()
    if strict_ok:
        print(
            "Strict TLS works. You can set ELN_TLS_DISABLE_HOSTNAME_CHECK=false "
            "or remove it from setup/.env."
        )
        return 0

    if current_ok and disable_hostname_check:
        print(
            "The current compatibility mode still works, but the ELN server "
            "certificate has not been fixed yet."
        )
    else:
        print("Strict TLS is not ready yet.")

    return 1


if __name__ == "__main__":
    sys.exit(main())
