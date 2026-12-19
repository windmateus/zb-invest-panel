import json
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import requests

from app.config import SEC_RAW_DIR, TickerConfig
from app.models import FundamentalRow
from app.providers.market import fetch_market_dy
from app.services.calculator import compute_derived_metrics

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
CACHE_TTL = 12 * 3600  # 12 hours


def _sec_headers(user_agent: str) -> dict[str, str]:
    return {
        "User-Agent": user_agent,
        "Accept-Encoding": "gzip, deflate",
    }


def _fetch_json_cached(url: str, local_path: Path, user_agent: str, force: bool = False) -> dict:
    SEC_RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not force and local_path.exists():
        age = time.time() - local_path.stat().st_mtime
        if age < CACHE_TTL and local_path.stat().st_size > 100:
            with local_path.open("r", encoding="utf-8") as f:
                return json.load(f)

    tmp_path = local_path.with_suffix(".json.tmp")
    try:
        with requests.get(url, headers=_sec_headers(user_agent), timeout=60, stream=True) as resp:
            resp.raise_for_status()
            with tmp_path.open("wb") as out:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        out.write(chunk)
        tmp_path.replace(local_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    with local_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve_sec_cik(ticker: TickerConfig, user_agent: str) -> tuple[str, str]:
    """Return (10-digit CIK string, entity title) for a US ticker."""
    if ticker.cik:
        return str(int(ticker.cik)).zfill(10), ticker.name or ticker.symbol

    tickers_path = SEC_RAW_DIR / "company_tickers.json"
    data = _fetch_json_cached(SEC_TICKERS_URL, tickers_path, user_agent, force=False)
    sym = ticker.symbol.strip().upper()
    candidates = {sym, sym.replace(".", "-"), sym.replace("-", ".")}
    for entry in data.values():
        entry_ticker = str(entry.get("ticker", "")).strip().upper()
        if entry_ticker in candidates:
            cik = str(int(entry["cik_str"])).zfill(10)
            title = str(entry.get("title", "") or ticker.name or sym).strip()
            return cik, title

    raise ValueError(f"Ticker {sym} não encontrado na base SEC EDGAR (company_tickers.json).")


def _days_between(start_str: str, end_str: str) -> int:
    return (date.fromisoformat(end_str) - date.fromisoformat(start_str)).days


def _get_usgaap_entries(facts: dict, tags: list[str]) -> list[dict]:
    """Collect USD entries across prioritized US-GAAP tags (tagged with priority index)."""
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    all_entries: list[dict] = []
    for prio, tag in enumerate(tags):
        concept = us_gaap.get(tag)
        if not concept:
            continue
        usd_list = concept.get("units", {}).get("USD", [])
        for item in usd_list:
            if "end" in item and "val" in item and item.get("form") in ("10-K", "10-K/A", "10-Q", "10-Q/A"):
                enriched = dict(item)
                enriched["_prio"] = prio
                all_entries.append(enriched)
    return all_entries


def _extract_annual_flow(facts: dict, tags: list[str]) -> dict[str, float]:
    """Extract annual (10-K, ~365d duration) values keyed by fiscal period end date (in USD millions)."""
    entries = _get_usgaap_entries(facts, tags)
    best: dict[str, tuple[int, str, float]] = {}  # end -> (prio, filed, val)
    for e in entries:
        if e.get("form") not in ("10-K", "10-K/A"):
            continue
        start = e.get("start")
        end = e.get("end")
        if not start or not end:
            continue
        days = _days_between(start, end)
        if not (330 <= days <= 395):
            continue
        prio = e["_prio"]
        filed = str(e.get("filed", ""))
        val = float(e["val"]) / 1_000_000.0
        cur = best.get(end)
        # Prefer higher priority tag (lower prio); within same prio, latest filing date
        if cur is None or prio < cur[0] or (prio == cur[0] and filed > cur[1]):
            best[end] = (prio, filed, val)
    return {end: v[2] for end, v in best.items()}


def _extract_instant(facts: dict, tags: list[str], forms: tuple[str, ...]) -> dict[str, float]:
    """Extract point-in-time balance sheet values keyed by date (in USD millions)."""
    entries = _get_usgaap_entries(facts, tags)
    best: dict[str, tuple[int, str, float]] = {}
    for e in entries:
        if e.get("form") not in forms:
            continue
        if e.get("start"):  # instant concepts have no start date
            continue
        end = e.get("end")
        if not end:
            continue
        prio = e["_prio"]
        filed = str(e.get("filed", ""))
        val = float(e["val"]) / 1_000_000.0
        cur = best.get(end)
        if cur is None or prio < cur[0] or (prio == cur[0] and filed > cur[1]):
            best[end] = (prio, filed, val)
    return {end: v[2] for end, v in best.items()}


def _nearest_value(series: dict[str, float], target_end: str, max_days: int = 7) -> Optional[float]:
    if target_end in series:
        return series[target_end]
    t_dt = date.fromisoformat(target_end)
    best_diff = max_days + 1
    best_val: Optional[float] = None
    for k, v in series.items():
        diff = abs((date.fromisoformat(k) - t_dt).days)
        if diff < best_diff:
            best_diff = diff
            best_val = v
    return best_val


def _extract_ytd_flow(
    facts: dict,
    tags: list[str],
    target_end: str,
    expected_days: int,
    tolerance: int = 20,
) -> Optional[float]:
    """Extract YTD flow ending near `target_end` with duration close to `expected_days`."""
    entries = _get_usgaap_entries(facts, tags)
    t_dt = date.fromisoformat(target_end)
    best: Optional[tuple[int, str, float]] = None
    for e in entries:
        if e.get("form") not in ("10-Q", "10-Q/A"):
            continue
        start = e.get("start")
        end = e.get("end")
        if not start or not end:
            continue
        if abs((date.fromisoformat(end) - t_dt).days) > 12:
            continue
        days = _days_between(start, end)
        if abs(days - expected_days) > tolerance:
            continue
        prio = e["_prio"]
        filed = str(e.get("filed", ""))
        val = float(e["val"]) / 1_000_000.0
        if best is None or prio < best[0] or (prio == best[0] and filed > best[1]):
            best = (prio, filed, val)
    return best[2] if best else None


def _find_latest_10q_after(facts: dict, latest_10k_end: str) -> Optional[tuple[str, int]]:
    """Find the most recent 10-Q end date after `latest_10k_end` and its YTD duration in days."""
    entries = _get_usgaap_entries(
        facts,
        [
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "NetIncomeLoss",
        ],
    )
    k_dt = date.fromisoformat(latest_10k_end)
    latest_end: Optional[str] = None
    for e in entries:
        if e.get("form") not in ("10-Q", "10-Q/A"):
            continue
        end = e.get("end")
        if not end or end <= latest_10k_end:
            continue
        if latest_end is None or end > latest_end:
            latest_end = end

    if not latest_end:
        return None
    ytd_days = (date.fromisoformat(latest_end) - k_dt).days
    if ytd_days < 60 or ytd_days > 310:
        return None
    return latest_end, ytd_days


# US-GAAP tag priority maps
TAGS_REV = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
]
TAGS_EBIT = ["OperatingIncomeLoss"]
TAGS_DA = [
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "Depreciation",
]
TAGS_PRETAX = [
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
]
TAGS_TAX = ["IncomeTaxExpenseBenefit"]
TAGS_OP_DESC = [
    "IncomeLossFromDiscontinuedOperationsNetOfTax",
    "IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity",
]
TAGS_NET_INCOME = ["NetIncomeLoss", "ProfitLoss"]
TAGS_EQUITY = [
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
]
TAGS_CASH_COMBINED = ["CashCashEquivalentsAndShortTermInvestments"]
TAGS_CASH_ONLY = [
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
]
TAGS_SHORT_INV = [
    "MarketableSecuritiesCurrent",
    "ShortTermInvestments",
    "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
]
TAGS_DEBT_ST = ["ShortTermBorrowings", "NotesAndLoansPayable", "CommercialPaper"]
TAGS_DEBT_CP = ["LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"]
TAGS_DEBT_CURRENT_TOTAL = ["DebtCurrent"]
TAGS_DEBT_LP_NC = ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"]
TAGS_DEBT_LT_TOTAL = [
    "LongTermDebt",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
]
TAGS_FCO = ["NetCashProvidedByUsedInOperatingActivities"]
TAGS_CAPEX = [
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
]
TAGS_FCF = ["NetCashProvidedByUsedInFinancingActivities"]
TAGS_DIV = ["PaymentsOfDividends", "PaymentsOfOrdinaryDividends", "PaymentsOfDividendsCommonStock"]


