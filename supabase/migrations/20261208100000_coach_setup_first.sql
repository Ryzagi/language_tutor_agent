-- Onboarding asks for questions a day, his zone and his time before the first session (founder, 2026-12-08): the
-- first_session step is gone. A learner left there has his notebook, and perhaps a question of the old first session
-- still open; he goes on to questions a day, and once he picks his time he continues with that question or the next.
update coach.learner set onboarding_step = 'questions' where onboarding_step = 'first_session';

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
