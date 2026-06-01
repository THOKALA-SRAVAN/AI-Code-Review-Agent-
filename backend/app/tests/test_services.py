"""Unit tests for ReviewService and OllamaService.

Service methods are called directly — no HTTP layer involved.
Async methods are awaited directly (asyncio_mode = auto in pytest.ini).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import requests.exceptions

from app.models import Review, ReviewCache
from app.services.ollama_service import (
    OllamaService,
    _extract_json,
    _normalise_issue,
    _normalise_issues,
    build_prompt,
)
from app.services.review_service import (
    MAX_CODE_BYTES,
    SUPPORTED_LANGUAGES,
    ReviewService,
    _run_static_analysis,
    _validate_code,
    _validate_language,
)

from .conftest import MOCK_OLLAMA_RESULT

# ---------------------------------------------------------------------------
# Input validation (pure functions — no fixtures needed)
# ---------------------------------------------------------------------------


class TestValidateLanguage:

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Python", "python"),
            ("TYPESCRIPT", "typescript"),
            ("  Java  ", "java"),
            ("c++", "c++"),
            ("go", "go"),
        ],
    )
    def test_normalises_to_lowercase(self, raw: str, expected: str) -> None:
        assert _validate_language(raw) == expected

    def test_rejects_unsupported_language(self) -> None:
        with pytest.raises(ValueError, match="not supported"):
            _validate_language("cobol")

    def test_error_message_contains_submitted_value(self) -> None:
        with pytest.raises(ValueError, match="brainfuck"):
            _validate_language("brainfuck")

    def test_error_message_lists_supported_languages(self) -> None:
        with pytest.raises(ValueError) as exc_info:
            _validate_language("fortran")
        assert "python" in str(exc_info.value).lower()

    def test_all_supported_languages_accepted(self) -> None:
        for lang in SUPPORTED_LANGUAGES:
            assert _validate_language(lang) == lang


class TestValidateCode:

    def test_accepts_minimal_snippet(self) -> None:
        _validate_code("x = 1")  # must not raise

    def test_accepts_near_limit(self) -> None:
        _validate_code("x" * (MAX_CODE_BYTES - 1))

    def test_rejects_blank_whitespace(self) -> None:
        with pytest.raises(ValueError):
            _validate_code("   \n\t  ")

    def test_rejects_empty_string(self) -> None:
        with pytest.raises(ValueError):
            _validate_code("")

    def test_rejects_oversized_code(self) -> None:
        with pytest.raises(ValueError, match="100 KB"):
            _validate_code("x" * (MAX_CODE_BYTES + 1))

    def test_error_shows_submitted_size(self) -> None:
        big = "x" * (MAX_CODE_BYTES + 5_000)
        with pytest.raises(ValueError) as exc_info:
            _validate_code(big)
        assert "KB" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Static analysis fallback
# ---------------------------------------------------------------------------


class TestStaticAnalysis:

    def test_detects_hardcoded_password(self) -> None:
        issues = _run_static_analysis("password = 'hunter2secret'", "python")
        assert any(
            i["severity"] == "critical" and i["category"] == "security" for i in issues
        )

    def test_detects_eval(self) -> None:
        issues = _run_static_analysis("result = eval(user_input)", "python")
        assert any(i["severity"] == "high" for i in issues)

    def test_detects_exec(self) -> None:
        issues = _run_static_analysis("exec(dangerous_code)", "python")
        assert any(i["severity"] == "high" for i in issues)

    def test_detects_select_star(self) -> None:
        issues = _run_static_analysis("SELECT * FROM users", "sql")
        assert any(
            i["severity"] == "medium" and i["category"] == "performance" for i in issues
        )

    def test_detects_todo_comment(self) -> None:
        issues = _run_static_analysis("# TODO: fix auth\ndef foo(): pass", "python")
        assert any(i["severity"] == "low" for i in issues)

    def test_detects_fixme_comment(self) -> None:
        issues = _run_static_analysis("# FIXME: broken logic", "python")
        assert any(i["severity"] == "low" for i in issues)

    def test_issue_has_line_number(self) -> None:
        code = "x = 1\npassword = 'secret_abc'\ny = 3"
        issues = _run_static_analysis(code, "python")
        sec = next(i for i in issues if i["category"] == "security")
        assert sec["line"] == 2

    def test_clean_code_returns_info_placeholder(self) -> None:
        clean = "def add(a: int, b: int) -> int:\n    return a + b\n"
        issues = _run_static_analysis(clean, "python")
        assert all(
            i["severity"] == "info" for i in issues
        ), "Clean code should produce only info-level placeholder issues"

    def test_all_issues_have_confidence(self) -> None:
        code = "api_key = 'totally_secret_value'"
        issues = _run_static_analysis(code, "python")
        for issue in issues:
            assert 0.0 <= issue["confidence"] <= 1.0


# ---------------------------------------------------------------------------
# ReviewService (async tests — asyncio_mode=auto in pytest.ini)
# ---------------------------------------------------------------------------


class TestReviewService:

    @pytest.fixture()
    def service(self, test_db, mock_ollama) -> ReviewService:
        return ReviewService(db=test_db, ollama=mock_ollama)

    # ── submit_review ──────────────────────────────────────────────────────

    async def test_submit_returns_review_object(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        review = await service.submit_review(
            code=sample_code["python_clean"], language="python"
        )
        assert isinstance(review, Review)
        assert review.id is not None
        assert review.language == "python"

    async def test_submit_stores_issues(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        review = await service.submit_review(
            code=sample_code["python_with_issues"], language="python"
        )
        assert isinstance(review.issues, list)
        assert len(review.issues) == len(MOCK_OLLAMA_RESULT.issues)

    async def test_submit_stores_summary(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        review = await service.submit_review(
            code=sample_code["python_clean"], language="python"
        )
        assert review.summary == MOCK_OLLAMA_RESULT.summary

    async def test_submit_records_user_id(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        review = await service.submit_review(
            code=sample_code["python_clean"],
            language="python",
            user_id="test-user-123",
        )
        assert review.user_id == "test-user-123"

    async def test_submit_creates_cache_entry(
        self, service: ReviewService, test_db, sample_code: dict
    ) -> None:
        review = await service.submit_review(
            code=sample_code["python_clean"], language="python"
        )
        entry = test_db.query(ReviewCache).filter_by(review_id=review.id).first()
        assert entry is not None
        assert len(entry.code_hash) == 64  # SHA-256 produces 64-char hex

    async def test_second_submit_returns_cached(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        code = sample_code["go_clean"]
        r1 = await service.submit_review(code=code, language="go")
        r2 = await service.submit_review(code=code, language="go")

        assert r1.id == r2.id
        assert r2.cached is True

    async def test_cache_skips_ollama_call(
        self, service: ReviewService, mock_ollama, sample_code: dict
    ) -> None:
        code = sample_code["go_clean"]
        await service.submit_review(code=code, language="go")
        await service.submit_review(code=code, language="go")

        assert mock_ollama.generate_review.call_count == 1

    async def test_submit_rejects_invalid_language(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        with pytest.raises(ValueError, match="not supported"):
            await service.submit_review(
                code=sample_code["python_clean"], language="brainfuck"
            )

    async def test_submit_rejects_blank_code(self, service: ReviewService) -> None:
        with pytest.raises(ValueError):
            await service.submit_review(code="   ", language="python")

    async def test_submit_calls_ollama_with_correct_args(
        self, service: ReviewService, mock_ollama, sample_code: dict
    ) -> None:
        code = sample_code["python_clean"]
        await service.submit_review(code=code, language="python")

        mock_ollama.generate_review.assert_called_once_with(code, "python")

    # ── Ollama failure fallback ────────────────────────────────────────────

    async def test_ollama_down_triggers_static_analysis(
        self, test_db, mock_ollama_down, sample_code: dict
    ) -> None:
        service = ReviewService(db=test_db, ollama=mock_ollama_down)
        review = await service.submit_review(
            code=sample_code["python_with_issues"], language="python"
        )
        # Static analysis finds at least one real issue in the problem code
        assert len(review.issues) > 0

    async def test_ollama_down_still_persists_review(
        self, test_db, mock_ollama_down, sample_code: dict
    ) -> None:
        service = ReviewService(db=test_db, ollama=mock_ollama_down)
        review = await service.submit_review(
            code=sample_code["python_clean"], language="python"
        )
        stored = test_db.query(Review).filter_by(id=review.id).first()
        assert stored is not None

    # ── get_review ──────────────────────────────────────────────────────────

    async def test_get_review_returns_stored_review(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        created = await service.submit_review(
            code=sample_code["python_clean"], language="python"
        )
        fetched = await service.get_review(created.id)
        assert fetched.id == created.id
        assert fetched.language == "python"

    async def test_get_review_not_found_raises_file_not_found(
        self, service: ReviewService
    ) -> None:
        with pytest.raises(FileNotFoundError, match="not found"):
            await service.get_review("non-existent-uuid")

    # ── get_user_history ───────────────────────────────────────────────────

    async def test_history_returns_newest_first(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        uid = "order-check-user"
        created_ids: list[str] = []
        for i in range(3):
            r = await service.submit_review(
                code=f"def fn_{i}(): return {i}", language="python", user_id=uid
            )
            created_ids.append(r.id)

        history = await service.get_user_history(user_id=uid)
        history_ids = [r.id for r in history]

        assert history_ids == list(
            reversed(created_ids)
        ), "History must be sorted newest-first (descending created_at)"

    async def test_history_pagination_no_overlap(
        self, service: ReviewService, sample_code: dict
    ) -> None:
        uid = "paging-svc-user"
        for i in range(5):
            await service.submit_review(
                code=f"def f_{i}(): pass", language="python", user_id=uid
            )

        page1 = await service.get_user_history(user_id=uid, limit=3, offset=0)
        page2 = await service.get_user_history(user_id=uid, limit=3, offset=3)

        ids1 = {r.id for r in page1}
        ids2 = {r.id for r in page2}
        assert ids1.isdisjoint(ids2), "Paginated pages must not share entries"
        assert len(page1) == 3
        assert len(page2) == 2

    async def test_history_clamps_limit(self, service: ReviewService) -> None:
        result = await service.get_user_history(user_id="any", limit=9_999, offset=0)
        assert isinstance(result, list)  # must not raise

    async def test_history_empty_for_unknown_user(self, service: ReviewService) -> None:
        result = await service.get_user_history(user_id="ghost-user")
        assert result == []


# ---------------------------------------------------------------------------
# OllamaService helpers (pure functions — no fixtures needed)
# ---------------------------------------------------------------------------


class TestBuildPrompt:

    def test_includes_language(self) -> None:
        prompt = build_prompt("def foo(): pass", "python")
        assert "python" in prompt.lower()

    def test_includes_code(self) -> None:
        code = "def special_function(): pass"
        prompt = build_prompt(code, "python")
        assert code in prompt

    def test_includes_review_categories(self) -> None:
        prompt = build_prompt("x = 1", "python")
        for keyword in ("security", "performance", "json"):
            assert (
                keyword.lower() in prompt.lower()
            ), f"Prompt should mention '{keyword}' to guide the model"

    def test_truncates_oversized_code(self) -> None:
        large = "x = 1\n" * 5_000
        prompt = build_prompt(large, "python")
        assert "truncated" in prompt.lower()

    def test_normal_code_not_truncated(self) -> None:
        code = "def add(a, b): return a + b"
        prompt = build_prompt(code, "python")
        assert "truncated" not in prompt.lower()


class TestExtractJson:

    def test_parses_clean_json(self) -> None:
        data = _extract_json('{"issues": [], "summary": "ok"}')
        assert data == {"issues": [], "summary": "ok"}

    def test_parses_fenced_json(self) -> None:
        text = '```json\n{"issues": [], "summary": "fenced"}\n```'
        assert _extract_json(text)["summary"] == "fenced"

    def test_parses_json_embedded_in_prose(self) -> None:
        text = 'Here is the result:\n{"issues": [{"severity": "high"}]}'
        data = _extract_json(text)
        assert data["issues"][0]["severity"] == "high"

    def test_parses_fenced_without_language_tag(self) -> None:
        text = '```\n{"issues": [], "summary": "no-lang"}\n```'
        assert _extract_json(text)["summary"] == "no-lang"

    def test_raises_when_no_json_found(self) -> None:
        with pytest.raises(ValueError, match="No valid JSON"):
            _extract_json("This is just plain English text with no JSON.")


class TestNormaliseIssue:

    def test_valid_issue_passes_through(self) -> None:
        raw = {
            "severity": "high",
            "category": "security",
            "line": 5,
            "message": "SQL injection",
            "confidence": 0.9,
        }
        result = _normalise_issue(raw)
        assert result is not None
        assert result["severity"] == "high"
        assert result["line"] == 5
        assert result["confidence"] == 0.9

    def test_severity_lowercased(self) -> None:
        raw = {
            "severity": "HIGH",
            "category": "security",
            "message": "test",
            "confidence": 0.9,
        }
        assert _normalise_issue(raw)["severity"] == "high"

    def test_invalid_severity_defaults_to_info(self) -> None:
        raw = {"severity": "ULTRA_DANGER", "category": "bug", "message": "x"}
        result = _normalise_issue(raw)
        assert result["severity"] == "info"
        assert result["confidence"] == 0.50  # info default

    def test_invalid_category_defaults_to_style(self) -> None:
        raw = {"severity": "low", "category": "nonsense", "message": "x"}
        assert _normalise_issue(raw)["category"] == "style"

    def test_blank_message_returns_none(self) -> None:
        assert (
            _normalise_issue({"severity": "high", "category": "bug", "message": "  "})
            is None
        )

    def test_missing_message_returns_none(self) -> None:
        assert _normalise_issue({"severity": "high", "category": "bug"}) is None

    def test_non_dict_returns_none(self) -> None:
        assert _normalise_issue("not a dict") is None
        assert _normalise_issue(42) is None
        assert _normalise_issue(None) is None

    def test_negative_line_becomes_none(self) -> None:
        raw = {"severity": "low", "category": "style", "message": "x", "line": -5}
        assert _normalise_issue(raw)["line"] is None

    def test_custom_confidence_preserved(self) -> None:
        raw = {
            "severity": "medium",
            "category": "bug",
            "message": "x",
            "confidence": 0.77,
        }
        assert _normalise_issue(raw)["confidence"] == 0.77

    def test_out_of_range_confidence_uses_default(self) -> None:
        raw = {"severity": "high", "category": "bug", "message": "x", "confidence": 1.5}
        assert _normalise_issue(raw)["confidence"] == 0.85  # high default


class TestNormaliseIssues:

    def test_filters_invalid_entries(self) -> None:
        raw = [
            {
                "severity": "high",
                "category": "security",
                "message": "real",
                "confidence": 0.9,
            },
            {"severity": "high", "message": ""},  # blank message → dropped
            "not a dict",  # non-dict → dropped
            None,  # None → dropped
        ]
        results = _normalise_issues(raw)
        assert len(results) == 1
        assert results[0]["message"] == "real"

    def test_empty_list_returns_empty(self) -> None:
        assert _normalise_issues([]) == []

    def test_non_list_returns_empty(self) -> None:
        assert _normalise_issues("not a list") == []
        assert _normalise_issues(None) == []


# ---------------------------------------------------------------------------
# OllamaService — HTTP-level behaviour (mocked requests)
# ---------------------------------------------------------------------------


class TestOllamaServiceHttp:

    def test_health_check_true_when_server_responds(self) -> None:
        svc = OllamaService(base_url="http://fake", model="m", max_retries=1)
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()

        with patch("app.services.ollama_service._http_health", return_value=mock_resp):
            import asyncio

            assert (
                asyncio.get_event_loop().run_until_complete(svc.health_check()) is True
            )

    def test_health_check_false_on_connection_error(self) -> None:
        svc = OllamaService(base_url="http://fake", model="m", max_retries=1)
        with patch(
            "app.services.ollama_service._http_health",
            side_effect=requests.exceptions.ConnectionError("refused"),
        ):
            import asyncio

            assert (
                asyncio.get_event_loop().run_until_complete(svc.health_check()) is False
            )

    async def test_generate_review_parses_well_formed_response(self) -> None:
        svc = OllamaService(base_url="http://fake", model="m", max_retries=1)
        ollama_body = {
            "response": (
                '{"issues": [{"severity": "high", "category": "security", '
                '"line": 1, "message": "eval used", "suggestion": "avoid eval", '
                '"confidence": 0.92}], "summary": "One security issue."}'
            ),
            "prompt_eval_count": 100,
            "eval_count": 200,
        }
        with patch.object(svc, "_sync_generate", return_value=ollama_body):
            result = await svc.generate_review("eval(x)", "python")

        assert len(result.issues) == 1
        assert result.issues[0]["severity"] == "high"
        assert result.summary == "One security issue."
        assert result.prompt_tokens == 100
        assert result.completion_tokens == 200

    async def test_generate_review_returns_fallback_on_connection_error(self) -> None:
        svc = OllamaService(base_url="http://fake", model="m", max_retries=1)
        with patch.object(
            svc,
            "_sync_generate",
            side_effect=requests.exceptions.ConnectionError("refused"),
        ):
            result = await svc.generate_review("def foo(): pass", "python")

        assert result.prompt_tokens == 0
        assert len(result.issues) == 1
        assert result.issues[0]["severity"] == "info"
        assert "unavailable" in result.issues[0]["message"].lower()

    async def test_generate_review_returns_fallback_on_malformed_json(self) -> None:
        svc = OllamaService(base_url="http://fake", model="m", max_retries=1)
        with patch.object(
            svc,
            "_sync_generate",
            return_value={
                "response": "This is not JSON at all!",
                "prompt_eval_count": 0,
                "eval_count": 0,
            },
        ):
            result = await svc.generate_review("def foo(): pass", "python")

        # Must not raise — returns a valid (degraded) OllamaResult
        assert isinstance(result.issues, list)
        assert isinstance(result.summary, str)

    def test_fallback_result_has_correct_shape(self) -> None:
        result = OllamaService._fallback_result("timeout after 30s", 5_000)
        assert result.processing_time_ms == 5_000
        assert result.prompt_tokens == 0
        assert len(result.issues) == 1
        assert result.issues[0]["severity"] == "info"
        assert result.issues[0]["confidence"] == 1.0
