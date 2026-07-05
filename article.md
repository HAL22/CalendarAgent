# Let's Create a Calendar AI Agent

In the pursuit of curing my FOMO about the fast and crazy field of AI agents, I decided to learn and upskill on the subject.

The best way to learn, for me, is to build something real. So I built a small agent that can read and create events on my Google Calendar. I talk to it in plain English — "What meetings do I have tomorrow?" or "Schedule a dentist appointment next Tuesday at 3pm" — and it figures out which tools to call.

This post walks through how it works, why I chose the stack I did, and how you can build the same thing.

## What We're Building

At a high level, the system has three parts:

1. **You** — typing natural-language commands in a terminal loop
2. **A Pydantic AI agent** — decides what to do and calls tools
3. **A Google Calendar MCP server** — exposes calendar operations as tools the agent can use

```mermaid
flowchart LR
    User["You (terminal)"] --> Agent["Pydantic AI Agent"]
    Agent --> LLM["OpenAI GPT-4o-mini"]
    LLM --> Agent
    Agent --> MCP["Google Calendar MCP Server"]
    MCP --> GCal["Google Calendar API"]
    GCal --> MCP
    MCP --> Agent
    Agent --> User
```

The agent never talks to Google directly. It talks to the MCP server, which handles OAuth and the Calendar API. That separation is the key design choice in this project.

## Why Pydantic AI?

