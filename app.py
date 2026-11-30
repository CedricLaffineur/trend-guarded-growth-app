"""Streamlit app for Trend-Guarded Growth.

Run locally:  pip install -r requirements.txt  then  streamlit run app.py
Owner: Cedric (with Julia).

Every number on this page comes from strategy.py, which holds the SAME
functions as the group's Colab notebook (sections 1-6). This file only reads
the user's choices, calls those functions and displays the results. With the
default settings (10 months, 10 bps, BIL) it reproduces the prospectus.
"""
import pandas as pd
import streamlit as st

import strategy as s

REPO_URL = "https://github.com/CedricLaffineur/trend-guarded-growth-app"
DEFAULT_BPS = int(round(s.COST * 10_000))

st.set_page_config(page_title="Trend-Guarded Growth", layout="wide")


# ---------------------------------------------------------------------------
# 1. Controls (defaults = base case in the notebook and prospectus)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Assumptions")
    window = st.slider("Moving-average window (months)", 6, 12, s.MA_WINDOW,
                       help="An ETF is held while its month-end price is above "
                            "its average over this many month-ends (including the current one).")
    cost_bps = st.slider("Transaction cost (bps of value traded)", 0, 50, DEFAULT_BPS,
                         help="Charged on one-way turnover at every monthly reset, "
                              "as in the notebook (1 bp = 0.01%).")
    safe = st.selectbox("Safe asset", [s.SAFE, s.SAFE_ALT], index=0,
                        help="Where a 25% slice goes when its ETF is below trend. "
                             "BIL = 1-3 month US T-bills (base case); IEF = 7-10 year US Treasuries.")
    is_default = (window == s.MA_WINDOW and cost_bps == DEFAULT_BPS and safe == s.SAFE)
    if is_default:
        st.success("Base case: these are the numbers in the prospectus.")
    else:
        st.info("Changed from the base case in the prospectus.")
        st.caption("The risk-free rate stays BIL's return in every case.")


# ---------------------------------------------------------------------------
# 2. Data and backtest: notebook functions only
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner="Downloading prices from Yahoo Finance…", ttl=24 * 3600)
def load_data():
    """Notebook section 2: month-end prices, monthly returns, risk-free rate."""
    prices_adj = s.download_prices(s.TICKERS, s.START, s.END, adjusted=True)
    prices_sig = (prices_adj if s.SIGNAL_ADJUSTED
                  else s.download_prices(s.TICKERS, s.START, s.END, adjusted=False))
    returns = s.monthly_returns(prices_adj)
    rf = s.risk_free(returns)
    return prices_sig, returns, rf


@st.cache_data(show_spinner="Running the backtest…")
def run(window, cost, safe):
    """Notebook sections 3-6 with the user's settings, on the reporting window."""
    prices_sig, returns, rf = load_data()
    signal = s.trend_signal(prices_sig, window)                    # §3
    bt = s.run_backtest(returns, signal, s.RISKY, safe, cost)      # §4-5: gross, net, turnover
    bench = s.benchmark_returns(returns, s.RISKY, rebalance=s.BENCH_REBALANCE)

    period = slice(s.BACKTEST_START, s.END)
    bt = bt.loc[period]
    strat = pd.DataFrame({"Strategy": bt["net"], "Strategy before costs": bt["gross"]})
    table = s.performance_table(strat, bench.loc[period], rf.loc[period])   # §6

    # Implementation figures (same definitions as notebook §5 and prospectus §6)
    held = s.target_weights(signal, s.RISKY, safe)[s.RISKY].loc[period] > 0
    prev = s.target_weights(signal, s.RISKY, safe)[s.RISKY].shift(1).loc[period] > 0
    impl = {
        "turnover": bt["turnover"].mean(),                         # one-way, per month
        "cost_drag": cost * bt["turnover"].mean() * 12,            # per year
        "switches": (held != prev).any(axis=1).sum() / len(held) * 12,
        "invested": held.mean().mean(),                            # average share of slices in ETFs
    }
    cum = (1 + pd.concat({"Strategy": bt["net"], "Benchmark": bench.loc[period]}, axis=1)).cumprod()
    return table, cum, impl


try:
    table, cum, impl = run(window, cost_bps / 10_000, safe)
