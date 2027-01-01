# Pocket coach

## What this is

The pocket coach is a Telegram bot that teaches the grammar and usage of English, and of any other language it holds a
course of, to Russian speakers, a few short questions a day. It has two parts: a pure-Python rules engine
(`src/coach/engine/`), which decides what the learner sees and keeps his notebook, and the bot shell around it (aiogram
3, FastAPI, psycopg 3 and Postgres), which talks to Telegram, stores the learners and sends the day's notifications. The
design lives in `docs/superpowers/specs/`.

A new learner's `/start` walks him through onboarding in this order: the greeting, the language he learns (English, and
Spanish and Chinese once the stored content holds live themes of them; the others are shown as coming soon, and each tap
on one is logged as a `language_wanted` event), the topics of his sentences (the games behind one button), his level
(from zero, a level he names, or a level test of ten questions on his topics, below), then the setup: how many
questions a day, his time zone and his daily time. Picking the time ends onboarding: the closing message, then his first
session at once (the rule card of his first theme and the first of three questions). No question is sent before that.

Later he may change the language he learns in his profile. Each language keeps its own notebook (level, themes,
reviews): the one in use stands in `coach.notebook`, the others wait in `coach.shelved_notebook`. The days, the streak,
the number of questions a day, the interests, the friends and the words are his in every language
(`src/coach/engine/courses.py`).

## Requirements

