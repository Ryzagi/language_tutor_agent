-- A sentence to build may be heard in place of read in Russian (2026-12-26). This migration adds one column that may be
-- null and one table, so the code running when it is applied reads and writes as before.

-- Whether he builds the sentence from a recording: null for a question that never was one to hear, true for one that is,
-- false for one that was until he could not listen, or his Telegram takes no voice messages; it then shows the Russian.
alter table coach.sent add column heard boolean;

-- Telegram's own copy of a recording, by the recording's path in the storage bucket: Telegram fetches a recording from
-- the bucket once, and every later message sends this copy, so the storage's traffic does not grow with the learners.
create table coach.recording (
  path        text primary key,
  tg_file_id  text not null,
  stored_at   timestamptz not null default now()
);

alter table coach.recording enable row level security;
-- Supabase's defaults grant new tables to the API roles: no table or sequence of coach is theirs.
revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
