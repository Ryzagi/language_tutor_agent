-- Rule cards become structured (formatting task A): a summary, an optional pattern, 2 to 4 examples and an optional
-- trap. A card stored as text becomes the summary of a card with no examples until the next content load.
alter table coach.theme
  alter column rule_card_ru type jsonb
  using jsonb_build_object('summary', rule_card_ru, 'pattern', null, 'examples', '[]'::jsonb, 'trap', null);

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
