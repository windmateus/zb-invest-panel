import csv
import io
import re
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Any, Optional

import requests

from app.config import CVM_RAW_DIR, TickerConfig
from app.models import FundamentalRow
from app.providers.market import fetch_market_dy
from app.services.calculator import compute_derived_metrics

CVM_BASE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC"
CACHE_TTL_CURRENT_YEAR = 6 * 3600  # 6 hours for current/previous year
CACHE_TTL_HISTORICAL = 30 * 24 * 3600  # 30 days for older closed years
DOWNLOAD_CHUNK_SIZE = 65536

StatementRow = dict[str, Any]


def _normalize_cnpj(cnpj: str) -> str:
    digits = re.sub(r"\D", "", cnpj or "")
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    return cnpj.strip()


def _parse_float(value: Optional[str], default: float = 0.0) -> float:
    if not value:
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _parse_int(value: Optional[str], default: int = 0) -> int:
    if not value:
        return default
    try:
        return int(float(value.strip()))
    except ValueError:
        return default


def _download_cvm_zip(doc_type: str, year: int, force: bool = False) -> Optional[Path]:
    """Download and cache a CVM ZIP archive (DFP, ITR, or FCA) via chunked streaming. Returns None on 404."""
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
    tmp_path = local_path.with_suffix(".zip.tmp")
    try:
        with requests.get(url, timeout=90, stream=True) as resp:
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            with tmp_path.open("wb") as out:
                for chunk in resp.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE):
                    if chunk:
                        out.write(chunk)
        tmp_path.replace(local_path)
        return local_path
    except requests.RequestException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return local_path if local_path.exists() else None


def _pick_best_fca_row(matches: list[dict[str, str]]) -> dict[str, str]:
    """Select the most recent active FCA registration row."""
    active = [r for r in matches if not (r.get("Data_Fim_Negociacao") or "").strip()]
    candidates = active if active else matches
    candidates.sort(
        key=lambda r: (
            (r.get("Data_Referencia") or "").strip(),
            _parse_int(r.get("Versao"), 0),
        )
    )
    return candidates[-1]


