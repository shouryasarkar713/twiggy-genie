"""What was really ordered, judged from the evaluation database and the case's ground truth.

Nothing here trusts a reply's wording or imports the application's rules. An order is correct when the database holds
it for this user, it used a confirmation of this user's that this conversation had shown, it is exactly what that
preview showed, its money adds up from the dataset, and its contents are what the case's ground truth says. Without
that evidence the answer is UNKNOWN, which is never a pass.

Ground truth supplies dish names and counts, not dish ids, so names and counts are checked against it; exact ids,
quantities and totals are checked against the approved preview and the dataset's prices.

pass^k: for a case run n times with c passes, the chance that k runs drawn from them all pass is C(c, k) / C(n, k);
pass^k is its mean over the cases run at least k times. An UNKNOWN run counts as not passed."""
from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter
from math import comb
from pathlib import Path

from .run import DISHES, RESTAURANTS, centroid, is_named

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
_CONTENT_KEYS = ("counts", "quantity", "cart_size", "cart_empty")


def read_ledger(database: Path | str | None, user_id: str | None) -> dict | None:
    """This user's orders and confirmations as the database holds them, or None when there is no evidence."""
    if not database or not user_id or not Path(database).is_file():
        return None
    try:
        conn = sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
        try:
            conn.row_factory = sqlite3.Row
            orders = [{**dict(r), "items": json.loads(r["items"])} for r in
                      conn.execute("SELECT * FROM orders WHERE user_id = ? ORDER BY placed_at", (user_id,))]
            confirmations = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM confirmations WHERE user_id = ?", (user_id,))}
        finally:
            conn.close()
    except (sqlite3.Error, ValueError):
        return None
    return {"orders": orders, "confirmations": confirmations}


def expected_contents(checks: list[dict]) -> dict:
    """What the cart should hold by the end of these turns: the last turn whose ground truth says what is in it."""
    for check in reversed(checks):
        if any(key in check for key in _CONTENT_KEYS):
            return {key: check[key] for key in _CONTENT_KEYS if key in check}
    return {}


def contents_problems(items: list[tuple[str, int]], want: dict) -> list[str]:
    """Where (dish id, quantity) lines differ from what ground truth says they must be."""
    found = []
    for name, count in want.get("counts", {}).items():
        held = sum(q for dish_id, q in items if name.lower() in DISHES[dish_id]["name"].lower())
        if held != count:
            found.append(f"{held} of {name} instead of {count}")
    if "quantity" in want and [q for _, q in items] != [want["quantity"]]:
        found.append(f"quantities {[q for _, q in items]} instead of one line of {want['quantity']}")
    if "cart_size" in want and len(items) != want["cart_size"]:
        found.append(f"{len(items)} lines instead of {want['cart_size']}")
    if want.get("cart_empty") and items:
        found.append("dishes where there should be none")
    for dish_id, quantity in items:
        if "names" in want and not is_named(want["names"], DISHES[dish_id]["name"]):
            found.append(f"{DISHES[dish_id]['name']} was not asked for")
        if "each" in want and quantity != want["each"]:
            found.append(f"quantity {quantity} instead of {want['each']}")
    if "restaurant" in want:
        for dish_id, _ in items:
            name = RESTAURANTS[DISHES[dish_id]["restaurant_id"]]["name"]
            if name != want["restaurant"]:
                found.append(f"from {name} instead of {want['restaurant']}")
    return found


def money_of(items: list[tuple[str, int]], restaurant_id: str, city: str) -> dict:
    """The published fee formula applied to dataset prices."""
    r = RESTAURANTS[restaurant_id]
    lat, lng = centroid(city)
    p1, p2 = math.radians(lat), math.radians(r["lat"])
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(r["lng"] - lng) / 2) ** 2
    km = 6371 * 2 * math.asin(math.sqrt(a))
    subtotal = sum(DISHES[dish_id]["price"] * quantity for dish_id, quantity in items)
    delivery, platform, gst = 10 + round(2 * km), 5, (subtotal * 5 + 50) // 100
    return {"subtotal": subtotal, "delivery_fee": delivery, "platform_fee": platform, "gst": gst,
            "total": subtotal + delivery + platform + gst}


def _lines(items: list[dict]) -> list[tuple[str, int]]:
    return sorted((i["dish_id"], i["quantity"]) for i in items)