def _combine_cash(
    cash_combined: dict[str, float],
    cash_only: dict[str, float],
    short_inv: dict[str, float],
    target_end: str,
) -> Optional[float]:
    v = _nearest_value(cash_combined, target_end)
    if v is not None:
        return v
    c = _nearest_value(cash_only, target_end)
    s = _nearest_value(short_inv, target_end)
    if c is None and s is None:
        return None
    return (c or 0.0) + (s or 0.0)


def _combine_debt(
    debt_st: dict[str, float],
    debt_cp: dict[str, float],
    debt_curr_total: dict[str, float],
    debt_lp_nc: dict[str, float],
    debt_lt_total: dict[str, float],
    target_end: str,
) -> Optional[float]:
    st = _nearest_value(debt_st, target_end)
    cp = _nearest_value(debt_cp, target_end)
    curr_total = _nearest_value(debt_curr_total, target_end)
    lp_nc = _nearest_value(debt_lp_nc, target_end)
    lt_total = _nearest_value(debt_lt_total, target_end)

    if lp_nc is not None:
        if cp is not None:
            return (st or 0.0) + cp + lp_nc
        if curr_total is not None:
            return curr_total + lp_nc
        return (st or 0.0) + lp_nc

    if lt_total is not None:
        return (st or 0.0) + lt_total

    if cp is not None:
        return (st or 0.0) + cp
    if curr_total is not None:
        return curr_total
    if st is not None:
        return st
    return None


