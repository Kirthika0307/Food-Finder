import pytest

from ingest.parse import parse_cost, parse_rating, parse_votes


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4.1/5", 4.1),
        ("4.1 /5", 4.1),
        ("4.1/ 5", 4.1),
        ("  4.1/5  ", 4.1),
        (4.1, 4.1),
        (4, 4.0),
        ("NEW", None),
        ("-", None),
        ("", None),
        (None, None),
        (6, None),
        (-0.1, None),
        ("not a rating", None),
    ],
)
def test_parse_rating(raw: object, expected: float | None) -> None:
    assert parse_rating(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("800", 800),
        ("1,200", 1200),
        ("₹800", 800),
        ("-", None),
        ("", None),
        (None, None),
        ("no digits", None),
        ("0", 0),
        (0, 0),
    ],
)
def test_parse_cost(raw: object, expected: int | None) -> None:
    assert parse_cost(raw) == expected


def test_negative_votes_become_zero() -> None:
    assert parse_votes(-5) == 0
    assert parse_votes(None) == 0
    assert parse_votes("1,556") == 1556
