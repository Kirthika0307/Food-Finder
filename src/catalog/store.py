"""Read-only catalog: serving rows and in-memory indexes."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq

from catalog.paths import CATALOG_PATH, INGEST_COMMAND, META_PATH

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {
    "restaurant_id",
    "name",
    "address",
    "location",
    "listed_in_city",
    "cuisines",
    "rating",
    "votes",
    "cost_for_two",
    "rest_type",
    "dish_liked",
    "online_order",
    "book_table",
    "listed_in_type",
    "url",
}
FORBIDDEN_COLUMNS = {"phone", "reviews_list", "menu_item"}


class CatalogError(RuntimeError):
    """Raised when the serving catalog cannot be loaded."""


@dataclass(frozen=True)
class Restaurant:
    restaurant_id: str
    name: str
    address: str
    location: str
    listed_in_city: str
    cuisines: tuple[str, ...]
    rating: float | None
    votes: int
    cost_for_two: int | None
    rest_type: str
    dish_liked: tuple[str, ...]
    online_order: str
    book_table: str
    listed_in_type: str
    url: str


@dataclass(frozen=True)
class CatalogMeta:
    rows_read: int
    rows_before_dedupe: int
    rows_after_dedupe: int
    locations: tuple[str, ...]
    cuisines: tuple[str, ...]
    built_at: str


@dataclass(frozen=True)
class Catalog:
    rows: dict[str, Restaurant]
    by_location: dict[str, tuple[str, ...]]
    by_cuisine: dict[str, tuple[str, ...]]
    meta: CatalogMeta

    def get(self, restaurant_id: str) -> Restaurant | None:
        return self.rows.get(restaurant_id)


def resolve_startup_catalog(
    catalog_path: Path = CATALOG_PATH,
    meta_path: Path = META_PATH,
) -> Catalog | None:
    """Load the catalog when it is present.

    Health checks do not need a catalog. A parquet without its meta file, or an
    unreadable parquet, is a startup failure rather than an empty city.
    """
    catalog_exists = catalog_path.is_file()
    meta_exists = meta_path.is_file()
    if not catalog_exists and not meta_exists:
        logger.warning(
            "Catalog is not loaded. Run `%s` before serving recommendations.",
            INGEST_COMMAND,
        )
        return None
    return load_catalog(catalog_path, meta_path)


def load_catalog(
    catalog_path: Path = CATALOG_PATH,
    meta_path: Path = META_PATH,
) -> Catalog:
    if not catalog_path.is_file():
        raise CatalogError(
            f"Catalog file is missing: {catalog_path}. Run `{INGEST_COMMAND}`."
        )
    if not meta_path.is_file():
        raise CatalogError(
            f"catalog_meta.json is missing: {meta_path}. "
            f"Run `{INGEST_COMMAND}`. Locations will not be guessed."
        )

    try:
        table = pq.read_table(catalog_path)
    except CatalogError:
        raise
    except Exception as exc:
        raise CatalogError(
            f"Catalog parquet is unreadable: {catalog_path}. "
            f"Run `{INGEST_COMMAND}` again. "
            "The server will not start as if the city had no restaurants."
        ) from exc

    names = set(table.column_names)
    leaked = names & FORBIDDEN_COLUMNS
    if leaked:
        raise CatalogError(
            "Catalog contains fields that must not be served: "
            + ", ".join(sorted(leaked))
        )
    missing = REQUIRED_COLUMNS - names
    if missing:
        raise CatalogError(
            "Catalog is missing columns: " + ", ".join(sorted(missing))
        )
    if table.num_rows == 0:
        raise CatalogError(
            f"Catalog parquet has no restaurants: {catalog_path}. "
            f"Run `{INGEST_COMMAND}` again."
        )

    meta = _read_meta(meta_path)
    rows: dict[str, Restaurant] = {}
    location_ids: dict[str, set[str]] = {}
    cuisine_ids: dict[str, set[str]] = {}

    for raw in table.to_pylist():
        restaurant = _restaurant(raw)
        if restaurant.restaurant_id in rows:
            raise CatalogError(
                f"Duplicate restaurant_id in catalog: {restaurant.restaurant_id}"
            )
        rows[restaurant.restaurant_id] = restaurant
        for label in (restaurant.location, restaurant.listed_in_city):
            _add_index(location_ids, label, restaurant.restaurant_id)
        for cuisine in restaurant.cuisines:
            _add_index(cuisine_ids, cuisine, restaurant.restaurant_id)

    return Catalog(
        rows=rows,
        by_location={key: tuple(sorted(ids)) for key, ids in location_ids.items()},
        by_cuisine={key: tuple(sorted(ids)) for key, ids in cuisine_ids.items()},
        meta=meta,
    )


def _add_index(index: dict[str, set[str]], label: str, restaurant_id: str) -> None:
    key = label.casefold().strip()
    if not key:
        return
    index.setdefault(key, set()).add(restaurant_id)


def _restaurant(raw: dict) -> Restaurant:
    rating = raw.get("rating")
    cost = raw.get("cost_for_two")
    return Restaurant(
        restaurant_id=str(raw["restaurant_id"]),
        name=raw.get("name") or "",
        address=raw.get("address") or "",
        location=raw.get("location") or "",
        listed_in_city=raw.get("listed_in_city") or "",
        cuisines=tuple(raw.get("cuisines") or ()),
        rating=None if rating is None else float(rating),
        votes=int(raw.get("votes") or 0),
        cost_for_two=None if cost is None else int(cost),
        rest_type=raw.get("rest_type") or "",
        dish_liked=tuple(raw.get("dish_liked") or ()),
        online_order=raw.get("online_order") or "",
        book_table=raw.get("book_table") or "",
        listed_in_type=raw.get("listed_in_type") or "",
        url=raw.get("url") or "",
    )


def _read_meta(path: Path) -> CatalogMeta:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(
            f"catalog_meta.json is unreadable: {path}. Run `{INGEST_COMMAND}`."
        ) from exc
    if not isinstance(payload, dict):
        raise CatalogError(f"catalog_meta.json is unreadable: {path}.")
    try:
        return CatalogMeta(
            rows_read=int(payload["rows_read"]),
            rows_before_dedupe=int(payload["rows_before_dedupe"]),
            rows_after_dedupe=int(payload["rows_after_dedupe"]),
            locations=tuple(payload["locations"]),
            cuisines=tuple(payload["cuisines"]),
            built_at=str(payload["built_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CatalogError(
            f"catalog_meta.json is missing required fields: {path}. "
            f"Run `{INGEST_COMMAND}`."
        ) from exc
