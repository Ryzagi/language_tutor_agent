-- An exercise may be sent to a learner again: a theme that ran out of new ones before he passed it brings back those he
-- did not get right (coach.store.stock). Until now the database refused a second row for one exercise. The index the
-- constraint kept is replaced by a plain one, which "was he sent this?" goes on using.
-- The constraint goes first: that takes the table's strongest lock at once. With the index first, a tap that had read
-- the table and was about to write would wait for the index, and dropping the constraint would wait for the tap.
alter table coach.sent drop constraint sent_learner_id_exercise_id_key;
create index sent_learner_exercise on coach.sent (learner_id, exercise_id, serial desc);
