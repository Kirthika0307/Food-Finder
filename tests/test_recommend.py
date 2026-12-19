"""Phase 3: deterministic recommendations, JSON, and the form."""

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.recommend import public_card_fields
from catalog.paths import INGEST_COMMAND
from catalog.store import Catalog, CatalogError, CatalogMeta
from retrieval.retrieve import retrieve
from test_retrieval import catalog_of, restaurant

QUERY = {
    "location": "Banashankari",
    "budget": "medium",
    "cuisine": "Italian",
    "min_rating": 4,
    "preferences": "quick service",
}


def client_for(*rows: object, locations: tuple[str, ...] | None = None) -> TestClient:
    catalog = catalog_of(*rows, locations=locations)  # type: ignore[arg-type]
    return TestClient(create_app(load_settings({}), catalog))


def italian_rows(count: int = 6) -> list:
    return [
        restaurant(
            restaurant_id=f"{index:02d}",
            name=f"Place {index}",
            address=f"Secret Address {index}",
            cuisines=("Italian",),
            rating=4.2,
            votes=40,
            cost_for_two=550,
            online_order="Yes",
            book_table="No",
            rest_type="SecretTypeXYZ",
            dish_liked=("SecretDishXYZ",),
            url="http://secret.example/secret-url",
        )
        for index in range(count)
    ]


def test_fixture_query_returns_fallback_ids_from_the_candidate_set() -> None:
    rows = italian_rows()
    catalog = catalog_of(*rows)
    client = TestClient(create_app(load_settings({}), catalog))

    response = client.post("/recommendations", json=QUERY)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "fallback"
    assert body["source"] == "fallback"
    assert set(body) == {
        "status",
        "source",
        "summary",
        "relaxations",
        "recommendations",
    }
    retrieved = [
        item.restaurant.restaurant_id
        for item in retrieve(catalog, QUERY).candidates
    ]
    returned = [card["restaurant_id"] for card in body["recommendations"]]
    assert returned == retrieved[:5]
    assert len(returned) == 5
    for card in body["recommendations"]:
        row = catalog.rows[card["restaurant_id"]]
        assert set(card) == set(public_card_fields())
        assert card["name"] == row.name
        assert card["cuisines"] == list(row.cuisines)
        assert card["rating"] == row.rating
        assert card["votes"] == row.votes
        assert card["cost_for_two"] == row.cost_for_two
        assert card["location"] == row.location
        assert row.name in card["explanation"]
        assert "Italian" in card["explanation"]
        assert f"{row.rating:.1f}" in card["explanation"]
        assert f"₹{row.cost_for_two:,}" in card["explanation"]
        assert row.location in card["explanation"]
        assert "SecretTypeXYZ" not in card["explanation"]
        assert "SecretDishXYZ" not in card["explanation"]
        assert "score" not in card
        assert "phone" not in card
    assert "Place 5" not in body["summary"]
    assert body["relaxations"] == []


