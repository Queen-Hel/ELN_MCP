"""MCP tool metadata for ELN integration."""

from typing import Any, Dict, List


def create_search_entries_tool() -> Dict[str, Any]:
    """Create the search_entries MCP tool definition."""
    return {
        "name": "search_entries",
        "title": "Search Entries",
        "description": "Search eLabFTW experiments and items in the Electronic Laboratory Notebook",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query for eLabFTW experiments and items",
                    "maxLength": 500,
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum results to return (default 50, max 1000)",
                    "minimum": 1,
                    "maximum": 1000,
                    "default": 50,
                },
            },
            "required": ["query"],
        },
        "annotations": {
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    }


def create_get_entry_tool() -> Dict[str, Any]:
    """Create the get_entry MCP tool definition."""
    return {
        "name": "get_entry",
        "title": "Get Entry",
        "description": "Retrieve a specific experiment or item from the Electronic Laboratory Notebook",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_id": {
                    "type": "string",
                    "description": "Typed entry ID from search results, for example experiment:1494 or item:154",
                    "maxLength": 100,
                },
            },
            "required": ["entry_id"],
        },
        "annotations": {
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    }


def get_tools() -> List[Dict[str, Any]]:
    """Get the list of all available MCP tools."""
    return [
        create_search_entries_tool(),
        create_get_entry_tool(),
    ]
