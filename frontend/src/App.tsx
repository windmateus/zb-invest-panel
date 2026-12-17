import { useEffect, useMemo, useState } from 'react';
import {
  Columns3,
  Download,
  RefreshCw,
  AlertCircle,
  Building2,
  Briefcase,
  Check,
} from 'lucide-react';
import {
  fetchConfig,
  fetchFundamentals,
  fetchPriceHistory,
  fetchTickers,
  getExportUrl,
  syncTicker,
} from './api/client';
import {
  COLUMNS,
  FundamentalsTable,
  type ColumnKey,
} from './components/FundamentalsTable';
import { PriceChart } from './components/PriceChart';
import type { FundamentalsResponse, PricePoint, TickerSummary } from './types';

function formatSyncDate(iso: string | null): string {
  if (!iso) return 'Não sincronizado';
  try {
    return new Date(iso).toLocaleString('pt-BR', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

export default function App() {
  const [portfolioName, setPortfolioName] = useState<string>('');
  const [tickers, setTickers] = useState<TickerSummary[]>([]);
  const [selectedSymbol, setSelectedSymbol] = useState<string>('');
  const [data, setData] = useState<FundamentalsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [pricePoints, setPricePoints] = useState<PricePoint[]>([]);
  const [priceLoading, setPriceLoading] = useState<boolean>(true);
  const [priceError, setPriceError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [showColumnsMenu, setShowColumnsMenu] = useState<boolean>(false);
  const [showExportMenu, setShowExportMenu] = useState<boolean>(false);
  const [visibleColumns, setVisibleColumns] = useState<Set<ColumnKey>>(
    () => new Set(COLUMNS.map((c) => c.key)),
  );

  useEffect(() => {
    let active = true;
    fetchConfig()
      .then((cfg) => {
        if (!active) return;
        setPortfolioName(cfg.portfolio_name);
        if (cfg.portfolio_name) {
          document.title = `${cfg.portfolio_name} — ZB Invest Panel`;
        }
      })
      .catch(() => {
        // fallback silently if config endpoint fails
      });
    fetchTickers()
      .then((list) => {
        if (!active) return;
        setTickers(list);
        if (list.length > 0) {
          setSelectedSymbol((prev) => prev || list[0].symbol);
        } else {
          setLoading(false);
          setPriceLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Erro ao carregar lista de ativos');
        setLoading(false);
        setPriceLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedSymbol) return;
    let active = true;
    setLoading(true);
    setError(null);
    setPriceLoading(true);
    setPriceError(null);

    fetchFundamentals(selectedSymbol)
      .then((res) => {
        if (!active) return;
        setData(res);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Erro ao carregar fundamentos');
        setData(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    fetchPriceHistory(selectedSymbol, 10, false)
      .then((res) => {
        if (!active) return;
        setPricePoints(res.points);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setPriceError(err instanceof Error ? err.message : 'Erro ao carregar cotações');
        setPricePoints([]);
      })
      .finally(() => {
        if (active) setPriceLoading(false);
      });

    return () => {
      active = false;
    };
  }, [selectedSymbol]);

  const groupedTickers = useMemo(() => {
    const b3 = tickers.filter((t) => t.exchange === 'B3');
    const nasdaq = tickers.filter((t) => t.exchange === 'NASDAQ');
    const nyse = tickers.filter((t) => t.exchange === 'NYSE');
    return { b3, nasdaq, nyse };
  }, [tickers]);

  async function handleRefresh() {
    if (!selectedSymbol || syncing) return;
    setSyncing(true);
    setError(null);
    setPriceError(null);
    try {
      const [updated, priceRes] = await Promise.all([
        syncTicker(selectedSymbol, true),
        fetchPriceHistory(selectedSymbol, 10, true).catch((err: unknown) => {
          setPriceError(err instanceof Error ? err.message : 'Falha ao atualizar cotações');
          return null;
        }),
      ]);
      setData(updated);
      if (priceRes) setPricePoints(priceRes.points);
      const refreshedList = await fetchTickers();
      setTickers(refreshedList);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Falha ao atualizar ativo');
    } finally {
      setSyncing(false);
    }
  }

  function toggleColumn(key: ColumnKey) {
    setVisibleColumns((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        if (next.size > 1) next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }

  function resetColumns() {
    setVisibleColumns(new Set(COLUMNS.map((c) => c.key)));
  }

  const activeTicker = tickers.find((t) => t.symbol === selectedSymbol);
  const currency = data?.currency ?? activeTicker?.currency ?? 'BRL';
  const exchange = data?.exchange ?? activeTicker?.exchange ?? 'B3';
  const companyName = data?.name ?? activeTicker?.name ?? selectedSymbol;

  return (
    <div className="min-h-screen bg-[#f8fafc] text-slate-800">
      {/* Portfolio top highlight banner */}
      <div className="border-b border-slate-200 bg-gradient-to-r from-slate-900 via-slate-800 to-emerald-950 text-white shadow-xs">
        <div className="mx-auto flex max-w-[1600px] items-center justify-between px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-400/30">
              <Briefcase className="h-5 w-5" />
            </div>
            <div className="flex items-baseline gap-2.5">
              <span className="text-[11px] font-semibold uppercase tracking-widest text-slate-400">
                Carteira
              </span>
              <span className="text-2xl font-extrabold tracking-tight text-white">
                {portfolioName || 'ZB Invest Panel'}
              </span>
            </div>
          </div>
          <div className="hidden items-center gap-2 text-xs text-slate-300 sm:flex">
            <span className="rounded-full bg-white/10 px-2.5 py-1 font-medium">
              {tickers.length} {tickers.length === 1 ? 'ativo' : 'ativos'}
            </span>
            <span className="text-slate-400">Fundamentos &amp; Balanço 10A</span>
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
        {/* Top bar: brand + quick ticker pills */}
        <header className="mb-5 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-white shadow-xs">
              <Building2 className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-lg font-bold tracking-tight text-slate-900">
                  {selectedSymbol || 'ZB Invest Panel'}
                </h1>
                {selectedSymbol && (
                  <>
                    <span
                      className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                        exchange === 'B3'
                          ? 'bg-emerald-100 text-emerald-800'
                          : exchange === 'NYSE'
                            ? 'bg-indigo-100 text-indigo-800'
                            : 'bg-blue-100 text-blue-800'
                      }`}
                    >
                      {exchange}
                    </span>
                    <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                      {currency === 'BRL' ? 'R$ Milhões' : 'US$ Milhões'}
                    </span>
                  </>
                )}
              </div>
              <p className="text-xs text-slate-500">
                {companyName || 'Fundamentos e Balanço — Últimos 10 anos + TTM'}
              </p>
            </div>
          </div>

          {/* Quick ticker selector pills grouped by B3 / Nasdaq / NYSE */}
          <div className="flex flex-wrap items-center gap-2">
            {groupedTickers.b3.length > 0 && (
              <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1">
                <span className="px-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  B3
                </span>
                {groupedTickers.b3.map((t) => (
                  <button
                    key={t.symbol}
                    type="button"
                    onClick={() => setSelectedSymbol(t.symbol)}
                    className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                      selectedSymbol === t.symbol
                        ? 'bg-emerald-700 text-white shadow-xs'
                        : 'text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {t.symbol}
                  </button>
                ))}
              </div>
            )}

            {groupedTickers.nasdaq.length > 0 && (
              <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1">
                <span className="px-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  NASDAQ
                </span>
                {groupedTickers.nasdaq.map((t) => (
                  <button
                    key={t.symbol}
                    type="button"
                    onClick={() => setSelectedSymbol(t.symbol)}
                    className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                      selectedSymbol === t.symbol
                        ? 'bg-blue-700 text-white shadow-xs'
                        : 'text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {t.symbol}
                  </button>
                ))}
              </div>
            )}

            {groupedTickers.nyse.length > 0 && (
              <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1">
                <span className="px-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  NYSE
                </span>
                {groupedTickers.nyse.map((t) => (
                  <button
                    key={t.symbol}
                    type="button"
                    onClick={() => setSelectedSymbol(t.symbol)}
                    className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                      selectedSymbol === t.symbol
                        ? 'bg-indigo-700 text-white shadow-xs'
                        : 'text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {t.symbol}
                  </button>
                ))}
              </div>
            )}
          </div>
        </header>

        {/* Table controls toolbar (matching 01.png & 02.png) */}
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs shadow-2xs">
              <div className="leading-tight">
                <div className="font-semibold text-slate-700">Ações/Geral</div>
                <div className="text-[10px] text-slate-400">Template</div>
              </div>
            </div>

            <div className="flex items-center rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-2xs">
              Anual (10 anos + TTM)
            </div>

            {/* Column visibility toggle */}
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setShowColumnsMenu((v) => !v);
                  setShowExportMenu(false);
                }}
                className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50"
                title="Selecionar colunas visíveis"
              >
                <Columns3 className="h-4 w-4 text-slate-500" />
                <span>
                  Colunas ({visibleColumns.size}/{COLUMNS.length})
                </span>
              </button>

              {showColumnsMenu && (
                <div className="absolute left-0 z-30 mt-1.5 w-64 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
                  <div className="mb-2 flex items-center justify-between border-b border-slate-100 pb-2">
                    <span className="text-xs font-semibold text-slate-700">
                      Colunas visíveis
                    </span>
                    <button
                      type="button"
                      onClick={resetColumns}
                      className="cursor-pointer text-[11px] font-medium text-blue-600 hover:underline"
                    >
                      Mostrar todas
                    </button>
                  </div>
                  <div className="grid max-h-72 grid-cols-2 gap-1 overflow-y-auto">
                    {COLUMNS.map((col) => {
                      const checked = visibleColumns.has(col.key);
                      return (
                        <button
                          key={col.key}
                          type="button"
                          onClick={() => toggleColumn(col.key)}
                          className={`flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-left text-xs transition-colors ${
                            checked
                              ? 'bg-slate-100 font-medium text-slate-800'
                              : 'text-slate-400 hover:bg-slate-50'
                          }`}
                        >
                          <span
                            className={`flex h-3.5 w-3.5 items-center justify-center rounded border ${
                              checked
                                ? 'border-slate-700 bg-slate-700 text-white'
                                : 'border-slate-300 bg-white'
                            }`}
                          >
                            {checked && <Check className="h-2.5 w-2.5" />}
                          </span>
                          <span className="truncate">{col.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Right actions: Refresh & Export */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleRefresh}
              disabled={syncing || loading || !selectedSymbol}
              className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              title="Atualizar dados da fonte oficial"
            >
              <RefreshCw
                className={`h-4 w-4 text-slate-500 ${syncing ? 'animate-spin' : ''}`}
              />
              <span>{syncing ? 'Atualizando...' : 'Atualizar'}</span>
            </button>

            <div className="relative">
              <button
                type="button"
                disabled={!selectedSymbol || !data?.rows.length}
                onClick={() => {
                  setShowExportMenu((v) => !v);
                  setShowColumnsMenu(false);
                }}
                className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                title="Exportar tabela"
              >
                <Download className="h-4 w-4 text-slate-500" />
                <span>Exportar</span>
              </button>

              {showExportMenu && selectedSymbol && (
                <div className="absolute right-0 z-30 mt-1.5 w-44 rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg">
                  <a
                    href={getExportUrl(selectedSymbol, 'xlsx')}
                    onClick={() => setShowExportMenu(false)}
                    className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    Baixar Excel (.xlsx)
                  </a>
                  <a
                    href={getExportUrl(selectedSymbol, 'csv')}
                    onClick={() => setShowExportMenu(false)}
                    className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    Baixar CSV (.csv)
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Error banner */}
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Main 23-column fundamentals table */}
        <FundamentalsTable
          rows={data?.rows ?? []}
          visibleColumns={visibleColumns}
          loading={loading || syncing}
          currency={currency}
        />

        {/* 10-year historical price chart */}
        {selectedSymbol && (
          <PriceChart
            symbol={selectedSymbol}
            currency={currency}
            points={pricePoints}
            loading={priceLoading || syncing}
            error={priceError}
          />
        )}

        {/* Footer metadata */}
        <footer className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
          <div>
            Fonte:{' '}
            <span className="font-medium text-slate-500">
              {exchange === 'B3'
                ? 'CVM Dados Abertos (DFP/ITR) + Yahoo Finance (Cotações/DY)'
                : 'SEC EDGAR XBRL (10-K/10-Q) + Yahoo Finance (Cotações/DY)'}
            </span>
            {' · '}Ativos configurados em{' '}
            <code className="rounded bg-slate-200/70 px-1 py-0.5 text-slate-600">
              config/tickers.yaml
            </code>
          </div>
          <div>
            Última atualização:{' '}
            <span className="font-medium text-slate-500">
              {formatSyncDate(data?.last_synced_at ?? null)}
            </span>
          </div>
        </footer>
      </div>
    </div>
  );
}

