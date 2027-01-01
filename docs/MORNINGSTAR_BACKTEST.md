# Morningstar annual-list backtest

This module evaluates annual Morningstar stock lists using Yahoo Finance adjusted daily prices through `yfinance`.

## Input

Create `data/morningstar_annual_lists.csv` with one row per constituent:

| Column | Required | Meaning |
|---|---|---|
| `year` | yes | Investment year / list label |
| `ticker` | yes | Historical ticker as it appeared in the original article |
| `publication_date` | yes | Original article publication date (YYYY-MM-DD) |
| `discount_to_fair_value` | no | Discount in percentage points, captured on publication date; used to select the top 10 |

Do not put the example ticker in the template into a real run. Replace it with verified constituents from the original Morningstar articles. Preserve delisted names and historical ticker symbols; document mergers, ticker changes, and delistings rather than silently deleting them.

## Run

Install the existing requirements, then:

```bash
python scripts/morningstar_backtest.py
```

Default mode buys on the first trading day on or after the publication date and exits on the last trading day on or before the 12-month anniversary. This is the least look-ahead-prone comparison for lists published after January 1.

To test a list that was actually published before the investment year:

```bash
python scripts/morningstar_backtest.py --entry-mode year_start
```

**Do not use `year_start` for a list published after January 1.** That would use information that was not available to the investor at entry and create look-ahead bias.

## Outputs

Files are written to `reports/morningstar_backtest/`:

- `stock_results.csv`: entry/exit prices and return for each constituent.
- `benchmark_results.csv`: SPY and QQQ returns over the same dates.
- `summary.csv` and `summary.json`: equal-weight portfolio mean/median returns, winners, benchmark comparison, and maximum drawdown.

Yahoo Finance is an unofficial data source. `auto_adjust=True` uses adjusted prices to account for distributions and splits. Verify missing prices, delistings, ticker changes, and corporate actions independently. Results exclude fees, taxes, and execution slippage.

The top-10 strategy is only valid if `discount_to_fair_value` values were recorded as of the original publication date. Do not populate this column with today's Morningstar discounts.

## Method notes

- The all-stock portfolio is equal-weighted at initial purchase and held without rebalancing; its terminal return is the arithmetic mean of constituent buy-and-hold returns.
- The top-10 portfolio selects the ten largest recorded discounts to fair value, then equal-weights those stocks.
- Maximum drawdown is calculated from the daily equal-initial-weight buy-and-hold portfolio value.
- Missing constituents remain visible in `stock_results.csv`; inspect coverage before interpreting the portfolio result.
- SPY and QQQ are ETF proxies for S&P 500 and Nasdaq-100, respectively.
