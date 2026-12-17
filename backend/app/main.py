from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from app.config import PROJECT_ROOT, get_ticker_config, load_config
from app.db import (
    get_all_meta,
    get_fundamentals,
    get_price_cache_meta,
    get_price_history,
    get_ticker_meta,
    init_db,
    save_price_history,
)
from app.models import (
    AppConfigResponse,
    FundamentalsResponse,
    PriceHistoryResponse,
    TickerSummary,
)
from app.providers.market import fetch_price_history
from app.services.exporter import export_csv, export_xlsx
from app.services.sync import sync_all, sync_ticker

PRICE_CACHE_TTL_SECONDS = 6 * 3600

app = FastAPI(title="ZB Invest Panel — Fundamentos 10 Anos", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/config", response_model=AppConfigResponse)
def read_config() -> AppConfigResponse:
    cfg = load_config()
    return AppConfigResponse(
        portfolio_name=cfg.settings.portfolio_name,
        years=cfg.settings.years,
        scale=cfg.settings.scale,
    )


@app.get("/api/tickers", response_model=list[TickerSummary])
def list_tickers() -> list[TickerSummary]:
    cfg = load_config()
    meta_map = get_all_meta()
    result: list[TickerSummary] = []
    for t in cfg.tickers:
        m = meta_map.get(t.symbol)
        result.append(
            TickerSummary(
                symbol=t.symbol,
                exchange=t.exchange,
                currency=t.currency,
                name=(m["name"] if m and m.get("name") else t.name or t.symbol),
                last_synced_at=m["last_synced_at"] if m else None,
                row_count=m["row_count"] if m else 0,
                sync_status=m["sync_status"] if m else "pending",
                sync_error=m["sync_error"] if m else None,
            )
        )
    return result


@app.get("/api/fundamentals/{symbol}", response_model=FundamentalsResponse)
def read_fundamentals(symbol: str, auto_sync: bool = Query(default=True)) -> FundamentalsResponse:
    sym = symbol.strip().upper()
    ticker = get_ticker_config(sym)
    if ticker is None:
        raise HTTPException(status_code=404, detail=f"Ticker '{sym}' não encontrado em config/tickers.yaml")

    rows = get_fundamentals(sym)
    meta = get_ticker_meta(sym)

    if not rows and auto_sync:
        try:
            sync_ticker(sym, force=False)
            rows = get_fundamentals(sym)
            meta = get_ticker_meta(sym)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Falha ao coletar dados de {sym}: {exc}")

    cfg = load_config()
    return FundamentalsResponse(
        symbol=sym,
        exchange=ticker.exchange,
        currency=ticker.currency,
        name=(meta["name"] if meta and meta.get("name") else ticker.name or sym),
        scale=cfg.settings.scale,
        last_synced_at=meta["last_synced_at"] if meta else None,
        rows=rows,
    )


@app.get("/api/prices/{symbol}", response_model=PriceHistoryResponse)
def read_prices(
    symbol: str,
    years: Optional[int] = Query(default=None, ge=1, le=30),
    force: bool = Query(default=False),
) -> PriceHistoryResponse:
    sym = symbol.strip().upper()
    ticker = get_ticker_config(sym)
    if ticker is None:
        raise HTTPException(status_code=404, detail=f"Ticker '{sym}' não encontrado em config/tickers.yaml")

    init_db()
    cfg = load_config()
    target_years = years if years is not None else cfg.settings.years

    cached_meta = get_price_cache_meta(sym)
    cached_points = get_price_history(sym)

    is_fresh = False
    if cached_meta and cached_points and cached_meta.get("years") == target_years:
        try:
            synced_dt = datetime.fromisoformat(cached_meta["last_synced_at"])
            age_seconds = (datetime.now(timezone.utc) - synced_dt).total_seconds()
            is_fresh = age_seconds < PRICE_CACHE_TTL_SECONDS
        except Exception:
            is_fresh = False

    last_synced_at = cached_meta["last_synced_at"] if cached_meta else None
    points = cached_points

    if force or not is_fresh:
        try:
            fetched = fetch_price_history(ticker.yf_symbol, years=target_years)
            if fetched:
                last_synced_at = save_price_history(sym, target_years, fetched)
                points = fetched
            elif not points:
                raise RuntimeError(f"Sem histórico de cotações retornado para {ticker.yf_symbol}.")
        except Exception as exc:
            if not points:
                raise HTTPException(status_code=502, detail=f"Falha ao obter cotações de {sym}: {exc}")

    ticker_meta = get_ticker_meta(sym)
    return PriceHistoryResponse(
        symbol=sym,
        exchange=ticker.exchange,
        currency=ticker.currency,
        name=(ticker_meta["name"] if ticker_meta and ticker_meta.get("name") else ticker.name or sym),
        years=target_years,
        last_synced_at=last_synced_at,
        points=points,
    )


@app.post("/api/sync")
def trigger_sync_all(force: bool = Query(default=False)) -> dict:
    return {"results": sync_all(force=force)}


@app.post("/api/sync/{symbol}", response_model=FundamentalsResponse)
def trigger_sync_one(symbol: str, force: bool = Query(default=True)) -> FundamentalsResponse:
    sym = symbol.strip().upper()
    ticker = get_ticker_config(sym)
    if ticker is None:
        raise HTTPException(status_code=404, detail=f"Ticker '{sym}' não encontrado em config/tickers.yaml")
    try:
        name, rows = sync_ticker(sym, force=force)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao atualizar {sym}: {exc}")

    meta = get_ticker_meta(sym)
    cfg = load_config()
    return FundamentalsResponse(
        symbol=sym,
        exchange=ticker.exchange,
        currency=ticker.currency,
        name=name,
        scale=cfg.settings.scale,
        last_synced_at=meta["last_synced_at"] if meta else None,
        rows=rows,
    )


@app.get("/api/export/{symbol}")
def export_fundamentals(
    symbol: str,
    format: Literal["csv", "xlsx"] = Query(default="xlsx"),
) -> Response:
    sym = symbol.strip().upper()
    ticker = get_ticker_config(sym)
    if ticker is None:
        raise HTTPException(status_code=404, detail=f"Ticker '{sym}' não encontrado em config/tickers.yaml")
    rows = get_fundamentals(sym)
    if not rows:
        raise HTTPException(status_code=404, detail=f"Sem dados sincronizados para '{sym}'")

    if format == "csv":
        content = export_csv(rows)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{sym}_fundamentos_10a.csv"'},
        )
    content = export_xlsx(sym, ticker.currency, rows)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{sym}_fundamentos_10a.xlsx"'},
    )


# Serve built frontend in production mode if present
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
