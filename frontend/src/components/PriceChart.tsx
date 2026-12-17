import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, TrendingDown, TrendingUp } from 'lucide-react';
import type { PricePoint } from '../types';

type RangeKey = '1A' | '3A' | '5A' | '10A';

const RANGE_OPTIONS: { key: RangeKey; years: number; label: string }[] = [
  { key: '1A', years: 1, label: '1A' },
  { key: '3A', years: 3, label: '3A' },
  { key: '5A', years: 5, label: '5A' },
  { key: '10A', years: 10, label: '10A' },
];

const MONTHS_PT = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'];

interface ParsedPoint {
  date: string;
  ts: number;
  close: number;
}

interface Props {
  symbol: string;
  currency: string;
  points: PricePoint[];
  loading: boolean;
  error: string | null;
}

function parseIsoUtc(iso: string): number {
  const [y, m, d] = iso.split('-').map(Number);
  return Date.UTC(y, (m || 1) - 1, d || 1);
}

function formatDateBr(iso: string): string {
  const [y, m, d] = iso.split('-');
  if (!y || !m || !d) return iso;
  return `${d}/${m}/${y}`;
}

function formatPrice(value: number, currency: string): string {
  const prefix = currency === 'BRL' ? 'R$' : 'US$';
  const formatted = new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
  return `${prefix} ${formatted}`;
}

function formatAxisPrice(value: number, currency: string): string {
  const prefix = currency === 'BRL' ? 'R$' : 'US$';
  const decimals = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
  const formatted = new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
  return `${prefix} ${formatted}`;
}

function formatPct(value: number): string {
  const sign = value > 0 ? '+' : '';
  const formatted = new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(value);
  return `${sign}${formatted}%`;
}

function computeNiceTicks(minVal: number, maxVal: number, targetCount = 5): number[] {
  if (minVal === maxVal) {
    const base = minVal || 1;
    return [base * 0.9, base, base * 1.1];
  }
  const range = maxVal - minVal;
  const roughStep = range / (targetCount - 1);
  const magnitude = Math.pow(10, Math.floor(Math.log10(roughStep)));
  const residual = roughStep / magnitude;
  let niceResidual = 1;
  if (residual <= 1.2) niceResidual = 1;
  else if (residual <= 2.5) niceResidual = 2;
  else if (residual <= 5.5) niceResidual = 5;
  else niceResidual = 10;

  const step = niceResidual * magnitude;
  const niceMin = Math.max(0, Math.floor(minVal / step) * step);
  const niceMax = Math.ceil(maxVal / step) * step;

  const ticks: number[] = [];
  for (let v = niceMin; v <= niceMax + step * 0.001; v += step) {
    ticks.push(Number(v.toFixed(6)));
  }
  return ticks;
}

