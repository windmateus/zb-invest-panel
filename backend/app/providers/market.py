from datetime import date, timedelta
from typing import Optional

import pandas as pd
import yfinance as yf


def fetch_market_dy(
    yf_symbol: str,
    period_ends: list[str],
    ttm_end: Optional[str] = None,
) -> dict[str, Optional[float]]:
    """Return mapping of period_end (ISO YYYY-MM-DD) -> Dividend Yield (%) via yfinance.

    DY is computed as (sum of split-adjusted dividends in the 365 days ending at period_end)
    divided by (closing price on or immediately before period_end) * 100.
    For TTM, uses the latest available market price and trailing 365 days of dividends.
    """
    result: dict[str, Optional[float]] = {p: None for p in period_ends}
    if ttm_end:
        result[ttm_end] = None

    try:
        ticker = yf.Ticker(yf_symbol)
        hist = ticker.history(period="13y", auto_adjust=False)
    except Exception:
        return result

    if hist is None or hist.empty or "Close" not in hist.columns:
        return result

    # Normalize index to timezone-naive dates
    idx = pd.to_datetime(hist.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    hist = hist.copy()
    hist.index = idx

    closes = hist["Close"].dropna()
    divs = hist["Dividends"] if "Dividends" in hist.columns else pd.Series(dtype=float)

    for p_str in period_ends:
        try:
            end_dt = pd.Timestamp(date.fromisoformat(p_str))
            start_dt = end_dt - pd.Timedelta(days=365)
            # Close price on or before period_end (within 15 days lookback)
            price_slice = closes.loc[:end_dt]
            if price_slice.empty:
                continue
            price = float(price_slice.iloc[-1])
            if price <= 0:
                continue
            div_sum = float(divs.loc[(divs.index > start_dt) & (divs.index <= end_dt)].sum())
            result[p_str] = (div_sum / price) * 100.0
        except Exception:
            continue

    if ttm_end:
        try:
            latest_dt = closes.index[-1]
            price = float(closes.iloc[-1])
            if price > 0:
                start_dt = latest_dt - pd.Timedelta(days=365)
                div_sum = float(divs.loc[(divs.index > start_dt) & (divs.index <= latest_dt)].sum())
                result[ttm_end] = (div_sum / price) * 100.0
        except Exception:
            pass

    return result
