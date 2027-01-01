#!/usr/bin/env python3
"""Backtest Morningstar annual stock lists with Yahoo Finance adjusted prices.

Input CSV columns:
    year,ticker,publication_date,discount_to_fair_value
One row per stock per annual list. publication_date is YYYY-MM-DD.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Iterable

import pandas as pd
import yfinance as yf

LOG = logging.getLogger("morningstar_backtest")
BENCHMARKS = ("SPY", "QQQ")
REQUIRED_COLUMNS = {"year", "ticker", "publication_date"}


def load_universe(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required CSV columns: {', '.join(sorted(missing))}")
    df["year"] = pd.to_numeric(df["year"], errors="raise").astype(int)
    df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()
    df["publication_date"] = pd.to_datetime(df["publication_date"], errors="raise").dt.normalize()
    if "discount_to_fair_value" not in df:
        df["discount_to_fair_value"] = pd.NA
    df["discount_to_fair_value"] = pd.to_numeric(df["discount_to_fair_value"], errors="coerce")
    df = df[df["ticker"].ne("")].copy()
    if df.duplicated(["year", "ticker"]).any():
        duplicates = df.loc[df.duplicated(["year", "ticker"], keep=False), ["year", "ticker"]]
        raise ValueError(f"Duplicate year/ticker rows found:\n{duplicates.to_string(index=False)}")
    return df


def download_adjusted_prices(tickers: Iterable[str], start: str, end: str) -> pd.DataFrame:
    symbols = sorted(set(tickers) | set(BENCHMARKS))
    raw = yf.download(
        tickers=symbols,
        start=start,
        end=end,  # Yahoo's end date is exclusive
        interval="1d",
        auto_adjust=True,
        actions=False,
        group_by="column",
        progress=False,
        threads=True,
    )
    if raw.empty:
        raise RuntimeError("Yahoo Finance returned no price data.")
    if isinstance(raw.columns, pd.MultiIndex):
        if "Close" not in raw.columns.get_level_values(0):
            raise RuntimeError("Yahoo Finance response has no Close field.")
        prices = raw["Close"].copy()
    else:
        if "Close" not in raw.columns:
            raise RuntimeError("Yahoo Finance response has no Close field.")
        prices = raw[["Close"]].rename(columns={"Close": symbols[0]})
    prices.index = pd.to_datetime(prices.index).tz_localize(None).normalize()
    prices = prices.sort_index()
    return prices.apply(pd.to_numeric, errors="coerce")


def first_price_on_or_after(series: pd.Series, date: pd.Timestamp) -> tuple[pd.Timestamp, float] | None:
    valid = series.loc[series.index >= date].dropna()
    if valid.empty:
        return None
    return valid.index[0], float(valid.iloc[0])


def last_price_on_or_before(series: pd.Series, date: pd.Timestamp) -> tuple[pd.Timestamp, float] | None:
    valid = series.loc[series.index <= date].dropna()
    if valid.empty:
        return None
    return valid.index[-1], float(valid.iloc[-1])


def get_period(row: pd.Series, entry_mode: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    year = int(row["year"])
    if entry_mode == "year_start":
        start = pd.Timestamp(year=year, month=1, day=1)
        end = pd.Timestamp(year=year, month=12, day=31)
    else:
        start = pd.Timestamp(row["publication_date"])
        end = start + pd.DateOffset(years=1)
    return start, end


def ticker_results(universe: pd.DataFrame, prices: pd.DataFrame, entry_mode: str) -> pd.DataFrame:
    rows: list[dict] = []
    for _, item in universe.iterrows():
        ticker = item["ticker"]
        if ticker not in prices:
            rows.append({"year": item["year"], "ticker": ticker, "status": "missing_ticker"})
            continue
        requested_entry, requested_exit = get_period(item, entry_mode)
        entry = first_price_on_or_after(prices[ticker], requested_entry)
        exit_ = last_price_on_or_before(prices[ticker], requested_exit)
        if entry is None or exit_ is None:
            rows.append({"year": item["year"], "ticker": ticker, "status": "missing_prices"})
            continue
        entry_date, entry_price = entry
        exit_date, exit_price = exit_
        if exit_date <= entry_date or entry_price <= 0:
            rows.append({"year": item["year"], "ticker": ticker, "status": "invalid_period"})
            continue
        rows.append({
            "year": int(item["year"]),
            "ticker": ticker,
            "publication_date": item["publication_date"].date().isoformat(),
            "requested_entry": requested_entry.date().isoformat(),
            "entry_date": entry_date.date().isoformat(),
            "entry_price_adj": entry_price,
            "requested_exit": requested_exit.date().isoformat(),
            "exit_date": exit_date.date().isoformat(),
            "exit_price_adj": exit_price,
            "return_pct": (exit_price / entry_price - 1) * 100,
            "discount_to_fair_value": item["discount_to_fair_value"],
            "status": "ok",
        })
    return pd.DataFrame(rows)


def benchmark_results(universe: pd.DataFrame, prices: pd.DataFrame, entry_mode: str) -> pd.DataFrame:
    rows = []
    for year, group in universe.groupby("year"):
        representative = group.iloc[0]
        requested_entry, requested_exit = get_period(representative, entry_mode)
        for ticker in BENCHMARKS:
            if ticker not in prices:
                continue
            entry = first_price_on_or_after(prices[ticker], requested_entry)
            exit_ = last_price_on_or_before(prices[ticker], requested_exit)
            if entry and exit_ and exit_[0] > entry[0]:
                rows.append({
                    "year": int(year), "ticker": ticker,
                    "entry_date": entry[0].date().isoformat(),
                    "exit_date": exit_[0].date().isoformat(),
                    "return_pct": (exit_[1] / entry[1] - 1) * 100,
                })
    return pd.DataFrame(rows)


def max_drawdown(prices: pd.DataFrame, tickers: list[str], start: pd.Timestamp, end: pd.Timestamp) -> float | None:
    available = [t for t in tickers if t in prices]
    if not available:
        return None
    window = prices.loc[(prices.index >= start) & (prices.index <= end), available]
    window = window.dropna(axis=1, how="all")
    if window.empty:
        return None
    # Buy-and-hold portfolio: allocate equal capital at entry and let weights drift.
    normalized = window.apply(lambda column: column / column.dropna().iloc[0])
    portfolio_wealth = normalized.mean(axis=1, skipna=True).dropna()
    if portfolio_wealth.empty:
        return None
    drawdown = portfolio_wealth / portfolio_wealth.cummax() - 1
    return float(drawdown.min() * 100)


def build_summary(universe: pd.DataFrame, details: pd.DataFrame, benchmarks: pd.DataFrame, prices: pd.DataFrame, entry_mode: str) -> pd.DataFrame:
    summaries = []
    for year, group in universe.groupby("year"):
        year_details = details[(details["year"] == year) & (details["status"] == "ok")].copy()
        if year_details.empty:
            continue
        start, end = get_period(group.iloc[0], entry_mode)
        top10_tickers = (
            group.dropna(subset=["discount_to_fair_value"])
            .nlargest(10, "discount_to_fair_value")["ticker"].tolist()
        )
        for label, selection in (
            ("all_stocks", year_details),
            ("top10_discount", year_details[year_details["ticker"].isin(top10_tickers)]),
        ):
            if selection.empty:
                continue
            returns = selection["return_pct"]
            summary = {
                "year": int(year),
                "strategy": label,
                "stocks_in_input": len(group) if label == "all_stocks" else min(10, len(group)),
                "stocks_with_prices": len(selection),
                "mean_return_pct": float(returns.mean()),
                "median_return_pct": float(returns.median()),
                "positive_stocks": int((returns > 0).sum()),
                "outperformed_spy": None,
                "outperformed_qqq": None,
                "max_drawdown_pct": max_drawdown(prices, selection["ticker"].tolist(), start, end),
            }
            for benchmark in BENCHMARKS:
                match = benchmarks[(benchmarks["year"] == year) & (benchmarks["ticker"] == benchmark)]
                if not match.empty:
                    summary[f"{benchmark.lower()}_return_pct"] = float(match.iloc[0]["return_pct"])
                    summary[f"outperformed_{benchmark.lower()}"] = bool(returns.mean() > match.iloc[0]["return_pct"])
            summaries.append(summary)
    return pd.DataFrame(summaries)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=Path, default=Path("data/morningstar_annual_lists.csv"))
    parser.add_argument("--entry-mode", choices=("publication_date", "year_start"), default="publication_date")
    parser.add_argument("--output-dir", type=Path, default=Path("reports/morningstar_backtest"))
    parser.add_argument("--start", help="Optional earliest download date (YYYY-MM-DD)")
    parser.add_argument("--end", help="Optional exclusive latest download date (YYYY-MM-DD)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    universe = load_universe(args.universe)
    earliest = universe["publication_date"].min().normalize()
    latest = max(
        (pd.Timestamp(row["publication_date"]) + pd.DateOffset(years=1) for _, row in universe.iterrows())
    )
    download_start = args.start or min(earliest, pd.Timestamp(year=int(universe["year"].min()), month=1, day=1)).date().isoformat()
    download_end = args.end or (latest + pd.Timedelta(days=5)).date().isoformat()

    LOG.info("Downloading adjusted daily prices for %d symbols", universe["ticker"].nunique() + len(BENCHMARKS))
    prices = download_adjusted_prices(universe["ticker"].tolist(), download_start, download_end)
    details = ticker_results(universe, prices, args.entry_mode)
    benchmarks = benchmark_results(universe, prices, args.entry_mode)
    summary = build_summary(universe, details, benchmarks, prices, args.entry_mode)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    details.to_csv(args.output_dir / "stock_results.csv", index=False)
    benchmarks.to_csv(args.output_dir / "benchmark_results.csv", index=False)
    summary.to_csv(args.output_dir / "summary.csv", index=False)
    payload = {
        "entry_mode": args.entry_mode,
        "price_source": "Yahoo Finance via yfinance",
        "auto_adjust": True,
        "summary": summary.where(pd.notna(summary), None).to_dict(orient="records"),
        "warnings": [
            "Yahoo Finance data is unofficial and may be incomplete or revised.",
            "Delisted stocks and ticker changes must be manually verified; missing symbols are not silently dropped.",
            "Top-10 selection is only valid when historical discount_to_fair_value values were recorded at publication time.",
            "Mean of individual buy-and-hold returns is an equal-weight buy-and-hold portfolio return, before fees and taxes.",
        ],
    }
    (args.output_dir / "summary.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(summary.to_string(index=False) if not summary.empty else "No completed results. Check input dates and price coverage.")
    print(f"\nReports written to: {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
