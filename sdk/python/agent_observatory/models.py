"""
Pydantic models for Agent Observatory SDK.

Defines the core data structures used to represent traces, spans,
token usage, and execution context across agent observability events.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class SpanKind(str, Enum):
    """Classification of what kind of work a span represents."""

    AGENT = "agent"
    TOOL = "tool"
    LLM = "llm"
    CHAIN = "chain"


class SpanStatus(str, Enum):
    """Terminal status of a span or trace."""

    OK = "ok"
    ERROR = "error"
    TIMEOUT = "timeout"


class TokenUsage(BaseModel):
    """Token consumption and estimated cost for a single LLM call."""

    prompt_tokens: int = Field(0, ge=0, description="Tokens consumed by the prompt.")
    completion_tokens: int = Field(
        0, ge=0, description="Tokens generated in the completion."
    )
    total_tokens: int = Field(
        0, ge=0, description="Sum of prompt and completion tokens."
    )
    estimated_cost_usd: float = Field(
        0.0, ge=0.0, description="Estimated cost in US dollars."
    )

    model_config = {"json_schema_extra": {"examples": [
        {
            "prompt_tokens": 512,
            "completion_tokens": 128,
            "total_tokens": 640,
            "estimated_cost_usd": 0.00192,
        }
    ]}}


class Span(BaseModel):
    """
    A single unit of work within a trace.

    Spans are the atomic building blocks of a trace. Each span records
    one logical operation (an LLM call, tool invocation, chain step, or
    full agent turn) along with its timing, inputs, outputs, and any
    associated metadata.
    """

    id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique span identifier (UUID v4).",
    )
    trace_id: str = Field(..., description="ID of the parent trace.")
    parent_span_id: Optional[str] = Field(
        None, description="ID of the enclosing span, if any."
    )
    name: str = Field(..., description="Human-readable name for the span.")
    kind: SpanKind = Field(..., description="Category of work this span represents.")
    status: SpanStatus = Field(SpanStatus.OK, description="Terminal outcome.")
    start_time: datetime = Field(
        default_factory=datetime.utcnow, description="UTC wall-clock start time."
    )
    end_time: Optional[datetime] = Field(
        None, description="UTC wall-clock end time (set on span close)."
    )
    duration_ms: Optional[float] = Field(
        None, ge=0.0, description="Elapsed time in milliseconds."
    )
    input: Any = Field(None, description="Serialisable input payload.")
    output: Any = Field(None, description="Serialisable output payload.")
    error: Optional[str] = Field(
        None, description="Error message if status is ERROR or TIMEOUT."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary key/value annotations."
    )
    token_usage: Optional[TokenUsage] = Field(
        None, description="Token consumption (LLM spans only)."
    )
    model: Optional[str] = Field(
        None, description="Model identifier used for LLM spans."
    )
    tags: list[str] = Field(
        default_factory=list, description="Freeform string tags for filtering."
    )

    model_config = {"json_schema_extra": {"examples": [
        {
            "id": "a1b2c3d4-...",
            "trace_id": "e5f6g7h8-...",
            "name": "gpt-4o call",
            "kind": "llm",
            "status": "ok",
            "duration_ms": 1240.5,
        }
    ]}}


class Trace(BaseModel):
    """
    A complete agent execution, composed of one or more spans.

    A trace is opened at the start of an agent run and closed once the
    run completes (or errors). It aggregates token usage and cost across
    all child spans and exposes the final status of the run.
    """

    id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique trace identifier (UUID v4).",
    )
    name: str = Field(..., description="Human-readable name for the trace.")
    agent_type: str = Field(
        ..., description="Classifier for the kind of agent (e.g. 'ReAct', 'RAG')."
    )
    start_time: datetime = Field(
        default_factory=datetime.utcnow, description="UTC wall-clock start time."
    )
    end_time: Optional[datetime] = Field(
        None, description="UTC wall-clock end time (set on trace close)."
    )
    total_duration_ms: Optional[float] = Field(
        None, ge=0.0, description="Total elapsed time in milliseconds."
    )
    spans: list[Span] = Field(
        default_factory=list, description="Ordered list of spans in this trace."
    )
    total_tokens: int = Field(
        0, ge=0, description="Aggregate token count across all LLM spans."
    )
    total_cost_usd: float = Field(
        0.0, ge=0.0, description="Aggregate estimated cost across all LLM spans."
    )
    status: SpanStatus = Field(SpanStatus.OK, description="Terminal outcome.")
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary key/value annotations."
    )


class TraceContext:
    """
    Holder for the currently active span and trace IDs.

    Uses :mod:`contextvars` so that context is properly isolated across
    async tasks and threads. Consumers should treat instances as
    read-only; mutation is performed internally by :class:`ObservatoryTracker`.
    """

    _current_trace_id: ContextVar[Optional[str]] = ContextVar(
        "current_trace_id", default=None
    )
    _current_span_id: ContextVar[Optional[str]] = ContextVar(
        "current_span_id", default=None
    )

    def __init__(self, trace_id: str, span_id: Optional[str] = None) -> None:
        self.trace_id: str = trace_id
        self.span_id: Optional[str] = span_id
        # Tokens are set lazily in __enter__ so that constructing a
        # TraceContext does NOT mutate the ContextVar until the context
        # manager is actually entered.
        self._token_trace: Any = None
        self._token_span: Any = None

    # ------------------------------------------------------------------
    # Class-level accessors (read the ContextVar from any call site)
    # ------------------------------------------------------------------

    @classmethod
    def get_current_trace_id(cls) -> Optional[str]:
        """Return the trace ID active in the current context, or ``None``."""
        return cls._current_trace_id.get()

    @classmethod
    def get_current_span_id(cls) -> Optional[str]:
        """Return the span ID active in the current context, or ``None``."""
        return cls._current_span_id.get()

    # ------------------------------------------------------------------
    # Context-manager protocol – sets ContextVars on enter, restores on exit
    # ------------------------------------------------------------------

    def __enter__(self) -> "TraceContext":
        self._token_trace = TraceContext._current_trace_id.set(self.trace_id)
        self._token_span = TraceContext._current_span_id.set(self.span_id)
        return self

    def __exit__(self, *_: Any) -> None:
        if self._token_trace is not None:
            TraceContext._current_trace_id.reset(self._token_trace)
        if self._token_span is not None:
            TraceContext._current_span_id.reset(self._token_span)

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"TraceContext(trace_id={self.trace_id!r}, span_id={self.span_id!r})"
        )
