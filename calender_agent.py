from pathlib import Path

from dotenv import load_dotenv
from fastmcp.client.transports import StdioTransport
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset

PROJECT_ROOT = Path(__file__).resolve().parent
CALENDAR_DIR = PROJECT_ROOT / "lib" / "mcp-google-calendar"
VENV_PYTHON = PROJECT_ROOT / "venv" / "bin" / "python"

load_dotenv(PROJECT_ROOT / ".env")


class CalenderAgent:
    def __init__(self, model: str = "openai:gpt-4o-mini"):
        self.message_history = []
        calendar_server = MCPToolset(
            StdioTransport(
                command=str(VENV_PYTHON),
                args=["-m", "mcp_server_google_calendar"],
                cwd=str(CALENDAR_DIR),
            ),
            init_timeout=180,
        )
        self.agent = Agent(
            model,
            toolsets=[calendar_server],
            system_prompt="You are a helpful assistant that can help with calendar tasks.",
        )

    def user_input(self, prompt: str) -> str:
        result = self.agent.run_sync(prompt, message_history=self.message_history)
        self.message_history = result.all_messages()
        return result.output
