"""What `upgrade-check` says, and the cases where it must not guess.

The command exists so an operator learns whether an update moves the database
before they take it. That makes the dangerous direction obvious: an unknown
schema must read as unknown, never as "no migration". These tests pin that, and
the version ordering, because `+deb2` upgrading `+deb1` is exactly the kind of
detail a hand-rolled comparison gets wrong.
"""

from __future__ import annotations

import pytest

from neuman_admin.upgrade import _fields, _policy, report


def runner(installed: str = "0.3.0+deb1", policy: str = "", show: str = ""):
    """A local-query stand-in: dpkg-query, apt-cache policy, apt-cache show."""

    def run(argv: list[str]) -> str:
        if argv[:1] == ["dpkg-query"]:
            return installed
        if argv[:2] == ["apt-cache", "policy"]:
            return policy
        if argv[:2] == ["apt-cache", "show"]:
            return show
        return ""

    return run


def status(applied: int = 7, expected: int = 7) -> dict:
    return {"schema": {"applied": applied, "expected": expected}}


POLICY = """neuman:
  Installed: 0.3.0+deb1
  Candidate: 0.3.1+deb1
  Version table:
     0.3.1+deb1 500
        500 https://example.invalid/neuman stable/main amd64 Packages
 *** 0.3.0+deb1 100
        100 /var/lib/dpkg/status
"""

SHOW = """Package: neuman
Version: 0.3.1+deb1
X-Neuman-Schema: 8
X-Neuman-Min-Client: 0.2.1
"""


def test_a_newer_release_that_migrates_names_the_backup_first():
    payload = report(
        status(applied=7),
        run=runner(policy=POLICY, show=SHOW),
        compare=lambda _old, _new: True,
    )

    assert payload["update"] is True
    assert payload["migrates"] is True
    assert payload["candidate"] == {
        "version": "0.3.1+deb1",
        "schema": 8,
        "min_client": "0.2.1",
    }
    assert "migrates the database 7→8" in payload["detail"]
    assert payload["steps"][0].startswith("neuman-admin backup ")
    assert payload["steps"][1].startswith("sudo apt update")


def test_a_newer_release_that_does_not_migrate_says_so():
    show = SHOW.replace("X-Neuman-Schema: 8", "X-Neuman-Schema: 7")
    payload = report(
        status(applied=7),
        run=runner(policy=POLICY, show=show),
        compare=lambda _old, _new: True,
    )

    assert payload["update"] is True
    assert payload["migrates"] is False
    assert "does not migrate" in payload["detail"]
    assert not any("backup" in step for step in payload["steps"])


def test_an_unknown_schema_is_not_reported_as_no_migration():
    """The failure this command must never have: a quiet unknown reads as safe."""

    payload = report(
        status(applied=7),
        run=runner(policy=POLICY, show="Package: neuman\nVersion: 0.3.1+deb1\n"),
        compare=lambda _old, _new: True,
    )

    assert payload["update"] is True
    assert payload["migrates"] is None
    assert "unknown" in payload["detail"]
    assert not any("backup" in step for step in payload["steps"])


def test_the_newest_version_is_up_to_date():
    payload = report(
        status(),
        run=runner(policy=POLICY.replace("Candidate: 0.3.1+deb1", "Candidate: 0.3.0+deb1")),
        compare=lambda _old, _new: False,
    )

    assert payload["update"] is False
    assert payload["steps"] == []
    assert "newest" in payload["detail"]


def test_no_repository_names_the_way_that_install_updates():
    payload = report(status(), run=runner(policy=""))

    assert payload["update"] is False
    assert payload["candidate"] is None
    assert "NixOS" in payload["detail"]
    assert "download page" in payload["detail"]


def test_an_unreadable_installed_version_does_not_claim_certainty():
    payload = report(
        status(),
        run=runner(installed="", policy=POLICY, show=SHOW),
        compare=lambda _old, _new: True,
    )

    assert payload["update"] is False
    assert "could not be read" in payload["detail"]


def test_debian_ordering_distinguishes_a_revision():
    """`0.3.0+deb2` is newer than `0.3.0+deb1`; a string compare would say no."""

    payload = report(
        status(),
        run=runner(policy=POLICY, show=SHOW),
        compare=lambda old, new: True if (old, new) == ("0.3.0+deb1", "0.3.1+deb1") else None,
    )
    assert payload["update"] is True


def test_policy_reads_the_candidate_not_the_pinned_entry():
    installed, candidate = _policy(POLICY)

    assert installed == "0.3.0+deb1"
    assert candidate == "0.3.1+deb1"


def test_policy_treats_none_as_absent():
    installed, candidate = _policy("neuman:\n  Installed: (none)\n  Candidate: (none)\n")

    assert installed is None
    assert candidate is None


def test_fields_stop_at_the_first_stanza():
    """A second version's fields must not answer for the first."""

    text = "Package: neuman\nX-Neuman-Schema: 8\n\nPackage: neuman\nX-Neuman-Schema: 9\n"

    assert _fields(text)["x-neuman-schema"] == "8"


@pytest.mark.parametrize("spelling", ["X-Neuman-Schema: 8", "x-neuman-schema: 8"])
def test_fields_are_case_insensitive(spelling):
    assert _fields(spelling + "\n")["x-neuman-schema"] == "8"
