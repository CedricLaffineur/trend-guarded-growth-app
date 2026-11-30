# Trend-Guarded Growth — Streamlit app

Interactive companion to our investor prospectus for **2270 Financial Modeling** (NOVA SBE).

**Live app:** https://trend-guarded-growth.streamlit.app
**Group:** [Moodle group name] — Julia, Lucie, Pascal, Kaja, Cedric, Constantin

## The strategy
A monthly trend-following allocation to four equity ETFs: SPY (US equities), EFA (developed markets outside the US), EEM (emerging markets) and VNQ (US real estate), 25% each. At each month-end, an ETF is held for the next month only if its price is above its 10-month moving average; otherwise its 25% slice moves to BIL (1-3 month US T-bills). Holdings are reset to target every month, and each trade costs 0.10% of the value traded.

Benchmark: the same four ETFs at 25% each, reset monthly. Sample: June 2007 – December 2025 (223 months), monthly, USD.

## What you can change
- **Moving-average window:** 6–12 months (base case 10)
- **Transaction cost:** 0–50 bps of value traded (base case 10)
- **Safe asset:** BIL (base case) or IEF (7-10 year US Treasuries)

The app shows the cumulative performance of the strategy and the benchmark (both starting at 1), the full table of performance measures (annualised return, CAGR, volatility, Sharpe ratio, maximum drawdown, beta, alpha, information ratio) and implementation figures (turnover, cost drag, switches per year).

**With the default settings, the app reproduces the numbers in the prospectus and the notebook.**

## Consistency with the notebook
`strategy.py` contains the functions from the group's Colab notebook, copied unchanged: parameters (§1), data download (§2), signal, allocation and backtest (§3–§5) and performance measures (§6). `app.py` only reads the user's choices, calls these functions and displays the results.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```
Requires Python 3.11 or later (the deployed app runs on Python 3.14) and an internet connection (data is downloaded from Yahoo Finance when the app starts, then cached).

## Files
- `app.py` — the Streamlit interface
- `strategy.py` — data download, backtest and performance measures; identical to the notebook
- `requirements.txt` — dependencies, pinned to the versions used in the notebook run, except pandas: Streamlit Community Cloud runs Python 3.14, for which pandas 2.2.3 (the Colab version) has no ready-made package, so the app uses pandas 2.3.3 or later. The app was tested with pandas 2.3.3 and 3.1 and gives the same numbers as the notebook.

## Data
Yahoo Finance via the `yfinance` package: daily closes adjusted for splits and dividends, converted to month-end closes. The risk-free rate is BIL's monthly total return. No data files are stored in this repository. Yahoo Finance data is unofficial and can be revised.

## AI use
This app was built with help from AI coding assistance (Claude). All calculations come from the group's own notebook code; the app was tested against the notebook output. See the prospectus for the full AI disclosure.
