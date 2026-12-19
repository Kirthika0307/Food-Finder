"""Filter, relax, and score catalog rows. This phase does not call a model."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.config import budget_for_cost
from catalog.store import Catalog, Restaurant
from ingest.parse import match_key

# The form and POST /recommendations must use this same cap.
PREFERENCE_MAX_LENGTH = 500
CANDIDATE_LIMIT = 15
MIN_RESULTS = 5
# Queries shorter than this stay exact, so "BT" does not hit every "BTM" row.
MIN_LOCATION_PREFIX = 4
# Cuisine tokens shorter than this stay exact, so "ba" does not hit "Bakery".
MIN_CUISINE_CONTAINS = 3

EMPTY_UNKNOWN_LOCATION = "unknown_location"
EMPTY_NO_USABLE_ROWS = "no_usable_rows"

# Small additive bonus. It cannot override location, cuisine, budget, or rating.
_SOFT_HIT = 0.5
_SOFT_CAP = 2.0
_KEYWORD = re.compile(r"[a-z0-9]+")
# "quick" and "family" are not verified labels. They only boost type and dish text.
_MAPPED_TERMS = {
    "quick": ("quick bites", "fast food"),
    "family": ("casual dining", "buffet"),
}


class RetrievalError(ValueError):
    """Raised when a preference object cannot be filtered."""


@dataclass(frozen=True)
class Preferences:
    location: str
    budget: str
    cuisine: str
    min_rating: float = 3.5
    preferences: str = ""


@dataclass(frozen=True)
class Relaxation:
    """One constraint dropped while trying to reach five rows."""

    constraint: str
    detail: str


@dataclass(frozen=True)
class Candidate:
    restaurant: Restaurant
    score: float


@dataclass(frozen=True)
class RetrievalResult:
    candidates: tuple[Candidate, ...]
    relaxations: tuple[Relaxation, ...]
    known_locations: tuple[str, ...]
    location_matched: bool
    empty_reason: str | None


def retrieve(catalog: Catalog, query: Preferences | Mapping[str, Any]) -> RetrievalResult:
    """Return at most 15 scored rows for a validated preference query."""
    raw = query if isinstance(query, Preferences) else parse_preferences(query)
    preferences = _normalize(raw)

    location_ids = _location_ids(catalog, preferences.location)
    if not location_ids:
        return RetrievalResult(
            candidates=(),
            relaxations=(),
            known_locations=catalog.meta.locations,
            location_matched=False,
            empty_reason=EMPTY_UNKNOWN_LOCATION,
        )

    cuisine_active = bool(preferences.cuisine)
    cuisine_ids = _cuisine_ids(catalog, preferences.cuisine) if cuisine_active else None
    budget_widened = False
    min_rating = preferences.min_rating
    relaxations: list[Relaxation] = []

    chosen = _filter_rows(
        catalog,
        location_ids,
        cuisine_ids if cuisine_active else None,
        min_rating,
        preferences.budget,
        budget_widened,
    )
    while len(chosen) < MIN_RESULTS:
        if cuisine_active:
            cuisine_active = False
            relaxations.append(Relaxation("cuisine", "dropped cuisine"))
        elif not budget_widened:
            budget_widened = True
            relaxations.append(
                Relaxation("budget", _budget_detail(preferences.budget))
            )
        elif min_rating > 0:
            previous = min_rating
            min_rating = _lower_rating(min_rating)
            relaxations.append(
                Relaxation(
                    "min_rating",
                    "lowered minimum rating from "
                    f"{_format_rating(previous)} to {_format_rating(min_rating)}",
                )
            )
        else:
            break
        chosen = _filter_rows(
            catalog,
            location_ids,
            cuisine_ids if cuisine_active else None,
            min_rating,
            preferences.budget,
            budget_widened,
        )

    ranked = [
        Candidate(
            restaurant=restaurant,
            score=_score(restaurant, preferences.preferences),
        )
        for restaurant in chosen
    ]
    ranked.sort(key=lambda item: (-item.score, item.restaurant.restaurant_id))
    candidates = tuple(ranked[:CANDIDATE_LIMIT])
    if not candidates:
        return RetrievalResult(
            candidates=(),
            relaxations=tuple(relaxations),
            known_locations=(),
            location_matched=True,
            empty_reason=EMPTY_NO_USABLE_ROWS,
        )
    return RetrievalResult(
        candidates=candidates,
        relaxations=tuple(relaxations),
        known_locations=(),
        location_matched=True,
        empty_reason=None,
    )


def parse_preferences(payload: Mapping[str, Any]) -> Preferences:
    """Read a request object. Keys other than the five preference fields are ignored."""
    if isinstance(payload, Preferences):
        return payload
    if not isinstance(payload, Mapping):
        raise RetrievalError("Preferences must be an object.")
    min_rating = payload.get("min_rating", None)
    if "min_rating" not in payload:
        min_rating = None
    preferences = payload.get("preferences", None)
    if "preferences" not in payload:
        preferences = None
    return Preferences(
        location=_required_text(payload.get("location"), "location"),
        budget=_budget(payload.get("budget")),
        cuisine=_optional_text(payload.get("cuisine"), "cuisine"),
        min_rating=_min_rating(min_rating, omitted="min_rating" not in payload),
        preferences=_preference_text(preferences, omitted="preferences" not in payload),
    )


def _normalize(preferences: Preferences) -> Preferences:
    """Apply the same checks to a hand-built Preferences object."""
    return Preferences(
        location=_required_text(preferences.location, "location"),
        budget=_budget(preferences.budget),
        cuisine=_optional_text(preferences.cuisine, "cuisine"),
        min_rating=_min_rating(preferences.min_rating, omitted=False),
        preferences=_preference_text(preferences.preferences, omitted=False),
    )


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise RetrievalError(f"{field} is required.")
    text = " ".join(value.split())
    if not text:
        raise RetrievalError(f"{field} is required.")
    return text


def _optional_text(value: object, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RetrievalError(f"{field} must be text.")
    return " ".join(value.split())


def _budget(value: object) -> str:
    if not isinstance(value, str):
        raise RetrievalError("budget must be low, medium, or high.")
    band = value.strip().casefold()
    if band not in {"low", "medium", "high"}:
        raise RetrievalError("budget must be low, medium, or high.")
    return band


def _min_rating(value: object, *, omitted: bool) -> float:
    if omitted or value is None:
        return 3.5
    if isinstance(value, bool):
        raise RetrievalError("min_rating must be between 0 and 5.")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            number = float(text)
        except ValueError as exc:
            raise RetrievalError("min_rating must be between 0 and 5.") from exc
    else:
        raise RetrievalError("min_rating must be between 0 and 5.")
    if math.isnan(number) or number < 0 or number > 5:
        raise RetrievalError("min_rating must be between 0 and 5.")
    return number


def _preference_text(value: object, *, omitted: bool) -> str:
    if omitted or value is None:
        return ""
    if not isinstance(value, str):
        raise RetrievalError("preferences must be text.")
    if len(value) > PREFERENCE_MAX_LENGTH:
        raise RetrievalError(
            f"preferences must be at most {PREFERENCE_MAX_LENGTH} characters."
        )
    return " ".join(value.split())


def _location_ids(catalog: Catalog, location: str) -> set[str]:
    """Match a locality exactly, then by prefix when the query is long enough.

    Prefix keeps "Banas" on Banashankari. It does not treat "Bangalore" as
    Central Bangalore, because that string does not start with the query.
    """
    token = match_key(location)
    exact: set[str] = set()
    for key, members in catalog.by_location.items():
        if key == token:
            exact.update(members)
    if exact or len(token) < MIN_LOCATION_PREFIX:
        return exact
    partial: set[str] = set()
    for key, members in catalog.by_location.items():
        if key.startswith(token):
            partial.update(members)
    return partial


def _cuisine_ids(catalog: Catalog, cuisine: str) -> set[str]:
    tokens = tuple(
        token for part in cuisine.split(",") if (token := match_key(part))
    )
    matched: set[str] = set()
    for key, members in catalog.by_cuisine.items():
        if _cuisine_key_matches(key, tokens):
            matched.update(members)
    return matched


def _cuisine_key_matches(key: str, tokens: tuple[str, ...]) -> bool:
    for token in tokens:
        if token == key:
            return True
        if len(token) >= MIN_CUISINE_CONTAINS and token in key:
            return True
    return False


def _filter_rows(
    catalog: Catalog,
    location_ids: set[str],
    cuisine_ids: set[str] | None,
    min_rating: float,
    budget: str,
    budget_widened: bool,
) -> list[Restaurant]:
    chosen: list[Restaurant] = []
    for restaurant_id in location_ids:
        restaurant = catalog.rows.get(restaurant_id)
        if restaurant is None:
            continue
        if restaurant.rating is None or restaurant.cost_for_two is None:
            continue
        if restaurant.rating < min_rating:
            continue
        if not _cost_allowed(restaurant.cost_for_two, budget, budget_widened):
            continue
        if cuisine_ids is not None and restaurant.restaurant_id not in cuisine_ids:
            continue
        chosen.append(restaurant)
    return chosen


def _cost_allowed(cost: int, budget: str, widened: bool) -> bool:
    band = budget_for_cost(cost)
    if not widened:
        return band == budget
    if budget == "low":
        return band in {"low", "medium"}
    if budget == "high":
        return band in {"medium", "high"}
    return True


def _budget_detail(budget: str) -> str:
    if budget == "low":
        return "widened budget from low to include medium"
    if budget == "high":
        return "widened budget from high to include medium"
    return "medium widened to all budgets"


def _lower_rating(current: float) -> float:
    lowered = round(current - 0.5, 1)
    if lowered < 0:
        return 0.0
    return float(lowered)


def _format_rating(value: float) -> str:
    return f"{value:.1f}"


def _score(restaurant: Restaurant, preferences: str) -> float:
    votes = restaurant.votes if restaurant.votes > 0 else 0
    rating = restaurant.rating if restaurant.rating is not None else 0.0
    return rating * math.log(1 + votes) + _soft_bonus(restaurant, preferences)


def _soft_bonus(restaurant: Restaurant, preferences: str) -> float:
    if not preferences:
        return 0.0
    haystack = " ".join(
        (
            restaurant.rest_type,
            restaurant.listed_in_type,
            " ".join(restaurant.dish_liked),
            " ".join(restaurant.cuisines),
        )
    ).casefold()
    bonus = 0.0
    seen: set[str] = set()
    for token in _KEYWORD.findall(preferences.casefold()):
        if token in seen:
            continue
        seen.add(token)
        if token in _MAPPED_TERMS:
            if any(_term_in(haystack, phrase) for phrase in _MAPPED_TERMS[token]):
                bonus += _SOFT_HIT
            continue
        if len(token) >= MIN_CUISINE_CONTAINS and _term_in(haystack, token):
            bonus += _SOFT_HIT
    return min(bonus, _SOFT_CAP)


def _term_in(haystack: str, term: str) -> bool:
    return (
        re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", haystack) is not None
    )
