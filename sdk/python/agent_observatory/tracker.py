"""
Core tracker for Agent Observatory SDK.

:class:`ObservatoryTracker` is the primary entry-point for instrumenting
agent code.  It manages trace/span lifecycle, accumulates telemetry in
memory, and ships completed traces to one or more exporters either on an
explicit flush or automatically on a background timer.

Module-level convenience helpers (:func:`configure`, :func:`track_agent`,
:func:`track_tool`) delegate to a process-global default tracker instance.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Generator, Optional

from .exporters import BaseExporter, ConsoleExporter, HTTPExporter
from .models import Span, SpanKind, SpanStatus, Trace, TraceContext, TokenUsage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Process-global default tracker (populated by configure())
# ---------------------------------------------------------------------------

_default_tracker: Optional["ObservatoryTracker"] = None


# ---------------------------------------------------------------------------
# Main tracker class
# ---------------------------------------------------------------------------


class ObservatoryTracker:
    """
    Manages trace and span lifecycle and batches telemetry for export.

    Parameters
    ----------
    endpoint:
        Base URL of the Observatory backend.  Pass ``None`` to use a
        :class:`~agent_observatory.exporters.ConsoleExporter` only.
    api_key:
        Optional bearer token for the backend API.
    batch_size:
        Maximum number of traces to accumulate before an automatic flush.
    flush_interval:
        Seconds between background flush cycles (default 5 s).
    exporter:
        Override the default exporter.  When *None* an
        :class:`~agent_observatory.exporters.HTTPExporter` is created from
        *endpoint*/*api_key* when *endpoint* is provided, otherwise a
        :class:`~agent_observatory.exporters.ConsoleExporter` is used.
    """

    def __init__(
        self,
        endpoint: str,
        api_key: Optional[str] = None,
        batch_size: int = 10,
        flush_interval: float = 5.0,
        exporter: Optional[BaseExporter] = None,
    ) -> None:
        self.endpoint = endpoint
        self.api_key = api_key
        self.batch_size = batch_size
        self.flush_interval = flush_interval

        # Exporter selection
        if exporter is not None:
            self._exporter = exporter
        elif endpoint:
            self._exporter: BaseExporter = HTTPExporter(endpoint, api_key=api_key)
        else:
            self._exporter = ConsoleExporter()

        # Internal state – guarded by _lock
        self._lock = threading.Lock()
        self._traces: dict[str, Trace] = {}     # trace_id -> Trace (open)
        self._spans: dict[str, Span] = {}       # span_id  -> Span  (open)
        self._pending: list[Trace] = []         # completed, not yet exported

        # Background flush thread
        self._stop_event = threading.Event()
        self._flush_thread = threading.Thread(
            target=self._background_flush,
            name="observatory-flush",
            daemon=True,
        )
        self._flush_thread.start()

    # ------------------------------------------------------------------
    # Trace lifecycle
    # ------------------------------------------------------------------

    def start_trace(
        self,
        name: str,
        agent_type: str = "generic",
        metadata: Optional[dict[str, Any]] = None,
    ) -> TraceContext:
        """
        Open a new trace and return a :class:`~agent_observatory.models.TraceContext`.

        Parameters
        ----------
        name:
            Human-readable label for the trace (e.g. ``"user-query-run"``).
        agent_type:
            Classifier for the agent type (e.g. ``"ReAct"``, ``"RAG"``).
        metadata:
            Optional key/value pairs attached to the trace.

        Returns
        -------
        TraceContext
            Context object whose ``trace_id`` can be passed to
            :meth:`start_span` and :meth:`end_trace`.
        """
        trace = Trace(
            name=name,
            agent_type=agent_type,
            start_time=datetime.utcnow(),
            metadata=metadata or {},
        )
        with self._lock:
            self._traces[trace.id] = trace

        logger.debug("ObservatoryTracker: started trace %s (%r).", trace.id, name)
        return TraceContext(trace_id=trace.id)

    def end_trace(self, trace_id: str) -> Optional[Trace]:
        """
        Close a trace, aggregate token usage, and queue it for export.

        Parameters
        ----------
        trace_id:
            ID returned by :meth:`start_trace`.

        Returns
        -------
        Trace | None
            The completed :class:`~agent_observatory.models.Trace`, or
            ``None`` if *trace_id* is unknown.
        """
        with self._lock:
            trace = self._traces.pop(trace_id, None)
            if trace is None:
                logger.warning(
                    "ObservatoryTracker: end_trace called for unknown trace %s.",
                    trace_id,
                )
                return None

            now = datetime.utcnow()
            trace.end_time = now
            trace.total_duration_ms = (
                (now - trace.start_time).total_seconds() * 1000
            )

            # Aggregate token usage from child spans
            total_tokens = 0
            total_cost = 0.0
            has_error = any(s.status == SpanStatus.ERROR for s in trace.spans)
            has_timeout = any(s.status == SpanStatus.TIMEOUT for s in trace.spans)

            for span in trace.spans:
                if span.token_usage:
                    total_tokens += span.token_usage.total_tokens
                    total_cost += span.token_usage.estimated_cost_usd

            trace.total_tokens = total_tokens
            trace.total_cost_usd = total_cost

            if has_error:
                trace.status = SpanStatus.ERROR
            elif has_timeout:
                trace.status = SpanStatus.TIMEOUT
            else:
                trace.status = SpanStatus.OK

            self._pending.append(trace)

        logger.debug(
            "ObservatoryTracker: ended trace %s (tokens=%d, cost=$%.6f).",
            trace_id,
            trace.total_tokens,
            trace.total_cost_usd,
        )

        # Flush if we've hit the batch size threshold.
        if len(self._pending) >= self.batch_size:
            self._do_flush()

        return trace

    # ------------------------------------------------------------------
    # Span lifecycle
    # ------------------------------------------------------------------

    def start_span(
        self,
        trace_id: str,
        name: str,
        kind: SpanKind = SpanKind.AGENT,
        parent_span_id: Optional[str] = None,
        input: Any = None,  # noqa: A002
        metadata: Optional[dict[str, Any]] = None,
        tags: Optional[list[str]] = None,
        model: Optional[str] = None,
    ) -> Span:
        """
        Open a new span within a trace.

        Parameters
        ----------
        trace_id:
            ID of the parent trace.
        name:
            Human-readable label for the span.
        kind:
            :class:`~agent_observatory.models.SpanKind` classification.
        parent_span_id:
            ID of an enclosing span (for nested operations).
        input:
            Serialisable input payload.
        metadata:
            Arbitrary key/value annotations.
        tags:
            Freeform string tags.
        model:
            Model identifier (LLM spans).

        Returns
        -------
        Span
            The newly opened span.  Pass ``span.id`` to :meth:`end_span`.
        """
        span = Span(
            trace_id=trace_id,
            name=name,
            kind=kind,
            parent_span_id=parent_span_id,
            input=input,
            metadata=metadata or {},
            tags=tags or [],
            model=model,
            start_time=datetime.utcnow(),
        )
        with self._lock:
            self._spans[span.id] = span

        logger.debug(
            "ObservatoryTracker: started span %s (%r) in trace %s.",
            span.id,
            name,
            trace_id,
        )
        return span

    def end_span(
        self,
        span_id: str,
        output: Any = None,
        status: SpanStatus = SpanStatus.OK,
        error: Optional[str] = None,
        token_usage: Optional[TokenUsage] = None,
    ) -> Optional[Span]:
        """
        Close a span and attach it to its parent trace.

        Parameters
        ----------
        span_id:
            ID of the span to close.
        output:
            Serialisable output payload.
        status:
            Terminal :class:`~agent_observatory.models.SpanStatus`.
        error:
            Error message string (required when *status* is ERROR/TIMEOUT).
        token_usage:
            Token consumption details (LLM spans).

        Returns
        -------
        Span | None
            The closed span, or ``None`` if *span_id* is unknown.
        """
        with self._lock:
            span = self._spans.pop(span_id, None)
            if span is None:
                logger.warning(
                    "ObservatoryTracker: end_span called for unknown span %s.",
                    span_id,
                )
                return None

            now = datetime.utcnow()
            span.end_time = now
            span.duration_ms = (now - span.start_time).total_seconds() * 1000
            span.output = output
            span.status = status
            span.error = error
            if token_usage is not None:
                span.token_usage = token_usage

            # Attach to parent trace
            trace = self._traces.get(span.trace_id)
            if trace is not None:
                trace.spans.append(span)
            else:
                logger.warning(
                    "ObservatoryTracker: span %s belongs to unknown/closed trace %s.",
                    span_id,
                    span.trace_id,
                )

        logger.debug(
            "ObservatoryTracker: ended span %s (%r) status=%s duration=%.1fms.",
            span_id,
            span.name,
            span.status.value,
            span.duration_ms or 0.0,
        )
        return span

    # ------------------------------------------------------------------
    # Context-manager helpers
    # ------------------------------------------------------------------

    @contextmanager
    def track_llm_call(
        self,
        model: str,
        prompt: Any,
        trace_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        tags: Optional[list[str]] = None,
    ) -> Generator[Span, None, None]:
        """
        Context manager that wraps a single LLM call in a span.

        Usage::

            with tracker.track_llm_call("gpt-4o", prompt=messages) as span:
                response = openai_client.chat.completions.create(...)
                span.output = response.choices[0].message.content
                span.token_usage = TokenUsage(
                    prompt_tokens=response.usage.prompt_tokens,
                    completion_tokens=response.usage.completion_tokens,
                    total_tokens=response.usage.total_tokens,
                )

        Parameters
        ----------
        model:
            Model identifier string.
        prompt:
            Input payload passed to the model.
        trace_id:
            Owning trace.  Falls back to the context-var value if ``None``.
        parent_span_id:
            Parent span ID for nesting.
        metadata:
            Arbitrary annotations.
        tags:
            Freeform tags.
        """
        resolved_trace_id = trace_id or TraceContext.get_current_trace_id()
        if resolved_trace_id is None:
            raise RuntimeError(
                "track_llm_call: no active trace. "
                "Call start_trace() first or pass trace_id explicitly."
            )

        span = self.start_span(
            trace_id=resolved_trace_id,
            name=f"llm:{model}",
            kind=SpanKind.LLM,
            parent_span_id=parent_span_id or TraceContext.get_current_span_id(),
            input=prompt,
            metadata=metadata or {},
            tags=tags or [],
            model=model,
        )
        ctx = TraceContext(trace_id=resolved_trace_id, span_id=span.id)
        try:
            with ctx:
                yield span
            self.end_span(
                span_id=span.id,
                output=span.output,
                status=SpanStatus.OK,
                token_usage=span.token_usage,
            )
        except Exception as exc:
            self.end_span(
                span_id=span.id,
                status=SpanStatus.ERROR,
                error=str(exc),
                token_usage=span.token_usage,
            )
            raise

    @contextmanager
    def track_agent(
        self,
        name: str,
        agent_type: str = "generic",
        metadata: Optional[dict[str, Any]] = None,
    ) -> Generator[TraceContext, None, None]:
        """
        Context manager that wraps an entire agent run in a trace.

        Usage::

            with tracker.track_agent("my-agent", agent_type="ReAct") as ctx:
                run_agent(...)

        Parameters
        ----------
        name:
            Trace name.
        agent_type:
            Agent classifier.
        metadata:
            Arbitrary annotations.
        """
        ctx = self.start_trace(name=name, agent_type=agent_type, metadata=metadata)
        try:
            with ctx:
                yield ctx
            self.end_trace(ctx.trace_id)
        except Exception:
            # Ensure trace is ended even on error; end_trace sets status from spans.
            with self._lock:
                trace = self._traces.get(ctx.trace_id)
                if trace is not None:
                    trace.status = SpanStatus.ERROR
            self.end_trace(ctx.trace_id)
            raise

    @contextmanager
    def track_tool(
        self,
        name: str,
        trace_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
        input: Any = None,  # noqa: A002
        metadata: Optional[dict[str, Any]] = None,
        tags: Optional[list[str]] = None,
    ) -> Generator[Span, None, None]:
        """
        Context manager that wraps a tool invocation in a span.

        Usage::

            with tracker.track_tool("web_search", input=query) as span:
                results = search(query)
                span.output = results

        Parameters
        ----------
        name:
            Tool name.
        trace_id:
            Owning trace; falls back to context-var value.
        parent_span_id:
            Parent span for nesting.
        input:
            Tool input payload.
        metadata:
            Arbitrary annotations.
        tags:
            Freeform tags.
        """
        resolved_trace_id = trace_id or TraceContext.get_current_trace_id()
        if resolved_trace_id is None:
            raise RuntimeError(
                "track_tool: no active trace. "
                "Call start_trace() first or pass trace_id explicitly."
            )

        span = self.start_span(
            trace_id=resolved_trace_id,
            name=f"tool:{name}",
            kind=SpanKind.TOOL,
            parent_span_id=parent_span_id or TraceContext.get_current_span_id(),
            input=input,
            metadata=metadata or {},
            tags=tags or [],
        )
        ctx = TraceContext(trace_id=resolved_trace_id, span_id=span.id)
        try:
            with ctx:
                yield span
            self.end_span(span_id=span.id, output=span.output, status=SpanStatus.OK)
        except Exception as exc:
            self.end_span(span_id=span.id, status=SpanStatus.ERROR, error=str(exc))
            raise

    # ------------------------------------------------------------------
    # Flush logic
    # ------------------------------------------------------------------

    def flush(self) -> None:
        """
        Immediately export all pending completed traces.

        This method is safe to call from any thread.  It blocks until
        the export attempt completes (or raises on failure).
        """
        self._do_flush()

    def _do_flush(self) -> None:
        """Internal synchronous flush, called with or without the lock."""
        with self._lock:
            if not self._pending:
                return
            batch, self._pending = self._pending, []

        try:
            self._exporter.export(batch)
            logger.debug(
                "ObservatoryTracker: flushed %d trace(s).", len(batch)
            )
        except Exception as exc:
            logger.error(
                "ObservatoryTracker: export failed (%s); %d trace(s) dropped.",
                exc,
                len(batch),
            )
            # Re-queue on failure so the next flush can retry.
            with self._lock:
                self._pending = batch + self._pending

    def _background_flush(self) -> None:
        """Entry point for the background flush thread."""
        while not self._stop_event.wait(timeout=self.flush_interval):
            try:
                self._do_flush()
            except Exception as exc:  # pragma: no cover
                logger.error("ObservatoryTracker: background flush error: %s", exc)

    def shutdown(self, timeout: float = 10.0) -> None:
        """
        Stop the background thread and flush any remaining traces.

        Parameters
        ----------
        timeout:
            Seconds to wait for the background thread to terminate.
        """
        self._stop_event.set()
        self._flush_thread.join(timeout=timeout)
        self._do_flush()

    def __enter__(self) -> "ObservatoryTracker":
        return self

    def __exit__(self, *_: Any) -> None:
        self.shutdown()


# ---------------------------------------------------------------------------
# Module-level convenience API
# ---------------------------------------------------------------------------


def configure(
    endpoint: str,
    api_key: Optional[str] = None,
    batch_size: int = 10,
    flush_interval: float = 5.0,
    exporter: Optional[BaseExporter] = None,
) -> ObservatoryTracker:
    """
    Create and register a process-global :class:`ObservatoryTracker`.

    All module-level helpers (:func:`track_agent`, :func:`track_tool`)
    delegate to this instance after :func:`configure` is called.

    Parameters
    ----------
    endpoint:
        Base URL of the Observatory backend.
    api_key:
        Optional API key / bearer token.
    batch_size:
        Auto-flush threshold (number of completed traces).
    flush_interval:
        Background flush interval in seconds.
    exporter:
        Override the default exporter.

    Returns
    -------
    ObservatoryTracker
        The newly configured global tracker.

    Example
    -------
    ::

        from agent_observatory import configure

        tracker = configure(
            endpoint="https://observatory.example.com",
            api_key="sk-...",
        )
    """
    global _default_tracker
    _default_tracker = ObservatoryTracker(
        endpoint=endpoint,
        api_key=api_key,
        batch_size=batch_size,
        flush_interval=flush_interval,
        exporter=exporter,
    )
    return _default_tracker


def _get_default_tracker() -> ObservatoryTracker:
    """Return the global tracker, raising if not configured."""
    if _default_tracker is None:
        raise RuntimeError(
            "No global ObservatoryTracker configured. "
            "Call agent_observatory.configure() first."
        )
    return _default_tracker


@contextmanager
def track_agent(
    name: str,
    agent_type: str = "generic",
    metadata: Optional[dict[str, Any]] = None,
) -> Generator[TraceContext, None, None]:
    """
    Module-level shortcut for :meth:`ObservatoryTracker.track_agent`.

    Requires :func:`configure` to have been called first.
    """
    with _get_default_tracker().track_agent(
        name=name, agent_type=agent_type, metadata=metadata
    ) as ctx:
        yield ctx


@contextmanager
def track_tool(
    name: str,
    trace_id: Optional[str] = None,
    parent_span_id: Optional[str] = None,
    input: Any = None,  # noqa: A002
    metadata: Optional[dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
) -> Generator[Span, None, None]:
    """
    Module-level shortcut for :meth:`ObservatoryTracker.track_tool`.

    Requires :func:`configure` to have been called first.
    """
    with _get_default_tracker().track_tool(
        name=name,
        trace_id=trace_id,
        parent_span_id=parent_span_id,
        input=input,
        metadata=metadata,
        tags=tags,
    ) as span:
        yield span
