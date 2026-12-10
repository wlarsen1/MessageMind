# Backend layout

| Package | Responsibility |
| --- | --- |
| `api/` | Flask application, HTTP endpoints, insights, semantic-search registration |
| `ai/` | Answer orchestration, model tools, verification, streaming delivery |
| `planning/` | Research plans, dates, signed request state, follow-up scope |
| `retrieval/` | Message queries, evidence, thread context, chronological and statistical routing |
| `contacts/` | Contact resolution and explicit aliases |
| `observability/` | Redacted search traces, latency, token usage and cost measurements |
| `infrastructure/` | Upstream time budgets and safe provider/database errors |

The repository-root `cloud_server.py` remains the Render/Gunicorn entry point.
It imports `server.api.cloud_server.app`; the start command is unchanged.
`api/cloud_server.py` resolves browser assets from the repository's `web/` folder.

This grouping preserves the existing dependencies and behavior. In particular,
legacy answer routes and the primary AI tool workflow remain available. It does
not introduce new API calls, settings, database migrations, or sync changes.

Tests use the corresponding package under `tests/`. See
[testing instructions](../tests/README.md) and [deployment](../docs/deployment.md).

## Answer components

`ai/ai_answers.py` registers the authenticated answer endpoint, validates consent
and request fields, and dispatches the primary tool workflow or compatibility
pipeline. `ai/legacy_answers.py` owns the older retrieval and exact-calculation
pipeline. `ai/evidence.py` formats bounded excerpts and validates citation IDs
without depending on Flask or the endpoint. Retrieval modules and model tools
import evidence helpers directly, rather than importing the HTTP route.
