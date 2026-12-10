# Frontend interface

The web app uses native ES modules, served through the Flask asset allowlist. There is no frontend build step or third-party browser dependency. `web/app.js` owns authentication, transport, feature navigation and wiring. `web/features/insights.mjs` owns statistics, advanced insights and contact comparisons; `web/features/conversation.mjs` owns the read-only source viewer. Each feature receives its authenticated request function and DOM helpers explicitly; Insights reads current sign-in state through a callback. Their clear/close methods invalidate in-flight results when a session ends.

- `web/chat/state.mjs` owns submitted turns in tab memory and builds the existing bounded follow-up payload. All turns remain visible; only the first and two most recent completed turns are sent as API context. Signed request state and up to six source GUID hints are preserved.
- `controller.mjs` owns requests, retry-in-place and contact/ranking/sender selection. Epoch- and attempt-bound request tickets prevent a cleared or signed-out conversation from reappearing when an older request finishes.
- `view.mjs` owns one composer, pending/error states, suggestions, accessible announcements and incremental turn rendering. Updating one response preserves earlier expanded evidence.
- `answer.mjs` and `evidence.mjs` render plain text, per-turn citation links and collapsed source/search details. Contact selection stays visible when action is required. The source viewer still uses the authenticated read-only conversation endpoint.
- `scroll.mjs` owns message viewport geometry and question positioning. The composer has its own layout row rather than covering messages. Visual viewport changes accommodate smaller screens and keyboard resizing.
- `chat.css` contains conversation styles; `style.css` contains the application shell and the other features.

No question, answer, source body or transcript is persisted to browser storage. Existing storage remains limited to authentication and the selected feature tab. Reloading, signing out or starting a new conversation clears conversation state. Research answers arrive as independently checked paragraphs. Exact calculations and older routes can still return one JSON response.

## Verification

Run `node --test tests/web/*.mjs` for request/state, rendering, citation, retry, private-state clearing and navigation regressions. Python tests verify DOM structure and the static asset boundary. `python3 -m tests.preview_chat` serves the real frontend and security headers on loopback with fictional API fixtures only. The preview makes no Supabase/OpenAI requests and is never imported by the production app. It supports contact clarification, a first-attempt retry failure, a slow response and a long answer for browser checks.

Live acceptance after deployment remains separate from synthetic preview testing.

## Verified paragraph delivery

The authenticated POST answer endpoint negotiates `text/event-stream` using the
Accept header; credentials stay in the Authorization header. Existing JSON callers
retain their response contract. Consent, identity selection, question and history
validation run before the stream begins.

`server/ai/answer_events.py` carries request-local progress and cancellation without
coupling research to HTTP. `message_agent.py` retains its whole-answer scope and
completeness review, then `paragraph_delivery.py` independently reviews up to five
paragraphs and applies the existing citation, population and absence proof gates.
Only accepted paragraphs and their cited sources leave the server. Published text
is immutable; first-introduced source ordering keeps citation numbers stable. This
is paragraph delivery after verification, not raw model-token streaming. AI checks
remain probabilistic and do not guarantee factual accuracy.

`answer_stream.py` owns a bounded queue, a two-producer limit per process,
keepalive comments and sanitized errors. Research retains its 100-second upstream
budget; the delivery deadline is 110 seconds. A disconnect stops later calls and
publications. An already-running upstream call may finish before cancellation is
observed (at most its existing 30-second request timeout); stopping does not undo
provider work or billing. Paragraph verification adds model requests and may
increase total latency and cost. There are no production typewriter delays.

`web/chat/transport.mjs` parses fragmented UTF-8 SSE, rejects missing source refs,
duplicate blocks and final rewrites, and falls back to JSON. Only the terminal
complete event supplies signed follow-up state. Stopped, failed and in-progress
answers never become follow-up history. Stop, clear and sign-out abort the fetch;
request tickets discard late events even when retrying the same turn. An interrupted
answer retains approved paragraphs with an explicit incomplete notice and retry.

Run the real-model synthetic acceptance suite with `--verified-paragraphs` in
`python3 -m tests.evaluation.run` (a disposable fixture database and private local
API key are required). CI runs offline cancellation, sanitization, immutable
paragraph, route negotiation and transport tests without an API key. Preview
latency is fictional test data only and is not part of production delivery.
