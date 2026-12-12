from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "tickers.yaml"
DATA_DIR = PROJECT_ROOT / "backend" / "data"
DB_PATH = DATA_DIR / "fundamentals.db"
CVM_RAW_DIR = DATA_DIR / "raw" / "cvm"
SEC_RAW_DIR = DATA_DIR / "raw" / "sec"


class TickerConfig(BaseModel):
    symbol: str
    exchange: Literal["B3", "NASDAQ", "NYSE"] = "B3"
    name: Optional[str] = None
    cnpj: Optional[str] = None
    cvm_code: Optional[str] = None
    cik: Optional[str] = None

    @field_validator("symbol", mode="before")
    @classmethod
    def _normalize_symbol(cls, v: str) -> str:
        return str(v).strip().upper()

    @field_validator("exchange", mode="before")
    @classmethod
    def _normalize_exchange(cls, v: str) -> str:
        return str(v).strip().upper()

    @property
    def currency(self) -> str:
        return "BRL" if self.exchange == "B3" else "USD"

    @property
    def yf_symbol(self) -> str:
        if self.exchange == "B3" and not self.symbol.endswith(".SA"):
            return f"{self.symbol}.SA"
        if self.exchange != "B3":
            return self.symbol.replace(".", "-")
        return self.symbol


class AppSettings(BaseModel):
    portfolio_name: str = "Minha Carteira"
    years: int = 10
    scale: Literal["millions", "thousands", "units"] = "millions"
    sec_user_agent: str = "zb-invest-panel research@zb-invest-panel.local"


class TickersFile(BaseModel):
    settings: AppSettings = Field(default_factory=AppSettings)
    tickers: list[TickerConfig] = Field(default_factory=list)


def load_config(path: Path = CONFIG_PATH) -> TickersFile:
    if not path.exists():
        return TickersFile()
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    cfg = TickersFile.model_validate(raw)
    for t in cfg.tickers:
        t.symbol = t.symbol.strip().upper()
    return cfg


def get_ticker_config(symbol: str) -> Optional[TickerConfig]:
    sym = symbol.strip().upper()
    cfg = load_config()
    for t in cfg.tickers:
        if t.symbol == sym:
            return t
    return None
