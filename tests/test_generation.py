"""Phase 4: Groq ranking stays inside the retrieval shortlist."""

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.main import create_app
from generation.client import TEMPERATURE, ChatError, HttpChatClient, ModelOutputError
from retrieval.retrieve import retrieve
from test_retrieval import catalog_of, restaurant

QUERY = {
    "location": "Banashankari",
    "budget": "medium",
    "cuisine": "Italian",
    "min_rating": 4,
    "preferences": "quiet-secret-preference",
}


class ScriptedClient:
    def __init__(self, replies: list[object]) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        if not isinstance(item, str):
            raise AssertionError("scripted reply must be text or an error")
        return item


def enabled_settings() -> Settings:
    return Settings(
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="secret-key",
        llm_model="openai/gpt-oss-120b",
        llm_timeout_seconds=20.0,
        llm_enabled=True,
    )


def rows() -> list:
    made = []
    for index, votes in enumerate((10, 100, 50)):
        made.append(
            restaurant(
                restaurant_id=f"{index:02d}",
                name=f"Place {index}",
                address=f"{index} Road",
                cuisines=("Italian",),
                rating=4.2,
                votes=votes,
                cost_for_two=550,
                online_order="Yes",
                book_table="No",
            )
        )
    return made


def payload(*picks: dict[str, object], summary: str = "One sentence.") -> str:
    return json.dumps({"summary": summary, "recommendations": list(picks)})


def test_unknown_id_is_dropped_and_facts_come_from_the_catalog() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        [
            payload(
                {
                    "restaurant_id": "not-real",
                    "explanation": "Invented place.",
                    "name": "Fake Name",
                    "rating": 9.9,
                    "cost_for_two": 1,
                },
                {
                    "restaurant_id": "00",
                    "explanation": "Known sunny room.",
                    "name": "Fake Name",
                    "rating": 9.9,
                },
            )
        ]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    response = client.post("/recommendations", json=QUERY)

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "ok"
    assert body["source"] == "llm"
    assert body["summary"] == "One sentence."
    assert [card["restaurant_id"] for card in body["recommendations"]] == ["00"]
    card = body["recommendations"][0]
    assert card["name"] == "Place 0"
    assert card["rating"] == 4.2
    assert card["cost_for_two"] == 550
    assert card["cuisines"] == ["Italian"]
    assert card["explanation"] == "Known sunny room."
    assert "Fake Name" not in response.text
    assert len(scripted.calls) == 1
    assert "family-friendly" in scripted.calls[0][0]["content"]
    assert "secret-key" not in scripted.calls[0][1]["content"]
    assert "phone" not in scripted.calls[0][1]["content"]


def test_timeout_falls_back_to_catalog_cards(
    caplog: pytest.LogCaptureFixture,
) -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient([ChatError("timeout")])
    client = TestClient(create_app(enabled_settings(), catalog, scripted))
    expected = [
        item.restaurant.restaurant_id
        for item in retrieve(catalog, QUERY).candidates[:5]
    ]

    with caplog.at_level(logging.INFO):
        response = client.post("/recommendations", json=QUERY)

    body = response.json()
    assert body["status"] == "fallback"
    assert body["source"] == "fallback"
    assert [card["restaurant_id"] for card in body["recommendations"]] == expected
    assert "serves Italian" in body["recommendations"][0]["explanation"]
    assert len(scripted.calls) == 1
    assert "secret-key" not in caplog.text
    assert "quiet-secret-preference" not in caplog.text
    assert "timeout" in caplog.text


def test_disabled_provider_does_not_call_the_client() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient([ChatError("timeout")])
    client = TestClient(create_app(load_settings({}), catalog, scripted))

    response = client.post("/recommendations", json=QUERY)

    assert response.json()["source"] == "fallback"
    assert scripted.calls == []


def test_markdown_fence_numeric_id_and_duplicates() -> None:
    catalog = catalog_of(
        restaurant(
            restaurant_id="7",
            name="Seven",
            address="7 Road",
            cuisines=("Italian",),
            rating=4.4,
            cost_for_two=600,
        )
    )
    raw = """```json
{"summary":"Kept.","recommendations":[
  {"restaurant_id": 7, "explanation":"First."},
  {"restaurant_id": "7", "explanation":"Duplicate."}
]}
```"""
    scripted = ScriptedClient([raw])
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "llm"
    assert [card["restaurant_id"] for card in body["recommendations"]] == ["7"]
    assert body["recommendations"][0]["explanation"] == "First."
    assert body["recommendations"][0]["name"] == "Seven"


def test_invalid_json_retries_once_then_falls_back() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(["nope", "still nope"])
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "fallback"
    assert len(scripted.calls) == 2
    assert "JSON object only" in scripted.calls[1][-1]["content"]


