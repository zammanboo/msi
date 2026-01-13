#!/usr/bin/env python3
"""
Grafana Dashboard Lister
Connects to Grafana via MCP server or direct API to list all dashboards
"""

import os
import sys
import json
import requests
from typing import List, Dict, Optional

def list_dashboards_via_api(grafana_url: str, api_token: str) -> List[Dict]:
    """
    List all Grafana dashboards using the API

    Args:
        grafana_url: Grafana instance URL (e.g., http://localhost:3000)
        api_token: Grafana API token or service account token

    Returns:
        List of dashboard metadata
    """
    headers = {
        'Authorization': f'Bearer {api_token}',
        'Content-Type': 'application/json'
    }

    # Search for all dashboards
    search_url = f"{grafana_url.rstrip('/')}/api/search?type=dash-db"

    try:
        response = requests.get(search_url, headers=headers, timeout=10)
        response.raise_for_status()
        dashboards = response.json()
        return dashboards
    except requests.exceptions.RequestException as e:
        print(f"Error connecting to Grafana: {e}", file=sys.stderr)
        sys.exit(1)

def print_dashboard_list(dashboards: List[Dict]):
    """Pretty print the dashboard list"""
    if not dashboards:
        print("No dashboards found.")
        return

    print(f"\nFound {len(dashboards)} dashboard(s):\n")
    print(f"{'ID':<10} {'UID':<15} {'Title':<50} {'Folder':<20}")
    print("-" * 100)

    for dash in dashboards:
        dash_id = dash.get('id', 'N/A')
        uid = dash.get('uid', 'N/A')
        title = dash.get('title', 'N/A')[:47] + '...' if len(dash.get('title', '')) > 50 else dash.get('title', 'N/A')
        folder = dash.get('folderTitle', 'General')[:17] + '...' if len(dash.get('folderTitle', '')) > 20 else dash.get('folderTitle', 'General')

        print(f"{dash_id:<10} {uid:<15} {title:<50} {folder:<20}")

    print()

def main():
    # Try to get Grafana connection info from environment
    grafana_url = os.environ.get('GRAFANA_URL', 'http://localhost:3000')
    api_token = os.environ.get('GRAFANA_API_TOKEN', '')

    if not api_token:
        print("Error: GRAFANA_API_TOKEN environment variable not set", file=sys.stderr)
        print("\nUsage:", file=sys.stderr)
        print("  export GRAFANA_URL=http://your-grafana-instance:3000", file=sys.stderr)
        print("  export GRAFANA_API_TOKEN=your-api-token", file=sys.stderr)
        print("  python list_grafana_dashboards.py", file=sys.stderr)
        sys.exit(1)

    print(f"Connecting to Grafana at: {grafana_url}")
    dashboards = list_dashboards_via_api(grafana_url, api_token)
    print_dashboard_list(dashboards)

    # Also save to JSON file
    output_file = 'grafana_dashboards.json'
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(dashboards, f, indent=2, ensure_ascii=False)
    print(f"Dashboard list saved to: {output_file}")

if __name__ == '__main__':
    main()
