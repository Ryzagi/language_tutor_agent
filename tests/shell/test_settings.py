from pathlib import Path

import pytest

from coach.settings import Settings, SettingsError, read_env_file

TOKEN = "123456:TEST-TOKEN"
SESSION_POOLER = "postgresql://postgres.ref:pw@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
GOOD = {"COACH_BOT_TOKEN": TOKEN, "COACH_DATABASE_URL": SESSION_POOLER}


def test_every_value_is_read_from_the_mapping_given():
    env = {
        **GOOD,
        "COACH_WEBHOOK_URL": "https://bot.example/telegram",
        "COACH_WEBHOOK_SECRET": "hush_hush",
        "COACH_ADMIN_CHAT_ID": "-1001",
        "COACH_BETA_LIMIT": "50",
        "COACH_OPENAI_CONTENT_KEY": "sk-test-content",
        "COACH_AI_WRITER_MODEL": "writer-x",
        "COACH_AI_CHECKER_MODEL": "checker-y",
        "COACH_AI_WRITE_EFFORT": "low",
        "COACH_NIGHT_TOKENS": "250000",
        "COACH_NIGHT_CHECK_TOKENS": "2500000",
    }
    assert Settings.from_env(env) == Settings(
        TOKEN,
        SESSION_POOLER,
        "https://bot.example/telegram",
        "hush_hush",
        -1001,
        50,
        openai_content_key="sk-test-content",
        ai_writer_model="writer-x",
        ai_checker_model="checker-y",
        ai_write_effort="low",
        night_tokens=250_000,
        night_check_tokens=2_500_000,
    )


def test_the_optional_values_have_defaults():
    assert Settings.from_env(GOOD) == Settings(TOKEN, SESSION_POOLER, None, None, None, 200)  # beta limit 200


@pytest.mark.parametrize("value", [None, ""])  # an empty value counts as unset
def test_the_night_has_no_tokens_by_default(value):
    names = ("COACH_NIGHT_TOKENS", "COACH_NIGHT_CHECK_TOKENS")
    settings = Settings.from_env({**GOOD, **({} if value is None else dict.fromkeys(names, value))})
    assert (settings.night_tokens, settings.night_check_tokens) == (0, 0)


@pytest.mark.parametrize("name", ["COACH_NIGHT_TOKENS", "COACH_NIGHT_CHECK_TOKENS"])
@pytest.mark.parametrize("value", ["-1", "250k", "1.5"])
def test_a_malformed_night_limit_is_read_as_0_which_is_off_with_one_warning(name, value, caplog):
    """It must not stop the bot and the worker at start-up: the night stays off, and the log names the setting."""
    settings = Settings.from_env({**GOOD, name: value})
    assert (settings.night_tokens, settings.night_check_tokens) == (0, 0)
    [record] = [r for r in caplog.records if r.name == "coach.settings"]
    assert record.levelname == "WARNING" and name in record.getMessage() and value not in record.getMessage()


@pytest.mark.parametrize("value", [None, ""])  # an empty value counts as unset
def test_no_content_key_and_gpt_5_4_for_both_models_by_default(value):
    names = ("COACH_OPENAI_CONTENT_KEY", "COACH_AI_WRITER_MODEL", "COACH_AI_CHECKER_MODEL")
    settings = Settings.from_env({**GOOD, **({} if value is None else dict.fromkeys(names, value))})
    assert settings.openai_content_key is None
    assert settings.ai_writer_model == settings.ai_checker_model == "gpt-5.4"


@pytest.mark.parametrize("value", [None, ""])  # an empty value counts as unset
def test_no_write_effort_by_default(value):
    env = {**GOOD, **({} if value is None else {"COACH_AI_WRITE_EFFORT": value})}
    assert Settings.from_env(env).ai_write_effort is None  # the adapter's own effort for writing is kept


@pytest.mark.parametrize("value", [None, ""])  # an empty value counts as unset
@pytest.mark.parametrize("name", ["COACH_BOT_TOKEN", "COACH_DATABASE_URL"])
def test_a_missing_required_variable_is_named(name, value):
    env = {key: v for key, v in GOOD.items() if key != name}
    if value is not None:
        env[name] = value
    with pytest.raises(SettingsError, match=name):
        Settings.from_env(env)


def test_nothing_is_read_from_the_process_environment(monkeypatch):
    monkeypatch.setenv("COACH_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("COACH_DATABASE_URL", SESSION_POOLER)
    with pytest.raises(SettingsError):
        Settings.from_env({})


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://postgres.ref:pw@aws-0-eu-west-1.pooler.supabase.com:6543/postgres",
        "host=aws-0-eu-west-1.pooler.supabase.com port=6543 dbname=postgres user=postgres.ref",
    ],
)
def test_the_transaction_pooler_is_refused(url):  # §20: port 6543 breaks prepared statements
    with pytest.raises(SettingsError, match="6543"):
        Settings.from_env({**GOOD, "COACH_DATABASE_URL": url})


@pytest.mark.parametrize("name, value", [("COACH_ADMIN_CHAT_ID", "admin"), ("COACH_BETA_LIMIT", "many")])
def test_a_bad_number_is_named(name, value):
    with pytest.raises(SettingsError, match=name):
        Settings.from_env({**GOOD, name: value})