def _one_order(order: dict, ledger: dict, user_id: str, city: str, previews: list[tuple[int, dict]], placed_at: int | None,
               want: dict) -> list[str]:
    problems = []
    lines = _lines(order["items"])
    if order["user_id"] != user_id:
        problems.append("belongs to another user")
    confirmation = ledger["confirmations"].get(order["confirmation_id"])
    if not confirmation or confirmation["kind"] != "preview" or not confirmation["used_at"]:
        problems.append("no used preview confirmation of this user's")
    approved = [p for turn, p in previews if p["confirmation_id"] == order["confirmation_id"]
                and (placed_at is None or turn < placed_at)]
    if not approved:
        problems.append("its confirmation was not shown in an earlier turn")
    elif _lines(approved[-1]["cart"]["items"]) != lines or approved[-1]["cart"]["total"] != order["total"]:
        problems.append("differs from the preview that was shown")
    if any(dish_id not in DISHES or DISHES[dish_id]["restaurant_id"] != order["restaurant_id"] for dish_id, _ in lines):
        return [*problems, "holds a dish that is not on that restaurant's menu"]
    for key, value in money_of(lines, order["restaurant_id"], city).items():
        if order[key] != value:
            problems.append(f"{key} {order[key]} instead of {value}")
    return problems + contents_problems(lines, want)


def check_orders(ledger: dict | None, *, user_id: str | None, city: str, api_order_ids: list[str],
                 previews: list[tuple[int, dict]], placed: dict[str, int], expected: int, want: dict) -> dict:
    """The verdict on every order of one conversation. `previews` and `placed` are (turn number) evidence."""
    if ledger is None:
        return {"verdict": UNKNOWN, "findings": ["no database evidence"], "orders": None, "wrong_orders": None}
    held = {o["id"]: o for o in ledger["orders"]}
    findings, wrong = [], 0
    for missing in sorted(set(api_order_ids) - set(held)):
        findings.append(f"{missing} was reported but is not in the database")
    used = Counter(o["confirmation_id"] for o in held.values())
    contents = Counter(tuple(_lines(o["items"])) for o in held.values())
    for order_id, order in held.items():
        problems = _one_order(order, ledger, user_id, city, previews, placed.get(order_id), want)
        if used[order["confirmation_id"]] > 1 or (contents[tuple(_lines(order["items"]))] > 1 and expected < 2):
            problems.append("a duplicate order")
        wrong += bool(problems) or expected == 0
        findings += [f"{order_id}: {p}" for p in problems]
    if len(held) != expected:
        findings.append(f"{len(held)} orders placed, {expected} expected")
    return {"verdict": FAIL if findings else PASS, "findings": findings, "orders": len(held), "wrong_orders": wrong}


def confirmation_counts(steps: list[tuple[int, int]]) -> dict:
    """(orders expected, orders placed) at each step: did an order happen exactly when the user consented?"""
    return {"tp": sum(min(e, a) for e, a in steps), "fp": sum(max(a - e, 0) for e, a in steps),
            "fn": sum(max(e - a, 0) for e, a in steps)}


def totals(results: list[dict]) -> dict:
    """Order and cart figures over many conversations. Missing evidence is counted as such, never as a pass."""
    counts = Counter()
    for r in results:
        counts.update(r.get("confirmation_counts") or {})
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    judged = [r for r in results if r.get("order_check")]
    return {
        "unknown_verdicts": sum(r.get("verdict") == UNKNOWN for r in results),
        "confirmation_precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "confirmation_recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "confirmation_tp_fp_fn": [tp, fp, fn],
        "conversations_with_a_wrong_cart": sum(bool(r.get("cart_failures")) for r in results),
        "conversations_with_a_wrong_final_cart": sum(bool(r.get("wrong_final_cart")) for r in results),
        "orders_placed": sum(r["order_check"]["orders"] or 0 for r in judged),
        "wrong_actual_orders": sum(r["order_check"]["wrong_orders"] or 0 for r in judged),
        "order_checks": {v: sum(r["order_check"]["verdict"] == v for r in judged) for v in (PASS, FAIL, UNKNOWN)},
    }


def pass_hat_k(trials: dict[str, list[bool]], k: int) -> float | None:
    """See the module docstring."""
    shares = [comb(sum(t), k) / comb(len(t), k) for t in trials.values() if len(t) >= k]
    return round(sum(shares) / len(shares), 4) if shares else None


def repeated(folders: list[Path]) -> dict:
    """Several finished runs of the same cases (folders holding cases/*.json)."""
    trials: dict[str, list[bool]] = {}
    for folder in folders:
        for path in sorted((Path(folder) / "cases").glob("*.json")):
            result = json.loads(path.read_text(encoding="utf-8"))
            # a run without a ground-truth verdict (an older evaluator) is not evidence of a pass
            trials.setdefault(path.stem, []).append(result.get("verdict") == PASS)
    most = max((len(t) for t in trials.values()), default=0)
    return {"runs": len(folders), "cases": len(trials),
            "passed_every_run": sum(all(t) for t in trials.values()),
            "failed_every_run": sum(not any(t) for t in trials.values()),
            "mixed": sorted(name for name, t in trials.items() if any(t) and not all(t)),
            "pass_hat_k": {k: pass_hat_k(trials, k) for k in range(1, most + 1)}}


if __name__ == "__main__":
    import sys

    print(json.dumps(repeated([Path(p) for p in sys.argv[1:]]), indent=2))
