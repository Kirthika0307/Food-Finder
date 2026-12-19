"""Phase 5: result copy, preference cap, and the non-local rate limit."""

from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.limit import RATE_LIMIT_MESSAGE, client_ip
from app.main import create_app
from test_retrieval import catalog_of, restaurant

QUERY = {
    "location": "Banashankari",
    "budget": "medium",
    "cuisine": "Italian",
    "min_rating": 4,
    "preferences": "",
}
FALLBACK_COPY = "The AI explanation is unavailable. This list is the deterministic ranking."


def italian_rows(count: int, **overrides: object) -> list:
    rows = []
    for index in range(count):
        fields = {
            "restaurant_id": f"{index:02d}",
            "name": f"Place {index}",
            "address": f"{index} Road",
            "cuisines": ("Italian",),
            "rating": 4.2,
            "votes": 40,
            "cost_for_two": 550,
        }
        fields.update(overrides)
        rows.append(restaurant(**fields))
    return rows


def test_fallback_page_shows_cards_without_the_ranking_banner() -> None:
    catalog = catalog_of(*italian_rows(5))
    client = TestClient(create_app(load_settings({}), catalog))

    page = client.post("/", data={**QUERY, "min_rating": "4"})

    assert page.status_code == 200
    assert FALLBACK_COPY not in page.text
    assert "catalog places" not in page.text
    assert "Place 0" in page.text
    assert "score" not in page.text
    assert "restaurant_id" not in page.text


def test_llm_page_has_no_fallback_banner() -> None:
    catalog = catalog_of(*italian_rows(5))
    settings = Settings(
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="secret-key",
        llm_model="openai/gpt-oss-120b",
        llm_timeout_seconds=20.0,
        llm_enabled=True,
    )

    class Client:
        def complete(self, messages: list[dict[str, str]]) -> str:
            return (
                '{"summary":"Picked.","recommendations":'
                '[{"restaurant_id":"00","explanation":"A catalog match."}]}'
            )

    page = TestClient(create_app(settings, catalog, Client())).post(
        "/", data={**QUERY, "min_rating": "4"}
    )

    assert page.status_code == 200
    assert "A catalog match." in page.text
    assert FALLBACK_COPY not in page.text


def test_dropped_cuisine_is_named_on_the_page() -> None:
    catalog = catalog_of(*italian_rows(5))
    client = TestClient(create_app(load_settings({}), catalog))

    page = client.post(
        "/",
        data={
            "location": "Banashankari",
            "budget": "medium",
            "cuisine": "Martian",
            "min_rating": "4",
            "preferences": "",
        },
    )

    assert page.status_code == 200
    assert "dropped cuisine" in page.text
    assert "Place 0" in page.text
    assert "Martian" in page.text


def test_budget_and_rating_steps_stay_in_order() -> None:
    rows = [
        restaurant(
            restaurant_id="low",
            name="Low",
            address="1",
            cuisines=("Chinese",),
            rating=3.2,
            cost_for_two=200,
        ),
        restaurant(
            restaurant_id="mid",
            name="Mid",
            address="2",
            cuisines=("Italian",),
            rating=4.4,
            cost_for_two=500,
        ),
    ]
    catalog = catalog_of(*rows)
    client = TestClient(create_app(load_settings({}), catalog))

    page = client.post(
        "/",
        data={
            "location": "Banashankari",
            "budget": "medium",
            "cuisine": "Italian",
            "min_rating": "4",
            "preferences": "",
        },
    )

    text = page.text
    assert page.status_code == 200
    assert text.index("dropped cuisine") < text.index("medium widened to all budgets")
    assert text.index("medium widened to all budgets") < text.index(
        "lowered minimum rating from 4.0 to 3.5"
    )
    assert "Low" in text


def test_unknown_location_has_no_fallback_banner() -> None:
    catalog = catalog_of(restaurant(), locations=("Banashankari", "Jayanagar"))
    client = TestClient(create_app(load_settings({}), catalog))

    page = client.post(
        "/",
        data={
            "location": "Delhi",
            "budget": "medium",
            "cuisine": "Italian",
            "min_rating": "4",
            "preferences": "",
        },
    )

    assert "This location is not in the catalog." in page.text
    assert "Banashankari" in page.text
    assert FALLBACK_COPY not in page.text
    assert 'class="restaurant-card"' not in page.text


def test_unusable_locality_does_not_say_the_location_is_unknown() -> None:
    catalog = catalog_of(restaurant(rating=None, cost_for_two=None))
    client = TestClient(create_app(load_settings({}), catalog))

    page = client.post("/", data={**QUERY, "min_rating": "4"})

    assert "no restaurant has both a rating and a cost" in page.text
    assert "not in the catalog" not in page.text
    assert FALLBACK_COPY not in page.text


def test_form_and_api_share_the_preference_cap() -> None:
    catalog = catalog_of(*italian_rows(1))
    client = TestClient(create_app(load_settings({}), catalog))

    home = client.get("/")
    rejected = client.post(
        "/recommendations",
        json={**QUERY, "preferences": "a" * 501},
    )

    assert 'maxlength="500"' in home.text
    assert rejected.status_code == 400
    assert "500" in rejected.json()["detail"]


def test_remote_client_is_rate_limited_before_the_model() -> None:
    catalog = catalog_of(*italian_rows(5))
    calls = {"count": 0}

    class Client:
        def complete(self, messages: list[dict[str, str]]) -> str:
            calls["count"] += 1
            return (
                '{"summary":"Picked.","recommendations":'
                '[{"restaurant_id":"00","explanation":"A catalog match."}]}'
            )

    settings = Settings(
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="secret-key",
        llm_model="openai/gpt-oss-120b",
        llm_timeout_seconds=20.0,
        llm_enabled=True,
    )
    app = create_app(settings, catalog, Client(), rate_limit=2)
    remote = TestClient(app, client=("203.0.113.8", 4242))

    first = remote.post("/recommendations", json=QUERY)
    second = remote.post("/recommendations", json=QUERY)
    third = remote.post("/recommendations", json=QUERY)

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.json()["detail"] == RATE_LIMIT_MESSAGE
    assert calls["count"] == 2

    local = TestClient(app)
    assert local.post("/recommendations", json=QUERY).status_code == 200
    assert calls["count"] == 3


def test_forwarded_browser_ips_do_not_share_one_proxy_bucket() -> None:
    catalog = catalog_of(*italian_rows(5))
    app = create_app(load_settings({}), catalog, rate_limit=1)
    proxy = TestClient(app, client=("203.0.113.8", 4242))

    first = proxy.post(
        "/recommendations",
        json=QUERY,
        headers={"X-Forwarded-For": "198.51.100.10, 203.0.113.8"},
    )
    second_same_browser = proxy.post(
        "/recommendations",
        json=QUERY,
        headers={"X-Forwarded-For": "198.51.100.10, 203.0.113.8"},
    )
    other_browser = proxy.post(
        "/recommendations",
        json=QUERY,
        headers={"X-Forwarded-For": "198.51.100.20, 203.0.113.8"},
    )

    assert first.status_code == 200
    assert second_same_browser.status_code == 429
    assert other_browser.status_code == 200


def test_client_ip_prefers_the_original_forwarded_address() -> None:
    assert (
        client_ip("203.0.113.8", "198.51.100.10, 203.0.113.8", "198.51.100.99")
        == "198.51.100.10"
    )
    assert client_ip("203.0.113.8", None, "198.51.100.20") == "198.51.100.20"
    assert client_ip("127.0.0.1") == "127.0.0.1"
