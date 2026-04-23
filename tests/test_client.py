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
from typing import Any, Dict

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

        try:
            print(json.dumps(response.json(), indent=2))
        except Exception:
            print(response.text)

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

    def test_list_tools(self) -> bool:
        """Test the authenticated tool listing endpoint."""
        print("\n" + "=" * 70)
        print("Test 5: List Tools")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        try:
            response = self.session.get(f"{self.base_url}/mcp/tools", timeout=5)
            self._print_response(response)

            if response.status_code != 200:
                print("FAIL: could not list tools")
                return False

            data = response.json()
            tools = data.get("tools", [])
            print(f"PASS: found {len(tools)} tools")
            for tool in tools:
                print(f"  - {tool['name']}: {tool['description']}")
            return True
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_search_entries(self, query: str = "test") -> bool:
        """Test the search endpoint."""
        print("\n" + "=" * 70)
        print(f"Test 6: Search Entries ({query!r})")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        try:
            payload = {"query": query, "limit": 10}
            print(json.dumps(payload, indent=2))

            response = self.session.post(
                f"{self.base_url}/mcp/search_entries",
                json=payload,
                timeout=15,
            )
            self._print_response(response)

            if response.status_code != 200:
                print(f"FAIL: HTTP {response.status_code}")
                return False

            data = response.json()
            entries = data.get("data", {}).get("entries", [])
            if entries:
                self.last_entry_id = entries[0].get("id")
                print(f"Discovered entry ID for follow-up test: {self.last_entry_id}")
            print("PASS: search executed successfully")
            return True
        except Exception as exc:
            print(f"FAIL: {exc}")
            return False

    def test_get_entry(self, entry_id: str = None) -> bool:
        """Test the get entry endpoint."""
        entry_id = entry_id or self.last_entry_id
        print("\n" + "=" * 70)
        print(f"Test 7: Get Entry ({entry_id!r})")
        print("=" * 70)

        if not self.token:
            print("SKIP: no ELN_MCP_BEARER_TOKEN available")
            return True

        if not entry_id:
            print("SKIP: no entry ID available. Set ELN_TEST_ENTRY_ID or let search find one.")
            return True

        try:
            payload = {"entry_id": entry_id}
            print(json.dumps(payload, indent=2))

            response = self.session.post(
                f"{self.base_url}/mcp/get_entry",
                json=payload,
                timeout=15,
            )
            self._print_response(response)

            if response.status_code == 200:
                print("PASS: entry retrieved successfully")
                return True

            if response.status_code == 404:
                print("PASS: entry was not found, but the endpoint behaved correctly")
                return True

            print(f"FAIL: HTTP {response.status_code}")
            return False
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
            "List Tools": self.test_list_tools(),
            "Search Entries": self.test_search_entries(),
            "Get Entry": self.test_get_entry(),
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
