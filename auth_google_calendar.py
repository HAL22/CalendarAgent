"""Complete Google OAuth once before running calender_agent.py.

The calendar MCP server blocks on OAuth at startup. pydantic-ai only waits
~5s by default for the MCP handshake, so auth must finish first.
"""
from mcp_server_google_calendar.auth import authorize

if __name__ == '__main__':
    authorize()
    print("OAuth complete. token.json saved — you can run main.py now.")
