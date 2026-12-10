from typing import Optional
from app.models import FundamentalRow


def _round(val: Optional[float], ndigits: int = 2) -> Optional[float]:
    if val is None:
        return None
    return round(val, ndigits)


def compute_derived_metrics(row: FundamentalRow) -> FundamentalRow:
    """Compute derived columns consistently across B3 and US stocks.

    Conventions matching reference screenshots (01.png & 02.png):
    - da is negative (e.g. -628)
    - ebitda = ebit - da (i.e. ebit + abs(da)) when ebit and da are present
    - capex is negative (e.g. -1659)
    - fcl = fco + capex
    - dl_ebitda = (divida - caixa_inv) / ebitda; None when net cash (divida <= caixa_inv) or ebitda <= 0
    - mrg_ebitda, mrg_liq, roe, payout, dy are in percentage points (e.g. 22.0 for 22%)
    """
    # Normalize D&A sign to negative (or 0)
    if row.da is not None and row.da > 0:
        row.da = -row.da

    # EBITDA = EBIT - D&A (since D&A is negative)
    if row.ebitda is None and row.ebit is not None:
        if row.da is not None:
            row.ebitda = row.ebit - row.da
        else:
            row.ebitda = row.ebit

    # Margins
    if row.receita_liq and row.receita_liq != 0:
        if row.ebitda is not None:
            row.mrg_ebitda = (row.ebitda / row.receita_liq) * 100.0
        if row.lucro_liq is not None:
            row.mrg_liq = (row.lucro_liq / row.receita_liq) * 100.0

    # Op Desc default 0 when DRE is present
    if row.op_desc is None and row.receita_liq is not None:
        row.op_desc = 0.0

    # ROE
    if row.lucro_liq is not None and row.patrimonio and row.patrimonio > 0:
        row.roe = (row.lucro_liq / row.patrimonio) * 100.0

    # DL / EBITDA (only when net debt > 0 and EBITDA > 0; otherwise None -> renders as "-")
    if row.divida is not None and row.caixa_inv is not None and row.ebitda and row.ebitda > 0:
        net_debt = row.divida - row.caixa_inv
        if net_debt > 0:
            row.dl_ebitda = net_debt / row.ebitda
        else:
            row.dl_ebitda = None
    else:
        row.dl_ebitda = None

    # Normalize Capex sign to negative
    if row.capex is not None and row.capex > 0:
        row.capex = -row.capex

    # FCL = FCO + Capex (capex is negative)
    if row.fco is not None and row.capex is not None:
        row.fcl = row.fco + row.capex
    elif row.fco is not None and row.fcl is None:
        row.fcl = row.fco

    # Payout = Proventos / Lucro Líq
    if row.proventos is not None and row.lucro_liq and row.lucro_liq > 0:
        row.payout = (row.proventos / row.lucro_liq) * 100.0

    # Round all values cleanly
    for field in [
        "receita_liq",
        "ebitda",
        "da",
        "ebit",
        "res_fin",
        "impostos",
        "op_desc",
        "lucro_liq",
        "patrimonio",
        "caixa_inv",
        "divida",
        "fco",
        "capex",
        "fcf",
        "fcl",
        "proventos",
    ]:
        setattr(row, field, _round(getattr(row, field), 2))

    row.mrg_ebitda = _round(row.mrg_ebitda, 1)
    row.mrg_liq = _round(row.mrg_liq, 1)
    row.roe = _round(row.roe, 1)
    row.dl_ebitda = _round(row.dl_ebitda, 2)
    row.payout = _round(row.payout, 1)
    row.dy = _round(row.dy, 2)

    return row