- Python 3.11 or later.
- [`uv`](https://docs.astral.sh/uv/).
- The Postgres server binaries `initdb` and `pg_ctl` on `PATH`, version 14 or later (for example Homebrew
  `postgresql@14`).

Development needs no Docker; the image (below) is for running the bot on a server.

## Settings

The entry points read these variables through `Settings.from_env`:

| Variable | What it holds | Required |
|---|---|---|
| `COACH_BOT_TOKEN` | The Telegram bot token from BotFather. | Yes |
| `COACH_DATABASE_URL` | The Postgres connection string. | Yes |
| `COACH_WEBHOOK_URL` | The public HTTPS address Telegram sends updates to. | Web process (`python -m coach.web.app`): both or neither |
| `COACH_WEBHOOK_SECRET` | The secret Telegram sends back with every update: 1 to 256 characters from `A-Z a-z 0-9 _ -`. | Web process: both or neither |
| `COACH_ADMIN_CHAT_ID` | The founder's chat: it gets the week's numbers every Monday from 07:00 UTC, and `/numbers` typed there gives them at any time. | No. Without it neither exists |
| `COACH_ADMIN_IDS` | The Telegram user ids, separated by commas, of those who may send every learner an announcement: `/notify <text>` shows them a preview, and its button sends it. | No. Without it the command does not exist |
| `COACH_BETA_LIMIT` | The closed-beta limit. Once that many learners exist, `/start` refuses new users. | No, default 200 |
| `COACH_OPENAI_CONTENT_KEY` | The OpenAI API key of the content project, the one the exercise writer spends from. | No. Needed by the pilot, the calibration, the night's writing and learners' questions to the coach |
| `COACH_AI_WRITER_MODEL` | The OpenAI model that drafts a theme's notes and writes the exercises. | No, default `gpt-5.4` |
| `COACH_AI_CHECKER_MODEL` | The OpenAI model for every other step: it audits the notes, screens a learner's own topic and checks each exercise. | No, default `gpt-5.4` |
| `COACH_AI_WRITE_EFFORT` | The reasoning effort the writer model writes each exercise at, one the installed OpenAI SDK knows, such as `low`, `medium` or `high`. The pilot's `--write-effort` wins over it. | No, default `medium` |
| `COACH_NIGHT_TOKENS` | The night's limit in tokens for the writer model's pool (a whole number). With one model for writing and checking, the limit of every call of the night. | No, default 0: the night's writing is off |
| `COACH_NIGHT_CHECK_TOKENS` | The night's limit in tokens for the checker model's pool, when the checker is another model than the writer (a whole number); not used with one model. | No, default 0: with two models the night's writing is off |
| `COACH_ASK_TOKENS` | The tokens all learners' questions to the coach may use together in one UTC day (a whole number). | No, default 0: questions to the coach are off |
| `COACH_ASK_PER_DAY` | The questions one learner may ask in one of his days (a whole number). | No, default 3; 0: questions to the coach are off |
| `COACH_AI_ASK_MODEL` | The OpenAI model that answers learners' questions. | No, default `gpt-5.4-mini` |
| `COACH_POSTHOG_KEY` | The PostHog project token (it starts with `phc_`) the worker sends the learners' events with. | No. Without it nothing is sent to PostHog |
| `COACH_POSTHOG_HOST` | PostHog's address for events: EU Cloud's, or `https://us.i.posthog.com` for a project in the US. | No, default `https://eu.i.posthog.com` |
| `COACH_AUDIO_URL` | The public address of the storage bucket with the recordings (Supabase: `https://<project-ref>.supabase.co/storage/v1/object/public/recordings`). Telegram fetches each recording from it once. | No. Without it nobody is asked to listen: those questions are asked in Russian |
| `COACH_APP_LIMIT` | How many learners without Telegram may learn at the same time: the phone app's interface (below). 0 lets in only learners of the bot, with a code. | No. Without it the interface does not exist |
| `COACH_APP_MIN_VERSION` | The oldest version of the app that is not asked to update. | No, default `0.1.0` |
| `COACH_CONTACT` | Where people write about their data: an e-mail address, a Telegram name such as `@name`, or the `https://` address of a page. It stands on the page `/privacy`, which both app stores ask for. | No. Without it the page does not exist |
| `COACH_HIDE_GAME_NAMES` | Where the names of games, of their heroes and of their players are hidden: `app` in the phone app alone, `all` in the bot too ("The names of games", below). Any other word hides them everywhere. | No. Without it they are shown |

With both webhook variables set, the web process receives Telegram's updates by webhook; with neither, it takes them
by long polling. One without the other stops it at start-up with an error naming the one missing.

The entry points also read a `.env` file in the working directory; a variable set in the environment wins over the
same one in `.env`. `.env` is never committed. The application never reads `DATABASE_URL`: it reads only
`COACH_DATABASE_URL`.

## Run it locally

```bash
uv sync
PYTHONPATH=src uv run python -m coach.devdb up          # a local cluster in .devdb/ with the migrations; prints the DSN
export COACH_DATABASE_URL='<the DSN it printed>'
export COACH_BOT_TOKEN='<your development bot token>'
PYTHONPATH=src uv run python -m coach.content.load --demo    # the demo pack, for a try-out in Telegram
PYTHONPATH=src uv run python -m coach.bot.poll          # long polling, and sends what the worker queues; removes the development bot's webhook first
PYTHONPATH=src uv run python -m coach.worker.main       # second terminal: days, notifications, reminders
PYTHONPATH=src uv run python -m coach.devdb down        # stop the cluster
```

## A development bot

In Telegram, open BotFather, send `/newbot`, and give it a name and a username ending in `bot`; the reply holds the
token. Always use a separate development bot. Telegram gives each update to one reader only, so two processes polling
the same bot take updates from each other (Telegram answers one of them with a conflict error), and `coach.bot.poll`
deletes the bot's webhook: running it with the production token would take the production bot's updates or cut its
webhook off.

## Content

The loader takes exactly one of two packs. Both hold the same 26 themes from A0 to C2, with the same map and rule cards.

- `--demo` loads the demo pack (`src/coach/content/demo_data/`): 24 realistic exercises for every theme, 20 by its
  writers and four from the starter files (two set in Marvel Rivals, two in chatting online), and three placement
  questions for every theme below C2. Use it to try the bot in Telegram. `tests/shell/test_demo.py` checks the rules
  every exercise keeps, so run it after editing the pack.
- `python -m coach.content.load --fixture` loads synthetic content for the tests. Every exercise names its theme and
  shows which option is right, so any path can be walked by hand, and its texts hold `<`, `>` and `&`, so a screen that
  forgets to escape them fails its test. It is not for learners.

Real content comes with plan 3. Loading a pack retires every theme it does not hold and hides every exercise it leaves
out. The loader refuses any database host other than `127.0.0.1` or `localhost` unless it is given `--allow-remote`.

### Courses of other languages

One stored content holds the themes of every language, and each learner works on the map of the language he learns
alone. The languages are declared in `src/coach/content/languages.py`, each with a thousand of its own for the orders
of its themes. A course is a pack of JSON files under `src/coach/content/packs/<lang>/`, read by
`src/coach/content/packs.py`; its files number their themes from 1. `--demo` stores English and every pack with a live
theme in one load and prints a line for each language.

```bash
PYTHONPATH=src uv run python -m coach.content.packs --check es          # every mechanical rule of the Spanish pack
PYTHONPATH=src uv run python -m coach.content.packs --check FILE.json   # the same for one theme's stock
```

- A course may end early. Nobody is placed, tested or moved above the last level it has live themes of.
- **Before the first load that holds another language than English**, the code that knows several languages must run in
  every process, the web process and the worker: older code puts the new themes on every learner's map.
- **After such a load the code is never rolled back past that change**: older code would give learners of English
  Spanish or Chinese themes, or fail. A fault found then is fixed by a new commit, not by a rollback.
- The loader refuses three things before anything is written, and says what is wrong:
  - a pack with any fault, in its map or in its stock, the same ones `--check` reports;
  - a load, `--fixture` too, that would leave no live theme of a language the stored content teaches now. If that is
    meant, name the language: `--drop-language es` (it may be given again for another). While a language is out, its
    learners keep their progress and their days stand still; they are told that the course is being updated;
  - a pack that gives a stored exercise another key. Keys are counted in the order of the stock files' names without
    `.json`, so more exercises of a theme go at the end of its file, or into a file whose name sorts after it (`a0-2.json`
    after `a0.json`, but `a0-10.json` before `a0-2.json`). An exercise mended in its place keeps its key.
- For English only, for now: the pilot, the calibration, the night's writing, hand-written notes, a topic of the
  learner's own and the offer of English explanations.

## Hand-written notes

`python -m coach.content.notes_load` stores a hand-written notes file as the writer notes of the themes it names.

```bash
PYTHONPATH=src uv run python -m coach.content.notes_load --file notes.json --dry-run   # what a load would do
PYTHONPATH=src uv run python -m coach.content.notes_load --file notes.json
```

- The file is a JSON list with an object for each theme, in the shape of the map's cards: `id`, `notes` (`tests`,
  `mistakes`, `contrast`, `both_fine`) and, for a theme that is not grammar, `type`. Each mistake gives its `tag`, its
  `family` (one of the fifteen `FAMILIES` of `src/coach/content/model.py`), its `owner` (`"this"`, or the id of the
  theme whose tag it is), its texts and, when it is not in the main slot, its `slot`. A rule card, titles, a level and
  `doubts` in the file are for people and are not read: a `TAKES OVER` line in `doubts` moves no tag.
