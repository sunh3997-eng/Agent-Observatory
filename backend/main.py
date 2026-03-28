"""
Agent Observatory — FastAPI backend entry point.

Endpoints
---------
POST   /api/traces            Ingest a new trace.
GET    /api/traces            List traces with pagination and optional filters.
GET    /api/traces/{trace_id} Full trace including all spans.
DELETE /api/traces/{trace_id} Remove a trace permanently.
GET    /api/stats             Aggregate platform statistics.
WS     /ws/live               Real-time stream of newly ingested traces.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional, Set

import uvicorn
from dotenv import load_dotenv
from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.middleware.cors import CORSMiddleware

from database import ClickHouseDB
from models import (
    SpanStatus,
    StatsResponse,
    Trace,
    TraceIngestRequest,
    TraceListResponse,
    TraceSummary,
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("observatory")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv()

CH_HOST = os.getenv("CLICKHOUSE_HOST", "localhost")
CH_PORT = int(os.getenv("CLICKHOUSE_PORT", "9000"))
CH_DB = os.getenv("CLICKHOUSE_DATABASE", "observatory")
CH_USER = os.getenv("CLICKHOUSE_USER", "default")
CH_PASSWORD = os.getenv("CLICKHOUSE_PASSWORD", "")

# ---------------------------------------------------------------------------
# Database singleton
# ---------------------------------------------------------------------------

db = ClickHouseDB(
    host=CH_HOST,
    port=CH_PORT,
    database=CH_DB,
    user=CH_USER,
    password=CH_PASSWORD,
)

# ---------------------------------------------------------------------------
# WebSocket connection manager
# ---------------------------------------------------------------------------


class ConnectionManager:
    """Manages the set of active WebSocket connections for live streaming."""

    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients.add(websocket)
        logger.info(
            "WS client connected. Total clients: %d", len(self._clients)
        )

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.discard(websocket)
        logger.info(
            "WS client disconnected. Total clients: %d", len(self._clients)
        )

    async def broadcast(self, payload: dict) -> None:
        """Send a JSON payload to all connected clients, dropping stale ones."""
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(json.dumps(payload, default=str))
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


manager = ConnectionManager()

# ---------------------------------------------------------------------------
# Application lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Initialise ClickHouse on startup; close on shutdown."""
    logger.info("Initialising database connection …")
    db.init()
    logger.info("Database ready.")
    yield
    logger.info("Shutting down database connection …")
    db.close()


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Agent Observatory API",
    version="0.1.0",
    description="AI Agent Observability Platform — backend API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _trace_dict_to_summary(t: dict) -> TraceSummary:
    """Convert a raw trace dict (from DB) to a TraceSummary response model."""
    spans = t.get("spans", [])
    return TraceSummary(
        trace_id=t["trace_id"],
        agent_type=t.get("agent_type", "unknown"),
        agent_version=t.get("agent_version"),
        session_id=t.get("session_id"),
        user_id=t.get("user_id"),
        start_time=t["start_time"],
        end_time=t.get("end_time"),
        duration_ms=t.get("duration_ms"),
        status=SpanStatus(t.get("status", "unset")),
        total_tokens=t.get("total_tokens", 0),
        total_cost_usd=t.get("total_cost_usd", 0.0),
        span_count=len(spans) if isinstance(spans, list) else t.get("span_count", 0),
        error=t.get("error"),
        tags=t.get("tags", []),
    )


