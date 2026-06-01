# API Reference

Base URL (development): `http://localhost:8000`  
Interactive docs: `http://localhost:8000/docs` (Swagger UI) · `http://localhost:8000/redoc`

All versioned endpoints are under the `/api/v1` prefix. The health endpoint lives at the root.

---

## Overview

The AI Code Review API is a REST API that accepts source code and returns structured quality feedback powered by a local Ollama LLM. Every response is JSON.

### Request lifecycle

1. Client sends `POST /api/v1/reviews/submit` with `code` and `language`
2. Server validates the request (language whitelist, 100 KB size limit)
3. Server checks the content-addressed cache (`SHA-256(language + code)`)
4. On cache miss, the code is sent to Ollama; on cache hit, the stored result is returned immediately
5. If Ollama is unreachable, a static-analysis fallback produces a degraded-mode result
6. The review is persisted to the database and returned in the HTTP 202 body

### Conventions

- All timestamps are ISO 8601 UTC
- All IDs are UUID v4 strings
- Error responses always include a `detail` string and an optional machine-readable `code`
- Severity and category values are lowercase strings (enums)

---

## Authentication

The API uses an **anonymous user identity** model. There is no login flow. A client-generated UUID is sent as a header on every request:

```
X-User-Id: 550e8400-e29b-41d4-a716-446655440000
```

The frontend generates this UUID on first load (`crypto.randomUUID()`) and stores it in `localStorage`. All reviews submitted with the same `X-User-Id` appear in that user's history.

**Required for:** `GET /history`, `DELETE /{review_id}`  
**Optional for:** `POST /submit`, `GET /{review_id}` (review is saved without an owner if omitted)

> Future versions will replace this header with a JWT `Authorization: Bearer <token>` scheme. Existing clients can continue sending `X-User-Id` alongside the JWT during the migration window.

---

## Endpoints

### `GET /health`

Returns the liveness and readiness status of the API and all backing services.

**No authentication required.**

#### Response `200 OK`

```json
{
  "status": "ok",
  "version": "1.0.0",
  "environment": "development",
  "database": "ok",
  "redis": "ok",
  "ollama": "ok"
}
```

| Field | Type | Values |
|---|---|---|
| `status` | string | `ok` (all services healthy) · `degraded` (at least one service has errors) |
| `database` | string | `ok` · `error` |
| `redis` | string | `ok` · `error` |
| `ollama` | string | `ok` · `error` |

**Use this endpoint for Docker health checks and uptime monitors.**

---

### `POST /api/v1/reviews/submit`

Submit source code for AI-powered review. Returns `202 Accepted` with the full result in the body (processing is synchronous).

#### Request headers

| Header | Required | Description |
|---|---|---|
| `Content-Type` | Yes | `application/json` |
| `X-User-Id` | No | UUID to associate the review with a user account |

#### Request body

```json
{
  "code": "def get_user(id):\n    query = f\"SELECT * FROM users WHERE id = {id}\"\n    return eval(query)\n",
  "language": "python",
  "context": {
    "file": "db.py"
  }
}
```

