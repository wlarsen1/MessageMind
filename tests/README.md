# Tests

Run from the repository root:

```sh
python3 -m compileall -q server mac tests cloud_server.py
python3 -m unittest discover -s tests -t . -v
node --test tests/web/*.mjs
```

The explicit top-level directory (`-t .`) imports tests as `tests.<package>`.
This avoids shadowing the production `mac` package with `tests/mac`.
Python tests are grouped like `server/`: `api`, `ai`, `planning`, `retrieval`,
`contacts`, `observability`, and `infrastructure`. `mac/` tests the Mac sync tools;
`web/` contains Python asset checks and JavaScript browser-behavior checks.

For one component, use its qualified module, for example:

```sh
python3 -m unittest tests.retrieval.test_chronological_router
```

`evaluation/` contains the synthetic corpus, evaluation contracts, and optional
model pilots. See [evaluation instructions](evaluation/README.md). The ordinary
unit suite uses mocks and makes no paid OpenAI requests. SQL regressions in `sql/`
run through the disposable PostgreSQL fixture in GitHub Actions. Use the same
commands above locally as CI; moving a test must not remove it from discovery.
