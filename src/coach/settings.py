"""The shell's settings, read from a mapping of environment variables that the entry point builds: the process
environment over an optional ``.env`` file. Nothing here reads ``os.environ``."""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

log = logging.getLogger(__name__)

TRANSACTION_POOLER_PORT = "6543"
DEFAULT_BETA_LIMIT = 200
DEFAULT_AI_MODEL = "gpt-5.4"
DEFAULT_ASK_MODEL = "gpt-5.4-mini"
DEFAULT_ASK_PER_DAY = 3
DEFAULT_POSTHOG_HOST = "https://eu.i.posthog.com"
DEFAULT_APP_MIN_VERSION = "0.1.0"


class SettingsError(ValueError):
    """A setting that is missing or malformed; the message names the variable at fault."""


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    database_url: str = field(repr=False)
    webhook_url: str | None = None
    webhook_secret: str | None = field(default=None, repr=False)
    admin_chat_id: int | None = None
    beta_limit: int = DEFAULT_BETA_LIMIT
    openai_content_key: str | None = field(default=None, repr=False)  # the content project's key (§20)
    ai_writer_model: str = DEFAULT_AI_MODEL
    ai_checker_model: str = DEFAULT_AI_MODEL
    ai_write_effort: str | None = None  # the writer's reasoning effort; None: the adapter's own (the pilot checks it)
    # The night's limits in tokens: the writer model's pool, and the checker model's when it is another model. The
    # night's writing is off while the first is 0, or the second with two models (coach.pipeline.night).
    night_tokens: int = 0
    night_check_tokens: int = 0
    # Learners' questions about an exercise (coach.bot.asking): the tokens they may use together in one UTC day, 0 for
    # off; the questions one learner may ask in one of his days; the model that answers.
    ask_tokens: int = 0
    ask_per_day: int = DEFAULT_ASK_PER_DAY
    ai_ask_model: str = DEFAULT_ASK_MODEL
    # The learners' events forwarded to PostHog (coach.worker.posthog): the project token, None for off, and the host.
    posthog_key: str | None = field(default=None, repr=False)
    posthog_host: str = DEFAULT_POSTHOG_HOST
    audio_url: str | None = None  # the storage bucket of the recordings; without it he reads what he would hear
    admin_ids: tuple[int, ...] = ()  # the Telegram users who may send every learner an announcement (/notify)
    # The interface for the phone app (coach.api): None and it does not exist, 0 and only learners of the bot come in, by
    # a code; more and new learners may start in the app while there are fewer than that many without Telegram. An app
    # older than the version is told to update.
    app_limit: int | None = None
    app_min_version: str = DEFAULT_APP_MIN_VERSION
    contact: str | None = None  # where people write about their data; the page /privacy (coach.api.privacy) needs it
    # Where the names of games and of all that is theirs are hidden (coach.content.names): "app" in the phone app alone,
    # "all" in the bot too, None nowhere.
    hide_game_names: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        bot_token = _required(env, "COACH_BOT_TOKEN")
        database_url = _required(env, "COACH_DATABASE_URL")
        _refuse_the_transaction_pooler(database_url)
        beta_limit = _number(env, "COACH_BETA_LIMIT")
        app_limit = _count(env, "COACH_APP_LIMIT", off=_APP_SHUT) if _optional(env, "COACH_APP_LIMIT") else None
        return cls(
            bot_token=bot_token,
            database_url=database_url,
            webhook_url=_optional(env, "COACH_WEBHOOK_URL"),
            webhook_secret=_optional(env, "COACH_WEBHOOK_SECRET"),
            admin_chat_id=_number(env, "COACH_ADMIN_CHAT_ID"),
            admin_ids=_numbers(env, "COACH_ADMIN_IDS"),
            beta_limit=DEFAULT_BETA_LIMIT if beta_limit is None else beta_limit,
            openai_content_key=_optional(env, "COACH_OPENAI_CONTENT_KEY"),
            ai_writer_model=_optional(env, "COACH_AI_WRITER_MODEL") or DEFAULT_AI_MODEL,
            ai_checker_model=_optional(env, "COACH_AI_CHECKER_MODEL") or DEFAULT_AI_MODEL,
            ai_write_effort=_optional(env, "COACH_AI_WRITE_EFFORT"),
            night_tokens=_count(env, "COACH_NIGHT_TOKENS"),
            night_check_tokens=_count(env, "COACH_NIGHT_CHECK_TOKENS"),
            ask_tokens=_count(env, "COACH_ASK_TOKENS", off=_ASK_OFF),
            ask_per_day=_count(env, "COACH_ASK_PER_DAY", default=DEFAULT_ASK_PER_DAY, off=_ASK_OFF),
            ai_ask_model=_optional(env, "COACH_AI_ASK_MODEL") or DEFAULT_ASK_MODEL,
            posthog_key=_optional(env, "COACH_POSTHOG_KEY"),
            posthog_host=_optional(env, "COACH_POSTHOG_HOST") or DEFAULT_POSTHOG_HOST,
            audio_url=(_optional(env, "COACH_AUDIO_URL") or "").rstrip("/") or None,
            app_limit=app_limit,
            app_min_version=_version(env, "COACH_APP_MIN_VERSION", DEFAULT_APP_MIN_VERSION),
            contact=(_optional(env, "COACH_CONTACT") or "").strip() or None,
            hide_game_names=_hidden_names(env, "COACH_HIDE_GAME_NAMES"),
        )


