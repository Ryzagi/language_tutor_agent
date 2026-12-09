"""The README names what a developer needs to run the bot (Task 9's settings, the entry points, §20)."""

from pathlib import Path

import pytest

README = Path(__file__).resolve().parents[2] / "README.md"


SETTINGS = [f"COACH_{name}" for name in ("BOT_TOKEN", "DATABASE_URL", "WEBHOOK_URL", "WEBHOOK_SECRET")]
SETTINGS += ["COACH_ADMIN_CHAT_ID", "COACH_BETA_LIMIT"]
SETTINGS += ["COACH_OPENAI_CONTENT_KEY", "COACH_AI_WRITER_MODEL", "COACH_AI_CHECKER_MODEL", "COACH_AI_WRITE_EFFORT"]
COMMANDS = [f"python -m coach.{c}" for c in ("devdb up", "devdb down", "content.load --fixture", "bot.poll")]
COMMANDS += ["python -m coach.worker.main", "python -m coach.pipeline.pilot", "uv run pytest -q"]


@pytest.mark.parametrize("needed", [*SETTINGS, *COMMANDS, "BotFather", "5432", "6543", "Data API"])
def test_the_readme_names(needed: str) -> None:
    assert needed in README.read_text(encoding="utf-8")
