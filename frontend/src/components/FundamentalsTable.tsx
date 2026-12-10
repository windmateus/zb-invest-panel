import type { FundamentalRow } from '../types';

export type ColumnKey = Exclude<keyof FundamentalRow, 'period_label' | 'period_end' | 'is_ttm'>;

export interface ColumnDef {
  key: ColumnKey;
  label: string;
  group: 'dre' | 'da' | 'balance' | 'roe' | 'cashflow' | 'shareholder';
  headerClass: string;
  format: 'millions' | 'pct0' | 'pct2' | 'ratio';
}

export const COLUMNS: ColumnDef[] = [
  { key: 'receita_liq', label: 'Receita Líq', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'ebitda', label: 'EBITDA', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'mrg_ebitda', label: 'Mrg EBITDA', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'pct0' },
  { key: 'da', label: 'D&A', group: 'da', headerClass: 'bg-[#e8ecff] text-[#1d4ed8]', format: 'millions' },
  { key: 'ebit', label: 'EBIT', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'res_fin', label: 'Res Fin', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'impostos', label: 'Impostos', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'op_desc', label: 'Op Desc', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'lucro_liq', label: 'Lucro Líq', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'millions' },
  { key: 'mrg_liq', label: 'Mrg Líq', group: 'dre', headerClass: 'bg-[#ebf5eb] text-[#1b5e20]', format: 'pct0' },
  { key: 'patrimonio', label: 'Patrimônio', group: 'balance', headerClass: 'bg-[#fdf0f0] text-[#991b1b]', format: 'millions' },
  { key: 'roe', label: 'ROE', group: 'roe', headerClass: 'bg-[#fef9e7] text-[#854d0e]', format: 'pct0' },
  { key: 'caixa_inv', label: 'Caixa&Inv', group: 'balance', headerClass: 'bg-[#fdf0f0] text-[#991b1b]', format: 'millions' },
  { key: 'divida', label: 'Dívida', group: 'balance', headerClass: 'bg-[#fdf0f0] text-[#991b1b]', format: 'millions' },
  { key: 'dl_ebitda', label: 'DL/EBITDA', group: 'balance', headerClass: 'bg-[#fdf0f0] text-[#991b1b]', format: 'ratio' },
  { key: 'fco', label: 'FCO', group: 'cashflow', headerClass: 'bg-[#e8f0fe] text-[#1e40af]', format: 'millions' },
  { key: 'capex', label: 'Capex', group: 'cashflow', headerClass: 'bg-[#e8f0fe] text-[#1e40af]', format: 'millions' },
  { key: 'fcf', label: 'FCF', group: 'cashflow', headerClass: 'bg-[#e8f0fe] text-[#1e40af]', format: 'millions' },
  { key: 'fcl', label: 'FCL', group: 'cashflow', headerClass: 'bg-[#e8f0fe] text-[#1e40af]', format: 'millions' },
  { key: 'proventos', label: 'Proventos', group: 'shareholder', headerClass: 'bg-[#f9efe3] text-[#7c3f12]', format: 'millions' },
  { key: 'payout', label: 'Payout', group: 'shareholder', headerClass: 'bg-[#f9efe3] text-[#7c3f12]', format: 'pct0' },
  { key: 'dy', label: 'DY', group: 'shareholder', headerClass: 'bg-[#f9efe3] text-[#7c3f12]', format: 'pct2' },
];

const intFmt = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const decFmt = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function formatValue(val: number | null, format: ColumnDef['format']): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '-';
  if (format === 'millions') {
    const rounded = Math.round(val);
    return rounded === 0 ? '0' : intFmt.format(rounded);
  }
  if (format === 'pct0') return `${Math.round(val)}%`;
  if (format === 'pct2') return `${decFmt.format(val)}%`;
  return decFmt.format(val);
}

