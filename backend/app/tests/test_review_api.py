"""HTTP-layer tests for the code review API endpoints.

All tests use the synchronous TestClient — no asyncio needed here.
Ollama is always mocked so tests never need a running LLM.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models import ReviewCache

# ---------------------------------------------------------------------------
# POST /api/v1/reviews/submit
# ---------------------------------------------------------------------------


class TestSubmitReview:
    """Happy-path and validation tests for the submit endpoint."""

    def test_valid_python_returns_202(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        )
        assert response.status_code == 202

    def test_response_body_has_required_fields(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        )
        data = response.json()
        assert "review_id" in data, "review_id missing from response"
        assert "status" in data, "status missing from response"
        assert "issues" in data, "issues missing from response"
        assert "cached" in data, "cached missing from response"

    def test_status_is_completed(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        ).json()
        assert data["status"] == "completed"

    def test_first_submit_is_not_cached(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        ).json()
        assert data["cached"] is False

    def test_issues_are_list(self, test_client: TestClient, sample_code: dict) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
        ).json()
        assert isinstance(data["issues"], list)
        assert len(data["issues"]) > 0

    def test_issue_schema_fields(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        issues = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
        ).json()["issues"]
        for issue in issues:
            assert "severity" in issue
            assert "category" in issue
            assert "message" in issue
            assert "confidence" in issue
            assert issue["severity"] in {"critical", "high", "medium", "low", "info"}

    def test_submit_with_user_id_header(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "user-abc"},
        )
        assert response.status_code == 202
        assert response.json()["review_id"]

    def test_submit_with_context_field(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={
                "code": sample_code["python_clean"],
                "language": "python",
                "context": {"file": "utils.py", "pr": "42"},
            },
        )
        assert response.status_code == 202

    @pytest.mark.parametrize(
        "lang", ["python", "javascript", "typescript", "go", "rust", "java"]
    )
    def test_supported_languages_accepted(
        self, test_client: TestClient, sample_code: dict, lang: str
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": lang},
        )
        assert response.status_code == 202, f"Language '{lang}' should be accepted"

    def test_request_id_header_present(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        )
        assert "x-request-id" in response.headers

    def test_process_time_header_present(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        )
        assert "x-process-time-ms" in response.headers

    def test_custom_request_id_echoed_back(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        my_id = "trace-id-xyz-789"
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-Request-ID": my_id},
        )
        assert response.headers.get("x-request-id") == my_id


class TestSubmitValidationErrors:
    """Tests that invalid input is rejected with the correct error structure."""

    def test_unsupported_language_returns_400(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "cobol"},
        )
        assert response.status_code == 400

    def test_unsupported_language_error_mentions_language(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "fortran"},
        )
        assert "fortran" in response.json()["detail"].lower()

    def test_400_has_detail_and_code_fields(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "cobol"},
        ).json()
        assert "detail" in data
        assert "code" in data
        assert data["code"] == "BAD_REQUEST"

    def test_missing_code_field_returns_422(self, test_client: TestClient) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"language": "python"},
        )
        assert response.status_code == 422

    def test_missing_language_field_returns_422(self, test_client: TestClient) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": "def foo(): pass"},
        )
        assert response.status_code == 422

    def test_blank_code_rejected(self, test_client: TestClient) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": "   ", "language": "python"},
        )
        # Pydantic rejects blank after field_validator → 422
        assert response.status_code == 422

    def test_code_too_long_returns_400(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["too_long"], "language": "python"},
        )
        assert response.status_code == 400

    def test_code_too_long_mentions_limit(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["too_long"], "language": "python"},
        ).json()
        assert "100 KB" in data["detail"]

    def test_empty_body_returns_422(self, test_client: TestClient) -> None:
        response = test_client.post("/api/v1/reviews/submit", json={})
        assert response.status_code == 422


class TestSubmitOllamaFailure:
    """Verify graceful degradation when Ollama is unreachable."""

    def test_ollama_down_still_returns_202(
        self, test_client_ollama_down: TestClient, sample_code: dict
    ) -> None:
        response = test_client_ollama_down.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
        )
        assert (
            response.status_code == 202
        ), "Endpoint must still return 202 when Ollama is unavailable"

    def test_ollama_down_returns_issues(
        self, test_client_ollama_down: TestClient, sample_code: dict
    ) -> None:
        data = test_client_ollama_down.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
        ).json()
        # Static analysis fallback should still produce issues
        assert len(data["issues"]) > 0

    def test_ollama_down_review_is_stored(
        self, test_client_ollama_down: TestClient, sample_code: dict
    ) -> None:
        r = test_client_ollama_down.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        )
        review_id = r.json()["review_id"]
        # Can be retrieved later
        get = test_client_ollama_down.get(f"/api/v1/reviews/{review_id}")
        assert get.status_code == 200


# ---------------------------------------------------------------------------
# GET /api/v1/reviews/{review_id}
# ---------------------------------------------------------------------------


class TestGetReview:

    def test_get_existing_review_returns_200(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        review_id = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        ).json()["review_id"]

        response = test_client.get(f"/api/v1/reviews/{review_id}")
        assert response.status_code == 200

    def test_get_returns_same_review_id(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        review_id = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
        ).json()["review_id"]

        data = test_client.get(f"/api/v1/reviews/{review_id}").json()
        assert data["review_id"] == review_id

    def test_get_nonexistent_review_returns_404(self, test_client: TestClient) -> None:
        response = test_client.get(
            "/api/v1/reviews/00000000-0000-0000-0000-000000000000"
        )
        assert response.status_code == 404

    def test_404_error_has_standard_format(self, test_client: TestClient) -> None:
        data = test_client.get("/api/v1/reviews/not-a-real-id").json()
        assert "detail" in data
        assert "code" in data
        assert data["code"] == "NOT_FOUND"

    def test_get_review_issues_match_submit(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        submit_data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
        ).json()

        get_data = test_client.get(f"/api/v1/reviews/{submit_data['review_id']}").json()
        assert len(get_data["issues"]) == len(submit_data["issues"])


# ---------------------------------------------------------------------------
# GET /api/v1/reviews/history
# ---------------------------------------------------------------------------


class TestHistory:

    def test_history_without_token_returns_401(
        self, unauthenticated_client: TestClient
    ) -> None:
        response = unauthenticated_client.get("/api/v1/reviews/history")
        assert response.status_code == 401

    def test_history_empty_for_new_user(self, test_client: TestClient) -> None:
        response = test_client.get(
            "/api/v1/reviews/history",
            headers={"X-User-Id": "brand-new-user"},
        )
        assert response.status_code == 200
        assert response.json() == []

    def test_history_shows_submitted_reviews(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "history-test-user"
        for code_key, lang in [("python_clean", "python"), ("go_clean", "go")]:
            test_client.post(
                "/api/v1/reviews/submit",
                json={"code": sample_code[code_key], "language": lang},
                headers={"X-User-Id": uid},
            )

        history = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": uid}
        ).json()
        assert len(history) == 2

    def test_history_entry_schema(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "schema-test-user"
        test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": uid},
        )
        entry = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": uid}
        ).json()[0]

        assert "review_id" in entry
        assert "language" in entry
        assert "issue_count" in entry
        assert "cached" in entry
        assert "created_at" in entry

    def test_history_isolates_users(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "user-alpha"},
        )
        history_beta = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": "user-beta"}
        ).json()
        assert history_beta == [], "User beta must not see user alpha's reviews"

    def test_history_pagination_limit(self, test_client: TestClient) -> None:
        uid = "paginate-user"
        for i in range(5):
            test_client.post(
                "/api/v1/reviews/submit",
                json={"code": f"def fn_{i}(): return {i}", "language": "python"},
                headers={"X-User-Id": uid},
            )

        page = test_client.get(
            "/api/v1/reviews/history?limit=3&offset=0", headers={"X-User-Id": uid}
        ).json()
        assert len(page) == 3

    def test_history_pagination_offset(self, test_client: TestClient) -> None:
        uid = "offset-user"
        for i in range(5):
            test_client.post(
                "/api/v1/reviews/submit",
                json={"code": f"def off_{i}(): return {i}", "language": "python"},
                headers={"X-User-Id": uid},
            )

        p1 = test_client.get(
            "/api/v1/reviews/history?limit=3&offset=0", headers={"X-User-Id": uid}
        ).json()
        p2 = test_client.get(
            "/api/v1/reviews/history?limit=3&offset=3", headers={"X-User-Id": uid}
        ).json()

        ids1 = {e["review_id"] for e in p1}
        ids2 = {e["review_id"] for e in p2}
        assert ids1.isdisjoint(ids2), "Pages must not overlap"
        assert len(p2) == 2


# ---------------------------------------------------------------------------
# GET /api/v1/reviews/{review_id} — caching tests
# ---------------------------------------------------------------------------


class TestCaching:

    def test_second_identical_submit_is_cached(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        payload = {"code": sample_code["python_clean"], "language": "python"}

        r1 = test_client.post("/api/v1/reviews/submit", json=payload)
        r2 = test_client.post("/api/v1/reviews/submit", json=payload)

        assert r1.json()["cached"] is False, "First submit must not be cached"
        assert (
            r2.json()["cached"] is True
        ), "Second submit of identical code must be cached"

    def test_cache_hit_returns_same_review_id(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        payload = {"code": sample_code["go_clean"], "language": "go"}

        id1 = test_client.post("/api/v1/reviews/submit", json=payload).json()[
            "review_id"
        ]
        id2 = test_client.post("/api/v1/reviews/submit", json=payload).json()[
            "review_id"
        ]

        assert id1 == id2, "Cache hit must reference the same stored review"

    def test_different_language_is_cache_miss(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        code = sample_code["python_clean"]

        r_py = test_client.post(
            "/api/v1/reviews/submit", json={"code": code, "language": "python"}
        )
        r_go = test_client.post(
            "/api/v1/reviews/submit", json={"code": code, "language": "go"}
        )

        assert (
            r_go.json()["cached"] is False
        ), "Same code in a different language must not produce a cache hit"
        assert r_py.json()["review_id"] != r_go.json()["review_id"]

    def test_ollama_called_once_per_unique_code(
        self, test_client: TestClient, mock_ollama: object, sample_code: dict
    ) -> None:
        payload = {"code": sample_code["rust_clean"], "language": "rust"}

        test_client.post("/api/v1/reviews/submit", json=payload)
        test_client.post("/api/v1/reviews/submit", json=payload)
        test_client.post("/api/v1/reviews/submit", json=payload)

        assert (
            mock_ollama.generate_review.call_count == 1
        ), "Ollama must be invoked only once; subsequent requests must be served from cache"


# ---------------------------------------------------------------------------
# DELETE /api/v1/reviews/{review_id}
# ---------------------------------------------------------------------------


class TestDeleteReview:

    def _submit(self, client: TestClient, code: str, lang: str, user_id: str) -> str:
        return client.post(
            "/api/v1/reviews/submit",
            json={"code": code, "language": lang},
            headers={"X-User-Id": user_id},
        ).json()["review_id"]

    def test_owner_can_delete_review(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "owner-delete-user"
        rid = self._submit(test_client, sample_code["python_clean"], "python", uid)

        response = test_client.delete(
            f"/api/v1/reviews/{rid}", headers={"X-User-Id": uid}
        )
        assert response.status_code == 204
        assert response.content == b""

    def test_deleted_review_is_gone(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "gone-user"
        rid = self._submit(test_client, sample_code["python_clean"], "python", uid)

        test_client.delete(f"/api/v1/reviews/{rid}", headers={"X-User-Id": uid})
        assert test_client.get(f"/api/v1/reviews/{rid}").status_code == 404

    def test_other_user_cannot_delete(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        rid = self._submit(test_client, sample_code["python_clean"], "python", "owner")
        response = test_client.delete(
            f"/api/v1/reviews/{rid}", headers={"X-User-Id": "attacker"}
        )
        assert response.status_code == 403

    def test_delete_nonexistent_review_returns_404(
        self, test_client: TestClient
    ) -> None:
        response = test_client.delete(
            "/api/v1/reviews/does-not-exist",
            headers={"X-User-Id": "any-user"},
        )
        assert response.status_code == 404

    def test_delete_without_token_returns_401(
        self, unauthenticated_client: TestClient
    ) -> None:
        response = unauthenticated_client.delete("/api/v1/reviews/nonexistent-id")
        assert response.status_code == 401

    def test_delete_removes_cache_entry(
        self, test_client: TestClient, test_db, sample_code: dict
    ) -> None:
        uid = "cache-del-user"
        payload = {"code": sample_code["python_clean"], "language": "python"}

        rid = test_client.post(
            "/api/v1/reviews/submit", json=payload, headers={"X-User-Id": uid}
        ).json()["review_id"]

        # Verify cache row exists
        test_db.expire_all()
        assert test_db.query(ReviewCache).filter_by(review_id=rid).first() is not None

        test_client.delete(f"/api/v1/reviews/{rid}", headers={"X-User-Id": uid})

        test_db.expire_all()
        assert (
            test_db.query(ReviewCache).filter_by(review_id=rid).first() is None
        ), "ReviewCache entry must be cascade-deleted when the review is removed"
