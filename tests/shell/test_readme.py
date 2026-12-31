"""The README names what a developer needs to run the bot (Task 9's settings, the entry points, §20)."""

from pathlib import Path

import pytest

README = Path(__file__).resolve().parents[2] / "README.md"


SETTINGS = [f"COACH_{name}" for name in ("BOT_TOKEN", "DATABASE_URL", "WEBHOOK_URL", "WEBHOOK_SECRET")]
SETTINGS += ["COACH_ADMIN_CHAT_ID", "COACH_ADMIN_IDS", "COACH_BETA_LIMIT"]
SETTINGS += ["COACH_OPENAI_CONTENT_KEY", "COACH_AI_WRITER_MODEL", "COACH_AI_CHECKER_MODEL", "COACH_AI_WRITE_EFFORT"]
SETTINGS += ["COACH_NIGHT_TOKENS", "COACH_NIGHT_CHECK_TOKENS"]
SETTINGS += ["COACH_ASK_TOKENS", "COACH_ASK_PER_DAY", "COACH_AI_ASK_MODEL"]
SETTINGS += ["COACH_POSTHOG_KEY", "COACH_POSTHOG_HOST", "COACH_AUDIO_URL"]
SETTINGS += ["COACH_APP_LIMIT", "COACH_APP_MIN_VERSION", "COACH_CONTACT", "COACH_HIDE_GAME_NAMES"]
COMMANDS = [f"python -m coach.{c}" for c in ("devdb up", "devdb down", "content.load --fixture", "bot.poll")]
COMMANDS += ["python -m coach.worker.main", "python -m coach.pipeline.pilot", "uv run pytest -q"]
COMMANDS += ["python -m coach.pipeline.calibrate", "python -m coach.pipeline.night", "python -m coach.api.dev"]


def test_the_settings_table_names_every_setting_with_its_default() -> None:
    """Each setting has one row in the table, and the night's two say that 0, their default, keeps the night off."""
    rows = [line for line in README.read_text(encoding="utf-8").splitlines() if line.startswith("| `COACH_")]
    named = [row.split("`")[1] for row in rows]
    assert named == SETTINGS
    night = [row for row in rows if "NIGHT" in row]
    assert len(night) == 2 and all("default 0" in row and "off" in row for row in night)


@pytest.mark.parametrize("needed", [*SETTINGS, *COMMANDS, "BotFather", "5432", "6543", "Data API"])
def test_the_readme_names(needed: str) -> None:
    assert needed in README.read_text(encoding="utf-8")
