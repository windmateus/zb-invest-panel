from typing import Optional

from app.config import TickerConfig, get_ticker_config, load_config
from app.db import init_db, save_sync_error, save_ticker_fundamentals
from app.models import FundamentalRow
from app.providers.cvm import fetch_b3_fundamentals
from app.providers.sec_edgar import fetch_sec_fundamentals


def sync_ticker(symbol: str, force: bool = False) -> tuple[str, list[FundamentalRow]]:
    init_db()
    cfg = load_config()
    ticker = get_ticker_config(symbol)
    if ticker is None:
        raise ValueError(f"Ticker '{symbol}' não encontrado em config/tickers.yaml.")
    return _sync_single(ticker, cfg.settings.years, cfg.settings.sec_user_agent, force=force)


def _sync_single(
    ticker: TickerConfig,
    years: int,
    sec_user_agent: str,
    force: bool = False,
) -> tuple[str, list[FundamentalRow]]:
    try:
        if ticker.exchange == "B3":
            name, rows = fetch_b3_fundamentals(ticker, years=years, force=force)
        else:
            name, rows = fetch_sec_fundamentals(
                ticker,
                user_agent=sec_user_agent,
                years=years,
                force=force,
            )
        save_ticker_fundamentals(
            symbol=ticker.symbol,
            exchange=ticker.exchange,
            currency=ticker.currency,
            name=name,
            rows=rows,
        )
        return name, rows
    except Exception as exc:
        save_sync_error(
            symbol=ticker.symbol,
            exchange=ticker.exchange,
            currency=ticker.currency,
            name=ticker.name or ticker.symbol,
            error=str(exc),
        )
        raise


def sync_all(force: bool = False) -> dict[str, dict]:
    init_db()
    cfg = load_config()
    results: dict[str, dict] = {}
    for ticker in cfg.tickers:
        try:
            name, rows = _sync_single(
                ticker,
                years=cfg.settings.years,
                sec_user_agent=cfg.settings.sec_user_agent,
                force=force,
            )
            results[ticker.symbol] = {"status": "ok", "name": name, "rows": len(rows)}
        except Exception as exc:
            results[ticker.symbol] = {"status": "error", "error": str(exc)}
    return results
