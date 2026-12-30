# Daily summary coverage and remaining conversations

Global daily recaps previously used the investigator's normal message pages.
A count could cover 59 messages while the content summary covered only a busy
contact in one page. The scoped conversation-history sampler did not apply to
global requests. Follow-ups also had no trusted record of which chats had been
covered, allowing “other people” to lose the day or repeat the original contact.

For global, single-day summary requests, evidence strategy selection now chooses
`daily_overview`. The server pages the day before the investigator answers,
preserving the validated local day and direction. It scans up to 240 messages in
12-message pages; on larger days it checks bounded pages at both chronological
ends and reports partial discovery. No database migration is required.

Evidence selection allocates slots across stable chat IDs before adding depth to
busy chats. It supplies at most 24 message records within the existing 32,000
character evidence limit. Same-named threads remain separate; records missing
stable chat IDs are never merged by their label. A whole-summary review checks
the conversation list. If verified citations omit a retrieved conversation, one
coverage repair is allowed before streaming. Final coverage reports how many
conversations actually received citations, so bounded retrieval or rejected
paragraphs cannot silently become a complete-history claim. The existing answer
format still limits the response to five insights; chats can share an insight
while retaining their own citations.

`daily_remaining` represents a continuation about other people/conversations.
The server retains the earlier concrete day when no replacement is supplied and
excludes conversation keys accumulated from verified output citations. Coverage
keys are 128-bit SHA-256 prefixes derived from stable thread IDs (or message IDs
when a thread ID is missing), not display names, assistant prose, or bodies.
At most 64 keys are retained in the existing signed, expiring request state. The
normal turn, timezone and signature checks remain enforced. A new explicit day
or unrelated question clears this carry-over. For older signed plans, cited
message hints are checked against database metadata within that day before their
thread IDs can be excluded. Unknown or out-of-window hints cannot supply a key.

Excluded threads cannot re-enter the evidence store through search/context or
restored history. Aggregate model tools that cannot apply these exclusions are
rejected; the server supplies eligible counts only when discovery is complete.
No question wording, message body, or previous answer can invent a saved identity.

Search details distinguish discovery of the day's conversations from reading all
their content. Busy-day limits, evidence limits, and truncated bodies remain
partial coverage. There is no new generic warning line under the answer.

Offline checks cover 59 messages dominated by one contact, quiet contacts,
same-named groups, local midnight boundaries, direction, a bounded busy-day scan,
truncated content, signed-state limits, legacy citation metadata, an explicit new
day, unrelated questions, one coverage repair, and streamed completion. Synthetic
GPT-4.1 acceptance checks on December 29, 2026 covered all four threads in the
initial summary, then retained December 28 and excluded the earlier Payton thread
on “what about messages with other people.” Those two nonstreaming checks cost an
estimated $0.052998 using reported tokens and the existing versioned rates. They
used no private messages and are not a guarantee of coverage in a particular
user's synchronized history.

The streamed acceptance check also retained all four conversations through the
paragraph verifier, explicitly distinguishing the two Friends groups. It cost an
estimated $0.076558 (11 model calls). Total paid acceptance testing for this change
was $0.129556. Streaming costs differ from a single JSON response because each
published paragraph is independently checked.