def read_env_file(path: Path) -> dict[str, str]:
    """The ``KEY=value`` pairs of a ``.env`` file. Blank lines, comments and lines with no ``=`` are skipped; one pair
    of matching quotes around a value is removed."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, _, value = text.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _optional(env: Mapping[str, str], name: str) -> str | None:
    return env.get(name) or None


def _required(env: Mapping[str, str], name: str) -> str:
    value = _optional(env, name)
    if value is None:
        raise SettingsError(f"{name} is not set")
    return value


def _number(env: Mapping[str, str], name: str) -> int | None:
    value = _optional(env, name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        raise SettingsError(f"{name} must be a whole number, not {value!r}") from None


def _numbers(env: Mapping[str, str], name: str) -> tuple[int, ...]:
    """Whole numbers separated by commas, none when it is not set."""
    try:
        return tuple(int(part) for part in (env.get(name) or "").split(",") if part.strip())
    except ValueError:
        raise SettingsError(f"{name} must be whole numbers separated by commas") from None


_ASK_OFF = "learners' questions to the coach are off"
_APP_SHUT = "nobody new can start in the app"


def _count(env: Mapping[str, str], name: str, *, default: int = 0, off: str = "the night's writing is off") -> int:
    """A whole number of 0 or more; ``default`` when it is not set. A value that is none is read as 0, with one warning
    that names the setting and not its value and says what is then ``off``: these settings turn on what spends money,
    and a typo in one must leave it off rather than stop the bot and the worker at start-up."""
    value = _optional(env, name)
    if value is None:
        return default
    try:
        number = int(value)
    except ValueError:
        number = -1
    if number < 0:
        log.warning("%s is not a whole number of 0 or more, so it is read as 0: %s", name, off)
        return 0
    return number


def _version(env: Mapping[str, str], name: str, default: str) -> str:
    """A version such as 0.1.0; ``default`` when it is not set, and with a warning when it is no version: the app that
    was sent it could not tell whether it is older."""
    value = _optional(env, name)
    if value is None or re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", value):
        return value or default
    log.warning("%s is not a version such as %s, so that one is used", name, default)
    return default


def _hidden_names(env: Mapping[str, str], name: str) -> str | None:
    """Where names are hidden, "app" or "all"; None when it is not set. Any other value hides them everywhere, with a
    warning: whoever set it wants them gone, and may not look whether he wrote it right."""
    value = (_optional(env, name) or "").strip().lower()
    if value in ("", "app", "all"):
        return value or None
    log.warning("%s is neither app nor all, so the names are hidden in the app and in the bot", name)
    return "all"


def _refuse_the_transaction_pooler(url: str) -> None:
    # psycopg's own parse error may quote the whole string, password included, so it is neither shown nor chained.
    try:
        port = conninfo_to_dict(url).get("port")
    except psycopg.ProgrammingError:
        raise SettingsError("COACH_DATABASE_URL is not a connection string psycopg can read") from None
    if TRANSACTION_POOLER_PORT in str(port or "").split(","):
        raise SettingsError(
            f"COACH_DATABASE_URL names port {TRANSACTION_POOLER_PORT}, Supabase's transaction pooler, which breaks"
            " prepared statements: use the session pooler on port 5432"
        )