def fetch_sec_fundamentals(
    ticker: TickerConfig,
    user_agent: str,
    years: int = 10,
    force: bool = False,
) -> tuple[str, list[FundamentalRow]]:
    """Fetch 10 annual periods + TTM for a US stock via SEC EDGAR XBRL + yfinance DY."""
    cik, resolved_name = resolve_sec_cik(ticker, user_agent)
    company_name = ticker.name or resolved_name

    facts_path = SEC_RAW_DIR / f"CIK{cik}.json"
    facts = _fetch_json_cached(
        SEC_FACTS_URL.format(cik=cik),
        facts_path,
        user_agent,
        force=force,
    )

    rev_map = _extract_annual_flow(facts, TAGS_REV)
    ebit_map = _extract_annual_flow(facts, TAGS_EBIT)
    da_map = _extract_annual_flow(facts, TAGS_DA)
    pretax_map = _extract_annual_flow(facts, TAGS_PRETAX)
    tax_map = _extract_annual_flow(facts, TAGS_TAX)
    opdesc_map = _extract_annual_flow(facts, TAGS_OP_DESC)
    netinc_map = _extract_annual_flow(facts, TAGS_NET_INCOME)

    eq_map = _extract_instant(facts, TAGS_EQUITY, ("10-K", "10-K/A"))
    cash_comb_map = _extract_instant(facts, TAGS_CASH_COMBINED, ("10-K", "10-K/A"))
    cash_only_map = _extract_instant(facts, TAGS_CASH_ONLY, ("10-K", "10-K/A"))
    short_inv_map = _extract_instant(facts, TAGS_SHORT_INV, ("10-K", "10-K/A"))
    debt_st_map = _extract_instant(facts, TAGS_DEBT_ST, ("10-K", "10-K/A"))
    debt_cp_map = _extract_instant(facts, TAGS_DEBT_CP, ("10-K", "10-K/A"))
    debt_curr_total_map = _extract_instant(facts, TAGS_DEBT_CURRENT_TOTAL, ("10-K", "10-K/A"))
    debt_lp_nc_map = _extract_instant(facts, TAGS_DEBT_LP_NC, ("10-K", "10-K/A"))
    debt_lt_total_map = _extract_instant(facts, TAGS_DEBT_LT_TOTAL, ("10-K", "10-K/A"))

    fco_map = _extract_annual_flow(facts, TAGS_FCO)
    capex_map = _extract_annual_flow(facts, TAGS_CAPEX)
    fcf_map = _extract_annual_flow(facts, TAGS_FCF)
    div_map = _extract_annual_flow(facts, TAGS_DIV)

    sorted_ends = sorted(rev_map.keys())[-years:]
    if not sorted_ends:
        raise RuntimeError(f"Nenhum dado 10-K encontrado na SEC EDGAR para {ticker.symbol} (CIK {cik}).")

    # TTM via latest 10-Q after latest 10-K
    latest_10k_end = sorted_ends[-1]
    q_info = _find_latest_10q_after(facts, latest_10k_end)
    ttm_end: Optional[str] = None
    ttm_row_raw: Optional[dict[str, Optional[float]]] = None

    if q_info:
        q_end, ytd_days = q_info
        q_dt = date.fromisoformat(q_end)
        prior_q_end = (q_dt - timedelta(days=365)).isoformat()

        def _ttm_flow(annual_map: dict[str, float], tags: list[str], default_zero: bool = False) -> Optional[float]:
            base = _nearest_value(annual_map, latest_10k_end)
            if base is None:
                return 0.0 if default_zero else None
            cur_ytd = _extract_ytd_flow(facts, tags, q_end, ytd_days)
            prev_ytd = _extract_ytd_flow(facts, tags, prior_q_end, ytd_days)
            if cur_ytd is not None and prev_ytd is not None:
                return base + cur_ytd - prev_ytd
            if default_zero and cur_ytd is not None and prev_ytd is None:
                return base + cur_ytd
            if default_zero and cur_ytd is None and prev_ytd is None:
                return base
            return None

        t_rev = _ttm_flow(rev_map, TAGS_REV)
        t_ebit = _ttm_flow(ebit_map, TAGS_EBIT)
        t_da = _ttm_flow(da_map, TAGS_DA)
        t_pretax = _ttm_flow(pretax_map, TAGS_PRETAX)
        t_tax = _ttm_flow(tax_map, TAGS_TAX)
        t_opdesc = _ttm_flow(opdesc_map, TAGS_OP_DESC, default_zero=True)
        t_net = _ttm_flow(netinc_map, TAGS_NET_INCOME)
        t_fco = _ttm_flow(fco_map, TAGS_FCO)
        t_capex = _ttm_flow(capex_map, TAGS_CAPEX)
        t_fcf = _ttm_flow(fcf_map, TAGS_FCF)
        t_div = _ttm_flow(div_map, TAGS_DIV, default_zero=True)

        q_eq = _extract_instant(facts, TAGS_EQUITY, ("10-Q", "10-Q/A"))
        q_cash_comb = _extract_instant(facts, TAGS_CASH_COMBINED, ("10-Q", "10-Q/A"))
        q_cash_only = _extract_instant(facts, TAGS_CASH_ONLY, ("10-Q", "10-Q/A"))
        q_short_inv = _extract_instant(facts, TAGS_SHORT_INV, ("10-Q", "10-Q/A"))
        q_debt_st = _extract_instant(facts, TAGS_DEBT_ST, ("10-Q", "10-Q/A"))
        q_debt_cp = _extract_instant(facts, TAGS_DEBT_CP, ("10-Q", "10-Q/A"))
        q_debt_curr_total = _extract_instant(facts, TAGS_DEBT_CURRENT_TOTAL, ("10-Q", "10-Q/A"))
        q_debt_lp_nc = _extract_instant(facts, TAGS_DEBT_LP_NC, ("10-Q", "10-Q/A"))
        q_debt_lt_total = _extract_instant(facts, TAGS_DEBT_LT_TOTAL, ("10-Q", "10-Q/A"))

        t_res_fin = (t_pretax - t_ebit) if (t_pretax is not None and t_ebit is not None) else None
        ttm_end = q_end
        ttm_row_raw = {
            "receita_liq": t_rev,
            "da": -abs(t_da) if t_da is not None else None,
            "ebit": t_ebit,
            "res_fin": t_res_fin,
            "impostos": -t_tax if t_tax is not None else None,
            "op_desc": t_opdesc if t_opdesc is not None else 0.0,
            "lucro_liq": t_net,
            "patrimonio": _nearest_value(q_eq, q_end),
            "caixa_inv": _combine_cash(q_cash_comb, q_cash_only, q_short_inv, q_end),
            "divida": _combine_debt(
                q_debt_st,
                q_debt_cp,
                q_debt_curr_total,
                q_debt_lp_nc,
                q_debt_lt_total,
                q_end,
            ),
            "fco": t_fco,
            "capex": -abs(t_capex) if t_capex is not None else None,
            "fcf": t_fcf,
            "proventos": abs(t_div) if t_div is not None else 0.0,
        }

    dy_map = fetch_market_dy(ticker.yf_symbol, sorted_ends, ttm_end)

    rows: list[FundamentalRow] = []
    for end_str in sorted_ends:
        ebit = _nearest_value(ebit_map, end_str)
        pretax = _nearest_value(pretax_map, end_str)
        res_fin = (pretax - ebit) if (pretax is not None and ebit is not None) else None
        da_val = _nearest_value(da_map, end_str)
        tax_val = _nearest_value(tax_map, end_str)
        capex_val = _nearest_value(capex_map, end_str)
        div_val = _nearest_value(div_map, end_str)

        yr_str, mo_str = end_str[:4], end_str[5:7]
        row = FundamentalRow(
            period_label=f"{mo_str}/{yr_str}",
            period_end=end_str,
            is_ttm=False,
            receita_liq=_nearest_value(rev_map, end_str),
            da=-abs(da_val) if da_val is not None else None,
            ebit=ebit,
            res_fin=res_fin,
            impostos=-tax_val if tax_val is not None else None,
            op_desc=_nearest_value(opdesc_map, end_str) or 0.0,
            lucro_liq=_nearest_value(netinc_map, end_str),
            patrimonio=_nearest_value(eq_map, end_str),
            caixa_inv=_combine_cash(cash_comb_map, cash_only_map, short_inv_map, end_str),
            divida=_combine_debt(
                debt_st_map,
                debt_cp_map,
                debt_curr_total_map,
                debt_lp_nc_map,
                debt_lt_total_map,
                end_str,
            ),
            fco=_nearest_value(fco_map, end_str),
            capex=-abs(capex_val) if capex_val is not None else None,
            fcf=_nearest_value(fcf_map, end_str),
            proventos=abs(div_val) if div_val is not None else 0.0,
            dy=dy_map.get(end_str),
        )
        rows.append(compute_derived_metrics(row))

    if ttm_end and ttm_row_raw:
        yr_short, mo_str = ttm_end[2:4], ttm_end[5:7]
        row = FundamentalRow(
            period_label=f"{mo_str}/{yr_short} TTM",
            period_end=ttm_end,
            is_ttm=True,
            dy=dy_map.get(ttm_end),
            **ttm_row_raw,
        )
        rows.append(compute_derived_metrics(row))

    return company_name, rows
