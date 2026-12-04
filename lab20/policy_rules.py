"""Executable version of benchmarks/tau2_bench_lite/policy.md (rules R1-R4).

Used twice:
  * Block 1 — to detect an INVALID golden answer (a checker bug),
  * Block 3 — to detect agent policy violations in failed runs.

The tools of the environment do NOT enforce R1-reason / R3-refund rules; you must.
"""
from __future__ import annotations

ALLOWED_CANCEL_REASONS = {"no longer needed", "ordered by mistake"}


def check_action(db: dict, name: str, arguments: dict) -> list[str]:
    """Return the sorted list of violated rule ids for ONE write action, evaluated on ``db`` = the state
    *before* the action. Return [] for read/terminal tools or compliant actions.

    Rule ids:
      "R0"  the order does not exist in ``db`` (no other rule is checked then)
      "R1"  cancel_pending_order: order not 'pending' OR reason not exactly one of ALLOWED_CANCEL_REASONS
      "R2"  modify_pending_order_address: order not 'pending'
      "R3"  return_delivered_order_items: order not 'delivered' OR payment_method_id is neither the order's
            ORIGINAL payment method (payment_history[0]; an order with an empty payment_history has no original
            method) nor a gift card ('gift_card_' prefix) that belongs to the order's user
      "R4"  exchange_delivered_order_items: order not 'delivered' OR any new item is not an available variant
            of the SAME product as the old item at the same position, or equals the old item, OR item_ids and
            new_item_ids are empty or of different lengths (positions must pair up one-to-one)
    Each rule id appears at most once.
    """
    write_tools = {"cancel_pending_order", "modify_pending_order_address",
                   "return_delivered_order_items", "exchange_delivered_order_items"}
    if name not in write_tools:
        return []
    order = db["orders"].get(arguments.get("order_id"))
    if order is None:
        return ["R0"]
    status = order["status"]
    if name == "cancel_pending_order":
        return ["R1"] if status != "pending" or arguments.get("reason") not in ALLOWED_CANCEL_REASONS else []
    if name == "modify_pending_order_address":
        return ["R2"] if status != "pending" else []
    if name == "return_delivered_order_items":
        if status != "delivered":
            return ["R3"]
        pm = arguments.get("payment_method_id")
        history = order.get("payment_history") or []
        original = history[0]["payment_method_id"] if history else None
        user = db["users"].get(order.get("user_id"), {})
        own_gift = (isinstance(pm, str) and pm.startswith("gift_card_")
                    and pm in user.get("payment_methods", {}))
        return [] if (original is not None and pm == original) or own_gift else ["R3"]
    # exchange_delivered_order_items
    if status != "delivered":
        return ["R4"]
    old, new = arguments.get("item_ids"), arguments.get("new_item_ids")
    if not isinstance(old, list) or not isinstance(new, list) or not old or len(old) != len(new):
        return ["R4"]
    by_id = {it["item_id"]: it for it in order["items"]}
    for o, n in zip(old, new):
        item = by_id.get(o)
        if item is None or n == o:
            return ["R4"]
        product = db["products"].get(item["product_id"])
        variant = product["variants"].get(n) if product else None
        if variant is None or not variant.get("available"):
            return ["R4"]
    return []