- The notes are stored as settled (audited, with no doubt standing), so the pilot writes from them as they are and
  never drafts them again. A theme's notes hold 2 to 8 mistakes. The mistakes one exercise may offer together share a
  slot, and at least one slot holds two or more.
- A tag whose owner is `"this"` is new unless the map holds it, and then the map must give it to this theme. A tag
  whose owner is another theme must be that theme's in the map, or a new tag of a theme before it in the file, in map
  order. A tag keeps its family.
- All or nothing: a theme the database does not hold or has retired, an unknown family, a tag whose owner or family
  is not the map's, or notes the store refuses: the whole file is refused, nothing is written, and the line on stderr
  names the theme and the field.
- Loading the same file again says `unchanged` for every theme and writes nothing. `--dry-run` does the whole load and
  rolls it back.
- It refuses any database host other than `127.0.0.1` or `localhost` unless it is given `--allow-remote`, before it
  connects. Exit codes: 0, loaded; 1, a missing setting, or a file it cannot read or refuses; 2, another machine's
  database without `--allow-remote`.
- A later `python -m coach.content.load` keeps the notes and the tags they brought into the map.

## Writing exercises with AI (the pilot)

`python -m coach.pipeline.pilot` writes exercises with OpenAI's models for the themes it is given, one theme after
another. A theme's writer notes are settled first, with no step of yours: the writer model drafts them when the theme
has none, the checker model audits them, the writer model revises them from the audit's doubts and the checker audits
them again, at most twice, and a mistake the audit still doubts is then left out. Only then are the notes stored, with
the doubts that stand, which are kept for you to read. Then `--per-theme` exercises are ordered on the theme, and the
writer writes each order, up to three attempts, `--parallel` orders at a time. Every attempt passes free checks, then
the checker's paid checks, in this order: the sense check first (does the sentence make sense by itself, with nothing
there only to force the answer or to name the topic), then its blind solve, its judgement of each wrong option, its
reading of the explanations and a safety check. An exercise that passes them all joins the stock the bot serves at
once; an order whose three attempts failed is flagged, and so is an order the writer answered "unfit" (its mistakes
cannot all be wrong in one natural sentence), after that one call.

```bash
PYTHONPATH=src uv run python -m coach.pipeline.pilot --themes a2-past-simple,a2-comparatives --per-theme 10 \
  --max-tokens 250000 --max-usd 5 --run a2-first --interests general,tech --second-checker gpt-5.4-mini
```

- **It spends real money** on the OpenAI account of `COACH_OPENAI_CONTENT_KEY`. With `--max-usd X` (a positive amount
  with at most two decimals) it starts no call once the command has spent X USD, so it goes past that limit by at most
  the calls already in flight. With `--max-tokens N` (a positive whole number) it starts no call that could take the
  command's calls past N tokens (see the next point). Given both, whichever stops a call first stops the run. Without
  either it says so on stderr and runs until the OpenAI project's own limit stops it. Every call is counted at the
  list price in `src/coach/ai/prices.py` and stored in the database under the run's name; a model without a price
  there is refused before any call.
- `--max-tokens` counts the input and output tokens of every call OpenAI billed, a refused or cut-off answer too. The
  output tokens hold the model's reasoning, and a cached input token counts once, as an input token. Before each call
  the command keeps free the most a call of its step is expected to use, its reserve (`RESERVE` in
  `src/coach/ai/meter.py`: 16,000 tokens for a writer call or a notes draft, 10,000 for an audit, 5,000 for the
  explanation check, 4,000 for the sense check, a blind solve call or the safety check, 3,000 for a pairwise call), and
  the calls in flight hold theirs until they end: a call starts only when the tokens used, the reserves held and its
  own reserve together stay within N. So the run stops up to one writer call short of N, and passes N only when a call
  uses more than its reserve, by what it used beyond it, `--parallel` or not.
- `--max-usd` and `--max-tokens` count what one command spends, so running the command again may spend that much
  again.
- A run stopped at `--max-usd` or `--max-tokens` (the line on stderr says which), or because OpenAI answers that the
  quota is used up, ends with exit code 3 and still prints its report; **the same command continues it**. What was
  finished is never paid for again, but the attempts in flight when it stopped (up to `--parallel` of them) are paid
  for again. An error from OpenAI that is no stop (a refused key, the service down) ends it with exit code 1, the
  report still written; once that is mended, the same command continues the run too. A stop or an error while a
  theme's notes are being settled stores nothing of them, so the next run starts that theme's notes again and pays for
  them again.
- `--write-effort EFFORT` is the reasoning effort the writer model writes each exercise at, and wins over
  `COACH_AI_WRITE_EFFORT`; without either it is `medium`. It must be one the installed OpenAI SDK knows, such as
  `low`, `medium` or `high`, or the command is refused before any call; a value the SDK lists but the model itself
  refuses fails at the first write call, after the notes were paid for. Writing is most of a run's cost, as the model
  reasons at length before each exercise: a lower effort costs less, and the reports of two runs that differ only in
  it show what the thinking buys. Drafting and auditing the notes, and every check, keep their own effort.
