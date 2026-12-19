import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from catalog.paths import INGEST_COMMAND
from catalog.store import CatalogError, load_catalog, resolve_startup_catalog
from ingest.build import CATALOG_SCHEMA, run_ingest
from sample_rows import source


def test_null_rating_and_cost_round_trip(tmp_path) -> None:
    result = run_ingest(
        [source(rate="NEW", **{"approx_cost(for two people)": "-"})],
        tmp_path,
    )
    catalog = load_catalog(result.catalog_path, result.meta_path)
    restaurant = next(iter(catalog.rows.values()))

    assert restaurant.rating is None
    assert restaurant.cost_for_two is None


def test_lookup_returns_serving_fields(tmp_path) -> None:
    result = run_ingest([source()], tmp_path)
    catalog = load_catalog(result.catalog_path, result.meta_path)
    restaurant = catalog.get(next(iter(catalog.rows)))

    assert restaurant is not None
    assert restaurant.name == "Jalsa"
    assert restaurant.cuisines == ("North Indian", "Mughlai")
    assert restaurant.rating == 4.1
    assert restaurant.votes == 10
    assert restaurant.cost_for_two == 800
    assert restaurant.location == "Banashankari"
    assert restaurant.rest_type == "Casual Dining"
    assert restaurant.dish_liked == ("Pasta", "Lunch Buffet")
    assert restaurant.online_order == "Yes"
    assert restaurant.book_table == "Yes"
    assert "banashankari" in catalog.by_location
    assert "north indian" in catalog.by_cuisine


def test_meta_lists_localities_and_not_delhi(tmp_path) -> None:
    result = run_ingest(
        [source(), source(name="Spice Elephant", address="80 Feet Road", location="Banashankari")],
        tmp_path,
    )
    meta = json.loads(result.meta_path.read_text(encoding="utf-8"))

    assert "Banashankari" in meta["locations"]
    assert "Delhi" not in meta["locations"]
    assert "North Indian" in meta["cuisines"]


def test_location_and_listed_city_are_both_indexed(tmp_path) -> None:
    result = run_ingest(
        [source(**{"listed_in(city)": "Jayanagar"})],
        tmp_path,
    )
    catalog = load_catalog(result.catalog_path, result.meta_path)
    restaurant_id = next(iter(catalog.rows))

    assert catalog.by_location["banashankari"] == (restaurant_id,)
    assert catalog.by_location["jayanagar"] == (restaurant_id,)


def test_missing_catalog_names_the_ingest_command(tmp_path) -> None:
    with pytest.raises(CatalogError, match=INGEST_COMMAND):
        load_catalog(tmp_path / "catalog.parquet", tmp_path / "catalog_meta.json")


def test_missing_files_do_not_block_startup(tmp_path) -> None:
    assert (
        resolve_startup_catalog(tmp_path / "catalog.parquet", tmp_path / "catalog_meta.json")
        is None
    )


def test_parquet_without_meta_fails(tmp_path) -> None:
    result = run_ingest([source()], tmp_path)
    result.meta_path.unlink()

    with pytest.raises(CatalogError, match="catalog_meta.json"):
        load_catalog(result.catalog_path, result.meta_path)


def test_unreadable_parquet_fails(tmp_path) -> None:
    catalog_path = tmp_path / "catalog.parquet"
    meta_path = tmp_path / "catalog_meta.json"
    catalog_path.write_text("not a parquet", encoding="utf-8")
    meta_path.write_text("{}", encoding="utf-8")

    with pytest.raises(CatalogError, match="unreadable"):
        load_catalog(catalog_path, meta_path)


def test_private_column_is_rejected(tmp_path) -> None:
    catalog_path = tmp_path / "catalog.parquet"
    meta_path = tmp_path / "catalog_meta.json"
    table = pa.table({"restaurant_id": ["abc"], "phone": ["080"]})
    pq.write_table(table, catalog_path)
    meta_path.write_text(
        json.dumps(
            {
                "rows_read": 1,
                "rows_before_dedupe": 1,
                "rows_after_dedupe": 1,
                "locations": [],
                "cuisines": [],
                "built_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CatalogError, match="phone"):
        load_catalog(catalog_path, meta_path)


def test_empty_catalog_is_rejected(tmp_path) -> None:
    catalog_path = tmp_path / "catalog.parquet"
    meta_path = tmp_path / "catalog_meta.json"
    pq.write_table(pa.Table.from_pylist([], schema=CATALOG_SCHEMA), catalog_path)
    meta_path.write_text(
        json.dumps(
            {
                "rows_read": 0,
                "rows_before_dedupe": 0,
                "rows_after_dedupe": 0,
                "locations": [],
                "cuisines": [],
                "built_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CatalogError, match="no restaurants"):
        load_catalog(catalog_path, meta_path)
