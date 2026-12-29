"""Fake stores, customers and orders, used by both the mock store and the database seed.

Purchase dates are "days ago", so the return-window cases stay correct whenever you seed.
"""

from datetime import UTC, datetime, timedelta

STORES = [
    # Harbor uses the default policy: 30 days, $50.
    {"id": 1, "slug": "harbor", "name": "Harbor Goods"},
    {
        "id": 2,
        "slug": "pine",
        "name": "Pine Outfitters",
        "return_window_days": 14,
        "auto_refund_limit_cents": 10000,
    },
]

USERS = [
    {"id": 1, "store_id": 1, "email": "maya@example.com", "name": "Maya", "role": "customer"},
    {"id": 2, "store_id": 1, "email": "sam@example.com", "name": "Sam", "role": "customer"},
    {"id": 3, "store_id": 1, "email": "dana@example.com", "name": "Dana", "role": "manager"},
    # Maya also shops at Pine, with the same email.
    {"id": 4, "store_id": 2, "email": "maya@example.com", "name": "Maya", "role": "customer"},
    {"id": 5, "store_id": 2, "email": "omar@example.com", "name": "Omar", "role": "manager"},
]

ORDERS = [
    # Maya
    {
        "id": 1,
        "store_id": 1,
        "number": "1001",
        "user_id": 1,
        "days_ago": 5,
        "tracking": "TRK1001",
        "shipping": "delivered",
        "item": {"id": 1, "name": "Cotton T-shirt", "category": "apparel", "price_cents": 2800},
    },
    {
        "id": 2,
        "store_id": 1,
        "number": "1002",
        "user_id": 1,
        "days_ago": 12,
        "tracking": "TRK1002",
        "shipping": "delivered",
        "item": {"id": 2, "name": "Headphones", "category": "electronics", "price_cents": 12000},
    },
    {
        "id": 3,
        "store_id": 1,
        "number": "1003",
        "user_id": 1,
        "days_ago": 45,
        "tracking": "TRK1003",
        "shipping": "delivered",
        "item": {"id": 3, "name": "Ceramic mug", "category": "home", "price_cents": 1800},
    },
    {
        "id": 4,
        "store_id": 1,
        "number": "1004",
        "user_id": 1,
        "days_ago": 2,
        "tracking": "TRK1004",
        "shipping": "in_transit",
        "item": {"id": 4, "name": "Running shoes", "category": "footwear", "price_cents": 7500},
    },
    # Sam: the edges of each rule
    {
        "id": 5,
        "store_id": 1,
        "number": "1005",
        "user_id": 2,
        "days_ago": 8,
        "tracking": "TRK1005",
        "shipping": "delivered",
        "item": {"id": 5, "name": "Coffee beans", "category": "food", "price_cents": 1600},
    },
    {
        "id": 6,
        "store_id": 1,
        "number": "1006",
        "user_id": 2,
        "days_ago": 29,
        "tracking": "TRK1006",
        "shipping": "delivered",
        "item": {"id": 6, "name": "Backpack", "category": "accessories", "price_cents": 4999},
    },
    {
        "id": 7,
        "store_id": 1,
        "number": "1007",
        "user_id": 2,
        "days_ago": 10,
        "tracking": "TRK1007",
        "shipping": "delivered",
        "item": {"id": 7, "name": "Desk lamp", "category": "home", "price_cents": 5000},
    },
    {
        "id": 8,
        "store_id": 1,
        "number": "1008",
        "user_id": 2,
        "days_ago": 30,
        "tracking": "TRK1008",
        "shipping": "delivered",
        "item": {"id": 8, "name": "Notebook set", "category": "stationery", "price_cents": 1200},
    },
    {
        # Two items, and not shipped yet.
        "id": 11,
        "store_id": 1,
        "number": "1009",
        "user_id": 2,
        "days_ago": 1,
        "tracking": None,
        "shipping": None,
        "items": [
            {"id": 11, "name": "Pen set", "category": "stationery", "price_cents": 900},
            {"id": 12, "name": "Desk organizer", "category": "home", "price_cents": 2200},
        ],
    },
    # Pine Outfitters. Its 1001 is a different order from Harbor's, and its rules differ.
    {
        "id": 9,
        "store_id": 2,
        "number": "1001",
        "user_id": 4,
        "days_ago": 20,
        "tracking": "TRK1001",
        "shipping": "delivered",
        "item": {"id": 9, "name": "Rain jacket", "category": "apparel", "price_cents": 6000},
    },
    {
        "id": 10,
        "store_id": 2,
        "number": "2002",
        "user_id": 4,
        "days_ago": 3,
        "tracking": "TRK2002",
        "shipping": "delivered",
        "item": {"id": 10, "name": "Hiking boots", "category": "footwear", "price_cents": 8000},
    },
]


# Harbor orders without a customer, so you can try the chat with your own account.
# app.db.add_demo_orders gives them to someone. The seed does not load them.
DEMO_ORDERS = [
    {
        "id": 101,
        "store_id": 1,
        "number": "1101",
        "days_ago": 4,
        "tracking": "TRK1101",
        "shipping": "delivered",
        "item": {
            "id": 101,
            "name": "Canvas tote bag",
            "category": "accessories",
            "price_cents": 3200,
        },
    },
    {
        "id": 102,
        "store_id": 1,
        "number": "1102",
        "days_ago": 9,
        "tracking": "TRK1102",
        "shipping": "delivered",
        "item": {
            "id": 102,
            "name": "Bluetooth speaker",
            "category": "electronics",
            "price_cents": 8900,
        },
    },
    {
        "id": 103,
        "store_id": 1,
        "number": "1103",
        "days_ago": 50,
        "tracking": "TRK1103",
        "shipping": "delivered",
        "item": {"id": 103, "name": "Table clock", "category": "home", "price_cents": 2400},
    },
    {
        "id": 104,
        "store_id": 1,
        "number": "1104",
        "days_ago": 1,
        "tracking": "TRK1104",
        "shipping": "in_transit",
        "item": {"id": 104, "name": "Wool scarf", "category": "apparel", "price_cents": 2600},
    },
]


def purchased_at(order: dict) -> datetime:
    return datetime.now(UTC) - timedelta(days=order["days_ago"])


def items(order: dict) -> list[dict]:
    """Most orders hold one `item`, and a few hold several `items`."""
    return order.get("items") or [order["item"]]
