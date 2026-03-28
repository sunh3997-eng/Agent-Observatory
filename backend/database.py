"""
Database layer for Agent Observatory.

Provides a ClickHouseDB class that wraps clickhouse-driver with a transparent
in-memory fallback for dev/demo environments where ClickHouse is not running.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MISSING_CLICKHOUSE = False

try:
    from clickhouse_driver import Client as _CHClient  # type: ignore
except ImportError:  # pragma: no cover
    _CHClient = None  # type: ignore
    _MISSING_CLICKHOUSE = True
    logger.warning(
        "clickhouse-driver is not installed. Using in-memory fallback store."
    )


def _now_ts() -> float:
    """Return current UTC Unix timestamp (seconds)."""
    return time.time()


def _hour_bucket(ts: float) -> str:
    """Truncate a Unix timestamp to the containing ISO-8601 hour string."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    return dt.strftime("%Y-%m-%dT%H:%M")


# ---------------------------------------------------------------------------
# In-memory fallback store
# ---------------------------------------------------------------------------


class _InMemoryStore:
    """Thread-safe in-memory store that mimics the ClickHouse interface."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        # List of raw trace dicts, newest-first ordering maintained on insert.
        self._traces: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def upsert_trace(self, trace: dict[str, Any]) -> None:
        """Insert or replace a trace (idempotent by trace_id)."""
        with self._lock:
            self._traces = [
                t for t in self._traces if t["trace_id"] != trace["trace_id"]
            ]
            self._traces.insert(0, trace)

    def delete_trace(self, trace_id: str) -> bool:
        """Remove a trace. Returns True if it existed."""
        with self._lock:
            before = len(self._traces)
            self._traces = [t for t in self._traces if t["trace_id"] != trace_id]
            return len(self._traces) < before

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def list_traces(
        self,
        page: int,
        limit: int,
        agent_type: Optional[str],
        status: Optional[str],
    ) -> tuple[list[dict[str, Any]], int]:
        """Return a page of trace summaries plus the total matching count."""
        with self._lock:
            filtered = self._traces
            if agent_type:
                filtered = [t for t in filtered if t.get("agent_type") == agent_type]
            if status:
                filtered = [t for t in filtered if t.get("status") == status]
            total = len(filtered)
            start = (page - 1) * limit
            page_items = filtered[start : start + limit]
            return page_items, total

    def get_trace(self, trace_id: str) -> Optional[dict[str, Any]]:
        """Return the full trace dict or None."""
        with self._lock:
            for t in self._traces:
                if t["trace_id"] == trace_id:
                    return t
            return None

    def get_stats(self) -> dict[str, Any]:
        """Compute aggregate statistics over all stored traces."""
        with self._lock:
            traces = list(self._traces)

        if not traces:
            return {
                "total_traces": 0,
                "avg_duration_ms": 0.0,
                "total_tokens": 0,
                "total_cost_usd": 0.0,
                "error_rate": 0.0,
                "models_breakdown": [],
                "traces_per_hour": _empty_hourly_buckets(),
            }

        total = len(traces)
        durations = [t["duration_ms"] for t in traces if t.get("duration_ms") is not None]
        avg_duration = sum(durations) / len(durations) if durations else 0.0
        total_tokens = sum(t.get("total_tokens", 0) for t in traces)
        total_cost = sum(t.get("total_cost_usd", 0.0) for t in traces)
        errors = sum(1 for t in traces if t.get("status") == "error")
        error_rate = errors / total if total else 0.0

        # Per-model breakdown (across all spans)
        model_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"call_count": 0, "total_tokens": 0, "total_cost_usd": 0.0}
        )
        for trace in traces:
            for span in trace.get("spans", []):
                model = span.get("model")
                if not model:
                    continue
                entry = model_stats[model]
                entry["call_count"] += 1
                tu = span.get("token_usage") or {}
                entry["total_tokens"] += tu.get("total_tokens", 0)
                entry["total_cost_usd"] += span.get("cost_usd") or 0.0

        models_breakdown = [
            {"model": m, **v}
            for m, v in sorted(
                model_stats.items(), key=lambda kv: kv[1]["call_count"], reverse=True
            )
        ]

        # Hourly buckets for the last 24 h
        cutoff = _now_ts() - 86400
        bucket_counts: dict[str, int] = defaultdict(int)
        for trace in traces:
            ts = trace.get("start_time", 0.0)
            if ts >= cutoff:
                bucket_counts[_hour_bucket(ts)] += 1

        traces_per_hour = _build_hourly_buckets(bucket_counts)

        return {
            "total_traces": total,
            "avg_duration_ms": avg_duration,
            "total_tokens": total_tokens,
            "total_cost_usd": total_cost,
            "error_rate": error_rate,
            "models_breakdown": models_breakdown,
            "traces_per_hour": traces_per_hour,
        }


def _empty_hourly_buckets() -> list[dict[str, Any]]:
    return _build_hourly_buckets({})


def _build_hourly_buckets(counts: dict[str, int]) -> list[dict[str, Any]]:
    """Return the last 24 one-hour buckets (oldest first) with counts."""
    now = datetime.now(tz=timezone.utc).replace(minute=0, second=0, microsecond=0)
    buckets = []
    for delta in range(23, -1, -1):
        hour_dt = now - timedelta(hours=delta)
        key = hour_dt.strftime("%Y-%m-%dT%H:%M")
        buckets.append({"hour": key, "count": counts.get(key, 0)})
    return buckets


# ---------------------------------------------------------------------------
# ClickHouseDB
# ---------------------------------------------------------------------------


class ClickHouseDB:
    """
    ClickHouse-backed trace store with a transparent in-memory fallback.

    All public methods are thread-safe. When ClickHouse is unreachable at
    startup the instance silently degrades to the in-memory implementation so
    the server remains fully functional for development and demos.
    """

    _CREATE_DB = "CREATE DATABASE IF NOT EXISTS {db}"

    _CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS {db}.traces
    (
        trace_id      String,
        agent_type    String    DEFAULT 'unknown',
        agent_version Nullable(String),
        session_id    Nullable(String),
        user_id       Nullable(String),
        start_time    Float64,
        end_time      Nullable(Float64),
        duration_ms   Nullable(Float64),
        status        String    DEFAULT 'unset',
        spans         String    DEFAULT '[]',   -- JSON array
        total_tokens  UInt64    DEFAULT 0,
        total_cost_usd Float64  DEFAULT 0,
        input_data    Nullable(String),          -- JSON
        output_data   Nullable(String),          -- JSON
        error         Nullable(String),
        tags          Array(String),
        metadata      String    DEFAULT '{{}}'   -- JSON object
    )
    ENGINE = ReplacingMergeTree()
    ORDER BY (trace_id)
    PARTITION BY toYYYYMM(toDateTime(start_time))
    SETTINGS index_granularity = 8192
    """

    _INSERT = """
    INSERT INTO {db}.traces
    (trace_id, agent_type, agent_version, session_id, user_id,
     start_time, end_time, duration_ms, status, spans,
     total_tokens, total_cost_usd, input_data, output_data,
     error, tags, metadata)
    VALUES
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 9000,
        database: str = "observatory",
        user: str = "default",
        password: str = "",
    ) -> None:
        self._host = host
        self._port = port
        self._database = database
        self._user = user
        self._password = password
        self._client: Optional[Any] = None  # clickhouse_driver.Client
        self._fallback = _InMemoryStore()
        self._using_fallback = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def init(self) -> None:
        """Connect to ClickHouse and create the schema. Falls back on failure."""
        if _MISSING_CLICKHOUSE or _CHClient is None:
            logger.warning(
                "clickhouse-driver unavailable; using in-memory fallback store."
            )
            self._using_fallback = True
            return

        try:
            self._client = _CHClient(
                host=self._host,
                port=self._port,
                user=self._user,
                password=self._password,
                connect_timeout=5,
                send_receive_timeout=30,
            )
            # Verify connectivity
            self._client.execute("SELECT 1")
            # Ensure schema exists
            self._client.execute(
                self._CREATE_DB.format(db=self._database)
            )
            self._client.execute(
                self._CREATE_TABLE.format(db=self._database)
            )
            logger.info(
                "Connected to ClickHouse at %s:%s (db=%s)",
                self._host,
                self._port,
                self._database,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Cannot reach ClickHouse (%s). Falling back to in-memory store. "
                "Reason: %s",
                f"{self._host}:{self._port}",
                exc,
            )
            self._using_fallback = True
            self._client = None

    def close(self) -> None:
        """Release the ClickHouse connection."""
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self._client = None

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    def insert_trace(self, trace: dict[str, Any]) -> None:
        """Persist a trace (upsert by trace_id)."""
        if self._using_fallback:
            self._fallback.upsert_trace(trace)
            return

        row = self._trace_to_row(trace)
        try:
            self._client.execute(  # type: ignore[union-attr]
                self._INSERT.format(db=self._database),
                [row],
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("ClickHouse insert failed, using fallback: %s", exc)
            self._fallback.upsert_trace(trace)

    def delete_trace(self, trace_id: str) -> bool:
        """Delete a trace by ID. Returns True if the trace existed."""
        if self._using_fallback:
            return self._fallback.delete_trace(trace_id)

        try:
            # Verify existence first
            rows = self._client.execute(  # type: ignore[union-attr]
                f"SELECT trace_id FROM {self._database}.traces "
                "WHERE trace_id = %(tid)s LIMIT 1 SETTINGS final = 1",
                {"tid": trace_id},
            )
            if not rows:
                return False
            self._client.execute(  # type: ignore[union-attr]
                f"ALTER TABLE {self._database}.traces "
                "DELETE WHERE trace_id = %(tid)s",
                {"tid": trace_id},
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.error("ClickHouse delete failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    def get_traces(
        self,
        page: int = 1,
        limit: int = 20,
        agent_type: Optional[str] = None,
        status: Optional[str] = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return (page_of_trace_dicts, total_count)."""
        if self._using_fallback:
            return self._fallback.list_traces(page, limit, agent_type, status)

        try:
            return self._ch_list_traces(page, limit, agent_type, status)
        except Exception as exc:  # noqa: BLE001
            logger.error("ClickHouse list failed, using fallback: %s", exc)
            return self._fallback.list_traces(page, limit, agent_type, status)

    def get_trace(self, trace_id: str) -> Optional[dict[str, Any]]:
        """Return the full trace dict or None."""
        if self._using_fallback:
            return self._fallback.get_trace(trace_id)

        try:
            return self._ch_get_trace(trace_id)
        except Exception as exc:  # noqa: BLE001
            logger.error("ClickHouse get_trace failed, using fallback: %s", exc)
            return self._fallback.get_trace(trace_id)

    def get_stats(self) -> dict[str, Any]:
        """Compute and return aggregate statistics."""
        if self._using_fallback:
            return self._fallback.get_stats()

        try:
            return self._ch_get_stats()
        except Exception as exc:  # noqa: BLE001
            logger.error("ClickHouse stats failed, using fallback: %s", exc)
            return self._fallback.get_stats()

    # ------------------------------------------------------------------
    # ClickHouse-specific implementations
    # ------------------------------------------------------------------

    def _trace_to_row(self, trace: dict[str, Any]) -> tuple:
        """Convert a trace dict to a ClickHouse INSERT row tuple."""
        return (
            trace["trace_id"],
            trace.get("agent_type", "unknown"),
            trace.get("agent_version"),
            trace.get("session_id"),
            trace.get("user_id"),
            float(trace["start_time"]),
            float(trace["end_time"]) if trace.get("end_time") is not None else None,
            float(trace["duration_ms"]) if trace.get("duration_ms") is not None else None,
            trace.get("status", "unset"),
            json.dumps(trace.get("spans", []), default=str),
            int(trace.get("total_tokens", 0)),
            float(trace.get("total_cost_usd", 0.0)),
            json.dumps(trace["input"], default=str) if trace.get("input") is not None else None,
            json.dumps(trace["output"], default=str) if trace.get("output") is not None else None,
            trace.get("error"),
            trace.get("tags", []),
            json.dumps(trace.get("metadata", {}), default=str),
        )

    def _row_to_summary(self, row: tuple, columns: list[str]) -> dict[str, Any]:
        """Map a SELECT result row to a summary dict."""
        d = dict(zip(columns, row))
        d["spans"] = json.loads(d.get("spans", "[]"))
        return d

    def _build_where(
        self,
        agent_type: Optional[str],
        status: Optional[str],
        params: dict[str, Any],
    ) -> str:
        clauses = ["1=1"]
        if agent_type:
            clauses.append("agent_type = %(agent_type)s")
            params["agent_type"] = agent_type
        if status:
            clauses.append("status = %(status)s")
            params["status"] = status
        return " AND ".join(clauses)

    def _ch_list_traces(
        self,
        page: int,
        limit: int,
        agent_type: Optional[str],
        status: Optional[str],
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, Any] = {"limit": limit, "offset": (page - 1) * limit}
        where = self._build_where(agent_type, status, params)

        count_sql = (
            f"SELECT count() FROM {self._database}.traces "
            f"WHERE {where} SETTINGS final = 1"
        )
        total = self._client.execute(count_sql, params)[0][0]  # type: ignore[union-attr]

        cols = [
            "trace_id", "agent_type", "agent_version", "session_id", "user_id",
            "start_time", "end_time", "duration_ms", "status",
            "total_tokens", "total_cost_usd", "error", "tags",
        ]
        select_sql = (
            f"SELECT {', '.join(cols)} FROM {self._database}.traces "
            f"WHERE {where} "
            "ORDER BY start_time DESC "
            "LIMIT %(limit)s OFFSET %(offset)s "
            "SETTINGS final = 1"
        )
        rows = self._client.execute(select_sql, params)  # type: ignore[union-attr]
        traces = [dict(zip(cols, r)) for r in rows]
        # Inject span_count placeholder (expensive to compute here)
        for t in traces:
            t["span_count"] = 0
        return traces, total

    def _ch_get_trace(self, trace_id: str) -> Optional[dict[str, Any]]:
        cols = [
            "trace_id", "agent_type", "agent_version", "session_id", "user_id",
            "start_time", "end_time", "duration_ms", "status", "spans",
            "total_tokens", "total_cost_usd", "input_data", "output_data",
            "error", "tags", "metadata",
        ]
        sql = (
            f"SELECT {', '.join(cols)} FROM {self._database}.traces "
            "WHERE trace_id = %(tid)s LIMIT 1 SETTINGS final = 1"
        )
        rows = self._client.execute(sql, {"tid": trace_id})  # type: ignore[union-attr]
        if not rows:
            return None
        d = dict(zip(cols, rows[0]))
        d["spans"] = json.loads(d.get("spans") or "[]")
        d["input"] = json.loads(d.pop("input_data")) if d.get("input_data") else None
        d["output"] = json.loads(d.pop("output_data")) if d.get("output_data") else None
        d["metadata"] = json.loads(d.get("metadata") or "{}")
        return d

    def _ch_get_stats(self) -> dict[str, Any]:
        """Run ClickHouse aggregation queries for the stats endpoint."""
        db = self._database
        client = self._client  # type: ignore[union-attr]

        # Overall aggregates
        agg_sql = f"""
        SELECT
            count() AS total_traces,
            avg(duration_ms) AS avg_duration_ms,
            sum(total_tokens) AS total_tokens,
            sum(total_cost_usd) AS total_cost_usd,
            countIf(status = 'error') / count() AS error_rate
        FROM {db}.traces
        SETTINGS final = 1
        """
        agg_row = client.execute(agg_sql)
        if not agg_row or agg_row[0][0] == 0:
            return {
                "total_traces": 0,
                "avg_duration_ms": 0.0,
                "total_tokens": 0,
                "total_cost_usd": 0.0,
                "error_rate": 0.0,
                "models_breakdown": [],
                "traces_per_hour": _empty_hourly_buckets(),
            }

        total, avg_dur, total_tok, total_cost, err_rate = agg_row[0]

        # Hourly buckets (last 24 h)
        cutoff = _now_ts() - 86400
        hourly_sql = f"""
        SELECT
            formatDateTime(toStartOfHour(toDateTime(start_time)), '%Y-%m-%dT%H:%i') AS hour,
            count() AS cnt
        FROM {db}.traces
        WHERE start_time >= {cutoff}
        GROUP BY hour
        ORDER BY hour
        SETTINGS final = 1
        """
        hourly_rows = client.execute(hourly_sql)
        bucket_counts = {r[0]: r[1] for r in hourly_rows}
        traces_per_hour = _build_hourly_buckets(bucket_counts)

        return {
            "total_traces": int(total),
            "avg_duration_ms": float(avg_dur or 0),
            "total_tokens": int(total_tok or 0),
            "total_cost_usd": float(total_cost or 0),
            "error_rate": float(err_rate or 0),
            "models_breakdown": [],  # Would require unnesting spans JSON
            "traces_per_hour": traces_per_hour,
        }