def test_unknown_location_returns_empty() -> None:
    client = client_for(
        restaurant(),
        locations=("Banashankari", "Jayanagar"),
    )

    response = client.post(
        "/recommendations",
        json={
            "location": "Delhi",
            "budget": "medium",
            "cuisine": "Italian",
            "min_rating": 4,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "empty"
    assert body["source"] is None
    assert body["recommendations"] == []
    assert body["known_locations"] == ["Banashankari", "Jayanagar"]
    assert "Delhi" not in body["known_locations"]
    assert "not in the catalog" in body["summary"]


def test_known_locality_with_no_usable_rows_is_a_different_empty_state() -> None:
    client = client_for(restaurant(rating=None, cost_for_two=None))

    response = client.post("/recommendations", json=QUERY)

    body = response.json()
    assert body["status"] == "empty"
    assert body["recommendations"] == []
    assert body["known_locations"] == []
    assert "not in the catalog" not in body["summary"]
    assert "rating and a cost" in body["summary"]


def test_fewer_than_five_cards_are_not_padded() -> None:
    client = client_for(*italian_rows(2))

    response = client.post("/recommendations", json=QUERY)

    body = response.json()
    assert body["status"] == "fallback"
    assert len(body["recommendations"]) == 2


def test_impossible_cuisine_relaxes_instead_of_failing() -> None:
    client = client_for(*italian_rows(5))

    response = client.post(
        "/recommendations",
        json={**QUERY, "cuisine": "Martian"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "fallback"
    assert body["relaxations"] == ["dropped cuisine"]
    assert len(body["recommendations"]) == 5


def test_overlong_preferences_are_rejected() -> None:
    client = client_for(*italian_rows(1))

    response = client.post(
        "/recommendations",
        json={**QUERY, "preferences": "a" * 501},
    )

    assert response.status_code == 400
    assert "500" in response.json()["detail"]


def test_form_and_json_share_validation_and_catalog_facts() -> None:
    rows = italian_rows()
    catalog = catalog_of(*rows)
    client = TestClient(create_app(load_settings({}), catalog))
    form = {
        "location": "Banashankari",
        "budget": "medium",
        "cuisine": "Italian",
        "min_rating": "4",
        "preferences": "quick service",
    }

    page = client.post("/", data=form)
    payload = client.post("/recommendations", json=QUERY)

    assert page.status_code == 200
    assert payload.status_code == 200
    body = payload.json()
    assert body["status"] == "fallback"
    assert page.text.count('class="restaurant-card"') == 5
    for card in body["recommendations"]:
        assert card["name"] in page.text
        assert "SecretTypeXYZ" not in page.text
        assert "SecretDishXYZ" not in page.text
        assert "Secret Address" not in page.text
        assert "secret-url" not in page.text
        assert "reviews_list" not in page.text
    assert "Place 5" not in page.text
    assert "score" not in page.text
    second = client.post("/recommendations", json=QUERY)
    assert second.json() == body


def test_form_escapes_html_in_restaurant_names() -> None:
    client = client_for(
        restaurant(
            restaurant_id="script",
            name="<script>alert(1)</script>",
            address="1 Road",
            cuisines=("Italian",),
            rating=4.4,
            cost_for_two=600,
        )
    )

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

    assert page.status_code == 200
    assert "<script>alert(1)</script>" not in page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text


def test_unknown_location_form_lists_catalog_localities() -> None:
    client = client_for(restaurant(), locations=("Banashankari", "Jayanagar"))

    page = client.post(
        "/",
        data={
            "location": "Delhi",
            "budget": "medium",
            "cuisine": "North Indian",
            "min_rating": "4",
            "preferences": "",
        },
    )

    assert page.status_code == 200
    assert page.text.count('class="restaurant-card"') == 0
    assert "This location is not in the catalog." in page.text
    assert "Banashankari" in page.text
    assert "Jayanagar" in page.text


def test_meta_routes_return_sorted_catalog_values() -> None:
    catalog = catalog_of(
        restaurant(location="Jayanagar", listed_in_city="Jayanagar", cuisines=("Italian",)),
        restaurant(
            restaurant_id="b",
            name="Other",
            address="2 Road",
            location="Banashankari",
            listed_in_city="Banashankari",
            cuisines=("Chinese",),
        ),
    )
    client = TestClient(create_app(load_settings({}), catalog))

    home = client.get("/")
    locations = client.get("/meta/locations")
    cuisines = client.get("/meta/cuisines")

    assert locations.status_code == 200
    assert locations.json() == {"locations": ["Banashankari", "Jayanagar"]}
    assert cuisines.json() == {"cuisines": ["Chinese", "Italian"]}
    assert 'value="Banashankari"' in home.text
    assert 'value="Italian"' in home.text
    assert '<select' in home.text
    assert 'id="location"' in home.text
    assert 'name="cuisine"' in home.text
    assert 'id="cuisine"' in home.text and "required" not in home.text.split('id="cuisine"', 1)[1].split(">", 1)[0]
    assert home.status_code == 200


def test_form_and_api_accept_an_omitted_cuisine() -> None:
    rows = italian_rows()
    rows.append(
        restaurant(
            restaurant_id="chinese",
            name="Chinese Place",
            address="Chinese Road",
            cuisines=("Chinese",),
            rating=4.4,
            votes=80,
            cost_for_two=500,
        )
    )
    client = client_for(*rows)

    page = client.post(
        "/",
        data={
            "location": "Banashankari",
            "budget": "medium",
            "cuisine": "",
            "min_rating": "4",
            "preferences": "",
        },
    )
    payload = client.post(
        "/recommendations",
        json={
            "location": "Banashankari",
            "budget": "medium",
            "min_rating": 4,
        },
    )

    assert page.status_code == 200
    assert payload.status_code == 200
    assert payload.json()["status"] == "fallback"
    assert payload.json()["relaxations"] == []
    names = {card["name"] for card in payload.json()["recommendations"]}
    assert "Chinese Place" in names
    assert "Chinese Place" in page.text
    assert "dropped cuisine" not in page.text


def test_missing_catalog_names_the_ingest_command() -> None:
    client = TestClient(create_app(load_settings({}), None))

    home = client.get("/")
    meta = client.get("/meta/locations")
    posted = client.post("/recommendations", json=QUERY)

    assert home.status_code == 503
    assert INGEST_COMMAND in home.text
    assert "location-options" not in home.text
    assert meta.status_code == 503
    assert INGEST_COMMAND in meta.json()["detail"]
    assert posted.status_code == 503
    assert INGEST_COMMAND in posted.json()["detail"]


def test_empty_meta_is_a_startup_failure() -> None:
    base = catalog_of(restaurant())
    empty = Catalog(
        rows=base.rows,
        by_location=base.by_location,
        by_cuisine=base.by_cuisine,
        meta=CatalogMeta(
            rows_read=1,
            rows_before_dedupe=1,
            rows_after_dedupe=1,
            locations=(),
            cuisines=base.meta.cuisines,
            built_at="2026-01-01T00:00:00+00:00",
        ),
    )

    with pytest.raises(CatalogError, match=INGEST_COMMAND):
        create_app(load_settings({}), empty)


def test_form_rejects_the_same_overlong_preference_text() -> None:
    client = client_for(*italian_rows(1))

    page = client.post(
        "/",
        data={
            "location": "Banashankari",
            "budget": "medium",
            "cuisine": "Italian",
            "min_rating": "4",
            "preferences": "b" * 501,
        },
    )

    assert page.status_code == 400
    assert "500" in page.text
    assert 'class="restaurant-card"' not in page.text
