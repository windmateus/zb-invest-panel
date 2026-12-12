import io
import re
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

from app.config import CVM_RAW_DIR, TickerConfig
from app.models import FundamentalRow
from app.providers.market import fetch_market_dy
from app.services.calculator import compute_derived_metrics

CVM_BASE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC"
CACHE_TTL_CURRENT_YEAR = 6 * 3600  # 6 hours for current/previous year
CACHE_TTL_HISTORICAL = 30 * 24 * 3600  # 30 days for older closed years


def _normalize_cnpj(cnpj: str) -> str:
    digits = re.sub(r"\D", "", cnpj or "")
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    return cnpj.strip()


def _download_cvm_zip(doc_type: str, year: int, force: bool = False) -> Optional[Path]:
    """Download and cache a CVM ZIP archive (DFP, ITR, or FCA). Returns None on 404."""
    CVM_RAW_DIR.mkdir(parents=True, exist_ok=True)
    prefix = doc_type.lower()
    filename = f"{prefix}_cia_aberta_{year}.zip"
    local_path = CVM_RAW_DIR / filename

    current_year = date.today().year
    ttl = CACHE_TTL_CURRENT_YEAR if year >= current_year - 1 else CACHE_TTL_HISTORICAL

    if not force and local_path.exists():
        age = time.time() - local_path.stat().st_mtime
        if age < ttl and local_path.stat().st_size > 1000:
            return local_path

    url = f"{CVM_BASE}/{doc_type.upper()}/DADOS/{filename}"
    try:
        resp = requests.get(url, timeout=90)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        local_path.write_bytes(resp.content)
        return local_path
    except requests.RequestException:
        return local_path if local_path.exists() else None


def _pick_best_fca_row(matches: pd.DataFrame) -> pd.Series:
    """Select the most recent active FCA registration row."""
    df = matches.copy()
    if "Data_Fim_Negociacao" in df.columns:
        active = df[df["Data_Fim_Negociacao"].isna() | (df["Data_Fim_Negociacao"].str.strip() == "")]
        if not active.empty:
            df = active
    sort_cols: list[str] = []
    if "Data_Referencia" in df.columns:
        sort_cols.append("Data_Referencia")
    if "Versao" in df.columns:
        df["_versao_num"] = pd.to_numeric(df["Versao"], errors="coerce").fillna(0).astype(int)
        sort_cols.append("_versao_num")
    if sort_cols:
        df = df.sort_values(sort_cols)
    return df.iloc[-1]


def resolve_b3_cnpj(ticker: TickerConfig) -> tuple[str, str]:
    """Return (formatted_cnpj, company_name) for a B3 ticker using CVM FCA (or optional config override)."""
    if ticker.cnpj:
        return _normalize_cnpj(ticker.cnpj), ticker.name or ticker.symbol

    sym = ticker.symbol.strip().upper()
    current_year = date.today().year
    candidate_years = (current_year, current_year - 1, current_year - 2)
    fca_frames: list[pd.DataFrame] = []

    for year in candidate_years:
        zip_path = _download_cvm_zip("FCA", year)
        if not zip_path:
            continue
        csv_name = f"fca_cia_aberta_valor_mobiliario_{year}.csv"
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                if csv_name not in zf.namelist():
                    continue
                with zf.open(csv_name) as f:
                    df = pd.read_csv(f, sep=";", encoding="latin-1", dtype=str)
            if "Codigo_Negociacao" not in df.columns:
                continue
            df["_code_norm"] = df["Codigo_Negociacao"].fillna("").str.strip().str.upper()
            fca_frames.append(df)

            matches = df[df["_code_norm"] == sym]
            if not matches.empty:
                row = _pick_best_fca_row(matches)
                cnpj = _normalize_cnpj(str(row["CNPJ_Companhia"]))
                name = str(row.get("Nome_Empresarial", "") or ticker.name or sym).strip()
                return cnpj, name
        except Exception:
            continue

    # Fallback: match by 4-letter ticker root (e.g. units like XXXX11 via XXXX3/XXXX4) if unambiguous
    root_match = re.match(r"^([A-Z]{4})\d+$", sym)
    if root_match:
        root_re = re.compile(rf"^{root_match.group(1)}\d+$")
        for df in fca_frames:
            matches = df[df["_code_norm"].str.match(root_re, na=False)]
            if matches.empty:
                continue
            cnpjs = {_normalize_cnpj(str(c)) for c in matches["CNPJ_Companhia"].dropna()}
            if len(cnpjs) == 1:
                row = _pick_best_fca_row(matches)
                cnpj = _normalize_cnpj(str(row["CNPJ_Companhia"]))
                name = str(row.get("Nome_Empresarial", "") or ticker.name or sym).strip()
                return cnpj, name

    raise ValueError(
        f"Não foi possível resolver o CNPJ para {sym} automaticamente via CVM FCA."
    )