export function PriceChart({ symbol, currency, points, loading, error }: Props) {
  const [range, setRange] = useState<RangeKey>('10A');
  const [hoverState, setHoverState] = useState<{ key: string; idx: number } | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [chartWidth, setChartWidth] = useState<number>(960);

  const hoverKey = `${symbol}:${range}:${points.length}`;
  const hoverIdx = hoverState?.key === hoverKey ? hoverState.idx : null;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateWidth = () => {
      const w = el.clientWidth;
      if (w > 0) setChartWidth(w);
    };
    updateWidth();
    if (typeof ResizeObserver !== 'undefined') {
      const obs = new ResizeObserver(updateWidth);
      obs.observe(el);
      return () => obs.disconnect();
    }
    window.addEventListener('resize', updateWidth);
    return () => window.removeEventListener('resize', updateWidth);
  }, []);

  const parsedAll = useMemo<ParsedPoint[]>(
    () =>
      points.map((p) => ({
        date: p.date,
        ts: parseIsoUtc(p.date),
        close: p.close,
      })),
    [points],
  );

  const visiblePoints = useMemo<ParsedPoint[]>(() => {
    if (parsedAll.length === 0) return [];
    const opt = RANGE_OPTIONS.find((o) => o.key === range) ?? RANGE_OPTIONS[3];
    if (opt.years >= 10) return parsedAll;
    const last = parsedAll[parsedAll.length - 1];
    const lastDate = new Date(last.ts);
    const cutoff = Date.UTC(
      lastDate.getUTCFullYear() - opt.years,
      lastDate.getUTCMonth(),
      lastDate.getUTCDate(),
    );
    const sliced = parsedAll.filter((p) => p.ts >= cutoff);
    return sliced.length >= 2 ? sliced : parsedAll;
  }, [parsedAll, range]);

  const stats = useMemo(() => {
    if (visiblePoints.length === 0) return null;
    const first = visiblePoints[0];
    const last = visiblePoints[visiblePoints.length - 1];
    let minPt = first;
    let maxPt = first;
    for (const p of visiblePoints) {
      if (p.close < minPt.close) minPt = p;
      if (p.close > maxPt.close) maxPt = p;
    }
    const pctChange = first.close > 0 ? ((last.close - first.close) / first.close) * 100 : 0;
    const spanYears = (last.ts - first.ts) / (365.25 * 24 * 3600 * 1000);
    const cagr =
      spanYears >= 0.9 && first.close > 0 && last.close > 0
        ? (Math.pow(last.close / first.close, 1 / spanYears) - 1) * 100
        : null;
    return {
      first,
      last,
      minPt,
      maxPt,
      pctChange,
      cagr,
      isPositive: pctChange >= 0,
    };
  }, [visiblePoints]);

  const height = chartWidth < 640 ? 220 : 270;
  const padTop = 18;
  const padRight = 18;
  const padBottom = 30;
  const padLeft = chartWidth < 500 ? 58 : 70;
  const plotW = Math.max(120, chartWidth - padLeft - padRight);
  const plotH = Math.max(100, height - padTop - padBottom);

  const chartGeometry = useMemo(() => {
    if (visiblePoints.length < 2) return null;
    const minTs = visiblePoints[0].ts;
    const maxTs = visiblePoints[visiblePoints.length - 1].ts;
    const tsSpan = Math.max(1, maxTs - minTs);

    let rawMin = Infinity;
    let rawMax = -Infinity;
    for (const p of visiblePoints) {
      if (p.close < rawMin) rawMin = p.close;
      if (p.close > rawMax) rawMax = p.close;
    }

    const yTicks = computeNiceTicks(rawMin, rawMax, 5);
    const yMin = yTicks[0];
    const yMax = yTicks[yTicks.length - 1];
    const ySpan = Math.max(0.0001, yMax - yMin);

    const toX = (ts: number) => padLeft + ((ts - minTs) / tsSpan) * plotW;
    const toY = (val: number) => padTop + plotH - ((val - yMin) / ySpan) * plotH;

    // Downsample SVG path slightly only if > 600 points for crisp rendering while keeping hover exact
    const stride = visiblePoints.length > 600 ? Math.floor(visiblePoints.length / 500) : 1;
    const pathParts: string[] = [];
    let lastIncluded = -1;
    for (let i = 0; i < visiblePoints.length; i += stride) {
      const x = toX(visiblePoints[i].ts);
      const y = toY(visiblePoints[i].close);
      pathParts.push(`${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`);
      lastIncluded = i;
    }
    if (lastIncluded !== visiblePoints.length - 1) {
      const last = visiblePoints[visiblePoints.length - 1];
      pathParts.push(`L${toX(last.ts).toFixed(1)},${toY(last.close).toFixed(1)}`);
    }

    const linePath = pathParts.join(' ');
    const firstX = toX(visiblePoints[0].ts).toFixed(1);
    const lastX = toX(visiblePoints[visiblePoints.length - 1].ts).toFixed(1);
    const baseY = (padTop + plotH).toFixed(1);
    const areaPath = `${linePath} L${lastX},${baseY} L${firstX},${baseY} Z`;

    // Build X-axis ticks (years for >= 3A, months for 1A)
    const xTicks: { x: number; label: string }[] = [];
    const minSpacing = chartWidth < 640 ? 58 : 68;
    let prevTickX = -Infinity;

    if (range === '1A') {
      let prevMonthKey = '';
      for (const p of visiblePoints) {
        const d = new Date(p.ts);
        const key = `${d.getUTCFullYear()}-${d.getUTCMonth()}`;
        if (key !== prevMonthKey) {
          prevMonthKey = key;
          const x = toX(p.ts);
          if (x - prevTickX >= minSpacing && x <= padLeft + plotW - 20) {
            const yrShort = String(d.getUTCFullYear()).slice(2);
            xTicks.push({ x, label: `${MONTHS_PT[d.getUTCMonth()]}/${yrShort}` });
            prevTickX = x;
          }
        }
      }
    } else {
      let prevYear = -1;
      for (const p of visiblePoints) {
        const yr = new Date(p.ts).getUTCFullYear();
        if (yr !== prevYear) {
          prevYear = yr;
          const x = toX(p.ts);
          if (x - prevTickX >= minSpacing && x <= padLeft + plotW - 18) {
            xTicks.push({ x, label: String(yr) });
            prevTickX = x;
          }
        }
      }
    }

    return {
      minTs,
      maxTs,
      tsSpan,
      yTicks,
      xTicks,
      linePath,
      areaPath,
      toX,
      toY,
    };
  }, [visiblePoints, plotW, plotH, padLeft, padTop, chartWidth, range]);

  function handlePointerMove(clientX: number, rect: DOMRect) {
    if (!chartGeometry || visiblePoints.length === 0 || rect.width <= 0) return;
    const relX = ((clientX - rect.left) / rect.width) * chartWidth;
    const clampedX = Math.max(padLeft, Math.min(padLeft + plotW, relX));
    const ratio = (clampedX - padLeft) / plotW;
    const targetTs = chartGeometry.minTs + ratio * chartGeometry.tsSpan;

    // Binary search nearest point by timestamp
    let lo = 0;
    let hi = visiblePoints.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (visiblePoints[mid].ts < targetTs) lo = mid + 1;
      else hi = mid;
    }
    let best = lo;
    if (
      lo > 0 &&
      Math.abs(visiblePoints[lo - 1].ts - targetTs) < Math.abs(visiblePoints[lo].ts - targetTs)
    ) {
      best = lo - 1;
    }
    setHoverState({ key: hoverKey, idx: best });
  }

  const hoveredPoint = hoverIdx !== null ? visiblePoints[hoverIdx] ?? null : null;
  const strokeColor = stats?.isPositive === false ? '#dc2626' : '#059669';
  const gradientId = `price-area-${symbol.replace(/[^a-zA-Z0-9]/g, '')}-${stats?.isPositive === false ? 'neg' : 'pos'}`;

  const hoverX = hoveredPoint && chartGeometry ? chartGeometry.toX(hoveredPoint.ts) : null;
  const hoverY = hoveredPoint && chartGeometry ? chartGeometry.toY(hoveredPoint.close) : null;
  const hoverPctFromStart =
    hoveredPoint && stats && stats.first.close > 0
      ? ((hoveredPoint.close - stats.first.close) / stats.first.close) * 100
      : null;

  return (
    <section className="mt-5 rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
      {/* Card Header */}
      <div className="flex flex-col gap-3 border-b border-slate-100 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:px-5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-bold text-slate-900">
              Cotação Histórica — {symbol}
            </h2>
            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              Últimos {range === '10A' ? '10 anos' : range}
            </span>
          </div>

          {!loading && stats && (
            <div className="mt-1.5 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs tabular-nums">
              <div className="flex items-baseline gap-1.5">
                <span className="text-lg font-extrabold tracking-tight text-slate-900">
                  {formatPrice(stats.last.close, currency)}
                </span>
                <span className="text-[11px] text-slate-400">
                  em {formatDateBr(stats.last.date)}
                </span>
              </div>

              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                  stats.isPositive
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'bg-rose-50 text-rose-700'
                }`}
              >
                {stats.isPositive ? (
                  <TrendingUp className="h-3.5 w-3.5" />
                ) : (
                  <TrendingDown className="h-3.5 w-3.5" />
                )}
                {formatPct(stats.pctChange)} ({range})
              </span>

              {stats.cagr !== null && (
                <span className="text-[11px] text-slate-500">
                  CAGR:{' '}
                  <strong className={stats.cagr >= 0 ? 'text-emerald-700' : 'text-rose-700'}>
                    {formatPct(stats.cagr)}/ano
                  </strong>
                </span>
              )}

              <span className="text-[11px] text-slate-500">
                Mín:{' '}
                <strong className="font-semibold text-slate-700">
                  {formatPrice(stats.minPt.close, currency)}
                </strong>
              </span>
              <span className="text-[11px] text-slate-500">
                Máx:{' '}
                <strong className="font-semibold text-slate-700">
                  {formatPrice(stats.maxPt.close, currency)}
                </strong>
              </span>
            </div>
          )}
        </div>

        {/* Period range buttons */}
        <div className="flex items-center gap-1 self-start rounded-lg border border-slate-200 bg-slate-50 p-1 sm:self-center">
          {RANGE_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setRange(opt.key)}
              className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                range === opt.key
                  ? 'bg-slate-900 text-white shadow-2xs'
                  : 'text-slate-600 hover:bg-white hover:text-slate-900'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {/* Chart Body */}
      <div ref={containerRef} className="relative px-2 py-3 sm:px-3">
        {loading ? (
          <div className="flex h-[270px] flex-col justify-between px-4 py-4">
            <div className="flex items-center gap-3">
              <div className="h-5 w-28 animate-pulse rounded-full bg-slate-200/80" />
              <div className="h-5 w-20 animate-pulse rounded-full bg-slate-200/60" />
            </div>
            <div className="h-44 w-full animate-pulse rounded-lg bg-slate-100" />
            <div className="flex justify-between">
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="h-3 w-10 animate-pulse rounded-full bg-slate-200/70" />
              ))}
            </div>
          </div>
        ) : error ? (
          <div className="flex h-[220px] items-center justify-center px-4">
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          </div>
        ) : !chartGeometry ? (
          <div className="flex h-[220px] items-center justify-center text-xs text-slate-400">
            Sem histórico de cotações disponível para {symbol}.
          </div>
        ) : (
          <div className="relative select-none">
            <svg
              width="100%"
              height={height}
              viewBox={`0 0 ${chartWidth} ${height}`}
              className="block w-full overflow-visible"
              onMouseMove={(e) => handlePointerMove(e.clientX, e.currentTarget.getBoundingClientRect())}
              onMouseLeave={() => setHoverState(null)}
              onTouchMove={(e) => {
                if (e.touches[0]) {
                  handlePointerMove(e.touches[0].clientX, e.currentTarget.getBoundingClientRect());
                }
              }}
              onTouchEnd={() => setHoverState(null)}
              role="img"
              aria-label={`Gráfico da cotação histórica de ${symbol} nos últimos ${range}`}
            >
              <defs>
                <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={strokeColor} stopOpacity="0.22" />
                  <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
                </linearGradient>
              </defs>

              {/* Horizontal grid lines + Y-axis labels */}
              {chartGeometry.yTicks.map((tickVal) => {
                const y = chartGeometry.toY(tickVal);
                return (
                  <g key={tickVal}>
                    <line
                      x1={padLeft}
                      x2={padLeft + plotW}
                      y1={y}
                      y2={y}
                      stroke="#e2e8f0"
                      strokeDasharray="3 3"
                      strokeWidth="1"
                    />
                    <text
                      x={padLeft - 8}
                      y={y + 4}
                      textAnchor="end"
                      className="fill-slate-400 text-[11px] tabular-nums"
                    >
                      {formatAxisPrice(tickVal, currency)}
                    </text>
                  </g>
                );
              })}

              {/* X-axis baseline + year labels */}
              <line
                x1={padLeft}
                x2={padLeft + plotW}
                y1={padTop + plotH}
                y2={padTop + plotH}
                stroke="#cbd5e1"
                strokeWidth="1"
              />
              {chartGeometry.xTicks.map((tick) => (
                <g key={`${tick.label}-${tick.x.toFixed(0)}`}>
                  <line
                    x1={tick.x}
                    x2={tick.x}
                    y1={padTop + plotH}
                    y2={padTop + plotH + 4}
                    stroke="#cbd5e1"
                    strokeWidth="1"
                  />
                  <text
                    x={tick.x}
                    y={padTop + plotH + 18}
                    textAnchor="middle"
                    className="fill-slate-400 text-[11px] tabular-nums"
                  >
                    {tick.label}
                  </text>
                </g>
              ))}

              {/* Area fill + Price line */}
              <path d={chartGeometry.areaPath} fill={`url(#${gradientId})`} />
              <path
                d={chartGeometry.linePath}
                fill="none"
                stroke={strokeColor}
                strokeWidth="2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />

              {/* Hover crosshair & dot */}
              {hoverX !== null && hoverY !== null && (
                <g>
                  <line
                    x1={hoverX}
                    x2={hoverX}
                    y1={padTop}
                    y2={padTop + plotH}
                    stroke="#64748b"
                    strokeWidth="1"
                    strokeDasharray="3 3"
                  />
                  <circle
                    cx={hoverX}
                    cy={hoverY}
                    r="6"
                    fill={strokeColor}
                    fillOpacity="0.2"
                  />
                  <circle
                    cx={hoverX}
                    cy={hoverY}
                    r="3.5"
                    fill={strokeColor}
                    stroke="#ffffff"
                    strokeWidth="1.5"
                  />
                </g>
              )}
            </svg>

            {/* Floating tooltip */}
            {hoveredPoint && hoverX !== null && hoverY !== null && (
              <div
                className="pointer-events-none absolute top-2 z-20 rounded-lg border border-slate-200 bg-slate-900/95 px-3 py-2 text-xs text-white shadow-md tabular-nums"
                style={{
                  left:
                    hoverX > chartWidth * 0.65
                      ? `${Math.max(8, hoverX - 165)}px`
                      : `${Math.min(chartWidth - 165, hoverX + 14)}px`,
                }}
              >
                <div className="text-[11px] text-slate-300">
                  {formatDateBr(hoveredPoint.date)}
                </div>
                <div className="mt-0.5 text-sm font-bold text-white">
                  {formatPrice(hoveredPoint.close, currency)}
                </div>
                {hoverPctFromStart !== null && (
                  <div
                    className={`mt-0.5 text-[11px] font-medium ${
                      hoverPctFromStart >= 0 ? 'text-emerald-300' : 'text-rose-300'
                    }`}
                  >
                    {formatPct(hoverPctFromStart)} desde {formatDateBr(stats!.first.date)}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
