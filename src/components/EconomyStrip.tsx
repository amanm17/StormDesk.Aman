import { useEffect, useMemo, useRef, useState } from 'react';
import { Globe2, Pencil, Pin, PinOff, Search, Table2, X } from 'lucide-react';
import type { Country, Mode } from '../lib/types';
import { fmt, stressColour } from '../lib/weather';

// The economies most users need first: G7, the largest EMs and India's main partners.
export const DEFAULT_WATCH = ['USA', 'CHN', 'DEU', 'JPN', 'IND', 'GBR', 'FRA', 'ITA', 'CAN', 'BRA', 'KOR', 'MEX', 'IDN', 'SAU', 'TUR', 'ZAF'];
const MAX_WATCH = 16;
const KEY = 'sd-watch';

function loadWatch(): string[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY) || 'null');
    if (Array.isArray(v) && v.every((x) => typeof x === 'string')) return v.slice(0, MAX_WATCH);
  } catch { /* private mode or bad value */ }
  return DEFAULT_WATCH;
}

export function useWatchlist() {
  const [watch, setWatch] = useState<string[]>(loadWatch);
  useEffect(() => {
    try { window.localStorage.setItem(KEY, JSON.stringify(watch)); } catch { /* ignore */ }
  }, [watch]);
  const toggle = (iso: string) => setWatch((w) => (w.includes(iso) ? w.filter((x) => x !== iso) : w.length >= MAX_WATCH ? w : [...w, iso]));
  return { watch, setWatch, toggle };
}

function flag(iso2?: string) {
  if (!iso2 || iso2.length !== 2) return '';
  return String.fromCodePoint(...[...iso2.toUpperCase()].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65));
}

const SHORT: Record<string, string> = { USA: 'US', GBR: 'UK', KOR: 'Korea', SAU: 'Saudi', ZAF: 'S. Africa', ARE: 'UAE', RUS: 'Russia' };
const shortName = (c: Country) => SHORT[c.iso3] ?? (c.name.length > 11 ? c.iso3 : c.name);

