"""Shared source rows for ingest tests."""


def source(**overrides: object) -> dict:
    row = {
        "name": "Jalsa",
        "address": "942, 21st Main Road",
        "location": "Banashankari",
        "listed_in(city)": "Banashankari",
        "listed_in(type)": "Buffet",
        "cuisines": "North Indian, Mughlai",
        "rate": "4.1/5",
        "votes": 10,
        "approx_cost(for two people)": "800",
        "rest_type": "Casual Dining",
        "dish_liked": "Pasta, Lunch Buffet",
        "online_order": "Yes",
        "book_table": "Yes",
        "url": "https://www.zomato.com/bangalore/jalsa?context=abc",
        "phone": "080 42297555",
        "reviews_list": "x" * 1000,
        "menu_item": "[]",
    }
    row.update(overrides)
    return row
