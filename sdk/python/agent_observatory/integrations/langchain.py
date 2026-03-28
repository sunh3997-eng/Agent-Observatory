"""
LangChain callback handler integration for Agent Observatory.

Drop :class:`ObservatoryCallbackHandler` into any LangChain chain, agent, or
LLM to automatically record spans for every chain step, tool call, and LLM
invocation:

    from agent_observatory import configure
    from agent_observatory.integrations.langchain import ObservatoryCallbackHandler

    tracker = configure(endpoint="https://observatory.example.com", api_key="sk-...")
    handler = ObservatoryCallbackHandler(tracker=tracker, trace_name="my-chain")

    chain.invoke(input, config={"callbacks": [handler]})

A new trace is created lazily on the first callback event if
:attr:`auto_trace` is ``True`` (the default).  If you have already opened a
trace via :meth:`~agent_observatory.tracker.ObservatoryTracker.start_trace`,
pass ``trace_id=<id>`` to the constructor and set ``auto_trace=False``.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional, Union
from uuid import UUID

from ..models import Span, SpanKind, SpanStatus, TokenUsage, TraceContext
from ..tracker import ObservatoryTracker

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional LangChain import guard
# ---------------------------------------------------------------------------

try:
    from langchain_core.callbacks.base import BaseCallbackHandler
    from langchain_core.messages import BaseMessage
    from langchain_core.outputs import LLMResult
except ImportError as _lc_err:  # pragma: no cover
    raise ImportError(
        "langchain-core is required for the LangChain integration. "
        "Install it with:  pip install 'agent-observatory-sdk[langchain]'"
    ) from _lc_err


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _extract_token_usage(response: "LLMResult") -> Optional[TokenUsage]:
    """
    Pull token usage out of an :class:`~langchain_core.outputs.LLMResult`.

    LangChain surfaces usage in two places depending on the provider:

    * ``response.llm_output["token_usage"]`` (OpenAI style)
    * ``response.llm_output["usage"]`` (Anthropic / Bedrock style)

    We try both and fall back to ``None`` if nothing is found.
    """
    if not response.llm_output:
        return None

    raw: Optional[dict[str, Any]] = response.llm_output.get(
        "token_usage"
    ) or response.llm_output.get("usage")
    if not raw:
        return None

    prompt = int(raw.get("prompt_tokens", raw.get("input_tokens", 0)))
    completion = int(raw.get("completion_tokens", raw.get("output_tokens", 0)))
    total = int(raw.get("total_tokens", prompt + completion))

    # Rough cost estimation – callers can override by subclassing.
    estimated_cost = _estimate_cost(response.llm_output.get("model_name", ""), total)

    return TokenUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
        estimated_cost_usd=estimated_cost,
    )


# Very rough per-million-token pricing table (input/output averaged).
_COST_PER_1K: dict[str, float] = {
    "gpt-4o": 0.005,
    "gpt-4": 0.03,
    "gpt-4-turbo": 0.01,
    "gpt-3.5-turbo": 0.0015,
    "claude-3-5-sonnet": 0.009,
    "claude-3-opus": 0.03,
    "claude-3-haiku": 0.00125,
}


def _estimate_cost(model_name: str, total_tokens: int) -> float:
    """Return an estimated USD cost for *total_tokens* on *model_name*."""
    model_lower = model_name.lower()
    for prefix, rate in _COST_PER_1K.items():
        if prefix in model_lower:
            return round(total_tokens / 1000 * rate, 8)
    # Unknown model – use a conservative default.
    return round(total_tokens / 1000 * 0.002, 8)


def _run_id_to_str(run_id: Union[UUID, str]) -> str:
    return str(run_id)


def _serialise(value: Any) -> Any:
    """Return a JSON-safe representation of *value*."""
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, dict):
        return {k: _serialise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialise(v) for v in value]
    # For LangChain message objects, coerce to string.
    return str(value)


# ---------------------------------------------------------------------------
# Callback handler
# ---------------------------------------------------------------------------


class ObservatoryCallbackHandler(BaseCallbackHandler):
    """
    LangChain callback handler that emits spans to Agent Observatory.

    Hooks
    -----
    * ``on_chain_start`` / ``on_chain_end`` / ``on_chain_error``
    * ``on_llm_start`` / ``on_llm_end`` / ``on_llm_error``
    * ``on_tool_start`` / ``on_tool_end`` / ``on_tool_error``

    Nested chains are handled correctly: each ``run_id`` maps to its own
    span, and ``parent_run_id`` is used to wire up the span hierarchy.

    Parameters
    ----------
    tracker:
        The :class:`~agent_observatory.tracker.ObservatoryTracker` instance
        to use.  If ``None``, the process-global tracker configured by
        :func:`~agent_observatory.tracker.configure` is used.
    trace_name:
        Name for the auto-created trace (only used when *auto_trace* is
        ``True``).
    agent_type:
        Agent type classifier attached to the auto-created trace.
    trace_id:
        Existing trace ID to attach spans to.  Mutually exclusive with
        *auto_trace=True*.
    auto_trace:
        When ``True`` (default), a trace is opened automatically on the
        first event and closed after the outermost chain/LLM finishes.
    metadata:
        Arbitrary key/value pairs attached to the auto-created trace.
    tags:
        Freeform string tags applied to every span.
    """

    # Tell LangChain we want to see errors even inside nested runs.
    raise_error: bool = False

    def __init__(
        self,
        tracker: Optional[ObservatoryTracker] = None,
        trace_name: str = "langchain-run",
        agent_type: str = "LangChain",
        trace_id: Optional[str] = None,
        auto_trace: bool = True,
        metadata: Optional[dict[str, Any]] = None,
        tags: Optional[list[str]] = None,
    ) -> None:
        super().__init__()

        if tracker is None:
            from ..tracker import _get_default_tracker
            tracker = _get_default_tracker()

        self._tracker = tracker
        self._trace_name = trace_name
        self._agent_type = agent_type
        self._trace_id: Optional[str] = trace_id
        self._auto_trace = auto_trace
        self._metadata = metadata or {}
        self._tags = tags or []

        # run_id -> Span (open spans)
        self._spans: dict[str, Span] = {}
        # Track the run_id of the outermost chain so we know when to close the trace.
        self._root_run_id: Optional[str] = None
        # Thread-safety for shared state
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_trace(self) -> str:
        """Return the active trace ID, creating one if needed."""
        with self._lock:
            if self._trace_id is not None:
                return self._trace_id
            ctx: TraceContext = self._tracker.start_trace(
                name=self._trace_name,
                agent_type=self._agent_type,
                metadata=self._metadata,
            )
            self._trace_id = ctx.trace_id
            return self._trace_id

    def _resolve_parent_span_id(self, parent_run_id: Optional[UUID]) -> Optional[str]:
        if parent_run_id is None:
            return None
        key = _run_id_to_str(parent_run_id)
        parent_span = self._spans.get(key)
        return parent_span.id if parent_span else None

    def _open_span(
        self,
        run_id: UUID,
        parent_run_id: Optional[UUID],
        name: str,
        kind: SpanKind,
        input: Any = None,
        metadata: Optional[dict[str, Any]] = None,
        model: Optional[str] = None,
    ) -> Span:
        trace_id = self._ensure_trace()
        parent_span_id = self._resolve_parent_span_id(parent_run_id)

        span = self._tracker.start_span(
            trace_id=trace_id,
            name=name,
            kind=kind,
            parent_span_id=parent_span_id,
            input=_serialise(input),
            metadata=metadata or {},
            tags=list(self._tags),
            model=model,
        )
        with self._lock:
            self._spans[_run_id_to_str(run_id)] = span
        return span

    def _close_span(
        self,
        run_id: UUID,
        output: Any = None,
        status: SpanStatus = SpanStatus.OK,
        error: Optional[str] = None,
        token_usage: Optional[TokenUsage] = None,
    ) -> Optional[Span]:
        key = _run_id_to_str(run_id)
        with self._lock:
            span = self._spans.pop(key, None)
        if span is None:
            logger.debug(
                "ObservatoryCallbackHandler: no open span for run_id %s.", key
            )
            return None
        self._tracker.end_span(
            span_id=span.id,
            output=_serialise(output),
            status=status,
            error=error,
            token_usage=token_usage,
        )
        return span

    def _maybe_end_trace(self, run_id: UUID) -> None:
        """Close the trace if this run_id is the outermost chain."""
        if not self._auto_trace:
            return
        if _run_id_to_str(run_id) == self._root_run_id and self._trace_id:
            self._tracker.end_trace(self._trace_id)
            with self._lock:
                self._trace_id = None
                self._root_run_id = None

    # ------------------------------------------------------------------
    # Chain callbacks
    # ------------------------------------------------------------------

    def on_chain_start(
        self,
        serialized: dict[str, Any],
        inputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        """Record the start of a chain run as a CHAIN span."""
        chain_name: str = (
            serialized.get("name")
            or serialized.get("id", ["chain"])[-1]
            or "chain"
        )

        # Track the outermost run so we know when to close the trace.
        with self._lock:
            if self._root_run_id is None and parent_run_id is None:
                self._root_run_id = _run_id_to_str(run_id)

        self._open_span(
            run_id=run_id,
            parent_run_id=parent_run_id,
            name=chain_name,
            kind=SpanKind.CHAIN,
            input=inputs,
            metadata=metadata or {},
        )

    def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record successful chain completion."""
        self._close_span(run_id=run_id, output=outputs, status=SpanStatus.OK)
        self._maybe_end_trace(run_id)

    def on_chain_error(
        self,
        error: Union[Exception, KeyboardInterrupt],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record a chain error."""
        self._close_span(
            run_id=run_id,
            status=SpanStatus.ERROR,
            error=str(error),
        )
        self._maybe_end_trace(run_id)

    # ------------------------------------------------------------------
    # LLM callbacks
    # ------------------------------------------------------------------

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        invocation_params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        """Record the start of an LLM call as an LLM span."""
        model_name: str = (
            (invocation_params or {}).get("model_name")
            or (invocation_params or {}).get("model")
            or serialized.get("name", "unknown-llm")
        )
        self._open_span(
            run_id=run_id,
            parent_run_id=parent_run_id,
            name=f"llm:{model_name}",
            kind=SpanKind.LLM,
            input=prompts,
            metadata=metadata or {},
            model=model_name,
        )

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list["BaseMessage"]],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        invocation_params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        """Record the start of a chat-model call (same as on_llm_start)."""
        model_name: str = (
            (invocation_params or {}).get("model_name")
            or (invocation_params or {}).get("model")
            or serialized.get("name", "unknown-chat-model")
        )
        # Serialise message lists to plain strings for storage.
        serialised_messages = [
            [str(m) for m in group] for group in messages
        ]
        self._open_span(
            run_id=run_id,
            parent_run_id=parent_run_id,
            name=f"llm:{model_name}",
            kind=SpanKind.LLM,
            input=serialised_messages,
            metadata=metadata or {},
            model=model_name,
        )

    def on_llm_end(
        self,
        response: "LLMResult",
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record a successful LLM response, extracting token usage."""
        # Pull the first generation text as output for readability.
        output: Any = None
        if response.generations:
            first_gen = response.generations[0]
            if first_gen:
                output = getattr(first_gen[0], "text", str(first_gen[0]))

        token_usage = _extract_token_usage(response)
        self._close_span(
            run_id=run_id,
            output=output,
            status=SpanStatus.OK,
            token_usage=token_usage,
        )

    def on_llm_error(
        self,
        error: Union[Exception, KeyboardInterrupt],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record an LLM error."""
        self._close_span(
            run_id=run_id,
            status=SpanStatus.ERROR,
            error=str(error),
        )

    # ------------------------------------------------------------------
    # Tool callbacks
    # ------------------------------------------------------------------

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        """Record the start of a tool invocation as a TOOL span."""
        tool_name: str = serialized.get("name", "unknown-tool")
        self._open_span(
            run_id=run_id,
            parent_run_id=parent_run_id,
            name=f"tool:{tool_name}",
            kind=SpanKind.TOOL,
            input=input_str,
            metadata=metadata or {},
        )

    def on_tool_end(
        self,
        output: str,
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record a successful tool result."""
        self._close_span(run_id=run_id, output=output, status=SpanStatus.OK)

    def on_tool_error(
        self,
        error: Union[Exception, KeyboardInterrupt],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        """Record a tool error."""
        self._close_span(
            run_id=run_id,
            status=SpanStatus.ERROR,
            error=str(error),
        )
