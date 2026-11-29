"""Cross-source import merging, including repeated CSV headers."""

from tiktok_mutuals.importer import merge_parsed_sources, parse_targets


def test_each_source_is_parsed_independently_and_headers_never_become_targets() -> None:
    first = parse_targets(
        "username,niche_tag,priority\n"
        "alice,fitness,10\n"
        "bob,books,5\n"
    )
    second = parse_targets(
        "username,niche_tag,priority\n"
        "bob,books,5\n"
        "@carol,cooking,20\n"
    )

    merged = merge_parsed_sources([first, second])

    assert [target.username for target in merged.targets] == ["alice", "bob", "carol"]
    assert [target.niche_tag for target in merged.targets] == [
        "fitness",
        "books",
        "cooking",
    ]
    assert not any(target.username.lower() == "username" for target in merged.targets)

    assert len(merged.duplicates) == 1
    duplicate = merged.duplicates[0]
    assert duplicate.line_number == 0
    assert duplicate.raw == "bob"
    assert "across import sources" in duplicate.reason
    assert not merged.issues


def test_cross_source_duplicate_check_is_case_insensitive() -> None:
    merged = merge_parsed_sources(
        [parse_targets("Alice"), parse_targets("https://tiktok.com/@alice")]
    )

    assert [target.username for target in merged.targets] == ["Alice"]
    assert len(merged.duplicates) == 1