def test_secrets_stay_out_of_the_repr():
    env = {**GOOD, "COACH_WEBHOOK_SECRET": "hush_hush", "COACH_OPENAI_CONTENT_KEY": "sk-test-SECRET"}
    text = repr(Settings.from_env(env))
    assert "TEST-TOKEN" not in text and ":pw@" not in text and "hush_hush" not in text
    assert "sk-test-SECRET" not in text


def test_posthog_is_off_by_default_and_its_key_stays_out_of_the_repr():
    settings = Settings.from_env(GOOD)
    assert (settings.posthog_key, settings.posthog_host) == (None, "https://eu.i.posthog.com")
    set_ = Settings.from_env({**GOOD, "COACH_POSTHOG_KEY": "phc_TEST", "COACH_POSTHOG_HOST": "https://us.example"})
    assert (set_.posthog_key, set_.posthog_host) == ("phc_TEST", "https://us.example")
    assert "phc_TEST" not in repr(set_)


@pytest.mark.parametrize("value", [None, ""])  # an empty value counts as unset
def test_the_app_has_no_interface_by_default(value):
    names = ("COACH_APP_LIMIT", "COACH_APP_MIN_VERSION")
    settings = Settings.from_env({**GOOD, **({} if value is None else dict.fromkeys(names, value))})
    assert (settings.app_limit, settings.app_min_version) == (None, "0.1.0")


def test_a_limit_of_0_for_the_app_is_not_the_same_as_none(caplog):
    settings = Settings.from_env({**GOOD, "COACH_APP_LIMIT": "0", "COACH_APP_MIN_VERSION": "1.12.3"})
    assert (settings.app_limit, settings.app_min_version) == (0, "1.12.3")
    assert Settings.from_env({**GOOD, "COACH_APP_LIMIT": "500"}).app_limit == 500
    assert not caplog.records


@pytest.mark.parametrize("value", ["-1", "many", "1.5"])
def test_a_malformed_limit_for_the_app_lets_nobody_new_in(value, caplog):
    assert Settings.from_env({**GOOD, "COACH_APP_LIMIT": value}).app_limit == 0
    [record] = caplog.records
    assert "COACH_APP_LIMIT" in record.getMessage() and value not in record.getMessage()
    assert "nobody new can start in the app" in record.getMessage()


@pytest.mark.parametrize("value", ["1.0", "v1.0.0", "1.0.0-beta", "latest", "1.0.0\n"])
def test_a_malformed_version_of_the_app_is_not_sent_to_it(value, caplog):
    assert Settings.from_env({**GOOD, "COACH_APP_MIN_VERSION": value}).app_min_version == "0.1.0"
    [record] = caplog.records
    assert "COACH_APP_MIN_VERSION" in record.getMessage() and "0.1.0" in record.getMessage()


@pytest.mark.parametrize("value, hidden", [("", None), ("app", "app"), ("all", "all"), (" App ", "app")])
def test_the_names_of_games_are_hidden_where_the_setting_says(value, hidden, caplog):
    assert Settings.from_env(GOOD).hide_game_names is None
    assert Settings.from_env({**GOOD, "COACH_HIDE_GAME_NAMES": value}).hide_game_names == hidden
    assert not caplog.records


@pytest.mark.parametrize("value", ["yes", "1", "everywhere"])
def test_any_other_word_hides_the_names_everywhere(value, caplog):
    assert Settings.from_env({**GOOD, "COACH_HIDE_GAME_NAMES": value}).hide_game_names == "all"
    [record] = caplog.records
    assert "COACH_HIDE_GAME_NAMES" in record.getMessage() and value not in record.getMessage()


def test_read_env_file(tmp_path: Path):
    path = tmp_path / "test.env"
    path.write_text(
        "# a comment\n\nCOACH_BOT_TOKEN=123:abc\n"
        'COACH_DATABASE_URL = "postgresql://h:5432/d?x=1"\n'
        "COACH_WEBHOOK_SECRET='a=b'\nnot a pair\n"
    )
    assert read_env_file(path) == {
        "COACH_BOT_TOKEN": "123:abc",
        "COACH_DATABASE_URL": "postgresql://h:5432/d?x=1",
        "COACH_WEBHOOK_SECRET": "a=b",
    }


def test_the_questions_to_the_coach_are_read_and_a_typo_keeps_them_off(caplog):
    env = {**GOOD, "COACH_ASK_TOKENS": "200000", "COACH_ASK_PER_DAY": "5", "COACH_AI_ASK_MODEL": "gpt-5.4"}
    settings = Settings.from_env(env)
    assert (settings.ask_tokens, settings.ask_per_day, settings.ai_ask_model) == (200_000, 5, "gpt-5.4")
    assert Settings.from_env({**GOOD, "COACH_ASK_PER_DAY": "0"}).ask_per_day == 0
    assert not caplog.records
    typo = Settings.from_env({**GOOD, "COACH_ASK_TOKENS": "200k", "COACH_ASK_PER_DAY": "many"})
    assert (typo.ask_tokens, typo.ask_per_day) == (0, 0)
    assert all("questions to the coach are off" in r.getMessage() for r in caplog.records) and len(caplog.records) == 2
