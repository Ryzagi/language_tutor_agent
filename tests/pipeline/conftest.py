"""The pipeline's tests use the shell's database fixtures: a temporary Postgres holding the fixture content, and a fresh
database cloned from it for every test.

Every pipeline test is also kept from what would spend real money or touch the live database, whatever its code or the
code under test does: the ``.env`` of the pilot command, of the calibration command and of the night's command is a
file that does not exist under the test's temporary folder, which is the working directory too; no ``COACH_`` variable
of the process environment is seen; and building the real OpenAI client through any of them (``pilot.OpenAiClient``,
``calibrate.OpenAiClient``, ``night.OpenAiClient``, which the worker's night builds too) fails the test. The adapter's
own tests build the client from its module, on a mock transport and a made-up key."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from coach.pipeline import calibrate, night, pilot
from tests.shell.conftest import content, contents, harness, pg_template, pool  # noqa: F401 (re-exported)


@pytest.fixture(autouse=True)
def no_real_env_or_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Yields the record of every attempt to build the real client, which a test that tries on purpose empties."""
    built: list[str] = []

    def no_real_client(*args: Any, **kwargs: Any) -> Any:
        built.append("OpenAiClient")  # fails the test below even when the code under test catches what is raised
        raise AssertionError("a test built the real OpenAI client")

    monkeypatch.chdir(tmp_path)
    for command in (pilot, calibrate, night):
        monkeypatch.setattr(command, "ENV_FILE", tmp_path / "absent" / ".env")
        monkeypatch.setattr(command, "OpenAiClient", no_real_client)
    for name in [name for name in os.environ if name.startswith("COACH_")]:
        monkeypatch.delenv(name)
    yield built
    assert not built, "a test built the real OpenAI client"
