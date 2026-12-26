-- A question may ask for the sentence to be built from word buttons in place of picked from options (2026-12-26). The
-- buttons he has tapped, in their order: null for a question with options, empty for one he has not begun to build. It
-- lives here and not in the bot's memory, so that a deploy between two taps loses nothing.
alter table coach.sent add column built smallint[];
