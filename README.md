# II-Agent Banking System

A multi-agent banking assistant for **TCS BaNCS**, built as a fork of
[II-Agent](https://github.com/Intelligent-Internet/ii-agent) (Apache-2.0).
The upstream general-purpose agent framework has been adapted into a
banking-staff workbench: specialist agents talk to BaNCS core-banking and
payments APIs over **MCP**, staff interact through an "office" chat surface,
and multi-agent workflows can be composed visually with a
Rowboat-style builder.

## What's inside

**Backend (Python / FastAPI, WebSocket-first)**

| Entry point | Role |
|---|---|
| `ws_server.py` | The deployed server (Docker runs this). WebSocket endpoint powering the frontend; agents: `AnthropicFC`, `PiNativeAgent`, `TCSBancsSpecialistAgent`. |
| `main.py` | Separate FastAPI server hosting the ROWBOAT multi-agent workflow API (`api/rowboat_routes.py`) and OAuth. Used in development; not part of the Docker deployment yet. |
| `cli.py` | Rich-based command-line interface. |

- **MCP integration** — `wrappers/mcp_client_wrapper.py` is the live
  integration layer: OAuth token injection, a banking tool registry, and
  `[BACKEND:<name>]` description markers that route tools to the
  `bancs-core` / `bancs-payments` MCP servers (default
  `http://localhost:8082` / `:8084/mcp`). The low-level client and
  transports live in `mcp_client/`.
- **Multi-agent workflows** — `api/rowboat_routes.py` +
  `bancs/multi_agent_coordinator.py`: workflow CRUD, execution, copilot
  chat, and the visual builder backend.
- **LLM providers** — `src/ii_agent/llm/`: Anthropic (direct or Vertex),
  Google Gemini, OpenAI, Ollama (see
  [RUNNING_WITH_LOCAL_MODELS.md](RUNNING_WITH_LOCAL_MODELS.md)), and Chutes.
- **Storage** — PostgreSQL via SQLAlchemy 2 + Alembic, pgvector for
  memory/embeddings.
- **A2A** — `a2a_integration/` implements Google's Agent-to-Agent protocol
  (JSON-RPC 2.0) for cross-agent discovery and messaging.

**Frontend (Next.js 15, React 19, Tailwind v4)**

- The **office surface** (`frontend/app/office/[slug]/`) is the main product
  area: live agent chat over WebSocket, approvals with audit trail,
  inter-agent threads, dashboards.
- **Generative UI** — `frontend/agentic-ui/` renders agent-emitted widgets
  (tables, forms, charts, kanban, …) via a component registry; AG-UI events
  ride the same shared WebSocket.
- Design tokens live in `frontend/app/styles/design-tokens.css` (oklch,
  banking-staff palette); Tailwind v4 via `@theme`.

## Requirements

- Docker Compose (for the containerized stack)
- Python 3.10+
- Node.js 18+ (frontend)
- An LLM provider credential: Anthropic API key, Google Gemini API key, or a
  Google Cloud project with Vertex AI enabled
- Running BaNCS MCP servers (`bancs-core`, `bancs-payments`) for banking
  tools; `mocks/` contains mock servers for local development

## Quick start

Two `.env` files are required.

`frontend/.env`:

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Root `.env` (backend):

```bash
# One of:
ANTHROPIC_API_KEY=your_anthropic_key
GEMINI_API_KEY=your_gemini_key

# Search provider
TAVILY_API_KEY=your_tavily_key

STATIC_FILE_BASE_URL=http://localhost:8000/
```

### Docker (recommended)

```bash
chmod +x start.sh stop.sh
./start.sh          # app at localhost:3000; ./stop.sh tears it down
```

With Vertex AI:

```bash
GOOGLE_APPLICATION_CREDENTIALS=/abs/path/to/credential \
PROJECT_ID=project-id \
REGION=region \
./start.sh
```

### Manual

```bash
# backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
python ws_server.py

# frontend
cd frontend && npm install && npm run dev
```

CLI: `python cli.py` (add `--project-id`/`--region` for Vertex,
`--workspace` to change the working directory, `--needs-permission` to
approve commands).

## Project structure

```
ws_server.py            deployed WebSocket server
main.py                 ROWBOAT/OAuth dev server
cli.py                  command-line interface
api/                    ROWBOAT workflow routes
bancs/                  multi-agent coordinator for banking workflows
wrappers/               MCP client wrapper (the live BaNCS integration layer)
mcp_client/             low-level MCP client + transports
a2a_integration/        Agent-to-Agent protocol server/client
src/ii_agent/           core: agents/, llm/, tools/, memory/, server/, db/
frontend/               Next.js app (office surface, agentic-ui widgets)
mocks/                  mock BaNCS MCP servers for local dev
docs/                   documentation
```

## Upstream & acknowledgements

This repository is a domain-specific fork of
[Intelligent-Internet/ii-agent](https://github.com/Intelligent-Internet/ii-agent)
(Apache-2.0 — see [LICENSE](LICENSE)). The upstream project in turn
acknowledges [AugmentCode](https://github.com/augmentcode/augment-swebench-agent),
Manus, and [Index Browser Use](https://github.com/lmnr-ai/index) for
components it incorporates; those acknowledgements carry over here.
