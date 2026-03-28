"""
Agent Observatory SDK
=====================

A lightweight Python SDK for observing AI agent executions.

Quick start::

    from agent_observatory import configure, track_agent, track_tool

    tracker = configure(
        endpoint="https://observatory.example.com",
        api_key="sk-...",
    )

    with track_agent("my-agent", agent_type="ReAct") as ctx:
        with track_tool("web_search", input="climate change") as span:
            results = my_search_tool("climate change")
            span.output = results

Public API
----------
The following names are part of the stable public API and are re-exported
from this package for convenience:

* :class:`ObservatoryTracker` – core tracker class.
* :class:`TraceContext` – context-var holder for the current trace/span.
* :class:`Span` – a single unit of work within a trace.
* :class:`SpanKind` – enum classifying span types (AGENT, TOOL, LLM, CHAIN).
* :func:`track_agent` – module-level context manager for agent traces.
* :func:`track_tool` – module-level context manager for tool spans.
* :func:`configure` – register a process-global tracker.
"""

from .models import Span, SpanKind, SpanStatus, TokenUsage, Trace, TraceContext
from .tracker import ObservatoryTracker, configure, track_agent, track_tool

__all__ = [
    # Core tracker
    "ObservatoryTracker",
    # Context
    "TraceContext",
    # Models
    "Span",
    "SpanKind",
    "SpanStatus",
    "TokenUsage",
    "Trace",
    # Module-level convenience helpers
    "track_agent",
    "track_tool",
    "configure",
]

__version__ = "0.1.0"
__author__ = "Agent Observatory"