- Settling a theme's notes takes at most a draft, three audits and two revisions, a call each; a draft or a revision
  whose answer is faulty is asked for once more. Notes already stored are not settled again, except notes whose audit
  never ran and notes stored with a doubt about one of their mistakes (as notes stored before runs settled notes may
  be), which are settled once.
- When the audit still doubts so many mistakes that fewer than two would be left, the notes are stored whole with a
  doubt that says so, and no exercise is written from them: the theme is skipped, with a warning, by every run until a
  content load takes away a tag the notes name and they are drafted again.
- `--notes-only` settles the themes' notes and writes no exercise: the cheap first look.
- `--run NAME` (default `pilot`; lowercase letters, digits and hyphens, at most 30 characters, as it becomes part of
  the exercises' keys, and not beginning with `night-`, which names the nights' runs) names the run, and **the same
  name continues a run**: each theme's orders are planned once.
  Never run the same run name twice at the same time. Cost is recorded per run, not per theme, so to compare levels,
  run one level per run name.
- `--second-checker MODEL`, once the run has finished, has a second model blind-solve every exercise the run accepted,
  through a client of its own: what the same model checking its own writing misses. It must be another model than the
  writer's and the checker's, and it spends from what is left of `--max-usd` and of `--max-tokens`.
- The report is printed on stdout and written as JSON to `--report` (default `pilot-<run>.json` in the working
  directory, which git ignores): the writer's reasoning effort in this command (`write_effort`), what became of the
  orders and what failed the attempts, in a table by theme and another by exercise kind, the tokens and cost of every
  step, and the cost in three parts (notes, writing and checking, the second checker). The effort is the command's
  own, so a run continued at another effort reports the last one. `cost_per_accepted` is the cost of writing and
  checking alone, shared among the accepted exercises: the notes' cost (drafting, auditing and revising the themes'
  notes) is paid for a theme, not for an exercise, and the second checker runs only in the pilot. Every cost is an
  upper estimate: cached input tokens are counted at the full input price, though OpenAI bills them for less.
- It writes to the database of `COACH_DATABASE_URL` and refuses any host other than `127.0.0.1` or `localhost` unless
  it is given `--allow-remote`. It reads its settings as the other entry points do, so `COACH_BOT_TOKEN` must be set
  too, though it sends nothing to Telegram.
- A later `python -m coach.content.load` leaves the pilot's exercises and the themes' notes alone: a load replaces and
  hides only the exercises it loaded itself.
- Exit codes: 0, everything finished; 1, a setting is missing or OpenAI answered with an error; 2, refused before any
  call, with one line and no report (a flag it cannot read, another machine's database, a model without a price, a
  reasoning effort the SDK does not know, a second checker that is the writer or the checker, a `--report` whose folder
  does not exist, a theme or an interest it does not know), or a second checker refused once the run has finished
  because it wrote or checked this run before, with the run's report written; 3, stopped at `--max-usd`, at
  `--max-tokens` or by OpenAI's quota. Any other error ends it with its traceback and no report; what the run stored
  stays, and the same command continues it.

## Calibrating a checker model

`python -m coach.pipeline.calibrate` asks a checker model the paid checks (sense, solve, pairwise, explain, safety)
over exercises whose verdict is known, so that you can decide, check by check, whether a smaller model can take the
place of the one that checks today.

```bash
PYTHONPATH=src uv run python -m coach.pipeline.calibrate --checker gpt-5.4-mini --good 20 --max-tokens 200000
```

- **It spends real tokens** on the OpenAI account of `COACH_OPENAI_CONTENT_KEY`, every call asking `--checker MODEL`;
  without `--checker` it does nothing. With `--max-tokens N` it starts no call that could take its calls past N
  tokens, input and output, keeping free each call's reserve as the pilot does; without it, it says so on stderr and
  only the OpenAI project's own limit stops it. Its tokens count against the free pool of MODEL's kind for the day,
  the same pool a writing night's checks draw on.
- The good set: `--good N` (default 20) hand-checked exercises of the stock, the live ones a content load stored, one
  of each level in turn from A0 up, picked by a fixed seed, so that two calibrations ask about the same ones. Every
  check should pass them. The bad set: every stored draft a paid check failed, asked again of that check alone, which
  should fail it again, and every exercise the pipeline stored that is hidden now (only a person hides one), asked of
  every check, some of which should fail it. A draft failed by a refusal or by the free checks is left out. The two
  sets are asked about in turn, so a calibration stopped at its limit still has both.
- It prints a table with a line for each check: the good ones it passed out of those it ran on, the bad ones it
  caught again out of the drafts that check failed before, the items it could not run on (the explanation check needs
  the theme's notes to hold the exercise's mistakes) and its tokens; then how many hidden exercises some check caught;
  then every disagreement with what is known (a good exercise a check failed, with the model's reason; a draft its
  check now passes, with what the stored verdict said; a hidden exercise every check passed); then what could not run.
- It writes nothing but the spend of its calls, stored under the run name `calibrate` with the model's name, and it
  reads the database of `COACH_DATABASE_URL`, refusing any host other than `127.0.0.1` or `localhost` unless it is
  given `--allow-remote`. `COACH_BOT_TOKEN` must be set too, as for the other entry points.
