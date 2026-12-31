"""The JSON interface of the phone app. It runs the flows the bot runs (``coach.flow``), so a learner may use both and
no learning rule is written twice, and answers with the state they leave.

What the app and the server say to each other is written down in ``app/src/api/types.ts``. ``app`` has the paths, the
session check and the refusals, ``bodies`` what may be sent, ``acts`` what each request does in the learner's
transaction, ``views`` how his state reads as JSON and ``limits`` how much one may ask for. ``dev`` runs the interface
alone, for trying the app on this machine."""
