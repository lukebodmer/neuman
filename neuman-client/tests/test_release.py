"""What "is there a newer one" says, and the answers it must not invent.

The dangerous directions are a failed check reading as "you are current" and a
development build reading as out of date. Both are pinned here. The manifest
itself is a published shape (`release.json`), so parsing it is tested against a
dict rather than a network.
"""

from __future__ import annotations

import pytest

from neuman_client import cli, release


def test_a_newer_release_is_an_update_with_the_channels_own_action():
    payload = release.report(
        {"version": "0.3.1", "notes": "https://example.invalid/notes"},
        installed="0.3.0",
        channel="pkg",
    )

    assert payload["update"] is True
    assert payload["notes"] == "https://example.invalid/notes"
    assert payload["url"].endswith("/download")
    assert "0.3.1 is available" in payload["detail"]


def test_the_newest_release_is_current():
    payload = release.report({"version": "0.3.0"}, installed="0.3.0", channel="deb-repo")

    assert payload["update"] is False
    assert "newest published release" in payload["detail"]


def test_a_development_build_is_not_told_to_downgrade():
    payload = release.report({"version": "0.3.0"}, installed="0.4.0", channel="nix")

    assert payload["update"] is False
    assert "newer than the newest published release" in payload["detail"]


def test_a_version_that_is_not_major_minor_patch_is_refused():
    """A prerelease is a draft, not a suffix (D135), so it is not ordered."""

    payload = release.report({"version": "0.4.0-rc1"}, installed="0.3.0", channel="pkg")

    assert payload["update"] is False
    assert "does not name a version" in payload["detail"]


def test_a_manifest_with_no_version_is_honest():
    payload = release.report({}, installed="0.3.0", channel="pkg")

    assert payload["update"] is False
    assert "does not name a version" in payload["detail"]


@pytest.mark.parametrize("text", ["0.3", "0.3.0.1", "v0.3.0", "", None])
def test_version_parsing_refuses_anything_but_three_numbers(text):
    assert release._version(text) is None


def test_the_manifest_must_be_https():
    with pytest.raises(release.ReleaseError):
        release.fetch("http://example.invalid/release.json")


def test_a_failed_check_is_not_an_answer(monkeypatch, capsys):
    """Exit 2, never 0: 'could not ask' must not read as 'you are current'."""

    def refuse(_url):
        raise release.ReleaseError("no route to host")

    monkeypatch.setattr(cli, "release_check", refuse)

    code = cli.main(["update"])
    captured = capsys.readouterr()

    assert code == 2
    assert "could not check" in captured.err
    assert "current" not in captured.out


def test_an_available_update_exits_one(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "release_check",
        lambda _url: {
            "update": True,
            "detail": "Neuman 0.3.1 is available; this computer runs 0.3.0.",
            "command": "sudo apt update && sudo apt install --only-upgrade neuman-client",
            "hint": "",
            "url": "",
            "notes": "https://example.invalid/notes",
        },
    )

    code = cli.main(["update"])
    captured = capsys.readouterr()

    assert code == 1
    assert "0.3.1 is available" in captured.out
    assert "apt install --only-upgrade" in captured.out
    assert "what changed: https://example.invalid/notes" in captured.out
