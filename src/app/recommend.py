"""Recommendations. A Groq key ranks the shortlist; otherwise cards stay templated."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from catalog.store import Catalog, Restaurant
from generation.client import ChatClient
from generation.rank import Ranked, rank, truncate_explanation
from retrieval.retrieve import (
    EMPTY_NO_USABLE_ROWS,
    EMPTY_UNKNOWN_LOCATION,
    Preferences,
    RetrievalResult,
    parse_preferences,
    retrieve,
)

DISPLAY_LIMIT = 5

STATUS_EMPTY = "empty"
STATUS_FALLBACK = "fallback"
STATUS_OK = "ok"
SOURCE_FALLBACK = "fallback"
SOURCE_LLM = "llm"

_CARD_FIELDS = (
    "restaurant_id",
    "name",
    "cuisines",
    "rating",
    "votes",
    "cost_for_two",
    "location",
    "explanation",
)


@dataclass(frozen=True)
class RecommendationCard:
    restaurant_id: str
    name: str
    cuisines: tuple[str, ...]
    rating: float
    votes: int
    cost_for_two: int
    location: str
    explanation: str
    online_order: str
    book_table: str


@dataclass(frozen=True)
class RecommendationResponse:
    status: str
    source: str | None
    summary: str
    relaxations: tuple[str, ...]
    recommendations: tuple[RecommendationCard, ...]
    known_locations: tuple[str, ...]


def recommend(
    catalog: Catalog,
    query: Preferences | Mapping[str, Any],
    *,
    settings: Settings | None = None,
    chat_client: ChatClient | None = None,
) -> RecommendationResponse:
    """Validate, filter, and return at most five catalog-backed cards."""
    preferences = parse_preferences(query)
    found = retrieve(catalog, preferences)
    relaxations = tuple(step.detail for step in found.relaxations)
    if not found.candidates:
        return RecommendationResponse(
            status=STATUS_EMPTY,
            source=None,
            summary=_empty_summary(found.empty_reason),
            relaxations=relaxations,
            recommendations=(),
            known_locations=found.known_locations,
        )

    fallback = _fallback(found, relaxations)
    if settings is None or not settings.llm_enabled or chat_client is None:
        return fallback
    ranked = rank(preferences, found, chat_client, display_limit=DISPLAY_LIMIT)
    if ranked is None:
        return fallback
    return _from_model(found, ranked, relaxations)


def response_json(result: RecommendationResponse) -> dict[str, Any]:
    """Public JSON. Scores, prompts, phone numbers, and reviews stay out."""
    payload: dict[str, Any] = {
        "status": result.status,
        "source": result.source,
        "summary": result.summary,
        "relaxations": list(result.relaxations),
        "recommendations": [_card_json(card) for card in result.recommendations],
    }
    if result.status == STATUS_EMPTY:
        payload["known_locations"] = list(result.known_locations)
    return payload


def _fallback(
    found: RetrievalResult,
    relaxations: tuple[str, ...],
) -> RecommendationResponse:
    cards = tuple(
        _card(candidate.restaurant) for candidate in found.candidates[:DISPLAY_LIMIT]
    )
    return RecommendationResponse(
        status=STATUS_FALLBACK,
        source=SOURCE_FALLBACK,
        summary=_summary(cards),
        relaxations=relaxations,
        recommendations=cards,
        known_locations=(),
    )


def _from_model(
    found: RetrievalResult,
    ranked: Ranked,
    relaxations: tuple[str, ...],
) -> RecommendationResponse:
    by_id = {candidate.restaurant.restaurant_id: candidate.restaurant for candidate in found.candidates}
    cards = []
    for pick in ranked.picks:
        restaurant = by_id.get(pick.restaurant_id)
        if restaurant is None:
            continue
        base = _card(restaurant)
        cards.append(
            RecommendationCard(
                restaurant_id=base.restaurant_id,
                name=base.name,
                cuisines=base.cuisines,
                rating=base.rating,
                votes=base.votes,
                cost_for_two=base.cost_for_two,
                location=base.location,
                explanation=truncate_explanation(pick.explanation),
                online_order=base.online_order,
                book_table=base.book_table,
            )
        )
    if not cards:
        return _fallback(found, relaxations)
    return RecommendationResponse(
        status=STATUS_OK,
        source=SOURCE_LLM,
        summary=ranked.summary,
        relaxations=relaxations,
        recommendations=tuple(cards),
        known_locations=(),
    )


def _card(restaurant: Restaurant) -> RecommendationCard:
    if restaurant.rating is None or restaurant.cost_for_two is None:
        raise RuntimeError(
            f"Retrieval returned {restaurant.restaurant_id} without rating and cost."
        )
    location = restaurant.location or restaurant.listed_in_city
    return RecommendationCard(
        restaurant_id=restaurant.restaurant_id,
        name=restaurant.name,
        cuisines=restaurant.cuisines,
        rating=restaurant.rating,
        votes=restaurant.votes,
        cost_for_two=restaurant.cost_for_two,
        location=location,
        explanation=_explanation(restaurant, location),
        online_order=restaurant.online_order,
        book_table=restaurant.book_table,
    )


def _card_json(card: RecommendationCard) -> dict[str, Any]:
    return {
        "restaurant_id": card.restaurant_id,
        "name": card.name,
        "cuisines": list(card.cuisines),
        "rating": card.rating,
        "votes": card.votes,
        "cost_for_two": card.cost_for_two,
        "location": card.location,
        "explanation": card.explanation,
    }


def _empty_summary(reason: str | None) -> str:
    if reason == EMPTY_NO_USABLE_ROWS:
        return (
            "This locality is in the catalog, but no restaurant has both a rating and a cost."
        )
    if reason == EMPTY_UNKNOWN_LOCATION:
        return "This location is not in the catalog."
    return "No restaurants matched."


def _summary(cards: tuple[RecommendationCard, ...]) -> str:
    described = "; ".join(_cite(card) for card in cards)
    noun = "place" if len(cards) == 1 else "places"
    return f"{len(cards)} catalog {noun}: {described}."


def _cite(card: RecommendationCard) -> str:
    cuisine = _cuisine_text(card.cuisines)
    cuisine_bit = f"{cuisine}, " if cuisine else ""
    return (
        f"{card.name} ({cuisine_bit}rated {card.rating:.1f}, "
        f"{_inr(card.cost_for_two)} for two, {card.location})"
    )


def _explanation(restaurant: Restaurant, location: str) -> str:
    assert restaurant.rating is not None and restaurant.cost_for_two is not None
    cuisine = _cuisine_text(restaurant.cuisines)
    rating = f"{restaurant.rating:.1f}"
    cost = _inr(restaurant.cost_for_two)
    if cuisine:
        return (
            f"{restaurant.name} serves {cuisine} in {location}, "
            f"rated {rating}, with an estimated cost of {cost} for two."
        )
    return (
        f"{restaurant.name} is in {location}, rated {rating}, "
        f"with an estimated cost of {cost} for two."
    )


def _cuisine_text(cuisines: tuple[str, ...]) -> str:
    return ", ".join(cuisine for cuisine in cuisines if cuisine)


def _inr(cost: int) -> str:
    return f"₹{cost:,}"


def public_card_fields() -> tuple[str, ...]:
    return _CARD_FIELDS
