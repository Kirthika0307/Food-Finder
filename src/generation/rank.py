"""Ask Groq to rank the shortlist, then keep only ids retrieval already returned."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from catalog.store import Restaurant
from generation.client import ChatClient, ChatError, ModelOutputError
from retrieval.retrieve import Preferences, RetrievalResult

logger = logging.getLogger(__name__)

EXPLANATION_MAX_CHARS = 400
_JSON_NUDGE = (
    "Your previous reply was not valid JSON. "
    "Reply with the JSON object only, with no markdown."
)

_SYSTEM = """You recommend restaurants only from the JSON candidates in the user message.
Copy restaurant_id exactly. Do not mention restaurants that are absent from that list.
If a field is null, do not guess a value for it.
Write 1–2 sentences for each pick.
When relaxations are present, mention which constraint was widened.
Keyword matches such as "family-friendly" are inferences from restaurant type and dishes, not verified labels. Do not present them as verified attributes.
Respond with JSON only, in this shape and nothing else:
{"summary": "one sentence", "recommendations": [{"restaurant_id": "...", "explanation": "..."}]}"""


@dataclass(frozen=True)
class RankedPick:
    restaurant_id: str
    explanation: str


@dataclass(frozen=True)
class Ranked:
    summary: str
    picks: tuple[RankedPick, ...]


def rank(
    preferences: Preferences,
    found: RetrievalResult,
    client: ChatClient,
    *,
    display_limit: int = 5,
) -> Ranked | None:
    """Return guarded picks, or None when the client or the JSON cannot be used."""
    allowed = {
        candidate.restaurant.restaurant_id: candidate.restaurant
        for candidate in found.candidates
    }
    messages = _messages(preferences, found, allowed)
    saw_invalid = False
    for attempt in range(2):
        try:
            raw = client.complete(messages)
        except ChatError as exc:
            logger.info("LLM call failed (%s); using catalog explanations.", exc.code)
            return None
        except ModelOutputError:
            saw_invalid = True
        else:
            parsed = _parse(raw, set(allowed))
            if parsed is not None:
                summary, picks = parsed
                if not picks:
                    logger.info("LLM returned no usable restaurant ids; using catalog explanations.")
                    return None
                return Ranked(summary=summary, picks=picks[:display_limit])
            saw_invalid = True
        if attempt == 0 and saw_invalid:
            messages = [*messages, {"role": "user", "content": _JSON_NUDGE}]
            continue
        break
    if saw_invalid:
        logger.info("LLM output was not valid JSON; using catalog explanations.")
    return None


def truncate_explanation(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= EXPLANATION_MAX_CHARS:
        return collapsed
    return collapsed[: EXPLANATION_MAX_CHARS - 1].rstrip() + "…"


def _messages(
    preferences: Preferences,
    found: RetrievalResult,
    allowed: dict[str, Restaurant],
) -> list[dict[str, str]]:
    payload = {
        "preferences": {
            "location": preferences.location,
            "budget": preferences.budget,
            "cuisine": preferences.cuisine,
            "min_rating": preferences.min_rating,
            "preferences": preferences.preferences,
        },
        "relaxations": [step.detail for step in found.relaxations],
        "candidates": [_candidate(allowed[candidate.restaurant.restaurant_id]) for candidate in found.candidates],
    }
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _candidate(restaurant: Restaurant) -> dict[str, object]:
    return {
        "restaurant_id": restaurant.restaurant_id,
        "name": restaurant.name,
        "cuisines": list(restaurant.cuisines),
        "rating": restaurant.rating,
        "votes": restaurant.votes,
        "cost_for_two": restaurant.cost_for_two,
        "location": restaurant.location,
        "rest_type": restaurant.rest_type,
        "dish_liked": list(restaurant.dish_liked),
        "online_order": restaurant.online_order,
        "book_table": restaurant.book_table,
    }


def _parse(raw: str, allowed: set[str]) -> tuple[str, tuple[RankedPick, ...]] | None:
    try:
        payload = json.loads(_strip_one_fence(raw))
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    items = payload.get("recommendations")
    if not isinstance(items, list):
        return None
    summary = payload.get("summary")
    summary_text = summary.strip() if isinstance(summary, str) else ""
    picks: list[RankedPick] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        restaurant_id = _id_text(item.get("restaurant_id"))
        explanation = item.get("explanation")
        if restaurant_id is None or restaurant_id not in allowed or restaurant_id in seen:
            continue
        if not isinstance(explanation, str) or not explanation.strip():
            continue
        seen.add(restaurant_id)
        picks.append(RankedPick(restaurant_id, truncate_explanation(explanation)))
    return summary_text, tuple(picks)


def _strip_one_fence(raw: str) -> str:
    text = raw.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _id_text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not value.is_integer():
            return None
        return str(int(value))
    if isinstance(value, str):
        return value
    return None

