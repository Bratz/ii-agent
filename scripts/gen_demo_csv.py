"""Generate a deterministic 200-row transaction CSV for the Vision demo.

Seeded RNG -> identical CSV every run, so the demo chart looks the same
across rehearsal takes.
"""

import csv
import os
import random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "demo_assets" / "transactions_demo.csv"
ROW_COUNT = 200
SEED = 42

# (merchant, category, min_amt, max_amt, weight)
# Weights tuned so the top 5 by spend are visually distinct (~2x range),
# with shopping brands dominating (high per-txn amount).
MERCHANTS = [
    # shopping - big tickets, dominate totals
    ("Amazon",       "shopping",      500,  8000, 10),
    ("Flipkart",     "shopping",      500,  7000, 10),
    ("Myntra",       "shopping",      800,  5000,  8),
    ("Tanishq",      "shopping",     2000, 15000,  3),
    ("BigBasket",    "shopping",      400,  3500,  9),
    # food - frequent, small
    ("Swiggy",       "food",          300,  1800, 22),
    ("Zomato",       "food",          300,  2000, 20),
    # travel - wide range
    ("Uber",         "travel",        200,  1500, 14),
    ("Ola",          "travel",        200,  1400, 10),
    ("IRCTC",        "travel",        500,  5000,  5),
    # entertainment
    ("BookMyShow",   "entertainment", 300,   800,  8),
    ("Netflix",      "entertainment", 300,   650,  4),
    ("Spotify",      "entertainment", 300,   500,  4),
    # utilities / fintech
    ("PhonePe",      "utilities",     500,  3000,  8),
    ("HDFC Bank",    "utilities",     500,  2500,  4),
]


def _pick_merchant(rng):
    total = sum(m[4] for m in MERCHANTS)
    r = rng.uniform(0, total)
    acc = 0.0
    for m in MERCHANTS:
        acc += m[4]
        if r <= acc:
            return m
    return MERCHANTS[-1]


def _pick_date(rng, today):
    # Recency bias: sample day offset from 0..29 with quadratic weight toward 0 (most recent).
    # Use 1 - (u ** 0.5) so smaller offsets are more probable.
    u = rng.random()
    offset = int((1.0 - u ** 0.5) * 30)
    offset = max(0, min(29, offset))
    return today - timedelta(days=offset)


def main():
    rng = random.Random(SEED)
    today = date(2026, 4, 24)  # fixed for reproducibility

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    totals = defaultdict(float)
    for _ in range(ROW_COUNT):
        merchant, category, lo, hi, _w = _pick_merchant(rng)
        amount = round(rng.uniform(lo, hi), 2)
        d = _pick_date(rng, today)
        rows.append((d.isoformat(), merchant, f"{amount:.2f}", category))
        totals[merchant] += amount

    # Stable sort by date ascending so the CSV reads naturally.
    rows.sort(key=lambda r: r[0])

    with OUT_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "merchant", "amount", "category"])
        w.writerows(rows)

    top5 = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:5]

    print(f"CSV: {OUT_PATH}")
    print(f"Rows: {len(rows)}")
    print("Top 5 merchants by total spend (INR):")
    for i, (m, v) in enumerate(top5, 1):
        print(f"  {i}. {m:<12} {v:>12,.2f}")

    ratio = top5[0][1] / top5[-1][1] if top5[-1][1] else 0
    print(f"\nTop-1 / Top-5 ratio: {ratio:.2f}x  (target ~2x)")


if __name__ == "__main__":
    main()
