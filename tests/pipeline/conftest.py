"""The pipeline's tests use the shell's database fixtures: a temporary Postgres holding the fixture content, and a fresh
database cloned from it for every test.

Every pipeline test is also kept from what would spend real money or touch the live database, whatever its code or the
code under test does: the ``.env`` of the pilot command and of the calibration command is a file that does not exist
under the test's temporary folder, which is the working directory too; no ``COACH_`` variable of the process
environment is seen; and building the real OpenAI client through either command (``pilot.OpenAiClient``,
``calibrate.OpenAiClient``) fails the test. The adapter's own tests build the client from its module, on a mock
transport and a made-up key."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from coach.pipeline import calibrate, pilot
from tests.shell.conftest import content, contents, harness, pg_template, pool  # noqa: F401 (re-exported)


def _no_real_client(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("a test built the real OpenAI client")


@pytest.fixture(autouse=True)
def no_real_env_or_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.chdir(tmp_path)
    for command in (pilot, calibrate):
        monkeypatch.setattr(command, "ENV_FILE", tmp_path / "absent" / ".env")
        monkeypatch.setattr(command, "OpenAiClient", _no_real_client)
    for name in [name for name in os.environ if name.startswith("COACH_")]:
        monkeypatch.delenv(name)
    yield
