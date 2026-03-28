"""
Exporters for Agent Observatory SDK.

Defines the exporter interface and concrete implementations:

- :class:`HTTPExporter` – POSTs batched traces to an Observatory backend
  with retry logic and exponential back-off.
- :class:`ConsoleExporter` – pretty-prints traces to *stdout* with ANSI
  colours via :mod:`colorama`.
- :class:`NoOpExporter` – silently discards all traces (useful in tests).
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import Optional

import httpx
from colorama import Fore, Style, init as colorama_init

from .models import Span, SpanKind, SpanStatus, Trace

logger = logging.getLogger(__name__)

# Initialise colorama for cross-platform ANSI support.
colorama_init(autoreset=True)

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

_KIND_COLOURS: dict[SpanKind, str] = {
    SpanKind.AGENT: Fore.CYAN,
    SpanKind.TOOL: Fore.YELLOW,
    SpanKind.LLM: Fore.MAGENTA,
    SpanKind.CHAIN: Fore.BLUE,
}

_STATUS_COLOURS: dict[SpanStatus, str] = {
    SpanStatus.OK: Fore.GREEN,
    SpanStatus.ERROR: Fore.RED,
    SpanStatus.TIMEOUT: Fore.YELLOW,
}


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------


class BaseExporter(ABC):
    """Abstract base class for all Observatory exporters."""

    @abstractmethod
    def export(self, traces: list[Trace]) -> None:
        """
        Export a batch of completed traces.

        Parameters
        ----------
        traces:
            List of :class:`~agent_observatory.models.Trace` objects to ship.

        Raises
        ------
        ExportError
            If the exporter encounters an unrecoverable failure.
        """


class ExportError(RuntimeError):
    """Raised when an exporter cannot deliver its payload."""


# ---------------------------------------------------------------------------
# HTTP exporter
# ---------------------------------------------------------------------------


class HTTPExporter(BaseExporter):
    """
    Ships traces to an Observatory backend over HTTP(S).

    Each call to :meth:`export` serialises the traces to JSON and POSTs
    them to ``{endpoint}/v1/traces``.  Failed requests are retried up to
    *max_retries* times using exponential back-off starting at
    *backoff_base* seconds.

    Parameters
    ----------
    endpoint:
        Base URL of the Observatory API (e.g. ``https://api.example.com``).
    api_key:
        Optional bearer token sent in the ``Authorization`` header.
    timeout:
        Per-request timeout in seconds (default 10 s).
    max_retries:
        Number of retry attempts before giving up (default 3).
    backoff_base:
        Initial back-off delay in seconds; doubled on each retry (default 1 s).
    """

    def __init__(
        self,
        endpoint: str,
        api_key: Optional[str] = None,
        timeout: float = 10.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        self._client = httpx.Client(
            headers=headers,
            timeout=self.timeout,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def export(self, traces: list[Trace]) -> None:
        """Serialise and POST *traces* to the backend with retry logic."""
        if not traces:
            return

        url = f"{self.endpoint}/v1/traces"
        payload = json.dumps(
            [t.model_dump(mode="json") for t in traces], default=str
        )

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._client.post(url, content=payload)
                response.raise_for_status()
                logger.debug(
                    "HTTPExporter: exported %d trace(s) (attempt %d).",
                    len(traces),
                    attempt + 1,
                )
                return
            except httpx.HTTPStatusError as exc:
                # 4xx errors are not retryable – fail fast.
                if exc.response.status_code < 500:
                    raise ExportError(
                        f"HTTPExporter: server rejected payload "
                        f"(HTTP {exc.response.status_code}): {exc.response.text}"
                    ) from exc
                last_exc = exc
            except (httpx.RequestError, httpx.TimeoutException) as exc:
                last_exc = exc

            if attempt < self.max_retries:
                delay = self.backoff_base * (2 ** attempt)
                logger.warning(
                    "HTTPExporter: attempt %d failed (%s); retrying in %.1f s.",
                    attempt + 1,
                    last_exc,
                    delay,
                )
                time.sleep(delay)

        raise ExportError(
            f"HTTPExporter: all {self.max_retries + 1} attempts failed. "
            f"Last error: {last_exc}"
        ) from last_exc

    def close(self) -> None:
        """Release the underlying HTTP connection pool."""
        self._client.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # pragma: no cover – best-effort cleanup
            pass


# ---------------------------------------------------------------------------
# Console exporter
# ---------------------------------------------------------------------------


class ConsoleExporter(BaseExporter):
    """
    Pretty-prints traces to *stdout* using ANSI colours.

    Useful for local development.  Colours are rendered on any platform
    supported by :mod:`colorama`.

    Parameters
    ----------
    indent:
        Number of spaces to use when indenting span details (default 2).
    """

    def __init__(self, indent: int = 2) -> None:
        self.indent = indent

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def export(self, traces: list[Trace]) -> None:
        """Print each trace in *traces* to *stdout*."""
        for trace in traces:
            self._print_trace(trace)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _print_trace(self, trace: Trace) -> None:
        status_colour = _STATUS_COLOURS.get(trace.status, Fore.WHITE)
        header = (
            f"{Style.BRIGHT}{Fore.WHITE}Trace {trace.id[:8]}…{Style.RESET_ALL}"
            f"  name={Fore.WHITE}{trace.name!r}{Style.RESET_ALL}"
            f"  agent_type={Fore.WHITE}{trace.agent_type!r}{Style.RESET_ALL}"
            f"  status={status_colour}{trace.status.value.upper()}{Style.RESET_ALL}"
        )
        if trace.total_duration_ms is not None:
            header += (
                f"  duration={Fore.WHITE}{trace.total_duration_ms:.1f}ms{Style.RESET_ALL}"
            )
        header += (
            f"  tokens={Fore.WHITE}{trace.total_tokens}{Style.RESET_ALL}"
            f"  cost=${Fore.WHITE}{trace.total_cost_usd:.6f}{Style.RESET_ALL}"
        )
        print(header)

        for span in trace.spans:
            self._print_span(span)

        print()  # blank line between traces

    def _print_span(self, span: Span) -> None:
        pad = " " * self.indent
        kind_colour = _KIND_COLOURS.get(span.kind, Fore.WHITE)
        status_colour = _STATUS_COLOURS.get(span.status, Fore.WHITE)

        line = (
            f"{pad}{kind_colour}[{span.kind.value.upper()}]{Style.RESET_ALL}"
            f" {Fore.WHITE}{span.name!r}{Style.RESET_ALL}"
            f"  id={span.id[:8]}…"
        )
        if span.parent_span_id:
            line += f"  parent={span.parent_span_id[:8]}…"
        line += f"  status={status_colour}{span.status.value.upper()}{Style.RESET_ALL}"
        if span.duration_ms is not None:
            line += f"  {span.duration_ms:.1f}ms"
        if span.model:
            line += f"  model={Fore.CYAN}{span.model}{Style.RESET_ALL}"
        if span.token_usage:
            tu = span.token_usage
            line += (
                f"  tokens={tu.total_tokens}"
                f"  cost=${tu.estimated_cost_usd:.6f}"
            )
        if span.error:
            line += f"  error={Fore.RED}{span.error!r}{Style.RESET_ALL}"
        if span.tags:
            line += f"  tags={span.tags}"

        print(line)

        # Optionally show truncated input/output at higher verbosity.
        if span.input is not None:
            raw = _truncate(str(span.input), 120)
            print(f"{pad}  {Fore.BLUE}input:{Style.RESET_ALL} {raw}")
        if span.output is not None:
            raw = _truncate(str(span.output), 120)
            print(f"{pad}  {Fore.GREEN}output:{Style.RESET_ALL} {raw}")


# ---------------------------------------------------------------------------
# No-op exporter
# ---------------------------------------------------------------------------


class NoOpExporter(BaseExporter):
    """
    Silently discards all traces.

    Intended for use in unit tests where you want to verify tracker
    behaviour without any side-effects.
    """

    def export(self, traces: list[Trace]) -> None:  # noqa: D102
        pass  # intentionally empty


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _truncate(text: str, max_len: int) -> str:
    """Return *text* truncated to *max_len* characters with an ellipsis."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"