def test_invalid_json_then_a_valid_object_is_used() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        ["nope", payload({"restaurant_id": "01", "explanation": "Second."})]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "llm"
    assert [card["restaurant_id"] for card in body["recommendations"]] == ["01"]
    assert len(scripted.calls) == 2


def test_more_than_five_ids_keep_model_order_without_backfill() -> None:
    made = [
        restaurant(
            restaurant_id=str(index),
            name=f"Place {index}",
            address=f"{index} Road",
            cuisines=("Italian",),
            rating=4.2,
            votes=10,
            cost_for_two=550,
        )
        for index in range(6)
    ]
    catalog = catalog_of(*made)
    picks = [
        {"restaurant_id": str(index), "explanation": f"Pick {index}."}
        for index in (5, 4, 3, 2, 1, 0)
    ]
    scripted = ScriptedClient([payload(*picks)])
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    ids = [
        card["restaurant_id"]
        for card in client.post("/recommendations", json=QUERY).json()["recommendations"]
    ]

    assert ids == ["5", "4", "3", "2", "1"]


def test_empty_explanation_is_dropped_and_missing_summary_is_blank() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        [
            json.dumps(
                {
                    "recommendations": [
                        {"restaurant_id": "00", "explanation": "  "},
                        {"restaurant_id": "01", "explanation": "Kept."},
                    ]
                }
            )
        ]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "llm"
    assert body["summary"] == ""
    assert [card["restaurant_id"] for card in body["recommendations"]] == ["01"]


def test_only_unknown_ids_fall_back_without_a_second_call() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        [payload({"restaurant_id": "missing", "explanation": "No."})]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "fallback"
    assert len(scripted.calls) == 1
    assert len(body["recommendations"]) == 3


def test_long_explanation_is_truncated() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        [payload({"restaurant_id": "00", "explanation": "word " * 200})]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    explanation = client.post("/recommendations", json=QUERY).json()["recommendations"][0][
        "explanation"
    ]

    assert len(explanation) <= 400
    assert explanation.endswith("…")


def test_http_error_does_not_retry(caplog: pytest.LogCaptureFixture) -> None:
    catalog = catalog_of(*rows())
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500, json={"error": {"message": "secret-key"}})

    chat = HttpChatClient(enabled_settings(), transport=httpx.MockTransport(handler))
    client = TestClient(create_app(enabled_settings(), catalog, chat))

    with caplog.at_level(logging.DEBUG):
        body = client.post("/recommendations", json=QUERY).json()

    assert body["source"] == "fallback"
    assert len(seen) == 1
    sent = json.loads(seen[0].content.decode())
    assert sent["model"] == "openai/gpt-oss-120b"
    assert sent["temperature"] == TEMPERATURE
    assert sent["reasoning_effort"] == "low"
    assert sent["response_format"] == {"type": "json_object"}
    assert seen[0].url.path.endswith("/chat/completions")
    assert "secret-key" not in caplog.text


def test_qwen_request_disables_reasoning() -> None:
    settings = Settings(
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="secret-key",
        llm_model="qwen/qwen3.6-27b",
        llm_timeout_seconds=5.0,
        llm_enabled=True,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content.decode())
        assert sent["reasoning_effort"] == "none"
        assert sent["model"] == "qwen/qwen3.6-27b"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": payload(
                {"restaurant_id": "00", "explanation": "Qwen pick."}
            )}}]},
        )

    catalog = catalog_of(*rows())
    chat = HttpChatClient(settings, transport=httpx.MockTransport(handler))
    body = TestClient(create_app(settings, catalog, chat)).post(
        "/recommendations", json=QUERY
    ).json()

    assert body["source"] == "llm"
    assert body["recommendations"][0]["explanation"] == "Qwen pick."


def test_timeout_and_empty_body_are_not_successes() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("hung", request=request)

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "bad"}})

    client = HttpChatClient(enabled_settings(), transport=httpx.MockTransport(timeout))
    with pytest.raises(ChatError) as caught:
        client.complete([{"role": "user", "content": "hi"}])
    assert caught.value.code == "timeout"

    client = HttpChatClient(enabled_settings(), transport=httpx.MockTransport(empty))
    with pytest.raises(ModelOutputError):
        client.complete([{"role": "user", "content": "hi"}])


def test_form_shows_model_text_and_catalog_rating() -> None:
    catalog = catalog_of(*rows())
    scripted = ScriptedClient(
        [payload({"restaurant_id": "00", "explanation": "Known sunny room."})]
    )
    client = TestClient(create_app(enabled_settings(), catalog, scripted))

    page = client.post(
        "/",
        data={
            "location": "Banashankari",
            "budget": "medium",
            "cuisine": "Italian",
            "min_rating": "4",
            "preferences": "quick service",
        },
    )

    assert page.status_code == 200
    assert "Known sunny room." in page.text
    assert "Rated 4.2" in page.text
    assert "₹550" in page.text
    assert "Place 0" in page.text
