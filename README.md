# MessageMind

MessageMind syncs selected iMessage texts from a Mac to Supabase. Its private Render web app supports search, texting insights, and AI answers with citations.

- [Set up or run Mac sync](docs/mac-sync.md)
- [Deploy and configure Render](docs/deployment.md)
- [Set up the Supabase database](sql/README.md)
- [Troubleshoot search and sync](docs/troubleshooting.md)
- [Frontend interface and browser checks](docs/frontend.md)
- [Research timing and AI-cost measurements](docs/performance.md)
- [Read the original setup notes and feature history](docs/project-history.md)

Supabase stores uploaded messages without end-to-end encryption. Review cloud access and retention before uploading private conversations.

## Repository layout

- [server/](server/README.md) groups the backend into API, AI, planning, retrieval, contacts, observability, and infrastructure packages.
- [web/](web/) contains the browser interface and assets.
- [mac/](mac/) contains sync, LaunchAgent setup, and maintenance scripts.
- [tests/](tests/README.md) mirrors the backend packages and includes Mac, web, SQL, and evaluation checks.
- [sql/](sql/) contains Supabase setup scripts and diagnostics.
