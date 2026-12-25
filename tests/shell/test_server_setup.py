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
    turn_on = section.split("```bash\n", 1)[1].split("```", 1)[0]  # the first lines it gives: what turns it on
    assert "COACH_OPENAI_CONTENT_KEY='" in turn_on and "COACH_NIGHT_TOKENS='" in turn_on
    assert "COACH_AI_CHECKER_MODEL" not in turn_on and "COACH_NIGHT_CHECK_TOKENS" not in turn_on  # the default model
    assert "It stays off until `.env` holds the key and\nthe night's limit below" in section
    assert "setting it to `0` does not turn the night off" in section  # with one model the checkers' limit is unused
    assert "docker compose up -d --force-recreate" in section


def test_the_guide_sets_a_small_checker_model_only_after_the_calibration() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    section = text[text.index("## 9. Later: the night's writing") :]
    calibration = section.index("python -m coach.pipeline.calibrate --checker gpt-5.4-mini")
    assert calibration < section.index("COACH_AI_CHECKER_MODEL='gpt-5.4-mini'")
    assert "only once the calibration command has shown that it catches what the\n  large model catches" in section


def test_the_guide_and_the_readme_say_that_a_load_of_another_language_ends_the_rollbacks_past_it() -> None:
    readme = (GUIDE.parents[1] / "README.md").read_text(encoding="utf-8")
    assert "never rolled back past that change" in readme and "Before the first load that holds another" in readme
    guide = GUIDE.read_text(encoding="utf-8")
    day_to_day = guide[guide.index("## 7. Day to day") :]
    assert "Never roll back past the change that brought several languages" in day_to_day
    assert "Before the first load that does" in guide[: guide.index("## 7. Day to day")]