function getCellClass(col: ColumnDef, val: number | null): string {
  if (val === null || val === undefined) return 'text-slate-400';

  switch (col.key) {
    case 'receita_liq':
    case 'res_fin':
    case 'op_desc':
      return val < 0 ? 'text-[#b91c1c]' : 'text-[#166534]';
    case 'ebitda':
    case 'ebit':
    case 'lucro_liq':
      return val < 0 ? 'text-[#b91c1c] font-semibold' : 'text-[#166534] font-semibold';
    case 'da':
    case 'impostos':
      return val < 0 ? 'text-[#b91c1c]' : 'text-[#166534]';
    case 'mrg_ebitda':
    case 'mrg_liq':
    case 'roe':
      return val < 0 ? 'text-[#b91c1c]' : 'text-slate-700';
    case 'patrimonio':
      return val < 0 ? 'text-[#b91c1c]' : 'text-[#1d4ed8]';
    case 'caixa_inv':
      return 'text-[#d97706]';
    case 'divida':
      return 'text-[#991b1b]';
    case 'dl_ebitda':
      return val > 3 ? 'text-[#b91c1c] font-semibold' : 'text-slate-700';
    case 'fco':
    case 'fcf':
      return 'text-slate-900 font-semibold';
    case 'capex':
      return 'text-slate-600';
    case 'fcl':
      return val >= 0
        ? 'bg-emerald-50/75 text-[#15803d] font-medium'
        : 'bg-rose-50/75 text-[#b91c1c] font-medium';
    case 'proventos':
    case 'dy':
      return 'text-[#92400e]';
    case 'payout':
      if (val >= 50) return 'bg-emerald-50/75 text-[#15803d]';
      if (val > 0) return 'bg-amber-50/75 text-[#92400e]';
      return 'text-slate-500';
    default:
      return 'text-slate-700';
  }
}

interface Props {
  rows: FundamentalRow[];
  visibleColumns: Set<ColumnKey>;
  loading: boolean;
  currency: string;
}

export function FundamentalsTable({ rows, visibleColumns, loading, currency }: Props) {
  const activeCols = COLUMNS.filter((c) => visibleColumns.has(c.key));
  const currencyLabel = currency === 'BRL' ? 'R$ Mi' : 'US$ Mi';

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px] tabular-nums">
          <thead>
            <tr className="border-b border-slate-200">
              <th
                className="sticky left-0 z-20 min-w-[96px] bg-[#f8fafc] px-3 py-2.5 text-center font-semibold text-slate-800 border-r border-slate-200 shadow-[1px_0_0_0_#e2e8f0]"
                title={`Valores financeiros em ${currencyLabel}`}
              >
                Ano
              </th>
              {activeCols.map((col) => (
                <th
                  key={col.key}
                  className={`min-w-[84px] whitespace-nowrap px-3 py-2.5 text-center font-semibold border-r border-slate-200/70 last:border-r-0 ${col.headerClass}`}
                >
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array.from({ length: 11 }).map((_, idx) => (
                  <tr key={idx} className="border-b border-slate-100 last:border-b-0">
                    <td className="sticky left-0 z-10 bg-white px-3 py-2.5 text-center border-r border-slate-200">
                      <div className="h-4 w-14 mx-auto rounded-full bg-slate-200/80 animate-pulse" />
                    </td>
                    {activeCols.map((col) => (
                      <td
                        key={col.key}
                        className="px-3 py-2.5 text-center border-r border-slate-100 last:border-r-0"
                      >
                        <div className="h-4 w-10 mx-auto rounded-full bg-slate-200/75 animate-pulse" />
                      </td>
                    ))}
                  </tr>
                ))
              : rows.map((row) => (
                  <tr
                    key={`${row.period_end}-${row.is_ttm ? 'ttm' : 'fy'}`}
                    className={`border-b border-slate-100 last:border-b-0 transition-colors hover:bg-slate-50/80 ${
                      row.is_ttm ? 'border-t-2 border-t-orange-200/80' : ''
                    }`}
                  >
                    <td
                      className={`sticky left-0 z-10 whitespace-nowrap px-3 py-2 text-center border-r border-slate-200 shadow-[1px_0_0_0_#e2e8f0] ${
                        row.is_ttm
                          ? 'bg-[#fff3e6] text-[#c2410c] font-semibold'
                          : 'bg-white text-slate-700 font-medium'
                      }`}
                    >
                      {row.period_label}
                    </td>
                    {activeCols.map((col) => {
                      const val = row[col.key];
                      const formatted = formatValue(val, col.format);
                      const exactTitle =
                        val !== null && val !== undefined
                          ? `${col.label}: ${val} ${col.format === 'millions' ? currencyLabel : col.format === 'ratio' ? 'x' : '%'}`
                          : `${col.label}: Indisponível`;
                      return (
                        <td
                          key={col.key}
                          title={exactTitle}
                          className={`whitespace-nowrap px-3 py-2 text-center border-r border-slate-100 last:border-r-0 ${getCellClass(
                            col,
                            val,
                          )}`}
                        >
                          {formatted}
                        </td>
                      );
                    })}
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
