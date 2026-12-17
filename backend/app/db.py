import sqlite3
from datetime import datetime, timezone
from typing import Optional

from app.config import DATA_DIR, DB_PATH
from app.models import FundamentalRow, PricePoint


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ticker_meta (
                symbol TEXT PRIMARY KEY,
                exchange TEXT NOT NULL,
                currency TEXT NOT NULL,
                name TEXT NOT NULL,
                last_synced_at TEXT,
                sync_status TEXT NOT NULL DEFAULT 'pending',
                sync_error TEXT
            );

            CREATE TABLE IF NOT EXISTS fundamentals (
                symbol TEXT NOT NULL,
                period_end TEXT NOT NULL,
                period_label TEXT NOT NULL,
                is_ttm INTEGER NOT NULL DEFAULT 0,
                receita_liq REAL,
                ebitda REAL,
                mrg_ebitda REAL,
                da REAL,
                ebit REAL,
                res_fin REAL,
                impostos REAL,
                op_desc REAL,
                lucro_liq REAL,
                mrg_liq REAL,
                patrimonio REAL,
                roe REAL,
                caixa_inv REAL,
                divida REAL,
                dl_ebitda REAL,
                fco REAL,
                capex REAL,
                fcf REAL,
                fcl REAL,
                proventos REAL,
                payout REAL,
                dy REAL,
                PRIMARY KEY (symbol, period_end, is_ttm)
            );
            CREATE TABLE IF NOT EXISTS price_cache_meta (
                symbol TEXT PRIMARY KEY,
                years INTEGER NOT NULL DEFAULT 10,
                last_synced_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS price_history (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                close REAL NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            """
        )


def save_ticker_fundamentals(
    symbol: str,
    exchange: str,
    currency: str,
    name: str,
    rows: list[FundamentalRow],
) -> str:
    now_iso = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO ticker_meta (symbol, exchange, currency, name, last_synced_at, sync_status, sync_error)
            VALUES (?, ?, ?, ?, ?, 'ok', NULL)
            ON CONFLICT(symbol) DO UPDATE SET
                exchange = excluded.exchange,
                currency = excluded.currency,
                name = excluded.name,
                last_synced_at = excluded.last_synced_at,
                sync_status = 'ok',
                sync_error = NULL
            """,
            (symbol, exchange, currency, name, now_iso),
        )
        conn.execute("DELETE FROM fundamentals WHERE symbol = ?", (symbol,))
        for r in rows:
            conn.execute(
                """
                INSERT INTO fundamentals (
                    symbol, period_end, period_label, is_ttm,
                    receita_liq, ebitda, mrg_ebitda, da, ebit, res_fin, impostos, op_desc, lucro_liq, mrg_liq,
                    patrimonio, roe, caixa_inv, divida, dl_ebitda,
                    fco, capex, fcf, fcl,
                    proventos, payout, dy
                ) VALUES (
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?
                )
                """,
                (
                    symbol,
                    r.period_end,
                    r.period_label,
                    1 if r.is_ttm else 0,
                    r.receita_liq,
                    r.ebitda,
                    r.mrg_ebitda,
                    r.da,
                    r.ebit,
                    r.res_fin,
                    r.impostos,
                    r.op_desc,
                    r.lucro_liq,
                    r.mrg_liq,
                    r.patrimonio,
                    r.roe,
                    r.caixa_inv,
                    r.divida,
                    r.dl_ebitda,
                    r.fco,
                    r.capex,
                    r.fcf,
                    r.fcl,
                    r.proventos,
                    r.payout,
                    r.dy,
                ),
            )
    return now_iso


def save_sync_error(symbol: str, exchange: str, currency: str, name: str, error: str) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO ticker_meta (symbol, exchange, currency, name, sync_status, sync_error)
            VALUES (?, ?, ?, ?, 'error', ?)
            ON CONFLICT(symbol) DO UPDATE SET
                sync_status = 'error',
                sync_error = excluded.sync_error
            """,
            (symbol, exchange, currency, name, error[:1000]),
        )


def get_ticker_meta(symbol: str) -> Optional[dict]:
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT m.*, (SELECT COUNT(*) FROM fundamentals f WHERE f.symbol = m.symbol) AS row_count
            FROM ticker_meta m
            WHERE m.symbol = ?
            """,
            (symbol,),
        ).fetchone()
        return dict(row) if row else None


def get_all_meta() -> dict[str, dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT m.*, (SELECT COUNT(*) FROM fundamentals f WHERE f.symbol = m.symbol) AS row_count
            FROM ticker_meta m
            """
        ).fetchall()
        return {r["symbol"]: dict(r) for r in rows}


def get_fundamentals(symbol: str) -> list[FundamentalRow]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM fundamentals
            WHERE symbol = ?
            ORDER BY is_ttm ASC, period_end ASC
            """,
            (symbol,),
        ).fetchall()
        return [
            FundamentalRow(
                period_label=r["period_label"],
                period_end=r["period_end"],
                is_ttm=bool(r["is_ttm"]),
                receita_liq=r["receita_liq"],
                ebitda=r["ebitda"],
                mrg_ebitda=r["mrg_ebitda"],
                da=r["da"],
                ebit=r["ebit"],
                res_fin=r["res_fin"],
                impostos=r["impostos"],
                op_desc=r["op_desc"],
                lucro_liq=r["lucro_liq"],
                mrg_liq=r["mrg_liq"],
                patrimonio=r["patrimonio"],
                roe=r["roe"],
                caixa_inv=r["caixa_inv"],
                divida=r["divida"],
                dl_ebitda=r["dl_ebitda"],
                fco=r["fco"],
                capex=r["capex"],
                fcf=r["fcf"],
                fcl=r["fcl"],
                proventos=r["proventos"],
                payout=r["payout"],
                dy=r["dy"],
            )
            for r in rows
        ]


def save_price_history(symbol: str, years: int, points: list[PricePoint]) -> str:
    now_iso = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO price_cache_meta (symbol, years, last_synced_at)
            VALUES (?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                years = excluded.years,
                last_synced_at = excluded.last_synced_at
            """,
            (symbol, years, now_iso),
        )
        conn.execute("DELETE FROM price_history WHERE symbol = ?", (symbol,))
        conn.executemany(
            "INSERT INTO price_history (symbol, trade_date, close) VALUES (?, ?, ?)",
            [(symbol, p.date, p.close) for p in points],
        )
    return now_iso


def get_price_cache_meta(symbol: str) -> Optional[dict]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM price_cache_meta WHERE symbol = ?",
            (symbol,),
        ).fetchone()
        return dict(row) if row else None


def get_price_history(symbol: str) -> list[PricePoint]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT trade_date, close FROM price_history
            WHERE symbol = ?
            ORDER BY trade_date ASC
            """,
            (symbol,),
        ).fetchall()
        return [PricePoint(date=r["trade_date"], close=r["close"]) for r in rows]
