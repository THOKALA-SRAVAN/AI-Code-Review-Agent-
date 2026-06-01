"""End-to-end integration tests.

Each test exercises a complete user journey through the HTTP layer: submit →
retrieve → history → delete.  Ollama is still mocked (it's an external
process), but every other component — routing, middleware, service, database
— runs for real.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Complete review flows
# ---------------------------------------------------------------------------


class TestSubmitAndRetrieveFlow:

    def test_submit_then_get_returns_matching_data(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        submit = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_with_issues"], "language": "python"},
            headers={"X-User-Id": "e2e-user"},
        )
        assert submit.status_code == 202
        review_id = submit.json()["review_id"]

        get = test_client.get(f"/api/v1/reviews/{review_id}")
        assert get.status_code == 200

        data = get.json()
        assert data["review_id"] == review_id
        assert data["status"] == "completed"
        assert len(data["issues"]) > 0

    def test_submitted_review_is_not_cached_on_first_call(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["go_clean"], "language": "go"},
        ).json()
        assert data["cached"] is False

    def test_second_identical_submit_is_cached(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        payload = {"code": sample_code["go_clean"], "language": "go"}
        r1 = test_client.post("/api/v1/reviews/submit", json=payload)
        r2 = test_client.post("/api/v1/reviews/submit", json=payload)

        assert r1.json()["review_id"] == r2.json()["review_id"]
        assert r2.json()["cached"] is True

    def test_cached_review_is_retrievable_by_id(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        payload = {"code": sample_code["rust_clean"], "language": "rust"}
        r1 = test_client.post("/api/v1/reviews/submit", json=payload)
        r2 = test_client.post("/api/v1/reviews/submit", json=payload)

        assert r2.json()["cached"] is True
        review_id = r1.json()["review_id"]

        get = test_client.get(f"/api/v1/reviews/{review_id}")
        assert get.status_code == 200
        assert get.json()["review_id"] == review_id


# ---------------------------------------------------------------------------
# History flows
# ---------------------------------------------------------------------------


class TestHistoryFlow:

    def test_submitted_reviews_appear_in_history(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "history-flow-user"
        submitted: set[str] = set()

        for code_key, lang in [("python_clean", "python"), ("go_clean", "go")]:
            rid = test_client.post(
                "/api/v1/reviews/submit",
                json={"code": sample_code[code_key], "language": lang},
                headers={"X-User-Id": uid},
            ).json()["review_id"]
            submitted.add(rid)

        history = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": uid}
        ).json()
        history_ids = {e["review_id"] for e in history}

        assert submitted.issubset(
            history_ids
        ), "Every submitted review_id must appear in the user's history"

    def test_history_does_not_include_other_users_reviews(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "user-alice"},
        )
        history_bob = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": "user-bob"}
        ).json()
        assert history_bob == []

    def test_full_pagination_covers_all_reviews(self, test_client: TestClient) -> None:
        """Paginating through the entire history must return every review exactly once."""
        uid = "full-page-user"
        total = 7
        submitted: set[str] = set()

        for i in range(total):
            rid = test_client.post(
                "/api/v1/reviews/submit",
                json={"code": f"def unique_fn_{i}(): return {i}", "language": "python"},
                headers={"X-User-Id": uid},
            ).json()["review_id"]
            submitted.add(rid)

        retrieved: set[str] = set()
        offset, page_size = 0, 3
        while True:
            page = test_client.get(
                f"/api/v1/reviews/history?limit={page_size}&offset={offset}",
                headers={"X-User-Id": uid},
            ).json()
            if not page:
                break
            for entry in page:
                assert (
                    entry["review_id"] not in retrieved
                ), f"Duplicate review_id {entry['review_id']} found across pages"
                retrieved.add(entry["review_id"])
            offset += page_size

        assert (
            submitted == retrieved
        ), "Paginating through history must return every submitted review exactly once"

    def test_history_sorted_newest_first(self, test_client: TestClient) -> None:
        uid = "sort-order-user"
        review_ids: list[str] = []

        for i in range(3):
            rid = test_client.post(
                "/api/v1/reviews/submit",
                json={"code": f"def sorted_fn_{i}(): pass", "language": "python"},
                headers={"X-User-Id": uid},
            ).json()["review_id"]
            review_ids.append(rid)

        history = test_client.get(
            "/api/v1/reviews/history", headers={"X-User-Id": uid}
        ).json()
        history_ids = [e["review_id"] for e in history]

        # Oldest was submitted first → appears last in history
        assert history_ids == list(
            reversed(review_ids)
        ), "History must be sorted newest-first"


# ---------------------------------------------------------------------------
# Delete flows
# ---------------------------------------------------------------------------


class TestDeleteFlow:

    def test_deleted_review_disappears_from_get(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "delete-flow-user"
        rid = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": uid},
        ).json()["review_id"]

        assert (
            test_client.delete(
                f"/api/v1/reviews/{rid}", headers={"X-User-Id": uid}
            ).status_code
            == 204
        )
        assert test_client.get(f"/api/v1/reviews/{rid}").status_code == 404

    def test_deleted_review_disappears_from_history(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        uid = "del-history-user"
        rid = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": uid},
        ).json()["review_id"]

        history_before = {
            e["review_id"]
            for e in test_client.get(
                "/api/v1/reviews/history", headers={"X-User-Id": uid}
            ).json()
        }
        assert rid in history_before

        test_client.delete(f"/api/v1/reviews/{rid}", headers={"X-User-Id": uid})

        history_after = {
            e["review_id"]
            for e in test_client.get(
                "/api/v1/reviews/history", headers={"X-User-Id": uid}
            ).json()
        }
        assert rid not in history_after

    def test_after_delete_same_code_triggers_fresh_review(
        self, test_client: TestClient, mock_ollama, sample_code: dict
    ) -> None:
        uid = "resubmit-user"
        payload = {"code": sample_code["python_clean"], "language": "python"}
        headers = {"X-User-Id": uid}

        # First submit (Ollama call #1)
        rid1 = test_client.post(
            "/api/v1/reviews/submit", json=payload, headers=headers
        ).json()["review_id"]
        test_client.delete(f"/api/v1/reviews/{rid1}", headers=headers)

        # Cache entry removed — second submit should call Ollama again
        rid2 = test_client.post(
            "/api/v1/reviews/submit", json=payload, headers=headers
        ).json()["review_id"]

        assert rid1 != rid2, "After deletion, a fresh review ID must be issued"
        assert (
            mock_ollama.generate_review.call_count == 2
        ), "Ollama must be called again after the cached review is deleted"


# ---------------------------------------------------------------------------
# Infrastructure / cross-cutting concerns
# ---------------------------------------------------------------------------


class TestInfrastructure:

    def test_health_endpoint_returns_200(self, test_client: TestClient) -> None:
        assert test_client.get("/health").status_code == 200

    def test_health_endpoint_schema(self, test_client: TestClient) -> None:
        data = test_client.get("/health").json()
        for field in (
            "status",
            "version",
            "environment",
            "database",
            "redis",
            "ollama",
        ):
            assert field in data, f"'{field}' missing from /health response"

    def test_root_redirects_to_docs(self, test_client: TestClient) -> None:
        response = test_client.get("/", follow_redirects=False)
        assert response.status_code == 302
        assert "/docs" in response.headers["location"]

    def test_openapi_json_accessible(self, test_client: TestClient) -> None:
        response = test_client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
        assert schema["info"]["title"] == "AI Code Review Agent"

    def test_every_response_has_request_id(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        for path, method, kwargs in [
            (
                "/api/v1/reviews/submit",
                "post",
                {"json": {"code": sample_code["python_clean"], "language": "python"}},
            ),
            ("/health", "get", {}),
        ]:
            response = getattr(test_client, method)(path, **kwargs)
            assert (
                "x-request-id" in response.headers
            ), f"X-Request-ID header missing from {method.upper()} {path}"

    def test_caller_request_id_is_echoed(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        trace_id = "my-trace-id-abc123"
        response = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-Request-ID": trace_id},
        )
        assert response.headers.get("x-request-id") == trace_id


# ---------------------------------------------------------------------------
# Error format consistency
# ---------------------------------------------------------------------------


class TestErrorFormatConsistency:
    """Every error response must use the ErrorResponse envelope (detail + code)."""

    def test_404_has_detail_and_code(self, test_client: TestClient) -> None:
        data = test_client.get("/api/v1/reviews/no-such-id").json()
        assert "detail" in data
        assert data.get("code") == "NOT_FOUND"

    def test_400_has_detail_and_code(
        self, test_client: TestClient, sample_code: dict
    ) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "cobol"},
        ).json()
        assert "detail" in data
        assert data.get("code") == "BAD_REQUEST"

    def test_403_has_detail(self, test_client: TestClient, sample_code: dict) -> None:
        rid = test_client.post(
            "/api/v1/reviews/submit",
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "real-owner"},
        ).json()["review_id"]

        data = test_client.delete(
            f"/api/v1/reviews/{rid}", headers={"X-User-Id": "intruder"}
        ).json()
        assert "detail" in data

    def test_422_has_detail(self, test_client: TestClient) -> None:
        data = test_client.post(
            "/api/v1/reviews/submit",
            json={"language": "python"},  # missing 'code'
        ).json()
        assert "detail" in data
