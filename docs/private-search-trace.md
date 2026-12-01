# Private search trace

Primary Ask AI investigations now return a bounded `search_trace` to the existing
authenticated owner. Open **Search details → Private search trace** beneath an
answer. A failed streamed or JSON investigation also carries its trace; the chat
shows it with the retry message. Exact calculation routes and failures before the
investigation starts (authentication, consent, malformed input) have no trace.

The trace records:

- Interpreted message dates and event dates separately, with the browser timezone.
- Metadata name-matching attempts, resolved subjects, author/direct/group scope,
  message direction, and the evidence strategy. Duplicate groups retain separate
  stable chat IDs; unmatched names remain unmatched.
- Actual retrieval boundaries, whether topic words were used, matched counts and
  returned counts for each recorded search. These counts describe individual
  searches and may overlap; they are not a whole-history coverage percentage.
- Up to 36 retained message references with message IDs, stable chat IDs when
  available, conversation labels, timestamps, direction, context-only status and
  whether they were cited. Retained references are the bounded evidence supplied
  for research, not every database row scanned or every matching message.
- Bounded processing steps, rejected tool results/scope changes, citation-check
  counts, and the last phase reached on a failed request. A completed database call
  is not proof that its result passed subsequent validation. A completed model
  call is not proof that its answer was correct.

An incorrect date can therefore be distinguished from an unmatched contact, empty
retrieval, an unrelated thread, or a verification failure without saving message
bodies. Dates reflect the selected plan; a trace is diagnostic evidence, not a
claim that the plan matches the question. It does not repair search automatically.

## Privacy and lifecycle

The trace is request-local and returned through the same owner-authenticated,
consent-checked, `Cache-Control: no-store` response as the answer. There is no new
endpoint, database table, file export, analytics service or server-side trace store.
Private metadata stays out of the existing content-free performance logs. The
browser keeps it only in tab memory; clearing the chat/signing out removes it, and
retry discards the previous attempt's trace. Follow-up payloads whitelist their
existing question/source/signed-state fields and never include traces.

Message bodies, link-preview titles, topic query text, contact addresses, selection
keys, provider messages, exception text, API keys and raw tool arguments are not
copied into the trace. Identity references, saved names and IDs remain private
metadata: do not publish screenshots of the expanded trace without reviewing them.
Bounds: 64 processing events, 16 matching attempts (up to eight candidates each),
48 coverage records, 36 evidence references, and four selected subjects. Truncation
is explicit. A disconnected/stopped request cannot deliver a terminal trace; only
already verified paragraphs remain visible. This feature does not add AI calls.

## Verification

Offline tests cover the moving example's same-thread references and dates,
duplicate-name group IDs, planning/database failures, streaming error delivery,
literal rendering, excluded private fields, request isolation and bounds, retry
cleanup, and exclusion from follow-up history. The existing browser fixture can
preview the collapsed disclosure without real messages or a paid API call:
`python3 -m tests.preview_chat` (loopback port 8765).
