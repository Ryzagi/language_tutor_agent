"""The server guide's commands work for the user who types them (deploy/server-setup.md)."""

from pathlib import Path

GUIDE = Path(__file__).resolve().parents[2] / "deploy" / "server-setup.md"


def test_nothing_the_deploy_user_types_needs_sudo() -> None:
    """Step 2 makes the deploy user with no password and only the docker group, so it cannot use sudo: from
    ``sudo -iu deploy`` in step 3 to the ``exit`` back to your own user, no command asks for it."""
    text = GUIDE.read_text(encoding="utf-8")
    start = text.index("sudo -iu deploy\n") + len("sudo -iu deploy\n")
    end = text.index("`exit` takes you back to your own user", start)
    assert "sudo" not in text[start:end]


def test_the_guide_says_what_turns_the_night_on_and_that_it_stays_off_without_it() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    section = text[text.index("## 9. Later: the night's writing") :]
    for name in (
        "COACH_OPENAI_CONTENT_KEY",
        "COACH_NIGHT_TOKENS",
        "COACH_NIGHT_CHECK_TOKENS",
        "COACH_AI_CHECKER_MODEL",
    ):
        assert f"{name}='" in section, name
    assert "It stays off until `.env` holds the key and\nthe limits below" in section
    assert "docker compose up -d --force-recreate" in section
