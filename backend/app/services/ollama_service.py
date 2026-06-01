"""Ollama LLM integration service.

All public methods are async; blocking HTTP work is dispatched to a thread
pool via asyncio.to_thread so the event loop is never stalled.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar

import requests
import requests.exceptions

from app.config import get_settings

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

# ---------------------------------------------------------------------------
# Internal data types
# ---------------------------------------------------------------------------

# Severity / category values that the LLM is allowed to emit.
# Kept as plain sets so normalisation is a O(1) lookup.
_VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}
_VALID_CATEGORIES = {
    "security",
    "performance",
    "style",
    "bug",
    "maintainability",
    "complexity",
    "documentation",
}

# Default confidence when the LLM does not supply one, keyed by severity.
_SEVERITY_CONFIDENCE: dict[str, float] = {
    "critical": 0.95,
    "high": 0.85,
    "medium": 0.70,
    "low": 0.60,
    "info": 0.50,
}


@dataclass
class OllamaResult:
    """Parsed output from a single Ollama generate call."""

    issues: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    processing_time_ms: int = 0
    # Token counts from Ollama's response metadata (0 when unavailable)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw_response: str = ""


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------

_PROMPT_TEMPLATE = """\
You are a senior software engineer performing a thorough code review.
Analyse the {language} code below and return a JSON object that strictly follows
the schema shown. Do NOT include markdown fences or any text outside the JSON.

REQUIRED JSON SCHEMA
{{
  "issues": [
    {{
      "severity":   "<critical|high|medium|low|info>",
      "category":   "<security|performance|style|bug|maintainability|complexity|documentation>",
      "line":       <integer or null>,
      "message":    "<concise description of the problem>",
      "suggestion": "<specific actionable fix>",
      "confidence": <float 0.0–1.0>
    }}
  ],
  "summary": "<paragraph summarising the overall code quality>"
}}

REVIEW FOCUS AREAS
1. Security – injection, insecure defaults, exposed secrets, unsafe deserialization
2. Performance – O(n²) loops, redundant I/O, blocking calls, memory leaks
3. Style – naming conventions, dead code, overly complex expressions
4. Bugs – off-by-one errors, unhandled edge cases, incorrect logic
5. Maintainability – magic numbers, missing type hints, poor error handling

If no issues are found, return an empty "issues" array and a positive summary.

CODE TO REVIEW ({language})
```
{code}
```