except Exception as e:  # Yahoo outage or rate limit: say so clearly
    st.title("Trend-Guarded Growth")
    st.error(f"Could not load the data or run the backtest ({type(e).__name__}: {e}). "
             "Yahoo Finance sometimes rate-limits requests: please reload the page in a minute.")
    st.stop()


# ---------------------------------------------------------------------------
# 3. Page
# ---------------------------------------------------------------------------
st.title("Trend-Guarded Growth")
st.caption("Monthly trend-following on SPY, EFA, EEM and VNQ (25% each). Each slice is held "
           "while the ETF's month-end price is above its moving average, otherwise it moves "
           f"to the safe asset. Benchmark: {s.BENCH_LABEL}. Results in USD, net of costs.")

t = table
first, last = cum.index[0], cum.index[-1]


def tile(col, label, row, fmt, inverse=False):
    v, b = t.loc[row, "Strategy"], t.loc[row, "Benchmark"]
    col.metric(label, format(v, fmt), f"{format(v - b, '+' + fmt)} vs benchmark",
               delta_color="inverse" if inverse else "normal")


c1, c2, c3, c4 = st.columns(4)
tile(c1, "Annualised return", "Annualised return", ".2%")
tile(c2, "Volatility", "Volatility", ".2%", inverse=True)
tile(c3, "Sharpe ratio", "Sharpe ratio", ".2f")
tile(c4, "Maximum drawdown", "Max drawdown", ".1%")

# Cumulative performance, both series start at 1 (one month before the first return)
st.subheader(f"Cumulative performance, {first:%b %Y} – {last:%b %Y} (both start at 1)")
start_row = pd.DataFrame({"Strategy": [1.0], "Benchmark": [1.0]},
                         index=[first - pd.offsets.MonthEnd(1)])
cum = pd.concat([start_row, cum])
st.line_chart(cum, x_label="Date", y_label="Value of 1 USD invested",
              color=["#1f6feb", "#9aa5b1"])  # Strategy blue, Benchmark grey (column order)

with st.expander("Drawdowns (fall from the previous peak)"):
    st.area_chart(cum / cum.cummax() - 1, x_label="Date", y_label="Drawdown",
                  color=["#1f6feb", "#9aa5b1"])

# Full table, formatted exactly as in the notebook
st.subheader("Performance measures")
st.table(s.format_performance_table(table))

st.subheader("Implementation")
i1, i2, i3, i4 = st.columns(4)
i1.metric("Monthly turnover (one-way, avg.)", f"{impl['turnover']:.1%}")
i2.metric("Cost drag per year", f"{impl['cost_drag']:.2%}")
i3.metric("Switches per year", f"{impl['switches']:.1f}",
          help="Months in which at least one ETF moved between holding and the safe asset, per year.")
i4.metric("Average share invested in ETFs", f"{impl['invested']:.0%}")

with st.expander("How the numbers are calculated"):
    st.markdown(
        "- **Data:** Yahoo Finance via `yfinance`, daily closes adjusted for splits and dividends, "
        "converted to month-end closes. Prices from Jan 2006 are used only for the first moving averages.\n"
        "- **Timing:** the signal at month-end *t* sets the holdings for month *t+1* (no look-ahead). "
        "Trades happen at the month-end close and holdings are reset to target every month.\n"
        "- **Costs:** cost × one-way turnover at each reset; the first purchase is charged too. "
        "The benchmark is shown without costs.\n"
        "- **Annualised return** = mean monthly return × 12. **CAGR** = compound annual growth. "
        "**Volatility** = monthly standard deviation × √12.\n"
        "- **Sharpe ratio** = annualised mean excess return over the risk-free rate (BIL's monthly return) "
        "÷ annualised volatility of excess returns.\n"
        "- **Alpha and beta:** OLS regression of strategy excess returns on benchmark excess returns. "
        "Alpha = intercept × 12; beta is **not** annualised.\n"
        "- **Information ratio** = annualised mean active return ÷ annualised tracking error.\n"
        "- **Max drawdown** = largest fall from a running peak of the cumulative index (which starts at 1)."
    )

st.divider()
st.caption(f"Source code: [{REPO_URL}]({REPO_URL}) · Same functions as the group's Colab notebook · "
           "Course 2270 Financial Modeling, NOVA SBE · Past performance does not guarantee future results.")