- Exit codes: 0, every item was asked about; 1, a setting is missing or OpenAI answered with an error, what was found
  so far still printed; 2, refused before any call (a flag it cannot read, no `--checker`, another machine's
  database, a model without a price in `src/coach/ai/prices.py`); 3, stopped at `--max-tokens` or by OpenAI's quota,
  what was found so far still printed.

## Writing each night for learners' own topics

A learner may type a topic of his own ("Своя тема"). Each night the worker (`python -m coach.worker.main`) has OpenAI
write exercises set in those topics, and in nothing else: the built-in interests are served from the stock and never
written at night. The code is `src/coach/pipeline/night.py`.

- **It is off unless you turn it on**: `COACH_OPENAI_CONTENT_KEY` set and `COACH_NIGHT_TOKENS` above 0, and, when
  `COACH_AI_CHECKER_MODEL` names another model than `COACH_AI_WRITER_MODEL`, `COACH_NIGHT_CHECK_TOKENS` above 0 too.
  Off, the worker builds no OpenAI client and reads and writes nothing for the night; it logs one line that says why.
  A model without a price in `src/coach/ai/prices.py`, or a `COACH_AI_WRITE_EFFORT` the SDK does not know, keeps it off
  too.
- **Two pools of tokens.** OpenAI gives the content project two free pools a day, renewed at 00:00 UTC: one for the
  large models (such as `gpt-5.4`), one far larger for the small ones (such as `gpt-5.4-mini`). The writer's calls
  draw on the writer model's pool, limited by `COACH_NIGHT_TOKENS`; the screening and the checks draw on the checker
  model's, limited by `COACH_NIGHT_CHECK_TOKENS`. With one model for both, every call counts against
  `COACH_NIGHT_TOKENS` and the second setting is not used (so its 0 does not turn the night off). No call starts that
  could cross its pool's limit (each call keeps its reserve free, as the pilot's `--max-tokens` does), and no attempt
  (a writer's draft with all its checks) starts unless both pools can pay for every call it may make; the attempt then
  holds those reserves to its end, so no check is refused once its draft was paid for. The OpenAI project's own limit
  stays the real stop. Keep the checks on the writer's model until the calibration (above) has shown that a small one
  catches what it catches. The night's client makes no retry and waits at most 300 seconds for a writer's answer and
  180 for a check's, so a hung call is not sent again unseen.
- **When.** The worker starts the night at 00:10 UTC or after, once per UTC date, beside its ticks, which it never
  stops. The night of a date is the run `night-YYYYMMDD`: its orders, attempts and spend are stored under that name,
  and `coach.night_run` holds its lease, how it ended and its report. One process writes at a time: another start
  while the lease holds does nothing, and once a lease has lapsed (15 minutes after the last call or order of a
  process that stopped, as in a deploy) the next start takes it over. A start the same night reads back what the
  night has spent, by pool, so it spends only what is left, and goes on with the open order from its last attempt.
- **For whom.** Learners past onboarding, not blocked, with their own topic among their interests, who answered at
  least once in the last 3 days. Learners whose topics are the same once case, spaces and end punctuation are set
  aside share one topic, and its exercises. Each topic is screened once, by the checker model, before its first order:
  a rejected topic (such as gambling, politics, a private person, or instructions to the model) gets no exercise, and
  the learner is told once, in his own spelling. A learner's text reaches a prompt only cleaned and quoted as data, at
  most 40 characters. When the last learner who has a topic deletes his data, the topic keeps its key (its exercises
  are stored under it) and its verdict, but loses what he typed, until someone types it again.
- **What.** Orders go one at a time to the pair of topic and active theme with the least unseen stock (the fewest
  exercises one of its learners has not seen, plus the pair's orders that failed tonight); a pair with 10 gets none,
  and no pair gets more than 3 orders a night. The theme must be live, with writer notes and no `UNSETTLED` doubt: the
  night never drafts or audits notes. The writer may answer that an order is unfit (the topic does not fit, or its
  mistakes cannot all be wrong in one natural sentence): that order is closed as `unfit` after that one call, and a
  pair with two unfit orders gets no more. A pair whose last 3 orders, over all nights, all closed without an exercise
  gets none for 7 days after the last of them. Whatever the topic, the writer is told not to bring in current
  politics, war, religion, gambling, alcohol or drugs, and the safety check holds it to that. An accepted exercise
  joins the stock at once, with the topic's key as its interest, and is served only to learners whose topic has that
  key, on their topic's turn. A learner gets whatever was accepted for his topic: no minimum.
- **Errors from OpenAI** (a request it refuses, a server error, a timeout) cost one pair, not the night: a screening
  that meets one is counted on the topic, which is skipped until the next night and rejected (reason `error`) at its
  third; a writer's or a check's ends its order as flagged, its attempt stored with the fault `error`, and the night
  goes on with the next pair. Three such errors with no exercise accepted between them end the night as `error`.
- **How a night ends**: `finished` (no pair needs an exercise), `budget` (a pool cannot pay for the next call or
  attempt; the log names the pool), `quota` (OpenAI says the quota is used up), `late` (the UTC date changed: no
  attempt starts after midnight) or `error` (three errors from OpenAI in a row, or anything else, such as the
  database; logged by the error's class only, since its text may hold a key or a learner's text). Each end logs the night's report (by theme, kind and topic, with each pool's spend and
  limit) and stores it as JSON in `coach.night_run`. A night that failed before it could end (the database could not be
  reached) is tried again 5 minutes later.
- `python -m coach.pipeline.night [--allow-remote]` runs tonight's night once, by hand, with the same settings, and
  refuses a database on another machine without `--allow-remote`. Exit codes: 0, finished (or tonight's night had
  finished before); 1, a setting is missing, the night is off (the line says why) or it ended on an error; 2, another
  machine's database without `--allow-remote`, or another process holds tonight's lease; 3, stopped by a pool's limit,
  OpenAI's quota or midnight UTC.
- Do not run the pilot or a calibration on a writing night's date: they draw on the same free pools, and the night
  counts only its own spend.

## Supabase

`COACH_DATABASE_URL` must be the **session pooler**, copied from the Connect dialog:

```
postgresql://postgres.<project-ref>:<password>@aws-<n>-<region>.pooler.supabase.com:5432/postgres
```

- Never use the transaction pooler on port 6543. It breaks prepared statements, and the settings refuse it.
- Do not use the direct address either. It is IPv6 only.
- In the Supabase dashboard, switch the Data API off ("Enable Data API" in the project's API settings) and keep
  `coach` out of the exposed schemas. The tables have row-level security with no policies and no grants for the API
  roles, and the API stays off as well (§20 of the design).
- Migrations in `supabase/migrations/` reach Supabase only through the GitHub integration, when they are merged to the
  production branch. Nobody applies them by hand.

## Docker image

One image runs every process; its default command is the web process. It holds the dependencies from `uv.lock`
without the dev group, `src/` and `supabase/migrations/`, and runs as a non-root user. The settings come from the
environment at run time: no `.env` is copied in, and `.dockerignore` keeps every `.env` out of the build.

```bash
docker build -t pocket-coach .
# the web process: Telegram's updates (webhook at /telegram, or long polling) and /health, on port 8080 (or $PORT)
docker run --init --rm -p 8080:8080 \
  -e COACH_BOT_TOKEN -e COACH_DATABASE_URL -e COACH_WEBHOOK_URL -e COACH_WEBHOOK_SECRET pocket-coach
# the worker: days, notifications, reminders; and the night's writing, when its settings are passed as well
# (-e COACH_OPENAI_CONTENT_KEY -e COACH_NIGHT_TOKENS, and with a checker model of its own -e COACH_AI_CHECKER_MODEL
# -e COACH_NIGHT_CHECK_TOKENS)
docker run --init --rm -e COACH_BOT_TOKEN -e COACH_DATABASE_URL pocket-coach python -m coach.worker.main
# long polling without the web process, for development only: it deletes the bot's webhook
docker run --init --rm -e COACH_BOT_TOKEN -e COACH_DATABASE_URL pocket-coach python -m coach.bot.poll
```

- The web process has two modes. With `COACH_WEBHOOK_URL` and `COACH_WEBHOOK_SECRET` both set it sets the webhook and
  receives the updates at `POST /telegram`. With neither it deletes any webhook, keeping the updates that wait, and
  long-polls; `/telegram` does not exist then. `/health` says which:
  `{"ok": true, "content_version": N, "mode": "polling"}` or `"mode": "webhook"`. It answers 503 when the database
  cannot be reached, and when the long polling has ended by itself; the process then also stops, so that Docker starts
  it again. `coach.bot.poll` stays the development way: it opens no port.
- `-e NAME` passes the variable from your shell. Inside the container `127.0.0.1` is the container itself, so the
  database must be one it can reach, such as the Supabase session pooler.
- `--init` runs a small init process in front of Python, so `docker stop` ends the worker at once. Without it the
  worker, which handles no SIGTERM, is killed only after Docker's 10-second grace period.

## Tests

Every database test runs on a temporary Postgres cluster created under pytest's temporary directory and removed
afterwards.

- `uv run pytest -q` is the fast suite. Tests never touch a real or Supabase database, Telegram or the network, and
  never read `.env`.
- `uv run pytest -m slow` runs the simulation targets, about 17 minutes each.
- Also run `uv run mypy`, `uv run ruff check .` and `uv run ruff format --check .`.

## CI

GitHub Actions runs `.github/workflows/ci.yml` on every push and every pull request; a newer run for the same branch
or pull request cancels the one in progress.

- `lint`: `ruff check`, `ruff format --check` and `mypy`.
- `test`: the fast suite twice, with the Postgres 14 binaries (as the local tests) and with 17 (as Supabase).
- `image`: builds the Dockerfile without pushing it, checks that every entry point imports, and fails if a `.env`
  reaches the image. It plants decoy `.env` files in the build context first, so the check has something to catch.

`.github/workflows/slow.yml` runs the simulation targets (about 20 minutes) every Monday at 03:23 UTC, and by hand from
the Actions tab ("Simulation", then "Run workflow"). GitHub runs the weekly schedule only from the default branch.

CI and the Dockerfile both use uv 0.13.13; change them together.

## Deploy

A push to `master` reaches the server by itself, once the server is set up as `deploy/server-setup.md` says:

1. CI checks the commit (above).
2. When CI passed for that push, `.github/workflows/deploy.yml` builds the image of the commit and pushes it to
   GitHub's registry as `ghcr.io/<owner>/<repository>:<commit SHA>`. Until the deploy secrets are set, it stops here,
   green, with a notice.
3. Over SSH it copies `deploy/compose.yaml` and `deploy/remote.sh` to the deploy folder, and `remote.sh` goes on there:
   1. It pulls the image, with Docker logged in to `ghcr.io` by the job's own short-lived token for the pull only.
   2. It waits up to 5 minutes until the database has every migration the image ships
      (`python -m coach.store.schema --wait 300`). Supabase's GitHub connection applies them when `master` changes; if
      they do not arrive, it stops and the running version runs on.
   3. It starts the new `web` and `worker` (`deploy/compose.yaml`, settings from the server's `.env`) and waits up to
      90 seconds for `web` to be healthy (`GET /health`). If it is not, it puts the previous version back and the job
      fails.
   4. It records the version in `running-image` and removes images older than the last three.

The server starts in polling mode and stays in it until the webhook settings of its `.env` are filled in (section 8
of `deploy/server-setup.md`); a deploy changes nothing about that.

One deploy runs at a time. Run workflow on the Deploy workflow deploys by hand; given an earlier commit's SHA, it
rolls back to it. Once a load has stored a language beside English, never roll back to a commit from before the courses
of other languages (Courses of other languages, above): fix the fault in a new commit.

## Learners' questions to the coach

Under an explanation a learner may ask one question about the exercise he has just answered; the bot's own process asks
OpenAI and replies. The code is `src/coach/bot/asking.py`, and what the AI is told is `src/coach/ai/ask_prompt.py`.

- **It is off unless you turn it on**: `COACH_OPENAI_CONTENT_KEY` set, and `COACH_ASK_TOKENS` at 5000 or more. A limit
  below 5000, what is kept free for one question, a `COACH_ASK_PER_DAY` of 0, or a model without a price in
  `src/coach/ai/prices.py` keeps it off. Off, there is no button and no OpenAI client; start-up logs one line that says
  why.
- **It spends real money.** No question is asked that could take the UTC day past `COACH_ASK_TOKENS`. A call whose cost
  is not known (no answer within 20 seconds, a broken connection) counts as 5000 tokens. Every call's spend is stored in
  `coach.ai_spend` under the run `ask-YYYY-MM-DD`.
- A question that got no answer does not count toward the learner's day, but after 3 of them he can ask no more until his
  next day. One the shared limit refused, so that no call was made, counts for nothing.
- The request tells OpenAI not to store the question and the answer for later retrieval (`store` is false).

## The phone app's interface

The app (`app/`) is the same coach on a phone. It asks `src/coach/api/`, which runs the bot's own flows on the same
database and answers with what they leave as JSON, so a question answered in the app moves everything as one answered in
the bot, and a learner may use both on one day. What the two say to each other is written down in
`app/src/api/types.ts`.

- **It is off unless you turn it on.** Without `COACH_APP_LIMIT` the web process has no path under `/v1` and the bot
  knows no `/app`. With it the web process serves `/v1` in both of its modes, and phones reach it over HTTPS through a
  proxy that forwards to its port, such as the Caddy block in section 8 of `deploy/server-setup.md`.
- **A learner of the bot comes in with a code.** The app opens the bot at `https://t.me/<bot>?start=app`, or he sends
  it `/app`, and it answers with a code that lets one phone in as him within 10 minutes. The bot tells him in the chat
  of each phone that signs in so; a button there, and under `/app`, signs all of them out. A phone he has not used for
  half a year is signed out by itself.
- **A new learner may start in the app itself**, without Telegram, while fewer than `COACH_APP_LIMIT` such learners
  have a level, or signed up within the last day: one who never gets that far gives his place back. At most 200 come in
  an hour, and 10 a day from one address. He takes no place of `COACH_BETA_LIMIT`, and nothing that writes to Telegram
  ever writes to him: not the worker, the announcements or his friends' notices. A report of his hides the exercise from
  him alone; it still stands in the founder's report.
- **What it may use is limited**, so that the bot always has its share of the process, of the database's connections and
  of the traffic its plan allows: 500 requests a day for a learner and 10,000 for all of them, about 3 GB a month of the
  free plan's 5. Past that the app is told to wait, and the web process logs one error an hour. The numbers stand in
  `src/coach/api/limits.py`, to be raised with the plan. They are counted in the process and start anew with it. A
  request without a session is counted by the address it comes from, which the proxy passes on in `X-Forwarded-For`.
- **Once such a learner exists, never roll back** to a commit from before the interface: the older worker would write to
  a chat he does not have. Fix the fault in a new commit.
- **The page `/privacy`** says in both languages what is kept of a learner, who sees it and how it is deleted. The app
  links to it, and both stores ask for its address. It exists with `COACH_CONTACT`, without the interface too. Its text
  is `PRIVACY` in `src/coach/render/texts_ru.py` and `texts_en.py`: whoever changes what is stored, or whom it is sent
  to, changes it there and its date with it.

To try the app on this machine, run the interface alone, without Telegram, on the local cluster (Run it locally, above):

```bash
export COACH_DATABASE_URL='<the DSN that coach.devdb printed>'
PYTHONPATH=src uv run python -m coach.api.dev --port 8787    # --recordings <folder>, --limit <new learners>, --hide-names
curl -d '{"days": 1}' http://127.0.0.1:8787/dev/clock        # moves its clock on to a learner's next day
curl -d '{"tg_user_id": 1001}' http://127.0.0.1:8787/dev/code    # the code the bot would give this learner
```

It refuses a database that is not on this machine and never reads `.env`. Only this machine reaches it, with its
emulators and simulators; for a phone in the same network add `--host 0.0.0.0`. `--recordings` serves the recordings of
a folder (`<name>.ogg`, and `<name>.m4a` for a phone that asks for it); without it no question is one to listen to.

## The level test

A learner who does not know his level, or wants to check the one he named, answers ten questions, each at the level
closest to what his answers so far say of him. In three months he may take it again from his profile.

- **The questions are on the topics he picked**, one topic after another. They are exercises of the stock that look like
  the test's own questions: a sentence with one gap, and no contrast of two themes. None is one he has met, in practice
  or in a test, and practice does not ask it afterwards. A test fails when a topic has them on fewer than three themes of
  a level, two at C2 (`src/coach/store/topic_questions.py`).
- **Exercises too easy for their level are left out**: about one in five, which learners two levels lower get right
  anyway. They are good practice, but in a test they would place people too high. Their numbers stand in
  `src/coach/content/level_test.json`. An exercise written later is asked until it is added there, so read new ones on a
  topic for this before a load.
- **The test's own questions** (`coach.placement_item`, three on a theme, one of them kept for later tests) are about
  everyday things. They are asked on the turn of "A bit of everything", of whoever has only a topic he typed himself,
  and where his topics have nothing left at a level. A course without them has no test, and one in which they have fewer
  than ten themes has a shorter one.
- **A guess is right more often of three options than of four**, so each answer counts by the number its question has,
  and a question with four is asked before one with three. In a simulation the test finds the exact level of 55
  learners in 100, as it did with its own questions alone, and the level or the one next to it of 96.

## The names of games

The exercises on League of Legends, Overwatch and Marvel Rivals name the games, their heroes, their places and players,
which belong to others. `COACH_HIDE_GAME_NAMES` takes all of that away at once, without a new version of the app or a
load of content: `app` when a store or an owner objects to the app, `all` when somebody objects to the bot as well, or
before money is asked for anything. After changing it in `.env`, create the containers again.

- **The three games become one topic**, "Онлайн-игры" ("Online games"), for whoever chose any of them. His choice stays
  as it is stored, and comes back with the names; who takes the one topic out and puts it back has all three.
- **An exercise that names anything of a game is not asked**, wherever in it the name stands, in practice or in a level
  test. What is left is on games in general ("Our healer is late again"): about 1,270 of the 4,760 in English, 600 of
  950 in Spanish and 800 of 1,120 in Chinese. Where a theme has none left, its other exercises are asked, as for any
  topic. The exercises the night wrote for a topic a learner typed himself are looked at too, but the list knows the
  names of these three games alone.
- **A question that is open already** gives way to another when he asks for the next one. Messages the bot has sent stay
  as they are, and what stood open in the chat when `all` was set may still bring a name once: the explanation of a
  question he answers under its old message, or the coach's answer on one he was about to ask about.
- **His words that are names**, and sentences with names among the examples of the others, are left out while names are
  hidden, and none is deleted.
- **The names stand in one list**, `src/coach/content/names.py`. A test fails when an exercise on a game holds a word in
  capitals that is neither there nor known as an ordinary one, and when an exercise on anything else names a game.

## Product analytics in PostHog

What learners do is stored as rows of `coach.event`. With `COACH_POSTHOG_KEY` set, the worker sends a copy of every
learner's event to PostHog after its ticks, those stored before it was set as well. The code is
`src/coach/worker/posthog.py`, and what is sent is decided in `src/coach/worker/posthog_events.py`.

- **It names nobody.** A person in PostHog is `coach.learner.analytics_id`, a random id used for nothing else. An event
  carries only the properties `PROPERTIES` lists for its kind: no Telegram id, no name, no other learner, nothing typed.
  A new event or property has to be added to the list, and a test fails until it is decided.
- **Deleting a learner** deletes the only link between his id in PostHog and him, and his events that still wait. Those
  already sent stay in PostHog, under an id that leads to nobody; a request with his events that is on its way at that
  moment (up to about 10 seconds) still arrives.
- **Two kinds of event have no learner**, `account_deleted` (without any data) and `server_error`. They are sent under the
  id `server` and make no person in PostHog.
- **An error in the log is an event too**: `server_error`, from the web process and the worker, with the logger, the
  function, the line and the exception's class, never the message. At most 20 a minute a process are recorded; the next
  one says how many were `skipped`. The code is `src/coach/store/server_errors.py`.
- **The founder's own account** has the person property `internal` set to true: it is the learner whose chat is
  `COACH_ADMIN_CHAT_ID`, and the worker needs that variable for it.
- **A failure waits and is tried again**, after a minute to an hour; learners notice nothing. The log says why.
- **PostHog accepts a wrong token as if all were well** and stores nothing. So compare the founder's report, which says
  how many events were handed to PostHog and how many wait, with what PostHog shows. Events PostHog dropped, over the
  quota for example, count as handed over and show only in the worker's log. Set the token for the web process as well (the
  server's one `.env` does): `/numbers` reads it there.
