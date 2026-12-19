"""Clean, dedupe, and publish the serving catalog."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

import pyarrow as pa
import pyarrow.parquet as pq

from catalog.paths import CATALOG_PATH, DATA_DIR, META_PATH
from ingest.parse import (
    match_key,
    normalize_text,
    parse_cost,
    parse_rating,
    parse_votes,
    split_list,
)

IdFn = Callable[[str, str], str]

OMITTED_COLUMNS = ("reviews_list", "menu_item", "phone")

CATALOG_SCHEMA = pa.schema(
    [
        ("restaurant_id", pa.string()),
        ("name", pa.string()),
        ("address", pa.string()),
        ("location", pa.string()),
        ("listed_in_city", pa.string()),
        ("cuisines", pa.list_(pa.string())),
        ("rating", pa.float64()),
        ("votes", pa.int64()),
        ("cost_for_two", pa.int64()),
        ("rest_type", pa.string()),
        ("dish_liked", pa.list_(pa.string())),
        ("online_order", pa.string()),
        ("book_table", pa.string()),
        ("listed_in_type", pa.string()),
        ("url", pa.string()),
    ]
)


class IngestError(RuntimeError):
    """Raised when a catalog cannot be published."""


@dataclass(frozen=True)
class IngestResult:
    rows_read: int
    rows_before_dedupe: int
    rows_after_dedupe: int
    catalog_path: Path
    meta_path: Path


@dataclass
class _Candidate:
    name_key: str
    address_key: str
    votes: int
    rating: float | None
    url_key: str
    first_seen: int
    record: dict[str, Any]


def restaurant_id(name_key: str, address_key: str) -> str:
    digest = hashlib.sha256(f"{name_key}\n{address_key}".encode("utf-8")).hexdigest()
    return digest[:16]


def strip_url_query(value: object) -> str:
    text = normalize_text(value)
    if not text:
        return ""
    parts = urlsplit(text)
    if not parts.scheme and not parts.netloc:
        return text.split("?", 1)[0]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def clean_source_row(row: dict[str, Any], first_seen: int) -> _Candidate | None:
    """Map one dataset row to a candidate. Drop rows with no name or address."""
    name = normalize_text(row.get("name"))
    address = normalize_text(row.get("address"))
    name_key = name.casefold()
    address_key = address.casefold()
    if not name_key or not address_key:
        return None

    rating = parse_rating(row.get("rate"))
    votes = parse_votes(row.get("votes"))
    url = strip_url_query(row.get("url"))
    record = {
        "name": name,
        "address": address,
        "location": normalize_text(row.get("location")),
        "listed_in_city": normalize_text(row.get("listed_in(city)")),
        "cuisines": split_list(row.get("cuisines")),
        "rating": rating,
        "votes": votes,
        "cost_for_two": parse_cost(row.get("approx_cost(for two people)")),
        "rest_type": normalize_text(row.get("rest_type")),
        "dish_liked": split_list(row.get("dish_liked")),
        "online_order": normalize_text(row.get("online_order")),
        "book_table": normalize_text(row.get("book_table")),
        "listed_in_type": normalize_text(row.get("listed_in(type)")),
        "url": url,
    }
    return _Candidate(
        name_key=name_key,
        address_key=address_key,
        votes=votes,
        rating=rating,
        url_key=match_key(url),
        first_seen=first_seen,
        record=record,
    )


def prefer_candidate(candidate: _Candidate, incumbent: _Candidate) -> bool:
    """True when candidate should replace incumbent."""
    if candidate.votes != incumbent.votes:
        return candidate.votes > incumbent.votes
    candidate_rating = -1.0 if candidate.rating is None else candidate.rating
    incumbent_rating = -1.0 if incumbent.rating is None else incumbent.rating
    if candidate_rating != incumbent_rating:
        return candidate_rating > incumbent_rating
    if candidate.url_key != incumbent.url_key:
        if not candidate.url_key:
            return False
        if not incumbent.url_key:
            return True
        return candidate.url_key < incumbent.url_key
    return False


def dedupe_candidates(candidates: Iterable[_Candidate]) -> list[_Candidate]:
    chosen: dict[tuple[str, str], _Candidate] = {}
    for candidate in candidates:
        key = (candidate.name_key, candidate.address_key)
        incumbent = chosen.get(key)
        if incumbent is None or prefer_candidate(candidate, incumbent):
            chosen[key] = candidate
    return list(chosen.values())


def assign_ids(
    candidates: Iterable[_Candidate],
    id_fn: IdFn = restaurant_id,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: dict[str, tuple[str, str]] = {}
    for candidate in candidates:
        identity = (candidate.name_key, candidate.address_key)
        restaurant = id_fn(*identity)
        previous = seen.get(restaurant)
        if previous is not None and previous != identity:
            raise IngestError(
                "restaurant_id collision between two different restaurants. "
                "Ingest stopped so unrelated rows were not merged."
            )
        seen[restaurant] = identity
        record = dict(candidate.record)
        record["restaurant_id"] = restaurant
        records.append(record)
    records.sort(key=lambda record: record["restaurant_id"])
    return records


def build_records(
    rows: Iterable[dict[str, Any]],
    id_fn: IdFn = restaurant_id,
) -> tuple[list[dict[str, Any]], int, int]:
    """Return serving records, rows read, and rows that entered dedupe."""
    candidates: list[_Candidate] = []
    rows_read = 0
    for row in rows:
        rows_read += 1
        # Drop fields that must never be copied onto a serving record.
        row.pop("reviews_list", None)
        row.pop("menu_item", None)
        row.pop("phone", None)
        candidate = clean_source_row(row, rows_read)
        if candidate is not None:
            candidates.append(candidate)
    records = assign_ids(dedupe_candidates(candidates), id_fn)
    return records, rows_read, len(candidates)


def run_ingest(
    rows: Iterable[dict[str, Any]],
    output_dir: Path | None = None,
    id_fn: IdFn = restaurant_id,
) -> IngestResult:
    """Publish a catalog. An exception before publish leaves any existing files in place."""
    records, rows_read, rows_before = build_records(rows, id_fn)
    if not records:
        raise IngestError(
            "Ingest produced no restaurants. The existing catalog was left unchanged."
        )
    directory = DATA_DIR if output_dir is None else output_dir
    catalog_path = directory / CATALOG_PATH.name
    meta_path = directory / META_PATH.name
    meta = _meta(records, rows_read, rows_before)
    _publish(records, meta, catalog_path, meta_path)
    return IngestResult(
        rows_read=rows_read,
        rows_before_dedupe=rows_before,
        rows_after_dedupe=len(records),
        catalog_path=catalog_path,
        meta_path=meta_path,
    )


def iter_dataset_rows(limit: int | None = None) -> Iterator[dict[str, Any]]:
    """Stream the Hugging Face dataset. Imports datasets only when ingest runs."""
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise IngestError(
            "The datasets package is not installed. Run pip install -r requirements.txt."
        ) from exc

    try:
        dataset = load_dataset(
            "ManikaSaini/zomato-restaurant-recommendation",
            split="train",
            streaming=True,
        )
    except Exception as exc:
        raise IngestError(
            "Could not download the Zomato dataset. The existing catalog was left unchanged. "
            f"{exc}"
        ) from exc

    produced = 0
    for row in dataset:
        yield dict(row)
        produced += 1
        if limit is not None and produced >= limit:
            break


def _meta(
    records: list[dict[str, Any]],
    rows_read: int,
    rows_before: int,
) -> dict[str, Any]:
    return {
        "rows_read": rows_read,
        "rows_before_dedupe": rows_before,
        "rows_after_dedupe": len(records),
        "locations": _unique_display(
            value
            for record in records
            for value in (record["location"], record["listed_in_city"])
        ),
        "cuisines": _unique_display(
            cuisine for record in records for cuisine in record["cuisines"]
        ),
        "built_at": datetime.now(timezone.utc).isoformat(),
    }


def _unique_display(values: Iterable[str]) -> list[str]:
    chosen: dict[str, str] = {}
    for value in values:
        text = normalize_text(value)
        if not text:
            continue
        chosen.setdefault(text.casefold(), text)
    return [chosen[key] for key in sorted(chosen)]


def _publish(
    records: list[dict[str, Any]],
    meta: dict[str, Any],
    catalog_path: Path,
    meta_path: Path,
) -> None:
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_catalog = catalog_path.with_suffix(".parquet.staging")
    tmp_meta = meta_path.with_suffix(".json.staging")
    try:
        table = pa.Table.from_pylist(records, schema=CATALOG_SCHEMA)
        leaked = set(table.column_names) & set(OMITTED_COLUMNS)
        if leaked:
            raise IngestError(f"Serving schema leaked private columns: {sorted(leaked)}")
        pq.write_table(table, tmp_catalog)
        tmp_meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        _replace(tmp_catalog, catalog_path)
        _replace(tmp_meta, meta_path)
    finally:
        for path in (tmp_catalog, tmp_meta):
            if path.exists():
                path.unlink()


def _replace(source: Path, destination: Path) -> None:
    try:
        os.replace(source, destination)
    except PermissionError as exc:
        raise IngestError(
            f"Could not replace {destination.name} because the file is open. "
            "Stop the server and run ingest again. The previous file was not truncated."
        ) from exc
