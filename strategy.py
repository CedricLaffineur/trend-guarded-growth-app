"""Backtest logic for Trend-Guarded Growth (used by app.py).

Every function and parameter below is copied UNCHANGED from the group's Colab
notebook, so the app and the prospectus show the same numbers:
  section 1 parameters, section 2 data (Pascal), sections 3-5 backtest (Constantin),
  section 6 performance measures (Kaja).
If the notebook changes, copy the changed cell here again; do not edit it here.
"""
import time

import numpy as np
import pandas as pd
import yfinance as yf


# ============================================================================
# §1 Parameters (notebook cell: §1)
# ============================================================================
# --- Sample (set explicitly, as the brief requires)
START = "2006-01-01"           # extra history only to compute the first moving averages (up to 12 months)
BACKTEST_START = "2007-06-30"  # first month-end with returns reported (BIL trades from May 2007)
END = "2025-12-31"             # inclusive: §2 adds one day because yfinance treats `end` as exclusive

# --- Universe
RISKY = ["SPY", "EFA", "EEM", "VNQ"]   # 25% each when invested
SAFE = "BIL"                           # 1-3 month T-bills; app alternative: SAFE_ALT
RF_TICKER = "BIL"                      # risk-free rate = BIL monthly total return (same cash the strategy holds)

# --- Rule
MA_WINDOW = 10            # months, includes the current month-end (Faber 2007)
SIGNAL_ADJUSTED = True    # True = dividend-adjusted closes for the signal (base case); False = robustness check
COST = 0.0010             # 0.10% (10 bps) of value traded, on every trade incl. monthly reset trades
TARGET_WEIGHT = 1 / len(RISKY)

# --- Benchmark
BENCH_REBALANCE = True    # primary benchmark: same four ETFs at 25%, reset monthly; False = no rebalancing (robustness)
BENCH_LABEL = "Equal-weight SPY/EFA/EEM/VNQ (monthly reset)"

# --- Robustness grid (re-run on the same sample)
ROBUST_WINDOWS = [8, 12]
ROBUST_COSTS = [0.0, 0.0025]

# --- Data (§2)
SAFE_ALT = "IEF"          # 7-10y Treasuries: alternative safe asset in the app; downloaded so app and notebook share one data set
TBILL_TICKER = "^IRX"     # 13-week T-bill yield: used ONLY to cross-check the BIL risk-free rate in §2.4, not in any result
TICKERS = list(dict.fromkeys(RISKY + [SAFE, SAFE_ALT, RF_TICKER]))   # every ETF §2 downloads, no duplicates


# ============================================================================
# §2 Data via API (Pascal)
# ============================================================================
# ---------- §2 data functions (self-contained: copied unchanged into strategy.py for the app) ----------
_DATA_CACHE = {}   # in-memory cache: each request hits the API once per session; re-running cells reuses it


def _naive_dates(index):
    """Daily index as plain dates without time zone (yf.Ticker().history returns New York time)."""
    index = pd.DatetimeIndex(index)
    if index.tz is not None:
        index = index.tz_convert("America/New_York").tz_localize(None)
    return index.normalize()


