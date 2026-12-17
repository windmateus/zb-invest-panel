export interface FundamentalRow {
  period_label: string;
  period_end: string;
  is_ttm: boolean;
  receita_liq: number | null;
  ebitda: number | null;
  mrg_ebitda: number | null;
  da: number | null;
  ebit: number | null;
  res_fin: number | null;
  impostos: number | null;
  op_desc: number | null;
  lucro_liq: number | null;
  mrg_liq: number | null;
  patrimonio: number | null;
  roe: number | null;
  caixa_inv: number | null;
  divida: number | null;
  dl_ebitda: number | null;
  fco: number | null;
  capex: number | null;
  fcf: number | null;
  fcl: number | null;
  proventos: number | null;
  payout: number | null;
  dy: number | null;
}

export interface TickerSummary {
  symbol: string;
  exchange: string;
  currency: string;
  name: string;
  last_synced_at: string | null;
  row_count: number;
  sync_status: string;
  sync_error: string | null;
}

export interface AppConfig {
  portfolio_name: string;
  years: number;
  scale: string;
}

export interface FundamentalsResponse {
  symbol: string;
  exchange: string;
  currency: string;
  name: string;
  scale: string;
  last_synced_at: string | null;
  rows: FundamentalRow[];
}

export interface PricePoint {
  date: string;
  close: number;
}

export interface PriceHistoryResponse {
  symbol: string;
  exchange: string;
  currency: string;
  name: string;
  years: number;
  last_synced_at: string | null;
  points: PricePoint[];
}
