from collections.abc import Iterator

import pyarrow.parquet as pq
import pytest

from ingest.build import IngestError, build_records, run_ingest
from sample_rows import source


def test_duplicate_listings_keep_the_higher_vote_count() -> None:
    records, rows_read, rows_before = build_records(
        [
            source(votes=10, **{"listed_in(type)": "Buffet"}),
            source(votes=50, rate="3.0/5", **{"listed_in(type)": "Delivery"}),
        ]
    )

    assert rows_read == 2
    assert rows_before == 2
    assert len(records) == 1
    assert records[0]["votes"] == 50
    assert records[0]["listed_in_type"] == "Delivery"
    assert records[0]["rating"] == 3.0


def test_same_name_and_address_share_one_id_across_runs() -> None:
    first, _, _ = build_records([source(votes=10), source(votes=50)])
    second, _, _ = build_records([source(votes=50), source(votes=10)])

    assert first[0]["restaurant_id"] == second[0]["restaurant_id"]


def test_different_addresses_stay_separate() -> None:
    records, _, _ = build_records(
        [source(), source(address="Somewhere else", votes=99)]
    )

    assert len(records) == 2
    assert records[0]["restaurant_id"] != records[1]["restaurant_id"]


def test_name_case_and_whitespace_dedupe() -> None:
    records, _, rows_before = build_records(
        [source(name="Jalsa", votes=5), source(name="  jalsa  ", votes=9)]
    )

    assert rows_before == 2
    assert len(records) == 1
    assert records[0]["votes"] == 9


def test_equal_votes_keep_the_higher_rating() -> None:
    records, _, _ = build_records(
        [source(votes=10, rate="3.2/5"), source(votes=10, rate="4.6/5")]
    )

    assert records[0]["rating"] == 4.6


def test_tie_uses_normalized_url_then_first_seen() -> None:
    by_url, _, _ = build_records(
        [
            source(url="https://example.test/b"),
            source(url="https://example.test/a"),
        ]
    )
    assert by_url[0]["url"] == "https://example.test/a"

    by_order, _, _ = build_records(
        [source(name="Jalsa", url=""), source(name="JALSA", url="")]
    )
    assert by_order[0]["name"] == "Jalsa"


def test_empty_name_or_address_is_dropped() -> None:
    records, rows_read, rows_before = build_records(
        [source(name=" "), source(address=""), source()]
    )

    assert rows_read == 3
    assert rows_before == 1
    assert len(records) == 1


def test_mojibake_name_is_kept() -> None:
    records, _, _ = build_records([source(name="CafÃ© Down The Alley")])

    assert records[0]["name"] == "CafÃ© Down The Alley"


def test_null_rating_and_cost_are_stored() -> None:
    records, _, _ = build_records(
        [source(rate="NEW", **{"approx_cost(for two people)": "-"})]
    )

    assert records[0]["rating"] is None
    assert records[0]["cost_for_two"] is None
    assert records[0]["cuisines"] == ["North Indian", "Mughlai"]


def test_url_query_is_stripped_and_private_fields_are_absent() -> None:
    records, _, _ = build_records([source()])

    assert records[0]["url"] == "https://www.zomato.com/bangalore/jalsa"
    assert "phone" not in records[0]
    assert "reviews_list" not in records[0]
    assert "menu_item" not in records[0]


def test_hash_collision_stops_ingest() -> None:
    def same_id(name_key: str, address_key: str) -> str:
        return "same"

    with pytest.raises(IngestError, match="collision"):
        build_records(
            [source(name="A", address="1 One Road"), source(name="B", address="2 Two Road")],
            same_id,
        )


def test_publish_round_trip_omits_private_columns(tmp_path) -> None:
    result = run_ingest(
        [source(dish_liked=None, cuisines=None, location="Banashankari")],
        tmp_path,
    )

    schema_names = set(pq.read_schema(result.catalog_path).names)
    assert "phone" not in schema_names
    assert "reviews_list" not in schema_names
    assert "menu_item" not in schema_names
    assert result.rows_before_dedupe == 1
    assert result.rows_after_dedupe == 1


def test_failed_download_leaves_the_previous_catalog(tmp_path) -> None:
    run_ingest([source(votes=10)], tmp_path)
    original = (tmp_path / "catalog.parquet").read_bytes()

    def fail() -> Iterator[dict]:
        yield source(votes=99)
        raise RuntimeError("download failed")

    with pytest.raises(RuntimeError, match="download failed"):
        run_ingest(fail(), tmp_path)

    assert (tmp_path / "catalog.parquet").read_bytes() == original


def test_file_lock_does_not_truncate_the_catalog(tmp_path, monkeypatch) -> None:
    run_ingest([source(votes=10)], tmp_path)
    original = (tmp_path / "catalog.parquet").read_bytes()

    def locked(source_path, destination_path) -> None:
        raise PermissionError("file is open")

    monkeypatch.setattr("ingest.build.os.replace", locked)

    with pytest.raises(IngestError, match="file is open"):
        run_ingest([source(votes=99)], tmp_path)

    assert (tmp_path / "catalog.parquet").read_bytes() == original
    assert not (tmp_path / "catalog.parquet.staging").exists()
