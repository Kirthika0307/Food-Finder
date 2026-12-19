"""Build data/catalog.parquet from the Hugging Face Zomato dataset."""

from __future__ import annotations

import argparse
import sys

from catalog.paths import INGEST_COMMAND
from ingest.build import IngestError, iter_dataset_rows, run_ingest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the restaurant catalog.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Read only the first N source rows. Omit this for a full ingest.",
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("Limit must be a positive number.", file=sys.stderr)
        return 1

    try:
        result = run_ingest(iter_dataset_rows(args.limit))
    except IngestError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(f"rows before dedupe: {result.rows_before_dedupe}")
    print(f"rows after dedupe: {result.rows_after_dedupe}")
    print(f"rows read: {result.rows_read}")
    print(f"catalog: {result.catalog_path}")
    print(f"meta: {result.meta_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