def _read_statement_from_zip(
    zip_path: Path,
    doc_type: str,
    statement: str,
    year: int,
    cnpj: str,
) -> pd.DataFrame:
    """Read a specific statement (DRE, BPA, BPP, DFC_MI, DFC_MD) for a given CNPJ."""
    prefix = doc_type.lower()
    for scope in ("con", "ind"):
        csv_name = f"{prefix}_cia_aberta_{statement}_{scope}_{year}.csv"
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                if csv_name not in zf.namelist():
                    continue
                with zf.open(csv_name) as f:
                    raw_bytes = f.read()
        except Exception:
            continue

        # Fast line pre-filter by CNPJ before pandas parsing (CVM files can have 500k+ rows)
        lines = raw_bytes.decode("latin-1", errors="replace").splitlines()
        if not lines:
            continue
        header = lines[0]
        matched = [line for line in lines[1:] if cnpj in line]
        if not matched:
            continue

        df = pd.read_csv(
            io.StringIO("\n".join([header] + matched)),
            sep=";",
            dtype=str,
        )
        df = df[df["CNPJ_CIA"].str.strip() == cnpj]
        if df.empty:
            continue

        # Filter ORDEM_EXERC == 'ÚLTIMO'
        if "ORDEM_EXERC" in df.columns:
            df = df[df["ORDEM_EXERC"].str.strip().str.upper() == "ÚLTIMO"]
        if df.empty:
            continue

        # Convert numeric columns
        df["VL_CONTA_NUM"] = pd.to_numeric(df["VL_CONTA"], errors="coerce").fillna(0.0)
        df["VERSAO_NUM"] = pd.to_numeric(df["VERSAO"], errors="coerce").fillna(1).astype(int)

        # Normalize to millions based on ESCALA_MOEDA
        escala = df["ESCALA_MOEDA"].str.strip().str.upper() if "ESCALA_MOEDA" in df.columns else "MIL"
        divisor = escala.map({"MIL": 1_000.0, "UNIDADE": 1_000_000.0}).fillna(1_000.0)
        df["VAL_MI"] = df["VL_CONTA_NUM"] / divisor

        # Keep latest VERSAO per DT_FIM_EXERC (and DT_INI_EXERC if present)
        group_cols = ["DT_FIM_EXERC"]
        if "DT_INI_EXERC" in df.columns:
            group_cols.append("DT_INI_EXERC")
        max_ver = df.groupby(group_cols)["VERSAO_NUM"].transform("max")
        df = df[df["VERSAO_NUM"] == max_ver]
        return df

    return pd.DataFrame()


def _get_account(df: pd.DataFrame, code: str) -> Optional[float]:
    if df.empty:
        return None
    sub = df[df["CD_CONTA"].str.strip() == code]
    if sub.empty:
        return None
    return float(sub["VAL_MI"].iloc[0])


