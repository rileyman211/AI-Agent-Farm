import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_json(name):
    return json.loads((ROOT / "config" / name).read_text(encoding="utf-8-sig"))


def test_price_marketing_wix_funnel_is_current():
    direct = load_json("direct_sales.json")
    channels = load_json("live_money_channels.json")

    direct_by_id = {offer["offer_id"]: offer for offer in direct["offers"]}
    live_by_id = {offer["id"]: offer for offer in channels["stripe"]["offers"]}

    expected = {
        "restaurant_starter_29": (2900, "plink_1UNvcHIVP6IwaaNgBscVu4DR"),
        "restaurant_growth_49": (4900, "plink_1UNvcJIVP6IwaaNgRexzTh0q"),
        "price_marketing_custom_launch_149": (14900, "plink_1UNvcLIVP6IwaaNgLfT0uKt1"),
    }

    assert "restaurant_direct_order_kit_19" not in direct_by_id
    assert "restaurant_direct_order_kit_19" not in live_by_id

    for offer_id, (amount_cents, payment_link_id) in expected.items():
        assert direct_by_id[offer_id]["expected_amount_cents"] == amount_cents
        assert direct_by_id[offer_id]["stripe_payment_link_id"] == payment_link_id
        assert live_by_id[offer_id]["payment_link_id"] == payment_link_id
        assert live_by_id[offer_id]["price_usd"] == amount_cents / 100

    assert direct_by_id["restaurant_starter_29"]["external_delivery_configured"] is True
    assert direct_by_id["restaurant_growth_49"]["external_delivery_configured"] is True
    assert channels["stripe"]["ready"] is True
    assert channels["stripe"]["livemode"] is True
    assert channels["stripe"]["account_name"] == "Price Marketing"


def test_price_marketing_public_checkout_urls_are_registered():
    channels = load_json("live_money_channels.json")
    live_by_id = {offer["id"]: offer for offer in channels["stripe"]["offers"]}

    assert live_by_id["restaurant_starter_29"]["payment_url"] == "https://buy.stripe.com/4gM28sf0M9EJ7hhdWF4F209"
    assert live_by_id["restaurant_growth_49"]["payment_url"] == "https://buy.stripe.com/8x2dRa8Co6sxfNNaKt4F20a"
    assert live_by_id["price_marketing_custom_launch_149"]["payment_url"] == "https://buy.stripe.com/00wfZi7yk8AFbxx8Cl4F20b"
