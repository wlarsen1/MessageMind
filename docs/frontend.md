# Frontend interface

The web app uses native ES modules, served through the Flask asset allowlist. There is no frontend build step or third-party browser dependency. `web/app.js` integrates authentication, the existing feature tabs, Insights and the read-only source viewer with the conversation modules.

- `web/chat/state.mjs` owns submitted turns in tab memory and builds the existing bounded follow-up payload. All turns remain visible; only the first and two most recent completed turns are sent as API context. Signed request state and up to six source GUID hints are preserved.
- `controller.mjs` owns requests, retry-in-place and contact/ranking/sender selection. Epoch-bound request tickets prevent a cleared or signed-out conversation from reappearing when an older request finishes.
- `view.mjs` owns one composer, pending/error states, suggestions, accessible announcements and incremental turn rendering. Updating one response preserves earlier expanded evidence.
- `answer.mjs` and `evidence.mjs` render plain text, per-turn citation links and collapsed source/search details. Contact selection stays visible when action is required. The source viewer still uses the authenticated read-only conversation endpoint.
- `scroll.mjs` owns message viewport geometry and question positioning. The composer has its own layout row rather than covering messages. Visual viewport changes accommodate smaller screens and keyboard resizing.
- `chat.css` contains conversation styles; `style.css` contains the application shell and the other features.

No question, answer, source body or transcript is persisted to browser storage. Existing storage remains limited to authentication and the selected feature tab. Reloading, signing out or starting a new conversation clears conversation state. Answers still arrive as a complete server response; this layout does not add token streaming.

## Verification

Run `node --test tests/*.mjs` for request/state, rendering, citation, retry, private-state clearing and navigation regressions. Python tests verify DOM structure and the static asset boundary. `python3 -m tests.preview_chat` serves the real frontend and security headers on loopback with fictional API fixtures only. The preview makes no Supabase/OpenAI requests and is never imported by the production app. It supports contact clarification, a first-attempt retry failure, a slow response and a long answer for browser checks.

Live acceptance after deployment remains separate from synthetic preview testing.
