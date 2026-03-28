"""
Pydantic models for Agent Observatory.

Defines the domain models for traces, spans, and API responses.
These models mirror the SDK types to ensure compatibility.
"""

from __future__ import annotations

import enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class SpanKind(str, enum.Enum):
    """Classifies the role of a span within a trace."""

    LLM = "llm"
    TOOL = "tool"
    AGENT = "agent"
    RETRIEVAL = "retrieval"
    EMBEDDING = "embedding"
    RERANK = "rerank"
    GUARDRAIL = "guardrail"
    UNKNOWN = "unknown"


class SpanStatus(str, enum.Enum):
    """Terminal status of a span."""

    OK = "ok"
    ERROR = "error"
    UNSET = "unset"


# ---------------------------------------------------------------------------
# Core domain models
# ---------------------------------------------------------------------------


class TokenUsage(BaseModel):
    """Token consumption for a single LLM call."""

    prompt_tokens: int = Field(default=0, ge=0, description="Tokens sent to the model.")
    completion_tokens: int = Field(
        default=0, ge=0, description="Tokens returned by the model."
    )
    total_tokens: int = Field(default=0, ge=0, description="Sum of prompt + completion.")


class Span(BaseModel):
    """A single unit of work within a trace."""

    span_id: str = Field(..., description="Unique identifier for this span.")
    trace_id: str = Field(..., description="Parent trace identifier.")
    parent_span_id: Optional[str] = Field(
        default=None, description="Parent span, or None for the root span."
    )
    name: str = Field(..., description="Human-readable operation name.")
    kind: SpanKind = Field(default=SpanKind.UNKNOWN, description="Span classification.")
    status: SpanStatus = Field(
        default=SpanStatus.UNSET, description="Terminal status of the span."
    )
    start_time: float = Field(..., description="Unix epoch start timestamp (seconds).")
    end_time: Optional[float] = Field(
        default=None, description="Unix epoch end timestamp (seconds)."
    )
    duration_ms: Optional[float] = Field(
        default=None, description="Duration in milliseconds."
    )
    input: Optional[Any] = Field(default=None, description="Span input payload.")
    output: Optional[Any] = Field(default=None, description="Span output payload.")
    error: Optional[str] = Field(
        default=None, description="Error message if status is ERROR."
    )
    token_usage: Optional[TokenUsage] = Field(
        default=None, description="Token usage for LLM spans."
    )
    cost_usd: Optional[float] = Field(
        default=None, ge=0.0, description="Estimated cost in USD."
    )
    model: Optional[str] = Field(
        default=None, description="Model identifier for LLM spans."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary key-value metadata."
    )

    model_config = {"populate_by_name": True}


class Trace(BaseModel):
    """Container for a complete agent execution trace."""

    trace_id: str = Field(..., description="Globally unique trace identifier.")
    agent_type: str = Field(
        default="unknown", description="Logical agent category (e.g. 'rag', 'planner')."
    )
    agent_version: Optional[str] = Field(
        default=None, description="Semantic version of the agent."
    )
    session_id: Optional[str] = Field(
        default=None, description="User / session correlation identifier."
    )
    user_id: Optional[str] = Field(
        default=None, description="End-user identifier."
    )
    start_time: float = Field(..., description="Unix epoch start timestamp (seconds).")
    end_time: Optional[float] = Field(
        default=None, description="Unix epoch end timestamp (seconds)."
    )
    duration_ms: Optional[float] = Field(
        default=None, description="Total duration in milliseconds."
    )
    status: SpanStatus = Field(
        default=SpanStatus.UNSET, description="Overall trace status."
    )
    spans: list[Span] = Field(default_factory=list, description="All spans in the trace.")
    total_tokens: int = Field(default=0, ge=0, description="Aggregate token count.")
    total_cost_usd: float = Field(
        default=0.0, ge=0.0, description="Aggregate estimated cost in USD."
    )
    input: Optional[Any] = Field(
        default=None, description="Root-level input to the agent."
    )
    output: Optional[Any] = Field(
        default=None, description="Root-level output from the agent."
    )
    error: Optional[str] = Field(
        default=None, description="Top-level error message."
    )
    tags: list[str] = Field(
        default_factory=list, description="Freeform tags for filtering."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary key-value metadata."
    )

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# API request / response models
# ---------------------------------------------------------------------------


class TraceIngestRequest(BaseModel):
    """Payload accepted by POST /api/traces."""

    trace: Trace


class TraceSummary(BaseModel):
    """Lightweight trace representation returned by list endpoints."""

    trace_id: str
    agent_type: str
    agent_version: Optional[str] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    start_time: float
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    status: SpanStatus
    total_tokens: int
    total_cost_usd: float
    span_count: int
    error: Optional[str] = None
    tags: list[str] = Field(default_factory=list)


class TraceListResponse(BaseModel):
    """Paginated list of trace summaries."""

    traces: list[TraceSummary]
    total: int
    page: int
    limit: int
    pages: int


class HourlyBucket(BaseModel):
    """Trace count for a single hour bucket (last 24 h)."""

    hour: str = Field(..., description="ISO-8601 hour string, e.g. '2026-03-28T14:00'.")
    count: int


class ModelBreakdown(BaseModel):
    """Usage breakdown for a single model."""

    model: str
    call_count: int
    total_tokens: int
    total_cost_usd: float


class StatsResponse(BaseModel):
    """Aggregate statistics returned by GET /api/stats."""

    total_traces: int
    avg_duration_ms: float
    total_tokens: int
    total_cost_usd: float
    error_rate: float = Field(..., description="Fraction of traces with ERROR status [0, 1].")
    models_breakdown: list[ModelBreakdown] = Field(
        default_factory=list,
        description="Per-model aggregated usage, sorted by call count desc.",
    )
    traces_per_hour: list[HourlyBucket] = Field(
        default_factory=list,
        description="Trace counts bucketed by hour for the last 24 h.",
    )
