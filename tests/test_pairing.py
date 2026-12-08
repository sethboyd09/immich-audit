from __future__ import annotations

from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from immich_audit.metadata import combine_expectations
from immich_audit.model import Audit, Entry, Source
from immich_audit.pairing import full_names, pair


def medium(path: str, digest: str = "a" * 40, *, series: str = "s", index: int = 0) -> Entry:
    return Entry(Source(series, "/part.zip", path, index, digest), "media", "processed")


def sidecar(path: str, data: dict[str, Any] | None = None, *, series: str = "s") -> Entry:
    return Entry(
        Source(series, "/part.zip", path, 100),
        "photo_sidecar",
        "unresolved",
        data=data if data is not None else {"url": "", "title": ""},
    )


@pytest.mark.parametrize(
    "name",
    [
        "a.jpg.json",
        "a.jpg.supplemental-metadata.json",
    ],
)
def test_full_names(name: str) -> None:
    media, photo = medium("a.jpg"), sidecar(name)
    audit = Audit(1, entries=[photo, media])
    pair(audit, "default")
    assert media.sidecars == [photo]
    assert photo.status == "processed"
    assert not audit.limitations


@given(
    st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", min_size=1
    ),
    st.integers(min_value=0, max_value=9999),
)
def test_duplicate_spelling_preserved(stem: str, number: int) -> None:
    digits = f"{number:05d}"
    names = full_names(f"{stem}({digits}).JPG")
    assert f"{stem}.JPG({digits}).json" in names
    assert f"{stem}.JPG.supplemental-metadata({digits}).json" in names


def test_name_precedes_title() -> None:
    a, b = medium("a.jpg"), medium("b.jpg", "b" * 40)
    photo = sidecar("a.jpg.json", {"url": "", "title": "b.jpg"})
    audit = Audit(1, entries=[a, b, photo])
    pair(audit, "default")
    assert [e.source.path for e in photo.associated] == ["a.jpg"]
    assert not b.sidecars
    assert not audit.limitations


@given(st.binary(min_size=20, max_size=20), st.binary(min_size=20, max_size=20))
def test_distinct_hashes_never_choose_first(first: bytes, second: bytes) -> None:
    assume(first != second)
    a, b = medium("a.jpg", first.hex(), index=0), medium("a.jpg", second.hex(), index=1)
    photo = sidecar("a.jpg.json")
    audit = Audit(1, entries=[b, photo, a])
    pair(audit, "default")
    assert a.ambiguous and b.ambiguous and photo.ambiguous
    assert not a.sidecars and not b.sidecars
    assert [f["kind"] for f in audit.findings] == ["ambiguous"]
    assert len(audit.findings[0]["takeout"]) == 3


def test_equal_hash_occurrences_share_sidecar() -> None:
    a, b = medium("a.jpg", index=0), medium("a.jpg", index=1)
    photo = sidecar("a.jpg.json")
    audit = Audit(1, entries=[a, b, photo])
    pair(audit, "default")
    assert a.sidecars == b.sidecars == [photo]
    assert not audit.limitations


@pytest.mark.parametrize(
    "name", ["unrelated.json", "abcdefgh.supp.json", "abcdefgh.supplemental-metadata.json"]
)
def test_tier_two_is_candidate(name: str) -> None:
    photo = sidecar(name, {"url": "", "title": "abcdefgh.jpg"})
    media = medium("abcdefgh.jpg")
    audit = Audit(1, entries=[media, photo])
    pair(audit, "default")
    assert media.candidate
    assert [(g["code"], g["source"]["path"]) for g in audit.limitations] == [
        ("association_candidate", name),
    ]


def test_short_prefix_does_not_associate() -> None:
    media = medium("abcdefghijk.jpg")
    photo = sidecar("abcdefg.json")
    audit = Audit(1, entries=[media, photo])
    pair(audit, "default")
    assert not photo.used
    assert {f["kind"] for f in audit.findings} == {"media_without_sidecar", "sidecar_orphan"}


def test_only_literal_edited_suffix_borrows() -> None:
    original, edited, localized = (
        medium("a.jpg"),
        medium("a-edited.jpg", "b" * 40),
        medium("a-modifie.jpg", "c" * 40),
    )
    photo = sidecar("a.jpg.json")
    audit = Audit(1, entries=[original, edited, localized, photo])
    pair(audit, "default")
    assert edited.sidecars == [photo]
    assert not localized.sidecars
    assert any(g["source"]["path"] == "a-edited.jpg" for g in audit.limitations)


def test_series_are_independent() -> None:
    media, photo = medium("a.jpg", series="first"), sidecar("a.jpg.json", series="second")
    audit = Audit(2, entries=[media, photo])
    pair(audit, "default")
    assert not media.sidecars
    assert not photo.used


def test_sidecar_only_album_requires_timestamp_and_unique_hash() -> None:
    media = medium("year/a.jpg")
    data = {"url": "", "title": "a.jpg", "photoTakenTime": {"timestamp": "10"}}
    paired, member = sidecar("year/a.jpg.json", data), sidecar("album/a.jpg.json", data)
    metadata = Entry(
        Source("s", "/part.zip", "album/metadata.json", 101),
        "album_sidecar",
        "processed",
        data={"title": "Trip"},
    )
    audit = Audit(1, entries=[media, paired, member, metadata])
    pair(audit, "default")
    assert member.used and member.candidate
    assert member.associated == [media]
    assert media.sidecars == [paired]


def test_conflict_blocks_group_without_propagating_available_fields() -> None:
    a, b = medium("one/a.jpg"), medium("two/b.jpg")
    first = sidecar("one/a.jpg.json", {"url": "", "description": "first", "favorited": True})
    second = sidecar("two/b.jpg.json", {"url": "", "description": "second"})
    audit = Audit(1, entries=[a, b, first, second])
    media = pair(audit, "default")
    combine_expectations(media, audit)
    assert a.blocked == b.blocked == {"description"}
    assert a.expected["favorite"] is True
    assert "favorite" not in b.expected
    assert [f["field"] for f in audit.findings if f["kind"] == "ambiguous"] == ["description"]