def _get_leaf_sum(
    df: pd.DataFrame,
    code_prefix: str,
    include_patterns: list[str],
    exclude_patterns: list[str],
) -> Optional[float]:
    """Sum leaf-level CVM accounts under `code_prefix` matching description regex patterns."""
    if df.empty:
        return None
    sub = df[df["CD_CONTA"].str.strip().str.startswith(code_prefix)].copy()
    if sub.empty:
        return None

    # Identify leaf codes (no other code in `sub` has this code + '.' as prefix)
    all_codes = set(sub["CD_CONTA"].str.strip())
    leaf_mask = sub["CD_CONTA"].str.strip().apply(
        lambda c: not any(other.startswith(c + ".") for other in all_codes)
    )
    leaves = sub[leaf_mask]

    inc_re = re.compile("|".join(include_patterns), re.IGNORECASE)
    exc_re = re.compile("|".join(exclude_patterns), re.IGNORECASE) if exclude_patterns else None

    matched_vals: list[float] = []
    for _, row in leaves.iterrows():
        desc = str(row.get("DS_CONTA", ""))
        if inc_re.search(desc):
            if exc_re and exc_re.search(desc):
                continue
            matched_vals.append(float(row["VAL_MI"]))

    if not matched_vals:
        return None
    return sum(matched_vals)


def _extract_period_metrics(
    dre: pd.DataFrame,
    bpa: pd.DataFrame,
    bpp: pd.DataFrame,
    dfc: pd.DataFrame,
) -> dict[str, Optional[float]]:
    """Extract raw flow + balance metrics (in BRL millions) from filtered CVM frames."""
    # DRE
    receita_liq = _get_account(dre, "3.01")
    ebit = _get_account(dre, "3.05")
    res_fin = _get_account(dre, "3.06")
    impostos = _get_account(dre, "3.08")
    op_desc = _get_account(dre, "3.10")
    lucro_liq = _get_account(dre, "3.11")
    if lucro_liq is None:
        lucro_liq = _get_account(dre, "3.09")

    # Balance Sheet
    caixa = _get_account(bpa, "1.01.01")
    aplicacoes = _get_account(bpa, "1.01.02")
    if caixa is not None or aplicacoes is not None:
        caixa_inv = (caixa or 0.0) + (aplicacoes or 0.0)
    else:
        caixa_inv = None

    div_cp = _get_account(bpp, "2.01.04")
    div_lp = _get_account(bpp, "2.02.01")
    if div_cp is not None or div_lp is not None:
        divida = (div_cp or 0.0) + (div_lp or 0.0)
    else:
        divida = None

    patrimonio = _get_account(bpp, "2.03")

    # Cash Flow
    fco = _get_account(dfc, "6.01")
    fcf = _get_account(dfc, "6.03")

    # D&A from DFC Operating Activities (6.01.01.*)
    da_raw = _get_leaf_sum(
        dfc,
        "6.01.01.",
        include_patterns=[r"deprecia", r"amortiza", r"exaust"],
        exclude_patterns=[r"imposto", r"ir\b", r"csll", r"juros", r"varia[çc][ãa]o"],
    )
    da = -abs(da_raw) if da_raw is not None else None

    # Capex from DFC Investing Activities (6.02.*)
    capex_raw = _get_leaf_sum(
        dfc,
        "6.02.",
        include_patterns=[
            r"imobilizado",
            r"intang[ií]vel",
            r"ativo fixo",
            r"propriedade para investimento",
            r"investimento em infraestrutura",
            r"ativo contratual",
            r"concess[ãa]o",
        ],
        exclude_patterns=[
            r"venda",
            r"aliena",
            r"baixa",
            r"recebimento",
            r"resgate",
            r"aplica[çc][ãa]o financeira",
            r"t[ií]tulo",
            r"controlada",
            r"coligada",
            r"aquisi[çc][ãa]o de (empresa|neg[oó]cio|participa|investimento societ|controlada)",
            r"dividendo",
        ],
    )
    # Only keep outflows as negative capex
    capex = -abs(capex_raw) if capex_raw is not None and capex_raw < 0 else (capex_raw if capex_raw is not None else None)

    # Proventos (Dividendos + JCP pagos) from DFC Financing Activities (6.03.*)
    prov_raw = _get_leaf_sum(
        dfc,
        "6.03.",
        include_patterns=[r"dividendo", r"juros sobre o capital", r"\bjcp\b", r"juros sobre capital"],
        exclude_patterns=[r"recebido", r"n[ãa]o controlador"],
    )
    proventos = abs(prov_raw) if prov_raw is not None else None

    return {
        "receita_liq": receita_liq,
        "da": da,
        "ebit": ebit,
        "res_fin": res_fin,
        "impostos": impostos,
        "op_desc": op_desc,
        "lucro_liq": lucro_liq,
        "patrimonio": patrimonio,
        "caixa_inv": caixa_inv,
        "divida": divida,
        "fco": fco,
        "capex": capex,
        "fcf": fcf,
        "proventos": proventos,
    }


