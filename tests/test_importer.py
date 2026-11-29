"""Target parsing and normalization tests."""

from __future__ import annotations

import pytest

from tiktok_mutuals.importer import (
    build_profile_url,
    clean_niche,
    csv_template,
    extract_username,
    parse_priority,
    parse_targets,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("@Alice", "Alice"),
        ("alice", "alice"),
        ("  @alice  ", "alice"),
        ("https://www.tiktok.com/@alice", "alice"),
        ("https://www.tiktok.com/@alice?lang=en", "alice"),
        ("http://tiktok.com/@alice/video/123", "alice"),
        ("tiktok.com/@alice", "alice"),
        ("www.tiktok.com/@alice/", "alice"),
        ("@the.creator_1", "the.creator_1"),
    ],
)
def test_extract_username(raw: str, expected: str) -> None:
    assert extract_username(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "a", "not a username", "-invalid-", "tiktok.com/@x", "https://example.com/@alice"],
)
def test_extract_username_rejects_invalid(raw: str) -> None:
    assert extract_username(raw) is None


def test_build_profile_url() -> None:
    assert build_profile_url("alice") == "https://www.tiktok.com/@alice"


def test_clean_niche_and_priority() -> None:
    assert clean_niche("  Book   Tok  ") == "book tok"
    assert clean_niche("") == "unspecified"
    assert clean_niche("", "My Niche") == "my niche"
    assert parse_priority("72") == 72
    assert parse_priority("101") == 100
    assert parse_priority("-4") == 0
    assert parse_priority("oops", default=45) == 45


def test_parse_plain_lines_and_dedupe() -> None:
    parsed = parse_targets(
        "@alice\n"
        "https://www.tiktok.com/@bob\n"
        "alice\n"
        "\n"
        "# comment line\n"
        "not valid",
        default_niche="BookTok",
        default_priority=50,
    )
    assert [target.username for target in parsed.targets] == ["alice", "bob"]
    assert all(target.niche_tag == "booktok" for target in parsed.targets)
    assert all(target.priority == 50 for target in parsed.targets)
    assert len(parsed.duplicates) == 1
    assert len(parsed.issues) == 1


def test_parse_csv_with_headers() -> None:
    parsed = parse_targets(
        "username,profile_url,niche_tag,priority\n"
        "alice,,BookTok,70\n"
        "bob,https://www.tiktok.com/@bob,Fitness Tok,150\n"
        "carol,,,30\n"
        "bob,,duplicate,10\n",
        default_priority=50,
    )
    assert [target.username for target in parsed.targets] == ["alice", "bob", "carol"]
    alice, bob, carol = parsed.targets
    assert alice.niche_tag == "booktok"
    assert alice.priority == 70
    assert bob.niche_tag == "fitness tok"
    assert bob.priority == 100
    assert carol.niche_tag == "unspecified"
    assert carol.priority == 30
    assert len(parsed.duplicates) == 1


def test_parse_unheaded_rows() -> None:
    parsed = parse_targets(
        "alice,booktok,60\n"
        "https://www.tiktok.com/@bob,fitnesstok,40\n"
    )
    assert [target.username for target in parsed.targets] == ["alice", "bob"]
    assert parsed.targets[1].niche_tag == "fitnesstok"
    assert parsed.targets[1].priority == 40


def test_csv_template_is_parseable() -> None:
    parsed = parse_targets(csv_template())
    assert len(parsed.targets) == 2
    assert not parsed.issues