I picked [Pydantic AI](https://ai.pydantic.dev/) as the agent framework. A few reasons:

**Model-agnostic.** You pass a model string like `"openai:gpt-4o-mini"` and Pydantic AI handles the rest. Swap to Anthropic, Gemini, or a local model later without rewriting your agent logic. The framework normalizes tool calling, message history, and retries across providers.

**Structured by default.** Pydantic AI is built by the same team behind Pydantic, so validation, typed outputs, and clear error messages are first-class. If you want the agent to return structured data (not just a string), you define a Pydantic model as the `output_type`.

**MCP support built in.** Connecting an MCP server is a few lines with `MCPToolset`. No custom glue code to discover tools, serialize arguments, or manage the subprocess lifecycle.

**Simple mental model.** An `Agent` has a model, optional toolsets, and a system prompt. You call `run_sync()` with a user message. That's most of what you need.

### How a Pydantic AI Run Works

Each time you send a message, the agent goes through a loop. At the application level, it looks like this:

```mermaid
sequenceDiagram
    participant U as User
    participant A as Agent
    participant M as LLM
    participant T as MCP Toolset

    U->>A: "What's on my calendar tomorrow?"
    A->>M: messages + available tools
    M->>A: tool call: get-events(...)
    A->>T: execute get-events
    T->>A: event list JSON
    A->>M: tool result + messages
    M->>A: natural language response
    A->>U: "You have 3 meetings tomorrow..."
```

The agent may call multiple tools in one turn (check availability, then create an event) before returning a final answer. Pydantic AI manages the message history across turns, so follow-up questions like "move that to 4pm" still work.

### Under the Hood: The Agent Graph

That loop is not a simple `while` in your code. Pydantic AI runs it as a **state machine** built on `pydantic_graph`. When you call `agent.run_sync()`, you're kicking off a graph execution — the same engine powers `run()`, `run_sync()`, and `run_stream_events()`.

```mermaid
flowchart TB
    subgraph Entry["Your code"]
        Run["agent.run() / run_sync() / run_stream_events()"]
    end

    subgraph Graph["Agent Graph (pydantic_graph)"]
        Start([Start])
        UPN[UserPromptNode]
        MRN[ModelRequestNode]
        CTN[CallToolsNode]
        SFR[SetFinalResult]
        EndNode([End])
    end

    subgraph TM["ToolManager"]
        Validate["validate_tool_call()"]
        Execute["execute_tool_call()"]
        RetryState["retries / failed_tools"]
    end

    subgraph Model["LLM Provider"]
        API["model.request()"]
    end

    Run --> Start
    Start --> UPN
    UPN --> MRN
    MRN --> API
    API --> CTN
    CTN --> Validate
    Validate --> Execute
    Execute --> RetryState
    CTN -->|"tool results or retry prompts"| MRN
    CTN -->|"final text / structured output"| SFR
    SFR --> EndNode
```

Three main pieces orchestrate every run:

| Component | Role |
|-----------|------|
| **Agent Graph** | State machine — decides which step runs next |
| **ToolManager** | Registers tools, validates args, executes functions, tracks retries |
| **Model** | Sends messages + tool definitions to the LLM, receives responses |

The graph itself is built in `build_agent_graph()` inside Pydantic AI's `_agent_graph.py`. Each node has a specific job:

| Node | Purpose |
|------|---------|
| **UserPromptNode** | Entry point — accepts user input, builds initial `ModelRequest`, handles resume/history |
| **ModelRequestNode** | Prepares messages, tool defs, instructions → calls the LLM |
| **CallToolsNode** | Processes `ModelResponse` — runs tools, collects results, decides next step |
| **SetFinalResult** | Ends the run when a final answer is ready |

The typical loop inside a single `run_sync()` call:

```
UserPromptNode
    → ModelRequestNode  (send to LLM)
    → CallToolsNode     (handle response)
        → ModelRequestNode  (if tools were called — send results back)
        → CallToolsNode     (if model calls more tools)
        → SetFinalResult    (if model produced final output)
```

In our calendar agent, when you ask "What's on my calendar tomorrow?", `ModelRequestNode` sends your prompt plus the MCP tool definitions (`get-events`, `create-event`, etc.) to GPT-4o-mini. The model returns a tool call, `CallToolsNode` routes it through `ToolManager` to our `MCPToolset`, which forwards it to the Google Calendar MCP subprocess. The tool result goes back to `ModelRequestNode`, the model writes a natural-language summary, and `SetFinalResult` returns it to your `user_input()` method.

You never touch the graph directly — but knowing it exists explains why tool calls, retries, and multi-step reasoning all "just work" without you writing orchestration logic.

## What Is MCP?

[MCP (Model Context Protocol)](https://modelcontextprotocol.io/) is an open standard for connecting AI applications to external data and tools. Think of it as USB for AI: a common interface so any agent client can talk to any MCP server without custom integration code per service.

An MCP server exposes **tools** (functions the model can call), and optionally **resources** and **prompts**. Our calendar server exposes tools like:

| Tool | What it does |
|------|-------------|
| `get-events` | List events in a time range |
| `create-event` | Schedule a new event |
| `update-event` | Modify an existing event |
| `delete-event` | Remove an event |
| `check-availability` | Check free/busy slots |
| `get-current-date` | Return today's date in your timezone |

Instead of writing Google Calendar API calls inside our agent, we run a separate MCP server process. Pydantic AI spawns it, discovers its tools at startup, and routes tool calls over stdio.

For the calendar integration I used [mcp-google-calendar](https://github.com/guinacio/mcp-google-calendar) by guinacio — a well-maintained open-source MCP server with full Calendar API support, timezone handling, and conflict detection. I vendored it under `lib/mcp-google-calendar/` in my project.

## Project Setup

### Prerequisites

- Python 3.12+
- A Google Cloud project with the Calendar API enabled
- OAuth 2.0 desktop credentials saved as `credentials.json`
- An OpenAI API key

### Install dependencies

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` includes `pydantic-ai` and the calendar MCP server as a local editable install (`-e lib/mcp-google-calendar`).

### Google OAuth (do this once)

The calendar MCP server blocks on OAuth the first time it starts. Pydantic AI's default MCP handshake timeout is only ~5 seconds, which is not enough for a browser login flow. So we authenticate separately first:

```bash
python auth_google_calendar.py
```

This opens your browser, completes Google OAuth, and saves a `token.json` next to the MCP package. After that, the server starts instantly on every run.

Place your `credentials.json` (from Google Cloud Console) at:

```
lib/mcp-google-calendar/mcp_server_google_calendar/credentials.json
```

### Environment variables

Create a `.env` file in the project root:

```
OPENAI_API_KEY=sk-...
```

## Building the Agent

The core logic lives in `calender_agent.py`. It does three things: locate the MCP server, wire it into a Pydantic AI agent, and maintain conversation history.

### Connecting the MCP server

```python
from pathlib import Path
from fastmcp.client.transports import StdioTransport
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset

PROJECT_ROOT = Path(__file__).resolve().parent
CALENDAR_DIR = PROJECT_ROOT / "lib" / "mcp-google-calendar"
VENV_PYTHON = PROJECT_ROOT / "venv" / "bin" / "python"

calendar_server = MCPToolset(
    StdioTransport(
        command=str(VENV_PYTHON),
        args=["-m", "mcp_server_google_calendar"],
        cwd=str(CALENDAR_DIR),
    ),
    init_timeout=180,
)
```

`StdioTransport` spawns the MCP server as a subprocess and communicates over stdin/stdout. We point it at our venv Python, run the server as a module, and set `cwd` to the package directory so it finds `credentials.json` and `token.json`. The `init_timeout=180` gives the server up to three minutes to start — useful if credentials need refreshing.

### Creating the agent

```python
self.agent = Agent(
    model,
    toolsets=[calendar_server],
    system_prompt="You are a helpful assistant that can help with calendar tasks.",
)
```

That's it. Pydantic AI discovers all tools from the MCP server automatically. No manual `@agent.tool` decorators for calendar operations.

### Running a conversation

```python
def user_input(self, prompt: str) -> str:
    result = self.agent.run_sync(prompt, message_history=self.message_history)
    self.message_history = result.all_messages()
    return result.output
```

`run_sync` sends the prompt (plus history) to the model. If the model decides to call a tool, Pydantic AI executes it via the MCP server, feeds the result back, and loops until it has a final text response. `all_messages()` returns the full history so follow-up turns stay in context.

### The entry point

`main.py` is a simple REPL:

```python
from calender_agent import CalenderAgent

def main():
    agent = CalenderAgent()
    print("Calendar agent ready. Type 'quit' to exit.")
    while True:
        user_input = input("Enter a command: ").strip()
        if user_input.lower() in {"quit", "exit", "q"}:
            break
        response = agent.user_input(user_input)
        print(response)
```

Run it:

```bash
python main.py
```

## Example Prompts

Once running, try:

- "What meetings do I have this week?"
- "Am I free tomorrow afternoon?"
- "Create a team standup every Monday at 10am"
- "Move my 2pm meeting to 4pm"
- "What's today's date?" (models with old knowledge cutoffs get the real date from the calendar server)

The agent picks the right MCP tools, handles timezones, and responds in plain language.

## Architecture Summary

```mermaid
flowchart TB
    subgraph terminal["Your Machine"]
        main["main.py (REPL)"]
        agent["calender_agent.py"]
        mcp["mcp_server_google_calendar (subprocess)"]
        token["token.json"]
        creds["credentials.json"]
    end

    subgraph cloud["Cloud"]
        openai["OpenAI API"]
        gcal["Google Calendar API"]
    end

    main --> agent
    agent <-->|stdio| mcp
    agent <-->|HTTPS| openai
    mcp --> token
    mcp --> creds
    mcp <-->|HTTPS| gcal
```

## What I Learned

**Agents are mostly orchestration.** The interesting code is not the LLM call — it's wiring tools, managing auth, and handling multi-step flows. Pydantic AI and MCP handle most of that plumbing.

**MCP is worth learning.** If you build more than one agent, you'll want reusable tool servers. Write the Google Calendar integration once as an MCP server; any agent framework can use it.

**Auth is a footgun.** Subprocess-based MCP servers that block on OAuth need a separate auth step or a generous init timeout. Plan for that upfront.

**Start small.** This agent is ~35 lines of real logic. It reads and writes my calendar. That's enough to understand agents without drowning in framework abstractions.

## Next Steps

A few directions to take this further:

- Add a web UI with FastAPI instead of a terminal loop
- Swap `openai:gpt-4o-mini` for another model and see what changes (spoiler: almost nothing in your code)
- Add more MCP servers — email, tasks, weather — and let the agent coordinate across them
- Deploy the MCP server in SSE mode for remote access

The full project is in this repo. Clone it, add your credentials, run `auth_google_calendar.py`, then `python main.py`. You'll have a working calendar agent in minutes.
