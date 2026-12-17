import type {
  AppConfig,
  FundamentalsResponse,
  PriceHistoryResponse,
  TickerSummary,
} from '../types';

const BASE = '/api';

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `Erro HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export async function fetchConfig(): Promise<AppConfig> {
  const res = await fetch(`${BASE}/config`);
  return handleJson<AppConfig>(res);
}

export async function fetchTickers(): Promise<TickerSummary[]> {
  const res = await fetch(`${BASE}/tickers`);
  return handleJson<TickerSummary[]>(res);
}

export async function fetchFundamentals(symbol: string): Promise<FundamentalsResponse> {
  const res = await fetch(`${BASE}/fundamentals/${encodeURIComponent(symbol)}`);
  return handleJson<FundamentalsResponse>(res);
}

export async function fetchPriceHistory(
  symbol: string,
  years = 10,
  force = false,
): Promise<PriceHistoryResponse> {
  const params = new URLSearchParams({ years: String(years), force: String(force) });
  const res = await fetch(`${BASE}/prices/${encodeURIComponent(symbol)}?${params.toString()}`);
  return handleJson<PriceHistoryResponse>(res);
}

export async function syncTicker(symbol: string, force = true): Promise<FundamentalsResponse> {
  const res = await fetch(`${BASE}/sync/${encodeURIComponent(symbol)}?force=${force}`, {
    method: 'POST',
  });
  return handleJson<FundamentalsResponse>(res);
}

export async function syncAllTickers(force = false): Promise<{ results: Record<string, unknown> }> {
  const res = await fetch(`${BASE}/sync?force=${force}`, { method: 'POST' });
  return handleJson(res);
}

export function getExportUrl(symbol: string, format: 'xlsx' | 'csv'): string {
  return `${BASE}/export/${encodeURIComponent(symbol)}?format=${format}`;
}