Return only the JSON object, nothing else.
"""


def build_prompt(code: str, language: str) -> str:
    """Return the structured review prompt for *code* written in *language*."""
    # Truncate very large snippets so we stay within the model's context window.
    max_chars = 12_000
    if len(code) > max_chars:
        code = code[:max_chars] + f"\n... [truncated at {max_chars} chars]"
        logger.warning("Code truncated to %d chars before prompt assembly", max_chars)

    return _PROMPT_TEMPLATE.format(language=language, code=code)


# ---------------------------------------------------------------------------
# JSON extraction helpers
# ---------------------------------------------------------------------------

# Matches ```json ... ``` or ``` ... ``` blocks
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
# Matches the outermost {...} object
_BARE_JSON_RE = re.compile(r"\{[\s\S]*\}", re.DOTALL)


def _extract_json(text: str) -> dict[str, Any]:
    """Best-effort extraction of a JSON object from an LLM text response.

    Tries three strategies in order:
    1. Direct parse (Ollama's ``format: json`` usually gives clean output).
    2. Strip a markdown code fence and parse the interior.
    3. Regex-grab the first {...} block and parse it.
    """
    text = text.strip()

    # Strategy 1 — direct parse
    try:
        return dict(json.loads(text))
    except (json.JSONDecodeError, TypeError):
        pass

    # Strategy 2 — fenced block
    match = _FENCED_JSON_RE.search(text)
    if match:
        try:
            return dict(json.loads(match.group(1).strip()))
        except (json.JSONDecodeError, TypeError):
            pass

    # Strategy 3 — bare brace scan
    match = _BARE_JSON_RE.search(text)
    if match:
        try:
            return dict(json.loads(match.group(0)))
        except (json.JSONDecodeError, TypeError):
            pass

    raise ValueError(
        f"No valid JSON object found in LLM response (first 200 chars): {text[:200]!r}"
    )


# ---------------------------------------------------------------------------
# Issue normalisation
# ---------------------------------------------------------------------------


def _normalise_issue(raw: Any) -> dict[str, Any] | None:
    """Validate and normalise a single raw issue dict from the LLM.

    Returns None if the issue is too malformed to be useful.
    """
    if not isinstance(raw, dict):
        return None

    severity = str(raw.get("severity", "info")).lower()
    if severity not in _VALID_SEVERITIES:
        severity = "info"

    category = str(raw.get("category", "style")).lower()
    if category not in _VALID_CATEGORIES:
        category = "style"

    message = str(raw.get("message", "")).strip()
    if not message:
        return None  # Discard issues with no description

    # line — must be a positive integer or None
    raw_line = raw.get("line")
    line: int | None = None
    if isinstance(raw_line, (int, float)) and raw_line >= 1:
        line = int(raw_line)

    suggestion = str(raw.get("suggestion", "")).strip() or None

    # confidence — use LLM value if in range, else derive from severity
    raw_conf = raw.get("confidence")
    if isinstance(raw_conf, (int, float)) and 0.0 <= float(raw_conf) <= 1.0:
        confidence = float(raw_conf)
    else:
        confidence = _SEVERITY_CONFIDENCE[severity]

    return {
        "severity": severity,
        "category": category,
        "line": line,
        "message": message,
        "suggestion": suggestion,
        "confidence": round(confidence, 3),
    }


def _normalise_issues(raw_issues: Any) -> list[dict[str, Any]]:
    """Normalise a list of raw LLM issue objects, silently dropping invalid ones."""
    if not isinstance(raw_issues, list):
        return []
    normalised = [_normalise_issue(item) for item in raw_issues]
    return [i for i in normalised if i is not None]


# ---------------------------------------------------------------------------
# Low-level HTTP helpers (sync — called via asyncio.to_thread)
# ---------------------------------------------------------------------------


def _http_generate(
    base_url: str,
    model: str,
    prompt: str,
    timeout: int,
) -> requests.Response:
    """POST to Ollama's /api/generate endpoint and return the raw response."""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",  # tells Ollama to enforce JSON output mode
        "options": {
            "temperature": 0.1,  # low temp → deterministic structured output
            "num_predict": 2048,
        },
    }
    return requests.post(
        f"{base_url}/api/generate",
        json=payload,
        timeout=timeout,
    )


def _http_health(base_url: str, timeout: int = 5) -> requests.Response:
    """GET /api/tags — the standard Ollama liveness probe."""
    return requests.get(f"{base_url}/api/tags", timeout=timeout)


# ---------------------------------------------------------------------------
# Retry helper
# ---------------------------------------------------------------------------

_RETRYABLE = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
)


