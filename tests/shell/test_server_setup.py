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