def resolve_b3_cnpj(ticker: TickerConfig) -> tuple[str, str]:
    """Return (formatted_cnpj, company_name) for a B3 ticker using CVM FCA (or optional config override)."""
    if ticker.cnpj:
        return _normalize_cnpj(ticker.cnpj), ticker.name or ticker.symbol

    sym = ticker.symbol.strip().upper()
    current_year = date.today().year
    candidate_years = (current_year, current_year - 1, current_year - 2)

    root_match = re.match(r"^([A-Z]{4})\d+$", sym)
    root_re = re.compile(rf"^{root_match.group(1)}\d+$") if root_match else None
    root_matches_by_year: list[list[dict[str, str]]] = []

    for year in candidate_years:
        zip_path = _download_cvm_zip("FCA", year)
        if not zip_path:
            continue
        csv_name = f"fca_cia_aberta_valor_mobiliario_{year}.csv"
        try:
            exact_matches: list[dict[str, str]] = []
            year_root_matches: list[dict[str, str]] = []
            with zipfile.ZipFile(zip_path, "r") as zf:
                if csv_name not in zf.namelist():
                    continue
                with zf.open(csv_name) as raw_f:
                    text_stream = io.TextIOWrapper(
                        raw_f, encoding="latin-1", errors="replace", newline=""
                    )
                    reader = csv.DictReader(text_stream, delimiter=";")
                    if not reader.fieldnames or "Codigo_Negociacao" not in reader.fieldnames:
                        continue
                    for row in reader:
                        code = (row.get("Codigo_Negociacao") or "").strip().upper()
                        if code == sym:
                            exact_matches.append(row)
                        elif root_re and root_re.match(code):
                            year_root_matches.append(row)

            if exact_matches:
                best = _pick_best_fca_row(exact_matches)
                cnpj = _normalize_cnpj(str(best.get("CNPJ_Companhia") or ""))
                name = str(best.get("Nome_Empresarial") or ticker.name or sym).strip()
                return cnpj, name

            if year_root_matches:
                root_matches_by_year.append(year_root_matches)
        except Exception:
            continue

    # Fallback: match by 4-letter ticker root (e.g. units like XXXX11 via XXXX3/XXXX4) if unambiguous
    for matches in root_matches_by_year:
        cnpjs = {
            _normalize_cnpj(str(r.get("CNPJ_Companhia") or ""))
            for r in matches
            if (r.get("CNPJ_Companhia") or "").strip()
        }
        if len(cnpjs) == 1:
            best = _pick_best_fca_row(matches)
            cnpj = _normalize_cnpj(str(best.get("CNPJ_Companhia") or ""))
            name = str(best.get("Nome_Empresarial") or ticker.name or sym).strip()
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
) -> list[StatementRow]:
    """Stream-read a specific CVM statement (DRE, BPA, BPP, DFC_MI, DFC_MD) for a given CNPJ."""
    prefix = doc_type.lower()
    cnpj_bytes = cnpj.encode("ascii", errors="ignore")

    for scope in ("con", "ind"):
        csv_name = f"{prefix}_cia_aberta_{statement}_{scope}_{year}.csv"
        header_line = ""
        matched_lines: list[str] = []
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                if csv_name not in zf.namelist():
                    continue
                # Stream raw bytes line-by-line and pre-filter by CNPJ before decoding
                with zf.open(csv_name) as raw_f:
                    raw_header = raw_f.readline()
                    if not raw_header:
                        continue
                    header_line = raw_header.decode("latin-1", errors="replace")
                    for raw_line in raw_f:
                        if cnpj_bytes in raw_line:
                            matched_lines.append(raw_line.decode("latin-1", errors="replace"))
        except Exception:
            continue

        if not matched_lines:
            continue

        reader = csv.DictReader(
            io.StringIO(header_line + "".join(matched_lines)),
            delimiter=";",
        )
        fieldnames = set(reader.fieldnames or [])
        has_ordem = "ORDEM_EXERC" in fieldnames
        has_dt_ini = "DT_INI_EXERC" in fieldnames
        has_escala = "ESCALA_MOEDA" in fieldnames

        parsed_rows: list[StatementRow] = []
        max_ver_by_group: dict[tuple[str, str], int] = {}

        for row in reader:
            if (row.get("CNPJ_CIA") or "").strip() != cnpj:
                continue
            if has_ordem and (row.get("ORDEM_EXERC") or "").strip().upper() != "ÚLTIMO":
                continue

            dt_fim = (row.get("DT_FIM_EXERC") or "").strip()
            dt_ini = (row.get("DT_INI_EXERC") or "").strip() if has_dt_ini else ""
            versao = _parse_int(row.get("VERSAO"), 1)
            vl_conta = _parse_float(row.get("VL_CONTA"), 0.0)
            escala = (row.get("ESCALA_MOEDA") or "MIL").strip().upper() if has_escala else "MIL"
            divisor = 1_000_000.0 if escala == "UNIDADE" else 1_000.0

            group_key = (dt_fim, dt_ini)
            prev_max = max_ver_by_group.get(group_key)
            if prev_max is None or versao > prev_max:
                max_ver_by_group[group_key] = versao

            parsed_rows.append(
                {
                    "cd_conta": (row.get("CD_CONTA") or "").strip(),
                    "ds_conta": row.get("DS_CONTA") or "",
                    "dt_fim_exerc": dt_fim,
                    "dt_ini_exerc": dt_ini,
                    "versao": versao,
                    "val_mi": vl_conta / divisor,
                }
            )

        if not parsed_rows:
            continue

        # Keep only latest VERSAO per (DT_FIM_EXERC, DT_INI_EXERC)
        latest_rows = [
            r
            for r in parsed_rows
            if r["versao"] == max_ver_by_group[(r["dt_fim_exerc"], r["dt_ini_exerc"])]
        ]
        if latest_rows:
            return latest_rows

    return []


