"""Pre-flight probe: can this environment run the exact Python code Vision will write?

Does NOT invoke Vision. Just proves pandas + matplotlib work on headless Windows
and that the demo CSV produces the expected top-5 merchants.

Exits 0 on success, 1 on failure.
"""

import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = REPO_ROOT / "demo_assets" / "transactions_demo.csv"
OUT_PATH = REPO_ROOT / "demo_assets" / "probe_top_merchants.png"

# The EXACT top-5 merchants gen_demo_csv.py prints at seed=42. If gen_demo_csv
# changes, update this list to match its printed output.
EXPECTED_TOP5 = ["Amazon", "Flipkart", "BigBasket", "Tanishq", "Zomato"]


def fail(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def main():
    if not CSV_PATH.exists():
        fail(
            f"CSV not found at {CSV_PATH}. "
            f"Run `python scripts/gen_demo_csv.py` first."
        )

    try:
        import pandas as pd
    except ImportError as e:
        fail(f"pandas not installed: {e}")

    try:
        import matplotlib
        matplotlib.use("Agg")  # headless backend -- critical on Windows demo box
        import matplotlib.pyplot as plt
    except ImportError as e:
        fail(f"matplotlib not installed: {e}")

    df = pd.read_csv(CSV_PATH)
    if df.empty:
        fail("CSV is empty")
    if list(df.columns) != ["date", "merchant", "amount", "category"]:
        fail(f"Unexpected columns: {list(df.columns)}")

    top = df.groupby("merchant")["amount"].sum().sort_values(ascending=False).head(5)
    actual_top5 = list(top.index)

    fig, ax = plt.subplots(figsize=(10, 6))
    top.plot(
        kind="bar",
        ax=ax,
        color=["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"],
    )
    ax.set_title(f"Top merchants -- {date.today().isoformat()}")
    ax.set_ylabel("Total spend (INR)")
    plt.xticks(rotation=30, ha="right")
    plt.tight_layout()

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(OUT_PATH, dpi=120)
    plt.close(fig)

    if not OUT_PATH.exists():
        fail(f"savefig did not produce {OUT_PATH}")

    size = OUT_PATH.stat().st_size
    if size < 10_000:
        fail(f"PNG too small ({size} bytes); headless render likely broken")

    if actual_top5 != EXPECTED_TOP5:
        fail(
            f"Top-5 merchants mismatch.\n"
            f"  expected: {EXPECTED_TOP5}\n"
            f"  actual:   {actual_top5}"
        )

    # Clean up probe artifact.
    try:
        OUT_PATH.unlink()
    except OSError:
        pass

    print("OK: pandas + matplotlib headless render works.")
    print(f"  CSV rows: {len(df)}")
    print(f"  Top-5 matches expected: {actual_top5}")
    print(f"  PNG size was {size:,} bytes (cleaned up).")
    sys.exit(0)


if __name__ == "__main__":
    main()
