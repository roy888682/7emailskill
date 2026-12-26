#!/usr/bin/env python3
"""Refresh a bounded part of the recorded US ETF facts (category, issuer, inception, style)."""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import us_etf_market, us_etf_metadata

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--budget", type=int, default=120, help="seconds")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--path", type=Path, default=ROOT / us_etf_metadata.PATH)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    records = us_etf_metadata.load(args.path)
    names = us_etf_market.official_us_etfs()
    counts = us_etf_metadata.refresh(records, sorted(names), limit=args.limit, budget_seconds=args.budget,
                                     workers=args.workers,
                                     progress=lambda current, _: us_etf_metadata.save(current, args.path))
    changed = us_etf_metadata.save(records, args.path)
    print(json.dumps({"recorded": len(records), "listed": len(names),
                      "without_record": sum(name not in records for name in names), "changed": changed, **counts}))


if __name__ == "__main__":
    main()
