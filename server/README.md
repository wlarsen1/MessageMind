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