def _filter_ytd(df: pd.DataFrame, end_date: str) -> pd.DataFrame:
    """Keep the YTD rows ending at `end_date` (DT_INI_EXERC == YYYY-01-01)."""
    if df.empty:
        return df
    sub = df[df["DT_FIM_EXERC"].str.strip() == end_date]
    if sub.empty or "DT_INI_EXERC" not in sub.columns:
        return sub
    year = end_date[:4]
    ytd = sub[sub["DT_INI_EXERC"].str.strip().str.startswith(f"{year}-01-")]
    return ytd if not ytd.empty else sub


def _load_cvm_statement_dfc(zip_path: Path, doc_type: str, year: int, cnpj: str) -> pd.DataFrame:
    dfc = _read_statement_from_zip(zip_path, doc_type, "DFC_MI", year, cnpj)
    if dfc.empty:
        dfc = _read_statement_from_zip(zip_path, doc_type, "DFC_MD", year, cnpj)
    return dfc


def fetch_b3_fundamentals(
    ticker: TickerConfig,
    years: int = 10,
    force: bool = False,
) -> tuple[str, list[FundamentalRow]]:
    """Fetch 10 annual periods + TTM for a B3 stock using CVM DFP/ITR + yfinance DY."""
    cnpj, resolved_name = resolve_b3_cnpj(ticker)
    company_name = ticker.name or resolved_name

    current_year = date.today().year
    # Fetch candidate years (look back years + 2 to ensure we get `years` closed DFPs)
    candidate_years = list(range(current_year - years - 1, current_year + 1))

    annual_data: dict[str, dict[str, Optional[float]]] = {}
    for yr in candidate_years:
        zip_path = _download_cvm_zip("DFP", yr, force=force)
        if not zip_path:
            continue
        dre = _read_statement_from_zip(zip_path, "DFP", "DRE", yr, cnpj)
        if dre.empty:
            continue
        bpa = _read_statement_from_zip(zip_path, "DFP", "BPA", yr, cnpj)
        bpp = _read_statement_from_zip(zip_path, "DFP", "BPP", yr, cnpj)
        dfc = _load_cvm_statement_dfc(zip_path, "DFP", yr, cnpj)

        end_dates = sorted(dre["DT_FIM_EXERC"].str.strip().unique())
        end_date = end_dates[-1]
        metrics = _extract_period_metrics(
            dre[dre["DT_FIM_EXERC"].str.strip() == end_date],
            bpa[bpa["DT_FIM_EXERC"].str.strip() == end_date] if not bpa.empty else bpa,
            bpp[bpp["DT_FIM_EXERC"].str.strip() == end_date] if not bpp.empty else bpp,
            dfc[dfc["DT_FIM_EXERC"].str.strip() == end_date] if not dfc.empty else dfc,
        )
        annual_data[end_date] = metrics

    # Sort and keep last `years` annual periods
    sorted_ends = sorted(annual_data.keys())[-years:]
    if not sorted_ends:
        raise RuntimeError(f"Nenhum dado DFP encontrado na CVM para {ticker.symbol} (CNPJ {cnpj}).")

    # Attempt TTM using latest ITR newer than latest DFP
    latest_dfp_end = sorted_ends[-1]
    latest_dfp_year = int(latest_dfp_end[:4])
    ttm_end: Optional[str] = None
    ttm_metrics: Optional[dict[str, Optional[float]]] = None

    for itr_year in (current_year, current_year - 1):
        if itr_year <= latest_dfp_year:
            continue
        itr_zip = _download_cvm_zip("ITR", itr_year, force=force)
        if not itr_zip:
            continue
        itr_dre = _read_statement_from_zip(itr_zip, "ITR", "DRE", itr_year, cnpj)
        if itr_dre.empty:
            continue
        itr_ends = sorted(d for d in itr_dre["DT_FIM_EXERC"].str.strip().unique() if d > latest_dfp_end)
        if not itr_ends:
            continue
        cand_end = itr_ends[-1]
        cand_month_day = cand_end[4:]  # e.g. "-09-30"
        prior_end = f"{itr_year - 1}{cand_month_day}"

        prior_zip = _download_cvm_zip("ITR", itr_year - 1, force=False)
        if not prior_zip:
            continue

        itr_bpa = _read_statement_from_zip(itr_zip, "ITR", "BPA", itr_year, cnpj)
        itr_bpp = _read_statement_from_zip(itr_zip, "ITR", "BPP", itr_year, cnpj)
        itr_dfc = _load_cvm_statement_dfc(itr_zip, "ITR", itr_year, cnpj)

        prior_dre = _read_statement_from_zip(prior_zip, "ITR", "DRE", itr_year - 1, cnpj)
        prior_dfc = _load_cvm_statement_dfc(prior_zip, "ITR", itr_year - 1, cnpj)

        if prior_dre.empty:
            continue

        cur_m = _extract_period_metrics(
            _filter_ytd(itr_dre, cand_end),
            itr_bpa[itr_bpa["DT_FIM_EXERC"].str.strip() == cand_end] if not itr_bpa.empty else itr_bpa,
            itr_bpp[itr_bpp["DT_FIM_EXERC"].str.strip() == cand_end] if not itr_bpp.empty else itr_bpp,
            _filter_ytd(itr_dfc, cand_end),
        )
        prev_m = _extract_period_metrics(
            _filter_ytd(prior_dre, prior_end),
            pd.DataFrame(),
            pd.DataFrame(),
            _filter_ytd(prior_dfc, prior_end),
        )
        base_m = annual_data[latest_dfp_end]

        flow_keys = [
            "receita_liq",
            "da",
            "ebit",
            "res_fin",
            "impostos",
            "op_desc",
            "lucro_liq",
            "fco",
            "capex",
            "fcf",
            "proventos",
        ]
        ttm_metrics = {}
        for k in flow_keys:
            b, c, p = base_m.get(k), cur_m.get(k), prev_m.get(k)
            if b is not None and c is not None and p is not None:
                ttm_metrics[k] = b + c - p
            else:
                ttm_metrics[k] = None
        for k in ("patrimonio", "caixa_inv", "divida"):
            ttm_metrics[k] = cur_m.get(k)
        ttm_end = cand_end
        break

    # Fetch Dividend Yield from yfinance
    dy_map = fetch_market_dy(ticker.yf_symbol, sorted_ends, ttm_end)

    rows: list[FundamentalRow] = []
    for end_str in sorted_ends:
        m = annual_data[end_str]
        yr_str, mo_str = end_str[:4], end_str[5:7]
        row = FundamentalRow(
            period_label=f"{mo_str}/{yr_str}",
            period_end=end_str,
            is_ttm=False,
            dy=dy_map.get(end_str),
            **m,
        )
        rows.append(compute_derived_metrics(row))

    if ttm_end and ttm_metrics:
        yr_short, mo_str = ttm_end[2:4], ttm_end[5:7]
        row = FundamentalRow(
            period_label=f"{mo_str}/{yr_short} TTM",
            period_end=ttm_end,
            is_ttm=True,
            dy=dy_map.get(ttm_end),
            **ttm_metrics,
        )
        rows.append(compute_derived_metrics(row))

    return company_name, rows
