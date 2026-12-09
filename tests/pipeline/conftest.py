"""The pipeline's tests use the shell's database fixtures: a temporary Postgres holding the fixture content, and a fresh
database cloned from it for every test."""

from tests.shell.conftest import content, contents, harness, pg_template, pool  # noqa: F401 (re-exported)