| Field | Type | Required | Constraints |
|---|---|---|---|
| `code` | string | Yes | 1 char minimum · 100 KB maximum (UTF-8 bytes) · must not be blank |
| `language` | string | Yes | See [Supported languages](#supported-languages) below |
| `context` | object | No | Arbitrary string key/value metadata (e.g. filename, PR description) |

#### Response `202 Accepted`

```json
{
  "review_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "status": "completed",
  "issues": [
    {
      "severity": "critical",
      "category": "security",
      "line": 3,
      "message": "Use of eval() can execute arbitrary code.",
      "suggestion": "Avoid eval(); use safer alternatives such as ast.literal_eval().",
      "confidence": 0.95
    },
    {
      "severity": "high",
      "category": "security",
      "line": 2,
      "message": "SQL query is constructed from user input — possible SQL injection.",
      "suggestion": "Use parameterised queries or an ORM instead of f-string interpolation.",
      "confidence": 0.92
    }
  ],
  "summary": "The function contains two critical security vulnerabilities: SQL injection via f-string interpolation and arbitrary code execution via eval(). Both must be fixed before this code reaches production.",
  "processing_time_ms": 3241,
  "cached": false
}
```

| Field | Type | Description |
|---|---|---|
| `review_id` | string (UUID) | Stable identifier; use to retrieve or delete the review later |
| `status` | string | `completed` · `processing` · `failed` |
| `issues` | array | Zero or more issues; empty array means no issues found |
| `summary` | string \| null | Narrative summary written by the LLM |
| `processing_time_ms` | integer \| null | Wall-clock time for the review pipeline |
| `cached` | boolean | `true` when the result was served from cache (no LLM call was made) |

#### Issue object

| Field | Type | Description |
|---|---|---|
| `severity` | string | `critical` · `high` · `medium` · `low` · `info` |
| `category` | string | `security` · `performance` · `style` · `bug` · `maintainability` · `complexity` · `documentation` |
| `line` | integer \| null | 1-based line number; `null` when the issue is not line-specific |
| `message` | string | Human-readable description of the problem |
| `suggestion` | string \| null | Actionable fix suggestion |
| `confidence` | float | Model confidence in `[0.0, 1.0]`; derived from severity when the LLM omits it |

#### Errors

| Status | Code | When |
|---|---|---|
| 400 | `BAD_REQUEST` | Unsupported language or blank code |
| 422 | `VALIDATION_ERROR` | Body fails schema validation (missing field, type error) |
| 500 | `INTERNAL_ERROR` | Database write failed |

---

### `GET /api/v1/reviews/history`

Return the caller's review history, sorted newest-first.

#### Request headers

| Header | Required | Description |
|---|---|---|
| `X-User-Id` | **Yes** | UUID identifying the user whose history to retrieve |

#### Query parameters

| Parameter | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `limit` | integer | 50 | 1–200 | Maximum records to return |
| `offset` | integer | 0 | ≥ 0 | Records to skip (for pagination) |

#### Example

```bash
curl http://localhost:8000/api/v1/reviews/history?limit=10&offset=0 \
  -H "X-User-Id: 550e8400-e29b-41d4-a716-446655440000"
```

#### Response `200 OK`

```json
[
  {
    "review_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "language": "python",
    "issue_count": 2,
    "cached": false,
    "created_at": "2024-01-15T14:32:04.123456Z"
  },
  {
    "review_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "language": "go",
    "issue_count": 0,
    "cached": true,
    "created_at": "2024-01-15T13:10:22.000000Z"
  }
]
```

Returns an empty array `[]` when the user has no reviews. Never returns 404.

#### Pagination example

```bash
# Page 1
GET /api/v1/reviews/history?limit=20&offset=0

# Page 2
GET /api/v1/reviews/history?limit=20&offset=20

# Page 3
GET /api/v1/reviews/history?limit=20&offset=40
```

The last page is reached when the response contains fewer items than `limit`.

#### Errors

| Status | Code | When |
|---|---|---|
| 400 | `BAD_REQUEST` | `X-User-Id` header missing |

---

### `GET /api/v1/reviews/{review_id}`

Fetch the full result of a previously submitted review.

#### Path parameters

| Parameter | Type | Description |
|---|---|---|
| `review_id` | string (UUID) | The UUID returned by `POST /submit` |

#### Authentication

No `X-User-Id` required. Any caller with the `review_id` can retrieve it.

#### Example

```bash
curl http://localhost:8000/api/v1/reviews/3fa85f64-5717-4562-b3fc-2c963f66afa6
```

#### Response `200 OK`

Same shape as the `POST /submit` response — see [Issue object](#issue-object) above.

#### Errors

| Status | Code | When |
|---|---|---|
| 404 | `NOT_FOUND` | No review exists with that UUID |

---

### `DELETE /api/v1/reviews/{review_id}`

Delete a review that the caller owns. The linked cache entry is removed atomically by the database cascade.

#### Request headers

| Header | Required | Description |
|---|---|---|
| `X-User-Id` | **Yes** | Must match the `user_id` stored with the review |

#### Path parameters

| Parameter | Type | Description |
|---|---|---|
| `review_id` | string (UUID) | The UUID of the review to delete |

#### Example

```bash
curl -X DELETE \
  http://localhost:8000/api/v1/reviews/3fa85f64-5717-4562-b3fc-2c963f66afa6 \
  -H "X-User-Id: 550e8400-e29b-41d4-a716-446655440000"
```

#### Response `204 No Content`

Empty body on success.

#### Errors

| Status | Code | When |
|---|---|---|
| 400 | `BAD_REQUEST` | `X-User-Id` header missing |
| 403 | — | `X-User-Id` does not match the review's owner |
| 404 | `NOT_FOUND` | No review exists with that UUID |

---

## Supported languages

| Language | API value | Aliases accepted |
|---|---|---|
| Python | `python` | |
| JavaScript | `javascript` | |
| TypeScript | `typescript` | |
| Java | `java` | |
| Go | `go` | |
| Rust | `rust` | |
| C++ | `c++` | `cpp` |
| C | `c` | |
| C# | `c#` | `csharp` |
| Ruby | `ruby` | |
| PHP | `php` | |
| Swift | `swift` | |
| Kotlin | `kotlin` | |
| Scala | `scala` | |
| Bash / Shell | `bash` | `shell` |
| SQL | `sql` | |

Language values are **case-insensitive** — `"Python"`, `"PYTHON"`, and `"python"` are all accepted and normalised to lowercase before processing.

---

## Error response format

All errors use the same envelope:

```json
{
  "detail": "Language 'cobol' is not supported. Supported: bash, c, c#, ...",
  "code": "BAD_REQUEST"
}
```

| Field | Type | Description |
|---|---|---|
| `detail` | string | Human-readable explanation |
| `code` | string \| null | Machine-readable constant; null for framework-generated errors |

### Error codes reference

| HTTP status | `code` | Meaning |
|---|---|---|
| 400 | `BAD_REQUEST` | Unsupported language, blank/oversized code, missing required header |
| 403 | *(none)* | `X-User-Id` does not own the requested review |
| 404 | `NOT_FOUND` | Review UUID does not exist |
| 422 | `VALIDATION_ERROR` | Request body fails Pydantic schema validation |
| 500 | `INTERNAL_ERROR` | Unexpected server error; includes a request ID in `X-Request-ID` header |

---

## Rate limiting

| Limit | Window | Scope |
|---|---|---|
| 60 requests | 1 minute | Per `X-User-Id` (or IP when header is absent) |
| 500 requests | 1 hour | Per `X-User-Id` |

When a rate limit is exceeded the server returns `429 Too Many Requests`. The `Retry-After` header indicates when the window resets.

```json
HTTP/1.1 429 Too Many Requests
Retry-After: 42

{
  "detail": "Rate limit exceeded. Try again in 42 seconds.",
  "code": "RATE_LIMITED"
}
```

---

## Caching

Results are cached by content: `SHA-256(language + code)`. Identical submissions always return the same `review_id` and issues, with `"cached": true` and near-zero `processing_time_ms`.

The cache is stored in the `review_cache` database table (not Redis — Redis is used for rate limiting and session data). There is no cache expiry; entries persist until the owning review is deleted.

---

## Request tracing

Every response includes two diagnostic headers:

| Header | Example | Description |
|---|---|---|
| `X-Request-ID` | `abc12345-...` | Unique ID for this request; pass it in to the server for distributed tracing |
| `X-Process-Time-Ms` | `47` | Time the server spent handling the request (not including network) |

To propagate your own trace ID, send it as a request header — the server echoes it back unchanged:

```bash
curl http://localhost:8000/api/v1/reviews/submit \
  -H "X-Request-ID: my-trace-abc123" \
  ...
```

---

## SDK examples

### Python (`httpx`)

```python
import httpx
import uuid

USER_ID = str(uuid.uuid4())  # generate once, reuse across requests
BASE = "http://localhost:8000/api/v1"

with httpx.Client(headers={"X-User-Id": USER_ID}) as client:
    # Submit a review
    resp = client.post(f"{BASE}/reviews/submit", json={
        "code": "def add(a, b): return a + b",
        "language": "python",
    })
    resp.raise_for_status()
    review = resp.json()
    print(f"Review ID: {review['review_id']}")
    print(f"Issues: {len(review['issues'])}")

    # Fetch history
    history = client.get(f"{BASE}/reviews/history", params={"limit": 5}).json()
    for item in history:
        print(f"  {item['created_at']}  {item['language']}  {item['issue_count']} issues")
```

### JavaScript (`fetch`)

```javascript
const USER_ID = localStorage.getItem('userId') ?? crypto.randomUUID();
localStorage.setItem('userId', USER_ID);

const BASE = 'http://localhost:8000/api/v1';
const headers = { 'Content-Type': 'application/json', 'X-User-Id': USER_ID };

// Submit
const resp = await fetch(`${BASE}/reviews/submit`, {
  method: 'POST',
  headers,
  body: JSON.stringify({ code: 'function add(a, b) { return a + b; }', language: 'javascript' }),
});
const review = await resp.json();
console.log(review.review_id, review.issues.length, 'issues');

// History
const history = await fetch(`${BASE}/reviews/history?limit=10`, { headers }).then(r => r.json());
```

### curl

```bash
# Submit
curl -s -X POST http://localhost:8000/api/v1/reviews/submit \
  -H "Content-Type: application/json" \
  -H "X-User-Id: 550e8400-e29b-41d4-a716-446655440000" \
  -d '{"code": "SELECT * FROM users WHERE id = '"'"'$id'"'"'", "language": "sql"}' \
  | python -m json.tool

# Retrieve
curl -s http://localhost:8000/api/v1/reviews/3fa85f64-5717-4562-b3fc-2c963f66afa6 \
  | python -m json.tool

# Delete
curl -s -X DELETE http://localhost:8000/api/v1/reviews/3fa85f64-5717-4562-b3fc-2c963f66afa6 \
  -H "X-User-Id: 550e8400-e29b-41d4-a716-446655440000" \
  -w "%{http_code}"
```