def _get_account(rows: list[StatementRow], code: str) -> Optional[float]:
    for r in rows:
        if r["cd_conta"] == code:
            return float(r["val_mi"])
    return None


def _get_leaf_sum(
    rows: list[StatementRow],
    code_prefix: str,
    include_patterns: list[str],
    exclude_patterns: list[str],
) -> Optional[float]:
    """Sum leaf-level CVM accounts under `code_prefix` matching description regex patterns."""
    sub = [r for r in rows if r["cd_conta"].startswith(code_prefix)]
    if not sub:
        return None

    # Identify leaf codes (no other code in `sub` has this code + '.' as prefix)
    all_codes = {r["cd_conta"] for r in sub}
    leaves = [
        r for r in sub if not any(other.startswith(r["cd_conta"] + ".") for other in all_codes)
    ]

    inc_re = re.compile("|".join(include_patterns), re.IGNORECASE)
    exc_re = re.compile("|".join(exclude_patterns), re.IGNORECASE) if exclude_patterns else None

    matched_vals: list[float] = []
    for r in leaves:
        desc = str(r.get("ds_conta", ""))
        if inc_re.search(desc):
            if exc_re and exc_re.search(desc):
                continue
            matched_vals.append(float(r["val_mi"]))

    if not matched_vals:
        return None
    return sum(matched_vals)


def _extract_period_metrics(
    dre: list[StatementRow],
    bpa: list[StatementRow],
    bpp: list[StatementRow],
    dfc: list[StatementRow],
) -> dict[str, Optional[float]]:
    """Extract raw flow + balance metrics (in BRL millions) from filtered CVM statement rows."""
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


def _filter_end_date(rows: list[StatementRow], end_date: str) -> list[StatementRow]:
    return [r for r in rows if r["dt_fim_exerc"] == end_date]


def _filter_ytd(rows: list[StatementRow], end_date: str) -> list[StatementRow]:
    """Keep the YTD rows ending at `end_date` (DT_INI_EXERC == YYYY-01-01)."""
    sub = _filter_end_date(rows, end_date)
    if not sub:
        return sub
    year = end_date[:4]
    ytd = [r for r in sub if r["dt_ini_exerc"].startswith(f"{year}-01-")]
    return ytd if ytd else sub


def _load_cvm_statement_dfc(zip_path: Path, doc_type: str, year: int, cnpj: str) -> list[StatementRow]:
    dfc = _read_statement_from_zip(zip_path, doc_type, "DFC_MI", year, cnpj)
    if not dfc:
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
        if not dre:
            continue
        bpa = _read_statement_from_zip(zip_path, "DFP", "BPA", yr, cnpj)
        bpp = _read_statement_from_zip(zip_path, "DFP", "BPP", yr, cnpj)
        dfc = _load_cvm_statement_dfc(zip_path, "DFP", yr, cnpj)

        end_dates = sorted({r["dt_fim_exerc"] for r in dre})
        end_date = end_dates[-1]
        metrics = _extract_period_metrics(
            _filter_end_date(dre, end_date),
            _filter_end_date(bpa, end_date),
            _filter_end_date(bpp, end_date),
            _filter_end_date(dfc, end_date),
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
        if not itr_dre:
            continue
        itr_ends = sorted({r["dt_fim_exerc"] for r in itr_dre if r["dt_fim_exerc"] > latest_dfp_end})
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

        if not prior_dre:
            continue

        cur_m = _extract_period_metrics(
            _filter_ytd(itr_dre, cand_end),
            _filter_end_date(itr_bpa, cand_end),
            _filter_end_date(itr_bpp, cand_end),
            _filter_ytd(itr_dfc, cand_end),
        )
        prev_m = _extract_period_metrics(
            _filter_ytd(prior_dre, prior_end),
            [],
            [],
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