def download_daily(tickers, start, end, adjusted=True, retries=4, pause=10):
    """Daily closes from Yahoo Finance, one column per ticker.

    adjusted=True  -> closes adjusted for splits and dividends (total-return prices)
    adjusted=False -> closes adjusted for splits only (no dividends)
    `end` is INCLUSIVE here. yfinance treats `end` as exclusive, so we add one day; otherwise
    31 Dec 2025 (a trading day) would be dropped and December 2025 would use the 30 Dec close.
    """
    tickers = list(dict.fromkeys(tickers))
    key = (tuple(tickers), str(start), str(end), bool(adjusted))
    if key in _DATA_CACHE:
        return _DATA_CACHE[key].copy()

    end_excl = (pd.Timestamp(end) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    series = {}

    # 1) bulk request; tickers still missing are retried with increasing pauses (Yahoo rate limits)
    for attempt in range(1, retries + 1):
        todo = [t for t in tickers if t not in series]
        try:
            raw = yf.download(todo, start=start, end=end_excl, interval="1d", auto_adjust=adjusted,
                              actions=False, progress=False, threads=False)
            close = raw["Close"] if (raw is not None and not raw.empty) else pd.DataFrame()
            if isinstance(close, pd.Series):          # older yfinance versions with a single ticker
                close = close.to_frame(todo[0])
            for t in todo:
                if t in close.columns and close[t].notna().any():
                    series[t] = close[t]
        except Exception as e:                          # rate limit, network error, Yahoo change
            print(f"  bulk download attempt {attempt}/{retries} failed: {type(e).__name__}: {e}")
        if len(series) == len(tickers):
            break
        if attempt < retries:
            time.sleep(pause * attempt)

    # 2) fallback: any ticker still missing is requested on its own through yf.Ticker().history()
    for t in [t for t in tickers if t not in series]:
        for attempt in (1, 2):
            try:
                hist = yf.Ticker(t).history(start=start, end=end_excl, interval="1d",
                                            auto_adjust=adjusted, actions=False)
                if not hist.empty and hist["Close"].notna().any():
                    series[t] = hist["Close"]
                    print(f"  {t}: downloaded through the single-ticker fallback")
                    break
            except Exception as e:
                print(f"  {t}: fallback attempt {attempt}/2 failed: {type(e).__name__}: {e}")
            if attempt == 1:
                time.sleep(pause)

    missing = [t for t in tickers if t not in series]
    if missing:
        raise RuntimeError(f"Yahoo Finance returned no data for {missing}. This is usually a temporary "
                           "rate limit: wait a minute, then run §2 again (Runtime -> Run cell and below).")

    for t in series:
        s = series[t].copy()
        s.index = _naive_dates(s.index)
        series[t] = s
    daily = pd.concat(series, axis=1)[tickers].sort_index()
    daily = daily[~daily.index.duplicated(keep="last")]
    daily = daily.loc[pd.Timestamp(start):pd.Timestamp(end)].dropna(how="all")
    daily.columns.name = None
    _DATA_CACHE[key] = daily
    return daily.copy()


def month_end(daily):
    """Close on the last trading day of each month, labelled with the calendar month-end date.
    LOOK-AHEAD GUARD: yfinance's own monthly bars are labelled with the FIRST day of the month although
    they hold the month's last close; using them unchanged would shift every signal by one month."""
    try:
        return daily.resample("ME").last()
    except ValueError:                  # pandas < 2.2 only knows the older alias "M"
        return daily.resample("M").last()


def download_prices(tickers, start, end, adjusted=True):
    """Month-end closing prices, one column per ticker (index = calendar month-end).
    Only complete months are kept: a month whose month-end label is after `end` is dropped."""
    return month_end(download_daily(tickers, start, end, adjusted=adjusted)).loc[:pd.Timestamp(end)]


def monthly_returns(prices):
    """Simple monthly returns r_t = P_t / P_(t-1) - 1, realised over month t (end of t-1 to end of t).
    No forward-filling (fill_method=None): a missing price gives a missing return, so gaps cannot hide."""
    return prices.pct_change(fill_method=None).iloc[1:]


def risk_free(returns, rf_ticker=RF_TICKER):
    """Monthly risk-free rate = BIL's monthly total return (from adjusted closes).
    It is a return realised over the same month as the portfolio return, not a signal, so no shift is needed."""
    return returns[rf_ticker].rename("rf")


# ============================================================================
# §3 Signal (Constantin)
# ============================================================================
# monthly_returns() is already defined in §2

def trend_signal(prices, window):
    """1 if month-end price > its rolling mean (window incl. current month), else 0."""
    # average of the last window month-end prices, including this one
    avg = prices.rolling(window).mean()
    signal = (prices > avg).astype(int)
    # not enough history yet: no signal, so hold cash
    return signal.where(avg.notna(), 0)


# ============================================================================
# §4 Allocation (Constantin)
# ============================================================================
def target_weights(signal, risky, safe):
    """Holdings for each month, from the signal at the previous month-end."""
    # each risky ETF gets TARGET_WEIGHT when its signal is 1, otherwise 0
    weights = signal[risky] * TARGET_WEIGHT
    # whatever is not in the risky ETFs goes to the safe asset
    weights[safe] = 1 - weights[risky].sum(axis=1)
    # look-ahead guard: the signal at month-end t sets holdings for month t+1
    return weights.shift(1)


# ============================================================================
# §5 Backtest, benchmark, risk-matched mix (Constantin)
# ============================================================================
def run_backtest(returns, signal, risky, safe, cost):
    """Returns a DataFrame with gross return, net return and turnover per month."""
    columns = risky + [safe]
    w_target = target_weights(signal, risky, safe)[columns]   # holdings for each month
    asset_returns = returns[columns]
    # start fully in cash: the first purchase is charged as a trade
    drifted = pd.Series(0.0, index=columns)
    drifted[safe] = 1.0
    rows = []
    for date in asset_returns.index:
        target = w_target.loc[date]
        month_returns = asset_returns.loc[date]
        if target.isna().any() or month_returns.isna().any():   # not enough history yet
            continue
        # one-way traded value: half the sum of absolute weight changes
        turnover = 0.5 * (target - drifted).abs().sum()
        cost_paid = cost * turnover
        gross = (target * month_returns).sum()   # holdings earn this month's returns
        net = gross - cost_paid
        # weights drift with prices until the next month-end reset
        drifted = target * (1 + month_returns) / (1 + gross)
        rows.append({"date": date, "gross": gross, "net": net, "turnover": turnover})
    return pd.DataFrame(rows).set_index("date")


def benchmark_returns(returns, risky, rebalance=True):
    """25% in each risky ETF; monthly reset (primary) or buy-and-hold (robustness)."""
    risky_returns = returns[risky].dropna()
    if rebalance:
        # reset to 25% every month: the portfolio return is the simple average
        return risky_returns.mean(axis=1).rename("benchmark")
    # buy and hold: each ETF grows on its own from a 25% start
    growth = (1 + risky_returns).cumprod()
    value = growth.mean(axis=1)                     # total value, starting at 1
    previous_value = value.shift(1).fillna(1.0)     # value at the end of the previous month
    return (value / previous_value - 1).rename("benchmark")


def risk_matched_mix(returns, risky, safe, target_vol):
    """Equity/cash mix whose full-sample volatility equals the strategy's (after-the-fact comparison)."""
    equity_returns = benchmark_returns(returns, risky, rebalance=True)
    cash_returns = returns[safe]
    common = pd.concat([equity_returns, cash_returns], axis=1).dropna()
    equity_part = common.iloc[:, 0]
    cash_part = common.iloc[:, 1]

    # try equity weights from 0% to 100% in steps of 0.01%
    candidate_weights = np.linspace(0.0, 1.0, 10001)
    vol_gaps = []
    for equity_weight in candidate_weights:
        mix = equity_weight * equity_part + (1 - equity_weight) * cash_part
        annual_vol = mix.std() * np.sqrt(12)
        vol_gaps.append(abs(annual_vol - target_vol))
    best = candidate_weights[int(np.argmin(vol_gaps))]  # equity weight whose volatility is closest to the target

    mix_returns = best * equity_part + (1 - best) * cash_part
    return best, mix_returns.rename("risk_matched_mix")


# ============================================================================
# §6 Performance measures (Kaja)
# ============================================================================
# §6 Performance measures — owner: Kaja (with Julia)
# One function, used for the strategy, the benchmarks and the app (strategy.py copies it unchanged).
#
# Conventions (monthly data, decimal returns, e.g. 0.01 = 1%):
#   Annualised return  = arithmetic mean monthly return x 12
#   CAGR               = (final value of the cumulative index) ^ (12 / months) - 1
#   Volatility         = std of monthly returns (sample, ddof=1) x sqrt(12)
#   Sharpe ratio       = (mean monthly excess return x 12) / (std of monthly excess return x sqrt(12))
#   Beta, alpha        = OLS: (r_p - r_f) = a + b (r_b - r_f) + e ; alpha = a x 12 ; beta NOT annualised
#   Information ratio  = (mean of (r_p - r_b) x 12) / (std of (r_p - r_b) x sqrt(12))
#   Max drawdown       = largest fall from a running peak of the cumulative index (index starts at 1)
#   Worst month        = lowest single monthly return
# All series are aligned on their common dates before anything is computed.

PERIODS_PER_YEAR = 12  # monthly data


def max_drawdown(returns):
    """Largest peak-to-trough fall of the cumulative index, which starts at 1 (a negative number)."""
    wealth = (1 + returns).cumprod()
    peak = np.maximum(wealth.cummax(), 1.0)   # the starting value 1 counts as a peak
    return (wealth / peak - 1).min()


def ols_alpha_beta(excess_p, excess_b):
    """OLS of excess_p on a constant and excess_b. Returns (intercept, slope, t-stat of intercept)."""
    X = np.column_stack([np.ones(len(excess_b)), excess_b.to_numpy()])
    y = excess_p.to_numpy()
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ coef
    dof = len(y) - X.shape[1]
    sigma2 = resid @ resid / dof
    cov = sigma2 * np.linalg.inv(X.T @ X)
    # perfect fit (e.g. benchmark on itself): residuals are zero and the t-stat is meaningless
    t_alpha = coef[0] / np.sqrt(cov[0, 0]) if sigma2 > 1e-20 else np.nan
    return coef[0], coef[1], t_alpha


def performance_measures(r, bench, rf, periods=PERIODS_PER_YEAR):
    """All measures for one return series r against the benchmark bench. Returns a pd.Series."""
    n = len(r)
    excess = r - rf
    excess_b = bench - rf
    active = r - bench

    a, b, t_a = ols_alpha_beta(excess, excess_b)
    te = active.std() * np.sqrt(periods)               # annualised tracking error

    return pd.Series({
        "Annualised return": r.mean() * periods,
        "CAGR": (1 + r).prod() ** (periods / n) - 1,
        "Volatility": r.std() * np.sqrt(periods),
        "Sharpe ratio": excess.mean() * periods / (excess.std() * np.sqrt(periods)),
        "Max drawdown": max_drawdown(r),
        "Worst month": r.min(),
        "Beta": b,                                      # not annualised
        "Alpha (annualised)": a * periods,
        "Alpha t-stat": t_a,
        "Tracking error": te,
        # IR is undefined when the series is the benchmark itself (tracking error = 0)
        "Information ratio": active.mean() * periods / te if te > 1e-12 else np.nan,
        "Months": n,
    })


def performance_table(port, bench, rf, bench_name="Benchmark", periods=PERIODS_PER_YEAR):
    """
    One table, one row per measure, one column per series.

    port  : pd.Series (one strategy) or pd.DataFrame (several, e.g. net, gross, risk-matched mix),
            monthly returns indexed by month-end date.
    bench : pd.Series of benchmark monthly returns (alpha, beta and IR are measured against it).
    rf    : pd.Series of monthly risk-free returns (BIL).
    The benchmark itself is added as the last column (its beta is 1, alpha 0, IR undefined).
    """
    if isinstance(port, pd.Series):
        port = port.to_frame(port.name or "Strategy")

    # Align everything on common dates; no filling, so a gap can't silently enter the numbers
    data = pd.concat([port, bench.rename("__bench__"), rf.rename("__rf__")], axis=1, join="inner").dropna()
    if len(data) < 24:
        raise ValueError(f"Only {len(data)} common months after alignment — check the inputs.")
    b, f = data["__bench__"], data["__rf__"]

    table = {col: performance_measures(data[col], b, f, periods) for col in port.columns}
    table[bench_name] = performance_measures(b, b, f, periods)
    return pd.DataFrame(table)


def format_performance_table(table):
    """Display version for the prospectus: percentages for returns/risk, 2 decimals for ratios."""
    pct = ["Annualised return", "CAGR", "Volatility", "Max drawdown", "Worst month",
           "Alpha (annualised)", "Tracking error"]
    out = table.astype(object).copy()
    for row in table.index:
        for col in table.columns:
            v = table.loc[row, col]
            if pd.isna(v):
                out.loc[row, col] = "–"
            elif row in pct:
                out.loc[row, col] = f"{v:.2%}"
            elif row == "Months":
                out.loc[row, col] = f"{int(v)}"
            else:
                out.loc[row, col] = f"{v:.2f}"
    return out

