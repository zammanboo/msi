#!/usr/bin/env python3
"""
Query Grafana MCP Server to list dashboards
"""

import requests
import json
import sys

MCP_SERVER_URL = "http://0.0.0.0:8000"

def query_mcp_server(method, params=None):
    """Send JSON-RPC request to MCP server"""
    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params or {},
        "id": 1
    }

    try:
        response = requests.post(
            MCP_SERVER_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error connecting to MCP server: {e}", file=sys.stderr)
        return None

def list_tools():
    """List available tools from MCP server"""
    print("Querying MCP server for available tools...")
    result = query_mcp_server("tools/list")
    if result:
        print(json.dumps(result, indent=2))
        return result
    return None

def list_dashboards():
    """List Grafana dashboards using MCP server"""
    print("\nQuerying Grafana dashboards via MCP server...")

    # Try common MCP tool names for listing dashboards
    possible_methods = [
        "grafana_list_dashboards",
        "list_dashboards",
        "get_dashboards",
        "dashboards/list",
        "tools/call"
    ]

    for method in possible_methods:
        print(f"\nTrying method: {method}")
        result = query_mcp_server(method)
        if result and "error" not in result:
            print(json.dumps(result, indent=2))
            return result
        elif result:
            print(f"Error: {result.get('error', 'Unknown error')}")

    return None

def main():
    print(f"Connecting to Grafana MCP Server at: {MCP_SERVER_URL}\n")

    # First, list available tools
    tools = list_tools()

    print("\n" + "="*80 + "\n")

    # Try to list dashboards
    dashboards = list_dashboards()

    if dashboards:
        print("\n✓ Successfully retrieved dashboard information!")
        # Save to file
        with open('grafana_dashboards_mcp.json', 'w') as f:
            json.dump(dashboards, f, indent=2)
        print("Results saved to: grafana_dashboards_mcp.json")
    else:
        print("\n✗ Could not retrieve dashboards. Please check MCP server configuration.")

if __name__ == '__main__':
    main()
