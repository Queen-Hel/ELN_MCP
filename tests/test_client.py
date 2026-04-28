"""
Manual smoke-test client for the ELN MCP Server.

Start the server first:
    python -m server.main

Then run this test in a new terminal:
    python tests/test_client.py
"""

import json
import os
import sys
from typing import Any, Dict, Optional

import requests


class ELNMCPTestClient:
    """Manual smoke-test client for the ELN MCP server."""

    def __init__(self, base_url: str = None, token: str = None):
        """
        Initialize the test client.

        Args:
            base_url: Server URL. Falls back to ELN_MCP_SERVER_URL or localhost.
            token: Bearer token. Falls back to ELN_MCP_BEARER_TOKEN.
        """
        self.base_url = (
            base_url
            or os.getenv("ELN_MCP_SERVER_URL")
            or "http://localhost:8000"
        ).rstrip("/")
        self.token = (
            token
            or os.getenv("ELN_MCP_BEARER_TOKEN")
            or os.getenv("MCP_SERVER_TOKEN")
        )
        self.last_entry_id = os.getenv("ELN_TEST_ENTRY_ID")
        self.mcp_session_id: Optional[str] = None

        if not self.token:
            print("WARNING: ELN_MCP_BEARER_TOKEN is not set.")
            print("Set it with your own ELN API token before running authenticated tests.")
            print()

        self.session = requests.Session()
        self._set_auth_header()

    def _set_auth_header(self):
        """Set the bearer token in the session headers."""
        if self.token:
            self.session.headers.update(
                {
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                }
            )

    def _print_response(self, response: requests.Response, title: str = ""):
        """Pretty-print an HTTP response."""
        print("\n" + "=" * 70)
        if title:
            print(title)
            print("-" * 70)
        print(f"Status Code: {response.status_code}")
        if response.headers.get("Mcp-Session-Id"):
            print(f"Mcp-Session-Id: {response.headers['Mcp-Session-Id']}")

        try:
            print(json.dumps(response.json(), indent=2))
        except Exception:
            print(response.text)

    @staticmethod
    def _parse_sse_payload(response: requests.Response) -> Dict[str, Any]:
        """Extract the JSON payload from a one-message SSE response."""
        data_lines = []
        for line in response.text.splitlines():
            if line.startswith("data: "):
                data_lines.append(line[6:])

        if not data_lines:
            raise ValueError("SSE response did not contain a data payload")

        return json.loads("\n".join(data_lines))

    def _mcp_post(self, payload: Dict[str, Any], *, include_session: bool = True) -> requests.Response:
        """Send a JSON-RPC request to the MCP transport."""
        headers: Dict[str, str] = {}
        if include_session and self.mcp_session_id:
            headers["Mcp-Session-Id"] = self.mcp_session_id

        return self.session.post(
            f"{self.base_url}/mcp",
            json=payload,
            headers=headers,
            timeout=20,
        )

    def test_health(self) -> bool:
        """Test the public health endpoint."""
        print("\n" + "=" * 70)
        print("Test 1: Public Health Check")
        print("=" * 70)

        try:
            response = requests.get(f"{self.base_url}/health", timeout=5)
            self._print_response(response)

            if response.status_code == 200:
                print("PASS: server is running")
                return True

            print("FAIL: unexpected status code")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            print("Make sure the server is running: python -m server.main")
            return False

    def test_missing_token(self) -> bool:
        """Test that protected routes reject requests without a bearer token."""
        print("\n" + "=" * 70)
        print("Test 2: Missing Token Rejection")
        print("=" * 70)

        try:
            response = requests.get(f"{self.base_url}/mcp/tools", timeout=5)
            self._print_response(response)

            if response.status_code == 401:
                print("PASS: protected route rejected an unauthenticated request")
                return True

            print(f"FAIL: expected 401, got {response.status_code}")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_mcp_info(self) -> bool:
        """Test the authenticated MCP info endpoint."""
        print("\n" + "=" * 70)
        print("Test 3: MCP Info")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        try:
            response = self.session.get(f"{self.base_url}/mcp/info", timeout=5)
            self._print_response(response)

            if response.status_code == 200:
                print("PASS: MCP info returned successfully")
                return True

            print(f"FAIL: unexpected status code {response.status_code}")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_mcp_health(self) -> bool:
        """Test the authenticated MCP health endpoint."""
        print("\n" + "=" * 70)
        print("Test 4: MCP Health Check")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        try:
            response = self.session.get(f"{self.base_url}/mcp/health", timeout=10)
            self._print_response(response)

            if response.status_code == 200:
                print("PASS: MCP health endpoint responded")
                return True

            if response.status_code == 401:
                print("FAIL: bearer token was rejected at the MCP layer")
                return False

            print(f"FAIL: unexpected status code {response.status_code}")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_initialize(self) -> bool:
        """Test MCP initialize and store the returned session ID."""
        print("\n" + "=" * 70)
        print("Test 5: MCP Initialize")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        try:
            payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "eln-mcp-smoke-test",
                        "version": "1.0",
                    },
                },
            }

            response = self._mcp_post(payload, include_session=False)
            self._print_response(response)

            if response.status_code != 200:
                print(f"FAIL: expected 200, got {response.status_code}")
                return False

            self.mcp_session_id = response.headers.get("Mcp-Session-Id")
            if not self.mcp_session_id:
                print("FAIL: initialize response did not include Mcp-Session-Id")
                return False

            message = self._parse_sse_payload(response)
            protocol_version = message.get("result", {}).get("protocolVersion")
            if protocol_version != "2025-03-26":
                print(f"FAIL: unexpected protocol version {protocol_version!r}")
                return False

            print("PASS: initialize returned a valid MCP session")
            return True
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_initialized_notification(self) -> bool:
        """Test the MCP initialized notification."""
        print("\n" + "=" * 70)
        print("Test 6: MCP Initialized Notification")
        print("=" * 70)

        if not self.token or not self.mcp_session_id:
            print("SKIP: no initialized MCP session available")
            return True

        try:
            payload = {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            }

            response = self._mcp_post(payload)
            self._print_response(response)

            if response.status_code == 202:
                print("PASS: initialized notification accepted")
                return True

            print(f"FAIL: expected 202, got {response.status_code}")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_tools_list(self) -> bool:
        """Test the MCP tools/list flow."""
        print("\n" + "=" * 70)
        print("Test 7: MCP tools/list")
        print("=" * 70)

        if not self.token or not self.mcp_session_id:
            print("SKIP: no initialized MCP session available")
            return True

        try:
            payload = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            }

            response = self._mcp_post(payload)
            self._print_response(response)

            if response.status_code != 200:
                print(f"FAIL: expected 200, got {response.status_code}")
                return False

            message = self._parse_sse_payload(response)
            tools = message.get("result", {}).get("tools", [])
            print(f"Found {len(tools)} MCP tools")
            for tool in tools:
                print(f"  - {tool['name']}: {tool['description']}")

            if len(tools) >= 2:
                print("PASS: tools/list returned tool definitions")
                return True

            print("FAIL: expected at least 2 tools")
            return False
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_search_entries(self, query: str = "test") -> bool:
        """Test search_entries through tools/call."""
        print("\n" + "=" * 70)
        print(f"Test 8: MCP tools/call search_entries ({query!r})")
        print("=" * 70)

        if not self.token or not self.mcp_session_id:
            print("SKIP: no initialized MCP session available")
            return True

        try:
            payload = {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "search_entries",
                    "arguments": {
                        "query": query,
                        "limit": 10,
                    },
                },
            }

            response = self._mcp_post(payload)
            self._print_response(response)

            if response.status_code != 200:
                print(f"FAIL: expected 200, got {response.status_code}")
                return False

            message = self._parse_sse_payload(response)
            result = message.get("result", {})
            if result.get("isError"):
                print("FAIL: MCP reported a tool error")
                return False

            structured = result.get("structuredContent", {})
            entries = structured.get("entries", [])
            if entries:
                self.last_entry_id = entries[0].get("id")
                print(f"Discovered entry ID for follow-up test: {self.last_entry_id}")

            print("PASS: search_entries executed successfully through MCP")
            return True
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_get_entry(self, entry_id: str = None) -> bool:
        """Test get_entry through tools/call."""
        entry_id = entry_id or self.last_entry_id
        print("\n" + "=" * 70)
        print(f"Test 9: MCP tools/call get_entry ({entry_id!r})")
        print("=" * 70)

        if not self.token or not self.mcp_session_id:
            print("SKIP: no initialized MCP session available")
            return True

        if not entry_id:
            print("SKIP: no entry ID available. Set ELN_TEST_ENTRY_ID or let search find one.")
            return True

        try:
            payload = {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_entry",
                    "arguments": {
                        "entry_id": entry_id,
                    },
                },
            }

            response = self._mcp_post(payload)
            self._print_response(response)

            if response.status_code != 200:
                print(f"FAIL: expected 200, got {response.status_code}")
                return False

            message = self._parse_sse_payload(response)
            result = message.get("result", {})
            if result.get("isError"):
                text_items = result.get("content", [])
                error_text = text_items[0].get("text") if text_items else "unknown error"
                if "not found" in error_text.lower():
                    print("PASS: entry was not found, but the MCP tool behaved correctly")
                    return True
                print(f"FAIL: MCP reported a tool error: {error_text}")
                return False

            print("PASS: get_entry executed successfully through MCP")
            return True
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def run_all_tests(self) -> Dict[str, bool]:
        """Run the test suite and return the results."""
        print("\n" + "=" * 70)
        print("ELN MCP SERVER TEST SUITE")
        print("=" * 70)
        print(f"Server URL: {self.base_url}")
        print(f"Bearer token set: {'yes' if self.token else 'no'}")

        results = {
            "Public Health": self.test_health(),
            "Missing Token": self.test_missing_token(),
            "MCP Info": self.test_mcp_info(),
            "MCP Health": self.test_mcp_health(),
            "MCP Initialize": self.test_initialize(),
            "Initialized Notification": self.test_initialized_notification(),
            "tools/list": self.test_tools_list(),
            "tools/call search_entries": self.test_search_entries(),
            "tools/call get_entry": self.test_get_entry(),
        }

        print("\n" + "=" * 70)
        print("TEST RESULTS SUMMARY")
        print("=" * 70)

        passed_count = sum(1 for passed in results.values() if passed)
        total_count = len(results)

        for test_name, passed in results.items():
            status = "PASS" if passed else "FAIL"
            print(f"{status:4}  {test_name}")

        print("=" * 70)
        print(f"Total: {passed_count}/{total_count} tests passed")
        print("=" * 70)

        return results


def main():
    """Run the smoke-test suite."""
    token = os.getenv("ELN_MCP_BEARER_TOKEN") or os.getenv("MCP_SERVER_TOKEN")
    if not token:
        print("WARNING: ELN_MCP_BEARER_TOKEN is not set.")
        print()
        print("Set it before running authenticated tests:")
        print("PowerShell:")
        print("  $env:ELN_MCP_BEARER_TOKEN = 'your_personal_eln_api_token'")
        print()
        print("Command Prompt:")
        print("  set ELN_MCP_BEARER_TOKEN=your_personal_eln_api_token")
        print()
        print("Bash/WSL:")
        print("  export ELN_MCP_BEARER_TOKEN='your_personal_eln_api_token'")
        print()

    client = ELNMCPTestClient()
    results = client.run_all_tests()
    sys.exit(0 if all(results.values()) else 1)


if __name__ == "__main__":
    main()