def _broadcast_new_trace(trace_dict: dict) -> None:
    """Fire-and-forget broadcast helper called from a background task."""
    import asyncio

    payload = {
        "event": "new_trace",
        "trace": {
            "trace_id": trace_dict.get("trace_id"),
            "agent_type": trace_dict.get("agent_type"),
            "status": trace_dict.get("status"),
            "duration_ms": trace_dict.get("duration_ms"),
            "total_tokens": trace_dict.get("total_tokens"),
            "total_cost_usd": trace_dict.get("total_cost_usd"),
            "start_time": trace_dict.get("start_time"),
        },
    }

    # We need an event loop; FastAPI background tasks run in the main loop.
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(manager.broadcast(payload))
        else:
            loop.run_until_complete(manager.broadcast(payload))
    except RuntimeError:
        logger.warning("Could not obtain event loop for WS broadcast.")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.post(
    "/api/traces",
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a trace",
    response_description="The persisted trace_id",
)
async def ingest_trace(
    request: TraceIngestRequest,
    background_tasks: BackgroundTasks,
) -> dict:
    """
    Accept a fully-formed trace payload and persist it.

    After successful persistence a WebSocket broadcast is dispatched as a
    background task so the HTTP response is not delayed.
    """
    trace: Trace = request.trace
    trace_dict = trace.model_dump(mode="json")

    try:
        db.insert_trace(trace_dict)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to insert trace %s", trace.trace_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store trace: {exc}",
        ) from exc

    background_tasks.add_task(_broadcast_new_trace, trace_dict)

    return {"trace_id": trace.trace_id, "status": "accepted"}


@app.get(
    "/api/traces",
    response_model=TraceListResponse,
    summary="List traces",
)
async def list_traces(
    page: int = Query(default=1, ge=1, description="Page number (1-based)."),
    limit: int = Query(default=20, ge=1, le=200, description="Results per page."),
    agent_type: Optional[str] = Query(default=None, description="Filter by agent_type."),
    status: Optional[str] = Query(default=None, description="Filter by status."),
) -> TraceListResponse:
    """Return a paginated list of trace summaries with optional filters."""
    try:
        rows, total = db.get_traces(
            page=page, limit=limit, agent_type=agent_type, status=status
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to list traces")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve traces: {exc}",
        ) from exc

    import math

    summaries = [_trace_dict_to_summary(r) for r in rows]
    return TraceListResponse(
        traces=summaries,
        total=total,
        page=page,
        limit=limit,
        pages=math.ceil(total / limit) if limit else 1,
    )


@app.get(
    "/api/traces/{trace_id}",
    response_model=Trace,
    summary="Get a single trace",
)
async def get_trace(trace_id: str) -> Trace:
    """Return the full trace including all spans."""
    try:
        row = db.get_trace(trace_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to fetch trace %s", trace_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve trace: {exc}",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace '{trace_id}' not found.",
        )

    return Trace.model_validate(row)


@app.delete(
    "/api/traces/{trace_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete a trace",
)
async def delete_trace(trace_id: str) -> dict:
    """Permanently remove a trace by ID."""
    try:
        existed = db.delete_trace(trace_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to delete trace %s", trace_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete trace: {exc}",
        ) from exc

    if not existed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace '{trace_id}' not found.",
        )

    return {"trace_id": trace_id, "deleted": True}


@app.get(
    "/api/stats",
    response_model=StatsResponse,
    summary="Aggregate statistics",
)
async def get_stats() -> StatsResponse:
    """
    Return platform-wide aggregate statistics:
    - total traces, average duration, token and cost totals
    - error rate, top models, traces-per-hour histogram (last 24 h)
    """
    try:
        raw = db.get_stats()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to compute stats")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to compute statistics: {exc}",
        ) from exc

    return StatsResponse.model_validate(raw)


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------


@app.websocket("/ws/live")
async def websocket_live(websocket: WebSocket) -> None:
    """
    WebSocket endpoint that streams newly ingested traces in real-time.

    Each message is a JSON object with shape::

        {
            "event": "new_trace",
            "trace": { ...summary fields... }
        }

    Clients should handle disconnection and reconnect with exponential back-off.
    """
    await manager.connect(websocket)
    try:
        # Keep the connection alive; data flows server → client only.
        while True:
            # Receive and discard any client-sent messages (ping / keep-alive).
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------


@app.get("/health", include_in_schema=False)
async def health() -> dict:
    """Liveness probe."""
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Dev entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
