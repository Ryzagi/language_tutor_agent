"""Learners' own topics in the store: whether a learner is still to be told that his topic was rejected.

The night's screening stores a topic's verdict in ``coach.topic``; ``coach.topic_notice`` records, once per learner and
topic, that he was told it was rejected."""

from coach.content.topics import topic_key
from coach.store.learners import LearnerTx

CUSTOM = "custom"  # the interest of his own topic among his interests (as onboarding stores it)

# The topic's text when it is rejected and he was not told yet; the insert marks him told, in the same statement.
_UNTOLD = """
with rejected as (
  select key, text from coach.topic where key = %(key)s and verdict = 'rejected'
), told as (
  insert into coach.topic_notice (learner_id, topic_key, at)
  select %(learner)s, key, %(now)s from rejected
  on conflict do nothing
  returning topic_key
)
select rejected.text from rejected join told on told.topic_key = rejected.key
"""


async def untold_rejection(tx: LearnerTx) -> str | None:
    """The text of his own topic, as the prompts quote it, when the screening rejected it and he was not told so yet;
    he is then marked told, at ``tx.now``. None when his own topic is not among his interests, has no key, is not
    rejected (screened ok or not screened yet), or he was told before."""
    learner = tx.learner
    key = topic_key(learner.custom_interest)
    if key is None or CUSTOM not in learner.interests:
        return None
    row = await (await tx.conn.execute(_UNTOLD, {"key": key, "learner": learner.id, "now": tx.now})).fetchone()
    return None if row is None else str(row["text"])
