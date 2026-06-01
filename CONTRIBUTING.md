# Contributing

Thank you for contributing to AI Code Review Agent. This document covers everything you need to open a well-formed pull request.

---

## Development setup

### 1. Fork and clone

```bash
git clone https://github.com/your-org/ai-review.git
cd ai-review
```

### 2. Backend Python environment

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

`requirements-dev.txt` extends the production dependencies with `pytest-cov`, `flake8`, `flake8-bugbear`, `black`, and `mypy`.

### 3. Frontend Node environment

```bash
cd frontend
npm install
```

### 4. Start backing services (Docker)

The tests are self-contained (SQLite in-memory), but the full app needs postgres, redis, and ollama:

```bash
docker compose up postgres redis ollama
```

### 5. Configure environment variables

```bash
cp backend/.env.example backend/.env.dev
# Edit OLLAMA_MODEL if you want to use a different model
```

### 6. Verify everything works

```bash
# Backend
cd backend && pytest -v

# Frontend type-check
cd frontend && npm run type-check
```

---

## Code style

### Python — black + flake8

All Python is formatted with **black** (line length 100) and linted with **flake8**.

```bash
cd backend

# Format
black app --line-length 100

# Check format without changing files
black app --check --line-length 100

# Lint
flake8 app --max-line-length 100 --extend-ignore E203,W503
```

**Rules enforced by flake8-bugbear:**

- `B006` — mutable default arguments
- `B007` — unused loop variables
- `B009`/`B010` — `getattr`/`setattr` with constant strings

If you need to suppress a specific rule on a single line:

```python
result = some_dict  # noqa: B006
```

Use `# noqa` sparingly. If you find yourself suppressing the same rule repeatedly, raise it in a PR discussion.

### Python — type annotations

All public functions and methods must be fully annotated. Run mypy before pushing:

```bash
cd backend
mypy app --ignore-missing-imports --no-error-summary --exclude app/tests
```

### TypeScript — tsc strict mode

The frontend runs with `"strict": true`. No `any` casts without a comment explaining why. Check types:

```bash
cd frontend
npm run type-check
```

### Comments

Write comments only when the **why** is non-obvious. Do not comment what the code does — well-named identifiers already do that.

```python
# Flush before inserting the cache FK so review.id is populated
db.flush()
```

Not:

```python
# Add the review to the database session
db.add(review)
```

---

## Testing requirements

### Coverage gate

CI fails if coverage drops below **70%** on the backend (`--cov-fail-under=70`). New features must include tests. Bug fixes must include a regression test.

### Running tests

```bash
cd backend

# All tests with coverage report
pytest --cov=app --cov-report=term-missing -v

# Single test file
pytest app/tests/test_review_api.py -v

# Single test by name
pytest -k "test_submit_returns_202" -v

# Stop after first failure
pytest -x
```

### Test categories

| File | What it tests |
|---|---|
| `test_review_api.py` | HTTP layer — status codes, headers, response shapes via `TestClient` |
| `test_services.py` | Service and utility functions in isolation — validation, static analysis, JSON parsing |
| `test_integration.py` | End-to-end flows — submit → retrieve → history → delete journeys |

### Test conventions

- Use the `test_client` fixture for standard tests; use `test_client_ollama_down` for degraded-mode tests
- Prefer `assert response.status_code == 202` over catching exceptions — failures are more readable
- Every test that touches the database starts with a clean slate (the `test_db` fixture deletes all rows in reverse FK order after each test)
- Do **not** mock the database — tests run against a real in-memory SQLite instance via `StaticPool`. We learned from past experience that mocked DB tests hide migration issues

### Writing new tests

```python
def test_submit_unsupported_language(test_client):
    resp = test_client.post(
        "/api/v1/reviews/submit",
        json={"code": "print('hello')", "language": "cobol"},
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "BAD_REQUEST"
    assert "cobol" in body["detail"]
```

---

## Pull request process

### Branch naming

```
feat/<short-description>        # new feature
fix/<issue-number>-<description> # bug fix referencing an issue
chore/<description>              # tooling, dependencies, docs
refactor/<description>           # code reorganisation with no behaviour change
```

Examples:

```
feat/export-markdown
fix/42-cached-flag-not-set-on-history
chore/upgrade-sqlalchemy-2.0.25
```

### Before opening a PR

Run this checklist locally:

```bash
# Backend
cd backend
black app --check --line-length 100      # format
flake8 app --max-line-length 100         # lint
mypy app --ignore-missing-imports        # types
pytest --cov=app --cov-fail-under=70     # tests + coverage

# Frontend
cd ../frontend
npm run type-check                       # TypeScript
```

All of these also run in CI (`test.yml`). A PR cannot be merged if any job fails.

### PR description template

```markdown
## What

<!-- One paragraph describing what changed and why -->

## How

<!-- Brief implementation notes for the reviewer (optional for small PRs) -->

## Testing

<!-- How you verified the change works -->
- [ ] New/updated unit tests pass
- [ ] Manually tested in the browser / with curl
- [ ] No regressions in existing tests

## Checklist
- [ ] `black` passes
- [ ] `flake8` passes
- [ ] `mypy` passes
- [ ] Coverage ≥ 70%
- [ ] Docs updated (if API or behaviour changed)
```

### Review process

1. Open a draft PR as soon as you have something to discuss, even if it is not ready
2. Request a review from at least one maintainer when the work is complete and CI is green
3. Address review comments with new commits — do not force-push during review (it hides the diff history)
4. Squash your commits before merging (the merge button is set to "squash and merge")

---

## Commit message format

We follow a simplified [Conventional Commits](https://www.conventionalcommits.org/) style.

```
<type>(<scope>): <subject>

[optional body]

[optional footer: Fixes #123]
```

### Types

| Type | When to use |
|---|---|
| `feat` | New feature visible to users or API consumers |
| `fix` | Bug fix |
| `perf` | Performance improvement |
| `refactor` | Internal restructure with no observable behaviour change |
| `test` | New or updated tests only |
| `chore` | Dependency bumps, tooling config, CI changes |
| `docs` | Documentation only |
| `style` | Formatting, whitespace (no logic change) |

### Subject line rules

- Imperative mood: "add caching" not "added caching" or "adds caching"
- No capital first letter
- No period at the end
- 72 characters maximum

### Examples

```
feat(api): add markdown export endpoint

Adds GET /api/v1/reviews/{id}/export?format=markdown that streams a
pre-rendered Markdown report. Uses the same buildMarkdown() helper
already present in the frontend.

Fixes #78
```

```
fix(review-service): set cached flag on history query results

When reviews were fetched via get_user_history, the cached field
always showed false because the in-memory assignment only happened
in submit_review. Moved the flag logic into _db_get_history.

Fixes #91
```

```
chore: upgrade fastapi to 0.109.0
```

```
test(api): add regression test for blank-code 400 response
```

---

## Reporting bugs

Open a [GitHub Issue](https://github.com/your-org/ai-review/issues) with:

1. **Steps to reproduce** — the exact request (curl command or minimal code) that triggers the problem
2. **Expected behaviour**
3. **Actual behaviour** — include the full error message and the `X-Request-ID` from the response header
4. **Environment** — OS, Docker version, Python version, browser (for UI bugs)

---

## Proposing new features

Open a GitHub Issue tagged `enhancement` **before** starting to code. Describe the use case and the proposed API/UI change. This avoids duplicated effort and ensures the design fits the project direction before significant work is invested.