const STATS: { key: string; label: string; fmt: (v: number) => string }[] = [
  { key: 'gdp_growth', label: 'Growth', fmt: (v) => `${v.toFixed(1)}%` },
  { key: 'inflation', label: 'Inflation', fmt: (v) => `${v.toFixed(1)}%` },
  { key: 'current_account', label: 'Current acct', fmt: (v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}% GDP` },
  { key: 'gov_debt_gdp', label: 'Govt debt', fmt: (v) => `${v.toFixed(0)}% GDP` },
  { key: 'fiscal_balance_gdp', label: 'Fiscal bal.', fmt: (v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}% GDP` },
  { key: 'reserves_months', label: 'Reserves', fmt: (v) => `${v.toFixed(1)} mo imports` },
  { key: 'st_debt_reserves', label: 'ST debt', fmt: (v) => `${v.toFixed(0)}% reserves` },
  { key: 'credit_gap', label: 'Credit gap', fmt: (v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}pp` },
];
const BLOCKS: [string, string][] = [['block_external', 'External'], ['block_fiscal', 'Fiscal'], ['block_credit', 'Credit'], ['block_macro', 'Macro']];

function Bar({ label, value }: { label: string; value: number | null | undefined }) {
  const v = value ?? null;
  return (
    <div className="eco-bar">
      <span>{label}</span>
      <i><b style={{ width: `${v ?? 0}%`, background: v === null ? 'transparent' : stressColour(v) }} /></i>
      <em>{v === null ? '–' : Math.round(v)}</em>
    </div>
  );
}

export function EconomyCard({ c, onClose, onGlobe, pinned, onPin }: {
  c: Country; onClose: () => void; onGlobe: () => void; pinned: boolean; onPin: () => void;
}) {
  const ind = c.indicators ?? {};
  return (
    <section className="panel eco-card" aria-label={`${c.name} detail`}>
      <header>
        <div className="eco-id">
          <span className="eco-flag" aria-hidden>{flag(c.iso2)}</span>
          <div><strong>{c.name}</strong><small>{[c.currency, c.region].filter(Boolean).join(' · ')}</small></div>
        </div>
        <div className="eco-score" style={{ color: stressColour(c.stress) }}>
          <b>{Math.round(c.stress)}</b><span style={{ borderColor: stressColour(c.stress) }}>{c.weather}</span>
        </div>
        <div className="eco-actions">
          <button onClick={onPin} title={pinned ? 'Remove from watchlist' : 'Add to watchlist'}>{pinned ? <PinOff size={14} /> : <Pin size={14} />}</button>
          <button onClick={onGlobe} title="Show on globe"><Globe2 size={14} /></button>
          <button onClick={onClose} title="Close"><X size={14} /></button>
        </div>
      </header>
      <div className="eco-body">
        <div className="eco-col">
          <h4>Fundamentals {c.components.fundamentals != null ? Math.round(c.components.fundamentals) : '–'}</h4>
          {BLOCKS.map(([k, l]) => <Bar key={k} label={l} value={c.components[k as keyof Country['components']] as number | undefined} />)}
          <h4>Fast signals {c.components.fast != null ? Math.round(c.components.fast) : '–'}</h4>
          <Bar label="Currency" value={c.components.currency} />
          <Bar label="Exposure" value={c.components.exposure} />
          <Bar label="News" value={c.components.news} />
        </div>
        <div className="eco-col">
          <h4>Key data</h4>
          <dl className="eco-stats">
            {STATS.filter((s) => ind[s.key]?.value != null).map((s) => (
              <div key={s.key}><dt>{s.label}</dt><dd>{s.fmt(Number(ind[s.key].value))} <small>{String(ind[s.key].year).slice(0, 7)}</small></dd></div>
            ))}
          </dl>
          <p className="eco-foot">Confidence {c.confidence}%{c.data_quality === 'thin' ? ' · thin data' : ''} · {c.source}</p>
        </div>
      </div>
    </section>
  );
}

function Picker({ countries, watch, toggle, reset, close }: {
  countries: Country[]; watch: string[]; toggle: (iso: string) => void; reset: () => void; close: () => void;
}) {
  const [q, setQ] = useState('');
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onDown = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close(); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
  }, [close]);
  const list = useMemo(() => {
    const t = q.trim().toLowerCase();
    return countries
      .filter((c) => !t || c.name.toLowerCase().includes(t) || c.iso3.toLowerCase() === t)
      .sort((a, b) => Number(watch.includes(b.iso3)) - Number(watch.includes(a.iso3)) || (b.population ?? 0) - (a.population ?? 0))
      .slice(0, 60);
  }, [countries, q, watch]);
  return (
    <div className="eco-picker" ref={ref} role="dialog" aria-label="Edit watchlist">
      <div className="eco-picker-head">
        <Search size={14} />
        <input autoFocus placeholder="Find an economy" value={q} onChange={(e) => setQ(e.target.value)} />
        <span>{watch.length}/{MAX_WATCH}</span>
      </div>
      <ul>
        {list.map((c) => (
          <li key={c.iso3}>
            <label>
              <input type="checkbox" checked={watch.includes(c.iso3)} disabled={!watch.includes(c.iso3) && watch.length >= MAX_WATCH} onChange={() => toggle(c.iso3)} />
              <span aria-hidden>{flag(c.iso2)}</span> {c.name}
              <b style={{ color: stressColour(c.stress) }}>{Math.round(c.stress)}</b>
            </label>
          </li>
        ))}
      </ul>
      <button className="ghost" onClick={reset}>Reset to defaults</button>
    </div>
  );
}

function CompareTable({ rows, open, setOpen, onClose }: {
  rows: Country[]; open: string | null; setOpen: (iso: string | null) => void; onClose: () => void;
}) {
  return (
    <section className="panel eco-compare" aria-label="Compare economies">
      <header><strong>Compare</strong><button onClick={onClose} title="Close"><X size={14} /></button></header>
      <div className="eco-table-wrap">
        <table className="indicator-table eco-table">
          <thead><tr><th>Economy</th><th>Score</th><th>Fund.</th><th>Ext.</th><th>Fiscal</th><th>Credit</th><th>FX</th><th>News</th><th>Infl.</th><th>Debt</th><th>CA</th></tr></thead>
          <tbody>
            {rows.map((c) => {
              const i = c.indicators ?? {};
              const n = (k: string, d = 1) => (i[k]?.value != null ? Number(i[k].value).toFixed(d) : '–');
              const cell = (v: number | null | undefined) => <td style={{ color: v == null ? undefined : stressColour(v) }}>{v == null ? '–' : Math.round(v)}</td>;
              return (
                <tr key={c.iso3} className={open === c.iso3 ? 'active' : ''} onClick={() => setOpen(c.iso3)}>
                  <td><span aria-hidden>{flag(c.iso2)}</span> {c.name}</td>
                  <td style={{ color: stressColour(c.stress) }}><b>{Math.round(c.stress)}</b></td>
                  {cell(c.components.fundamentals)}{cell(c.components.block_external)}{cell(c.components.block_fiscal)}
                  {cell(c.components.block_credit)}{cell(c.components.currency)}{cell(c.components.news)}
                  <td>{n('inflation')}</td><td>{n('gov_debt_gdp', 0)}</td><td>{n('current_account')}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/**
 * One compact row of chips. Detail card and comparison table float over the page below the strip,
 * so opening them never pushes the globe or the dashboard down.
 */
export default function EconomyStrip({ countries, mode, onGlobe }: { countries: Country[]; mode: Mode; onGlobe: (name: string) => void }) {
  const { watch, setWatch, toggle } = useWatchlist();
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [comparing, setComparing] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const byIso = useMemo(() => new Map(countries.map((c) => [c.iso3, c])), [countries]);
  const rows = watch.map((iso) => byIso.get(iso)).filter((c): c is Country => Boolean(c));
  const sel = open ? byIso.get(open) : undefined;

  useEffect(() => {
    if (!open && !comparing) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(null); setComparing(false); } };
    const onDown = (e: MouseEvent) => { if (wrap.current && !wrap.current.contains(e.target as Node)) { setOpen(null); setComparing(false); } };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('mousedown', onDown); };
  }, [open, comparing]);

  if (!countries.length) return null;
  return (
    <div className="eco-wrap" ref={wrap}>
      <section className="panel eco-strip" aria-label="Key economies">
        <h2>Key economies</h2>
        <div className="eco-chips" role="list">
          {rows.map((c) => (
            <button key={c.iso3} role="listitem" className={`eco-chip${open === c.iso3 ? ' active' : ''}${c.data_quality === 'thin' ? ' thin' : ''}`}
              onClick={() => { setComparing(false); setOpen(open === c.iso3 ? null : c.iso3); }} title={`${c.name}: ${Math.round(c.stress)} ${c.weather}`}>
              <span className="eco-flag" aria-hidden>{flag(c.iso2)}</span>
              <span className="eco-name">{shortName(c)}</span>
              <b style={{ color: stressColour(c.stress) }}>{Math.round(c.stress)}</b>
              {mode === 'dense' && c.components.currency != null && <small>FX {Math.round(c.components.currency)}</small>}
              <i style={{ background: stressColour(c.stress) }} />
            </button>
          ))}
        </div>
        <div className="eco-tools">
          <button className={`eco-edit${comparing ? ' on' : ''}`} onClick={() => { setOpen(null); setComparing((v) => !v); }} aria-expanded={comparing} title="Compare in a table">
            <Table2 size={13} /> Compare
          </button>
          <button className="eco-edit" onClick={() => setEditing((e) => !e)} aria-expanded={editing} title="Choose economies"><Pencil size={13} /> Edit</button>
          {editing && <Picker countries={countries} watch={watch} toggle={toggle} reset={() => setWatch(DEFAULT_WATCH)} close={() => setEditing(false)} />}
        </div>
      </section>
      {(sel || comparing) && (
        <div className="eco-pop">
          {comparing && <CompareTable rows={rows} open={open} setOpen={(iso) => { setComparing(false); setOpen(iso); }} onClose={() => setComparing(false)} />}
          {sel && !comparing && (
            <EconomyCard c={sel} pinned={watch.includes(sel.iso3)} onPin={() => toggle(sel.iso3)}
              onClose={() => setOpen(null)} onGlobe={() => { setOpen(null); onGlobe(sel.name); }} />
          )}
        </div>
      )}
      <span className="sr-only">{fmt(rows.length)} economies</span>
    </div>
  );
}
