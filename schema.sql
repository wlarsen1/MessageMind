-- Apply in Supabase SQL Editor. Run on a private test project first.
create table if not exists public.messages (
  guid text primary key,
  apple_id bigint,
  timestamp timestamptz not null,
  direction text not null,
  sender text,
  contact_name text,
  conversation text,
  chat_kind text check (chat_kind is null or chat_kind in ('direct','group','unknown')),
  body text not null
);
create index if not exists messages_timestamp_idx on public.messages(timestamp desc);
create index if not exists messages_sender_idx on public.messages(sender);
alter table public.messages enable row level security;
revoke all on public.messages from anon, authenticated;
-- Do not create client-facing policies. Cloud server alone uses the secret key.
