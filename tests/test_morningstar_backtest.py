import tempfile
import unittest
from pathlib import Path

import pandas as pd

from scripts.morningstar_backtest import get_period, load_universe, ticker_results


class MorningstarBacktestTests(unittest.TestCase):
    def test_load_universe_normalizes_tickers_and_discount(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lists.csv"
            path.write_text(
                "year,ticker,publication_date,discount_to_fair_value\n"
                "2025, aapl ,2025-01-15,22.5\n",
                encoding="utf-8",
            )
            result = load_universe(path)
        self.assertEqual(result.iloc[0]["ticker"], "AAPL")
        self.assertEqual(float(result.iloc[0]["discount_to_fair_value"]), 22.5)

    def test_publication_period_is_twelve_months(self):
        row = pd.Series({"year": 2025, "publication_date": pd.Timestamp("2025-01-15")})
        start, end = get_period(row, "publication_date")
        self.assertEqual(start, pd.Timestamp("2025-01-15"))
        self.assertEqual(end, pd.Timestamp("2026-01-15"))

    def test_return_uses_first_and_last_available_prices(self):
        universe = pd.DataFrame([{
            "year": 2025,
            "ticker": "ABC",
            "publication_date": pd.Timestamp("2025-01-01"),
            "discount_to_fair_value": 20.0,
        }])
        dates = pd.to_datetime(["2025-01-02", "2025-06-01", "2026-01-02"])
        prices = pd.DataFrame({"ABC": [100.0, 120.0, 150.0]}, index=dates)
        result = ticker_results(universe, prices, "publication_date")
        self.assertEqual(result.iloc[0]["status"], "ok")
        self.assertAlmostEqual(result.iloc[0]["return_pct"], 50.0)


if __name__ == "__main__":
    unittest.main()
