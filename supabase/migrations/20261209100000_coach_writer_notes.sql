-- A theme's writer notes (plan 3A, Task 3): what an exercise on the theme tests and the mistakes Russian speakers make
-- there, drafted by the AI before it writes exercises, and the audit's doubts about them. Both are null until written;
-- notes_at is when the notes or their doubts were last written. A content load leaves all three as they are.
alter table coach.theme
  add column notes jsonb,
  add column doubts jsonb,
  add column notes_at timestamptz;

-- A tag's origin: 'load' for a tag a content load named, 'notes' for a new tag a theme's notes brought into the map.
-- A load replaces only its own tags; a 'notes' tag stays while its theme is live and no load names the same tag.
alter table coach.tag add column origin text not null default 'load';

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