def _with_retry(fn: Callable[[], _T], max_attempts: int, backoff_base: float) -> _T:
    """Call *fn* up to *max_attempts* times with exponential back-off.

    Raises the last exception if every attempt fails.
    Only retries on connection / timeout errors; HTTP errors propagate immediately.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except _RETRYABLE as exc:
            last_exc = exc
            if attempt == max_attempts:
                break
            sleep = backoff_base * (2 ** (attempt - 1))  # 1 s, 2 s, 4 s …
            logger.warning(
                "Ollama request failed (attempt %d/%d): %s — retrying in %.1fs",
                attempt,
                max_attempts,
                exc,
                sleep,
            )
            time.sleep(sleep)
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# OllamaService
# ---------------------------------------------------------------------------


class OllamaService:
    """Async facade over the Ollama local inference API.

    Instantiate once and reuse across requests (thread-safe — no mutable state).
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
        max_retries: int = 3,
        retry_backoff: float = 1.0,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.ollama_url).rstrip("/")
        self._model = model or settings.ollama_model
        self._timeout = timeout or settings.ollama_timeout_seconds
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff

        logger.info(
            "OllamaService initialised: url=%s model=%s timeout=%ds retries=%d",
            self._base_url,
            self._model,
            self._timeout,
            self._max_retries,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    def build_prompt(code: str, language: str) -> str:
        """Delegate to the module-level prompt builder (exposed for testing)."""
        return build_prompt(code, language)

    async def health_check(self) -> bool:
        """Return True if Ollama is reachable and responding, False otherwise."""
        try:
            resp = await asyncio.to_thread(_http_health, self._base_url, 5)
            resp.raise_for_status()
            logger.debug("Ollama health check passed: HTTP %d", resp.status_code)
            return True
        except Exception as exc:
            logger.warning("Ollama health check failed: %s", exc)
            return False

    async def generate_review(self, code: str, language: str) -> OllamaResult:
        """Send *code* to Ollama and return a parsed :class:`OllamaResult`.

        Never raises — on any failure it returns a degraded result with a
        single INFO-level issue describing the outage, so callers always get
        a usable response.

        Args:
            code:     Raw source code to review.
            language: Programming language name (e.g. ``"python"``).

        Returns:
            :class:`OllamaResult` with normalised issues and a summary.
        """
        prompt = build_prompt(code, language)
        logger.info(
            "Sending review request to Ollama: model=%s language=%s code_len=%d",
            self._model,
            language,
            len(code),
        )

        start = time.perf_counter()
        try:
            raw_result = await asyncio.to_thread(self._sync_generate, prompt)
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "Ollama generate failed after %dms: %s", elapsed_ms, exc, exc_info=True
            )
            return self._fallback_result(str(exc), elapsed_ms)

        elapsed_ms = int((time.perf_counter() - start) * 1000)

        try:
            result = self._parse_result(raw_result, elapsed_ms)
        except Exception as exc:
            logger.error("Failed to parse Ollama response: %s", exc, exc_info=True)
            return self._fallback_result(f"Response parsing failed: {exc}", elapsed_ms)

        logger.info(
            "Review complete: issues=%d elapsed_ms=%d prompt_tokens=%d completion_tokens=%d",
            len(result.issues),
            result.processing_time_ms,
            result.prompt_tokens,
            result.completion_tokens,
        )
        return result

    # ------------------------------------------------------------------
    # Internal — sync HTTP (run inside asyncio.to_thread)
    # ------------------------------------------------------------------

    def _sync_generate(self, prompt: str) -> dict[str, Any]:
        """Perform the blocking HTTP call with retry logic.

        Returns the parsed top-level JSON from Ollama's response body.
        """

        def _do_request() -> dict[str, Any]:
            resp = _http_generate(self._base_url, self._model, prompt, self._timeout)
            resp.raise_for_status()
            return dict(resp.json())

        return _with_retry(
            _do_request,
            max_attempts=self._max_retries,
            backoff_base=self._retry_backoff,
        )

    # ------------------------------------------------------------------
    # Internal — response parsing
    # ------------------------------------------------------------------

    def _parse_result(
        self, ollama_body: dict[str, Any], elapsed_ms: int
    ) -> OllamaResult:
        """Convert the Ollama API response body into an :class:`OllamaResult`.

        Ollama wraps the LLM output in ``body["response"]`` as a string.
        With ``format: json`` set the string should already be valid JSON,
        but we run it through the multi-strategy extractor to be safe.
        """
        raw_text: str = ollama_body.get("response", "")
        if not raw_text:
            raise ValueError("Ollama returned an empty 'response' field")

        logger.debug("Raw LLM response (%d chars): %.500s", len(raw_text), raw_text)

        parsed = _extract_json(raw_text)

        issues = _normalise_issues(parsed.get("issues", []))
        summary = str(parsed.get("summary", "")).strip()

        # Token usage metadata (present when Ollama returns it)
        prompt_tokens = int(ollama_body.get("prompt_eval_count", 0))
        completion_tokens = int(ollama_body.get("eval_count", 0))

        return OllamaResult(
            issues=issues,
            summary=summary or "Review completed.",
            processing_time_ms=elapsed_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            raw_response=raw_text,
        )

    # ------------------------------------------------------------------
    # Graceful degradation
    # ------------------------------------------------------------------

    @staticmethod
    def _fallback_result(error_detail: str, elapsed_ms: int) -> OllamaResult:
        """Return a safe placeholder result when Ollama is unavailable."""
        return OllamaResult(
            issues=[
                {
                    "severity": "info",
                    "category": "maintainability",
                    "line": None,
                    "message": (
                        "Automated review is temporarily unavailable. "
                        "Please try again in a moment."
                    ),
                    "suggestion": "Check that the Ollama service is running and reachable.",
                    "confidence": 1.0,
                }
            ],
            summary=(
                f"The AI review service could not be reached ({error_detail}). "
                "Your code was not analysed. Please retry."
            ),
            processing_time_ms=elapsed_ms,
        )


# ---------------------------------------------------------------------------
# Module-level singleton (shared across requests)
# ---------------------------------------------------------------------------

_service_instance: OllamaService | None = None


def get_ollama_service() -> OllamaService:
    """Return the module-level :class:`OllamaService` singleton.

    Safe to call from FastAPI dependencies — the instance is created once
    at first access and reused for all subsequent requests.
    """
    global _service_instance
    if _service_instance is None:
        _service_instance = OllamaService()
    return _service_instance
