# Agent Observatory

**Full-stack AI Agent observability. Know exactly what your agent did, how long it took, and what it cost.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-green)](https://fastapi.tiangolo.com/)
[![ClickHouse](https://img.shields.io/badge/ClickHouse-23.8-yellow)](https://clickhouse.com/)

---

## What It Does

Modern AI agents are opaque by default. When something goes wrong — or takes too long, or costs too much — you're left guessing. **Agent Observatory** puts a structured lens on every agent run:

- Capture every LLM call, tool invocation, chain step, and token count in real time
- Stream live trace events to a React dashboard via WebSocket
- Query historical runs with sub-second latency over ClickHouse
- Drop-in Python SDK with first-class LangChain and CrewAI integrations
- Cost attribution per run, per agent type, per model

---

## Architecture

```
Agent (LangChain / CrewAI / custom)
  └── Python SDK (agent_observatory)
        └── FastAPI Backend  (HTTP + WebSocket)
              └── ClickHouse  (columnar time-series storage)
                    └── React Dashboard  (Vite + shadcn/ui)

WebSocket ──────────────────────────────────────────────────►
  Live event streaming from backend to dashboard
```

| Component      | Technology               | Purpose                              |
|----------------|--------------------------|--------------------------------------|
| SDK            | Python 3.10+             | Instrument agents; ship trace events |
| Backend        | FastAPI + uvicorn        | REST API, WebSocket hub, ingest      |
| Storage        | ClickHouse 23.8          | Append-only trace & span storage     |
| Dashboard      | React 18, Vite, Tailwind | Trace explorer, live feed, metrics   |

---

## Quick Start (Docker)

> Requires Docker 24+ and Docker Compose v2.

```bash
git clone https://github.com/your-org/agent-observatory.git
cd agent-observatory

docker compose up -d
# ClickHouse migrations run automatically via clickhouse-init service

open http://localhost:3000   # Dashboard
# API docs: http://localhost:8000/docs
```

Stop everything:

```bash
docker compose down
```

---

## SDK Usage

### Installation

```bash
pip install agent-observatory
# With LangChain integration:
pip install "agent-observatory[langchain]"
```

### Basic Tracing

```python
from agent_observatory import ObservatoryTracker

tracker = ObservatoryTracker(endpoint="http://localhost:8000")

with tracker.start_trace("my-agent", agent_type="langchain") as trace:
    # Your agent code runs here.
    # Any spans, LLM calls, and tool uses are captured automatically.
    result = my_agent.run("What is the capital of France?")

print(f"Trace ID: {trace.trace_id}")
```

### Manual Spans

```python
with tracker.start_trace("pipeline", agent_type="custom") as trace:
    with trace.span("fetch-data", kind="tool") as span:
        data = fetch_from_api()
        span.set_attribute("records_fetched", len(data))

    with trace.span("llm-call", kind="llm") as span:
        response = llm.complete(prompt)
        span.set_attribute("tokens_used", response.usage.total_tokens)
        span.set_attribute("model", "gpt-4o")
```

---

## LangChain Integration

```python
from langchain_openai import ChatOpenAI
from langchain.chains import LLMChain
from agent_observatory import ObservatoryTracker
from agent_observatory.integrations.langchain import ObservatoryCallbackHandler

tracker = ObservatoryTracker(endpoint="http://localhost:8000")
handler = ObservatoryCallbackHandler(tracker=tracker)

llm = ChatOpenAI(model="gpt-4o")
chain = LLMChain(llm=llm, prompt=my_prompt)

# Pass the handler as a callback — no other changes needed.
result = chain.invoke(
    {"input": "Summarize the latest news on AI agents."},
    config={"callbacks": [handler]},
)
```

Every chain step, LLM call, token count, and latency is captured and streamed to the dashboard automatically.

---

## Development Setup

Manual setup without Docker, useful for contributing or extending the platform.

### Prerequisites

- Python 3.10+
- Node.js 18+
- A running ClickHouse instance (local or remote)

### Install All Dependencies

```bash
make install
```

This runs `pip install -e "sdk/python[langchain]"`, installs backend Python requirements, and runs `npm install` in the dashboard.

### Configure Environment

```bash
# backend/.env
CLICKHOUSE_HOST=localhost
CLICKHOUSE_PORT=9000
CLICKHOUSE_DB=observatory
CLICKHOUSE_USER=observatory
CLICKHOUSE_PASSWORD=observatory
```

### Run Database Migrations

```bash
clickhouse-client --database observatory --multiquery < backend/schema.sql
```

### Start Development Servers

```bash
# Both servers in parallel (recommended):
make dev

# Or individually:
make dev-backend    # FastAPI on :8000 with --reload
make dev-dashboard  # Vite on :5173 with HMR
```

---

## API Reference

| Method    | Path                          | Description                          |
|-----------|-------------------------------|--------------------------------------|
| `GET`     | `/health`                     | Health check                         |
| `POST`    | `/v1/traces`                  | Ingest a new trace                   |
| `GET`     | `/v1/traces`                  | List traces (paginated)              |
| `GET`     | `/v1/traces/{trace_id}`       | Get a single trace with all spans    |
| `POST`    | `/v1/spans`                   | Ingest one or more spans             |
| `GET`     | `/v1/spans/{trace_id}`        | List spans for a trace               |
| `GET`     | `/v1/metrics/summary`         | Aggregated cost, latency, token data |
| `GET`     | `/v1/metrics/agents`          | Per-agent-type breakdown             |
| `WS`      | `/ws/live`                    | WebSocket live event stream          |

Full interactive docs available at `http://localhost:8000/docs` when the backend is running.

---

## Dashboard Screenshots

> Screenshots will be added once the dashboard UI is complete.

Planned views:

- **Live Feed** — real-time stream of trace events as agents run
- **Trace Explorer** — searchable list of historical runs with filters
- **Trace Detail** — waterfall/Gantt view of spans within a single trace
- **Metrics** — cost over time, p50/p95 latency, token usage by model
- **Agent Comparison** — side-by-side comparison of agent runs

---

## Contributing

Contributions are welcome. Please open an issue before starting large changes.

```bash
# Run tests
make test

# Lint
make lint

# Clean build artifacts
make clean
```

All pull requests should include tests for new functionality and pass the existing test suite.

---

## License

[MIT](LICENSE) — Copyright 2026 Agent Observatory Contributors
