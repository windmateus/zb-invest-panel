from typing import Optional
from pydantic import BaseModel


class FundamentalRow(BaseModel):
    """Single row of the 23-column fundamentals table (values in millions, ratios in % or x)."""

    period_label: str  # e.g. "12/2025" or "09/26 TTM"
    period_end: str  # ISO date YYYY-MM-DD for sorting
    is_ttm: bool = False

    # DRE (values in millions)
    receita_liq: Optional[float] = None
    ebitda: Optional[float] = None
    mrg_ebitda: Optional[float] = None  # percentage, e.g. 22.0
    da: Optional[float] = None  # negative number, e.g. -628.0
    ebit: Optional[float] = None
    res_fin: Optional[float] = None
    impostos: Optional[float] = None  # negative when expense
    op_desc: Optional[float] = None
    lucro_liq: Optional[float] = None
    mrg_liq: Optional[float] = None  # percentage, e.g. 18.0

    # Balance Sheet & Debt (values in millions)
    patrimonio: Optional[float] = None
    roe: Optional[float] = None  # percentage, e.g. 33.0
    caixa_inv: Optional[float] = None
    divida: Optional[float] = None
    dl_ebitda: Optional[float] = None  # None when net cash (caixa >= divida) or ebitda <= 0

    # Cash Flow (values in millions)
    fco: Optional[float] = None
    capex: Optional[float] = None  # negative number
    fcf: Optional[float] = None
    fcl: Optional[float] = None  # FCO + Capex

    # Shareholder Return
    proventos: Optional[float] = None  # positive millions paid in period
    payout: Optional[float] = None  # percentage, e.g. 39.0
    dy: Optional[float] = None  # percentage, e.g. 1.57


class TickerSummary(BaseModel):
    symbol: str
    exchange: str
    currency: str
    name: str
    last_synced_at: Optional[str] = None
    row_count: int = 0
    sync_status: str = "pending"
    sync_error: Optional[str] = None


class AppConfigResponse(BaseModel):
    portfolio_name: str
    years: int
    scale: str


class FundamentalsResponse(BaseModel):
    symbol: str
    exchange: str
    currency: str
    name: str
    scale: str = "millions"
    last_synced_at: Optional[str] = None
    rows: list[FundamentalRow]


class PricePoint(BaseModel):
    date: str  # ISO date YYYY-MM-DD
    close: float


class PriceHistoryResponse(BaseModel):
    symbol: str
    exchange: str
    currency: str
    name: str
    years: int = 10
    last_synced_at: Optional[str] = None
    points: list[PricePoint]
