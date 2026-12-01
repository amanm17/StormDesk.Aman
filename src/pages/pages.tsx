import type { ReactNode } from 'react';
import { ExternalLink } from 'lucide-react';
import type { HealthPayload, Mode, Snapshot } from '../lib/types';
import { GUIDE_CHAPTERS } from '../content/guide';
import { ageText, bandColours, fmt } from '../lib/weather';
import { DataHealthPanel, IndicatorTable } from '../components/widgets';

function Chapter({ n, id, title, children }: { n: number; id: string; title: string; children: ReactNode }) {
  return (
    <section className="guide-chapter" id={`guide-${id}`}>
      <h2><span>{n}</span>{title}</h2>
      {children}
    </section>
  );
}

export function GuidePage({ snapshot }: { snapshot: Snapshot | null }) {
  const m = snapshot?.methodology;
  const f = snapshot?.forecast;
  const v = snapshot?.validation;
  const r = snapshot?.regime;
  const ch = (id: string) => GUIDE_CHAPTERS.findIndex((c) => c.id === id) + 1;
  const t = (id: string) => GUIDE_CHAPTERS.find((c) => c.id === id)?.title ?? '';
  const bt = (h: '1w' | '2w' | '1m') => f?.[h]?.backtest;
  return (
    <div className="guide-page">
      <aside className="guide-toc">
        <span>Contents</span>
        {GUIDE_CHAPTERS.map((c, i) => (
          <a key={c.id} href={`#guide-${c.id}`} onClick={(e) => { e.preventDefault(); document.getElementById(`guide-${c.id}`)?.scrollIntoView({ behavior: 'smooth' }); }}>
            <b>{i + 1}</b>{c.title}
          </a>
        ))}
      </aside>
      <article className="guide-body">
        <header className="guide-head">
          <h1>Guide</h1>
          <p>StormDesk's terms and method, in {GUIDE_CHAPTERS.length} chapters. Model {m?.version ?? ''}.</p>
        </header>

        <Chapter n={ch('weather')} id="weather" title={t('weather')}>
          <p>Every score is 0–100 stress on one six-band scale. The global index maps its own history percentile onto the bands, so each band has a fixed frequency.</p>
          <table className="guide-table">
            <thead><tr><th>Band</th><th>Score</th><th>Global index: history percentile</th></tr></thead>
            <tbody>
              {bandColours().map((b) => (
                <tr key={b.label}>
                  <td><b style={{ color: b.colour }}>{b.label}</b></td>
                  <td>{b.low}–{b.high}</td>
                  <td>{m?.band_percentiles?.[b.label] ?? ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="guide-note">The global band changes only once the score is {m?.hysteresis_points ?? 2} points past an edge, so it doesn't flicker between runs. Classes, countries and corridors use the same cut-offs on their own 0–100 scores.</p>
        </Chapter>

        <Chapter n={ch('score')} id="score" title={t('score')}>
          <pre className="formula">Indicator stress = mean of the expanding-window ranks of its raw stress measures</pre>
          <table className="guide-table">
            <thead><tr><th>Series type</th><th>Raw measures</th><th>Examples</th></tr></thead>
            <tbody>
              <tr><td>Spread or implied vol (up)</td><td>Level</td><td>Baa–10Y, ICE spreads, CP–fed funds, VIX, OVX</td></tr>
              <tr><td>Price, stress when falling</td><td>Drawdown from 2-year high (CMAX) · 20d realised vol</td><td>Nasdaq, S&P 500, BTC, ETH</td></tr>
              <tr><td>Price, stress when rising</td><td>20d change · 20d realised vol</td><td>Broad USD, USD vs EM FX, oil, gold</td></tr>
              <tr><td>Either way</td><td>|20d change| · 20d realised vol</td><td>UST yields, 3M bill, EUR, JPY, GBP, natural gas</td></tr>
            </tbody>
          </table>
          <p className="guide-note">Each measure is ranked against all its history up to that day (empirical CDF), never against later data. Histories start in 2000 where the source allows. P, M and V in the indicator table are display fields: 3-year percentile, 20-day z-score, volatility percentile.</p>
        </Chapter>

        <Chapter n={ch('classes')} id="classes" title={t('classes')}>
          <p>A segment score is the weighted mean of its members. Six core segments enter the index with equal weight; crypto, news and trade are shown but kept out, as in the official indices.</p>
          <table className="guide-table">
            <thead><tr><th>Segment</th><th>In index</th><th>Share now</th><th>Members</th></tr></thead>
            <tbody>
              {snapshot?.asset_classes.map((a) => (
                <tr key={a.key}>
                  <td>{a.title}</td>
                  <td>{a.core ? 'Yes' : 'No'}</td>
                  <td>{a.share_of_index != null ? `${fmt(a.share_of_index)}%` : '–'}</td>
                  <td>{a.key === 'trade' ? `Corridor model (§${ch('corridors')})` : a.members.map((x) => x.label).join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="guide-note">STLFSI4 and NFCI are published stress indices built from overlapping inputs, so they are benchmarks here, not inputs. The 10Y–3M curve is a recession lead, shown as an outlook signal.</p>
        </Chapter>

        <Chapter n={ch('global')} id="global" title={t('global')}>
          <pre className="formula">CISS = (w∘s)ᵀ C (w∘s)   ·   score = band-mapped expanding percentile of CISS</pre>
          <dl className="guide-dl">
            <dt>s, w</dt><dd>Segment scores on 0–1; equal weights over the segments available that day.</dd>
            <dt>C</dt><dd>EWMA correlation of (s − 0.5), λ = 0.93 per week (0.9856 per business day), as in the ECB's CISS (Hollo, Kremer & Lo Duca 2012). When segments are stressed together the index exceeds their average.</dd>
            <dt>Systemic</dt><dd>Share of the CISS that comes from co-movement: 1 − CISS(identity C) / CISS.</dd>
            <dt>Percentile</dt><dd>Of today's CISS in all history since {snapshot?.global.history_start ?? '2000'}; the first three years are a burn-in.</dd>
          </dl>
          {v && (
            <>
              <table className="guide-table">
                <thead><tr><th>Episode</th><th>Peak</th><th>Band</th></tr></thead>
                <tbody>{v.episodes.map((e) => <tr key={e.label}><td>{e.label}</td><td>{fmt(e.peak)} <small>{e.peak_date}</small></td><td>{e.band}</td></tr>)}</tbody>
              </table>
              <p className="guide-note">
                Weekly correlation with published indices since 2003: {Object.values(v.benchmarks).map((b) => `${b.name} ${b.pearson.toFixed(2)} (rank ${b.spearman.toFixed(2)})`).join(' · ')}. Median score {fmt(v.median_score)}.
              </p>
            </>
          )}
        </Chapter>

        <Chapter n={ch('confidence')} id="confidence" title={t('confidence')}>
          <pre className="formula">Confidence = 0.40·freshness + 0.25·reliability + 0.20·completeness + 0.15·fetch</pre>
          <dl className="guide-dl">
            <dt>Freshness</dt><dd>100 within 4 days of the last observation (10 for weekly), linear to 0 at 21 days (35).</dd>
            <dt>Reliability</dt><dd>{m ? Object.entries(m.source_reliability).map(([k, x]) => `${k} ${x}`).join(' · ') : ''}</dd>
            <dt>Completeness</dt><dd>History length ÷ three years.</dd>
            <dt>Fetch</dt><dd>100 fetched this run · 50 stored copy used.</dd>
          </dl>
          <p className="guide-note">Confidence is reported beside a score; it does not change the score.</p>
        </Chapter>

        <Chapter n={ch('outlook')} id="outlook" title={t('outlook')}>
          <p>A projection of the stress score, not of prices. Direct 1-, 2- and 4-week models on the logit of the score average three forecasters' quantiles: no change (historical h-step changes), OLS and quantile regression on level, 1-week and 1-month change.</p>
          <dl className="guide-dl">
            <dt>Band</dt><dd>80%, corrected by conformalised quantile regression on the last 150 out-of-sample forecasts, so it holds its stated coverage.</dd>
            <dt>Backtest</dt><dd>Rolling origin every 5 days since 2018, models refit as they would have been.{' '}
              {(['1w', '1m'] as const).map((h) => bt(h) ? ` ${h}: median error ${bt(h)!.mae_model} vs ${bt(h)!.mae_no_change} for no change, band coverage ${bt(h)!.coverage_80}% (raw ${bt(h)!.coverage_80_raw}%), Diebold-Mariano p = ${bt(h)!.dm_p}.` : '').join('')}
            </dd>
            <dt>Storm odds</dt><dd>P(score ≥ 61 at the horizon), read from the forecast quantiles.</dd>
          </dl>
          <p className="guide-note">At 1–4 weeks no model beats no change by much; the value is in honest ranges.</p>
        </Chapter>

        <Chapter n={ch('regime')} id="regime" title={t('regime')}>
          <p>A three-state Markov-switching model (Hamilton 1989) on the weekly CISS, with regime-specific mean and variance. Only filtered probabilities are used: a past week's label never uses later data.</p>
          {r?.states && (
            <table className="guide-table">
              <thead><tr><th>State</th><th>Mean CISS</th><th>≈ percentile</th><th>Weeks since 2000</th></tr></thead>
              <tbody>{Object.entries(r.states).map(([k, x]) => <tr key={k}><td>{k}</td><td>{x.mean_ciss.toFixed(3)}</td><td>{fmt(x.mean_percentile)}</td><td>{fmt(x.share_of_weeks)}%</td></tr>)}</tbody>
            </table>
          )}
          <p className="guide-note">Entering High stress needs P ≥ 0.6 two weeks running; leaving needs P ≤ 0.4. The driver label (liquidity squeeze, rates shock, risk-off, dollar squeeze, equity drawdown) comes from rules on the segment scores.</p>
        </Chapter>

        <Chapter n={ch('alerts')} id="alerts" title={t('alerts')}>
          <table className="guide-table">
            <thead><tr><th>Alert</th><th>Fires when</th><th>Severity</th></tr></thead>
            <tbody>
              <tr><td>Global band change</td><td>Band (with hysteresis) differs from 5 days ago and held 3 of the last 5 days</td><td>High if rising</td></tr>
              <tr><td>Segment band change</td><td>Same, with a 3-point margin and a ≥ 5-point move</td><td>High if rising into ≥ 61</td></tr>
              <tr><td>Extreme reading</td><td>Indicator stress ≥ 95: top 5% of its history</td><td>High</td></tr>
              <tr><td>Sharp move</td><td>|20-day z| ≥ 2.5</td><td>High if ≥ 3.5</td></tr>
              <tr><td>Contagion</td><td>Segment correlation ≥ 90th percentile on 3 of 5 days</td><td>High</td></tr>
              <tr><td>Outlook</td><td>≥ 25% odds of Storm Watch or worse in 4 weeks</td><td>High if ≥ 50%</td></tr>
              <tr><td>Event · Data</td><td>Decision within 3 days · a source failed or is stale</td><td>Medium</td></tr>
            </tbody>
          </table>
        </Chapter>

        <Chapter n={ch('countries')} id="countries" title={t('countries')}>
          <pre className="formula">Country = 0.55·fundamentals + 0.30·fast + 0.15·fundamentals·fast/100</pre>
          <dl className="guide-dl">
            <dt>Fundamentals</dt><dd>Four blocks, as in the IMF Vulnerability Exercise. External: reserves cover, short-term debt/reserves, current account + FDI, debt service/exports, external debt/GNI. Fiscal: government debt, fiscal balance, interest/revenue. Credit: BIS credit-to-GDP gap. Macro: inflation, growth.</dd>
            <dt>Scoring</dt><dd>Each indicator: half a logistic curve around a critical value (e.g. reserves 3 months, short-term debt 100% of reserves, credit gap +10pp), half its rank across countries. Data older than a year loses weight (half-life two years). Blocks combine as a quadratic mean, so one acute block shows.</dd>
            <dt>Adjustments</dt><dd>World Bank government effectiveness (±10) and reserve-currency issuers (−10).</dd>
            <dt>Fast</dt><dd>0.45 own-currency stress (same ranks as the index) + 0.35 market exposure + 0.20 GDELT news (7-day tone and conflict vs own history).</dd>
            <dt>Thin data</dt><dd>Fewer than 4 fundamentals: score pulled halfway to the global reading, confidence capped at 45, node faded on the globe.</dd>
          </dl>
        </Chapter>

        <Chapter n={ch('corridors')} id="corridors" title={t('corridors')}>
          <pre className="formula">Corridor = 0.40·endpoints + 0.60·√(exposure × hazard)</pre>
          <dl className="guide-dl">
            <dt>Exposure</dt><dd>Corridor goods ÷ importer's total goods imports (UN Comtrade, HS chapters per corridor), log-scaled: 25% scores 100. A corridor nobody depends on cannot score high.</dd>
            <dt>Hazard</dt><dd>0.6 channel (energy → commodities; metals → commodities, FX; manufactures → FX, equities) + 0.4 bilateral: the pair's 30-day article-weighted Goldstein score vs its 180-day baseline, plus sanction and coercion events (CAMEO 16, 17).</dd>
            <dt>Trade index</dt><dd>Corridor stresses weighted by log trade value. Shown beside the global index, not in it.</dd>
          </dl>
        </Chapter>

        <Chapter n={ch('scenarios')} id="scenarios" title={t('scenarios')}>
          <p>Shock one market; every other market moves by its conditional expectation, E[x | shock] = μ + Σ·shock/σ², from the covariance of 20-day moves since 2005. Shocked values are re-ranked and the index is re-aggregated.</p>
          <dl className="guide-dl">
            <dt>Normal</dt><dd>Full-sample covariance and today's segment correlation.</dd>
            <dt>Stressed</dt><dd>Covariance from days with the score ≥ 60, and segment correlation moving toward its stress-period level in proportion to the shock's effect.</dd>
            <dt>Episodes</dt><dd>Each market's move between two dates of a past episode, applied to today's levels with the correlation of that time.</dd>
          </dl>
          <p className="guide-note">Grids are pre-computed and interpolated; several shocks add linearly.</p>
        </Chapter>

        <Chapter n={ch('events')} id="events" title={t('events')}>
          <p>Pressure = importance × decay by days to the event: 1.0 on the day, 0.9 at 1d, 0.72 at ≤ 3d, 0.48 at ≤ 7d, 0.26 at ≤ 14d, 0.10 beyond. Event score = sum of the next 8 ÷ min(4, count), capped at 100. It measures calendar load, not the outcome.</p>
          <p className="guide-note">Fed, ECB, BoE and BoJ calendars are read from the banks' pages every run and checked (4–12 meetings a year, in order, known dates still present) before use. RBI dates come from its yearly press release, picked up from its RSS feed. A failed check keeps the stored dates.</p>
        </Chapter>

        <Chapter n={ch('data')} id="data" title={t('data')}>
          <dl className="guide-dl">
            <dt>Refresh</dt><dd>07:11, 13:11, 19:11 and 01:11 IST via GitHub Actions. Every run writes a status file; the site warns when the last run failed or the data is more than 12 hours old, and a failed run opens a GitHub issue.</dd>
            <dt>Statuses</dt><dd>Live: fetched this run · Partly live: some series from storage · Stored: fetch failed, last values used · Stale: older than its cadence · Unavailable: no data.</dd>
            <dt>Gold</dt><dd>Spot XAU/USD from gold-api.com, stored each run. Earlier history uses PAX Gold, a token backed 1:1 by London gold. LBMA prices are not free.</dd>
            <dt>News</dt><dd>GDELT 1.0 daily event files, published about 07:00 UTC the next day. Stress share, article-weighted tone, conflict share (CAMEO quad class 4), per-country and per-pair aggregates.</dd>
            <dt>History limits</dt><dd>ICE BofA spreads: 3 years free on FRED, so Baa–10Y carries credit history. S&P 500: 10 years; Nasdaq covers before. CoinGecko: 365 days, extended by storage.</dd>
            <dt>Tape colours</dt><dd>Red: the move adds stress given the series' direction. Green: it eases stress.</dd>
            <dt>Light / After Dark</dt><dd>The globe's terminator is the real one, updated every minute. Themes never change the data.</dd>
          </dl>
        </Chapter>
      </article>
    </div>
  );
}

const REGISTRY = [
  { name: 'FRED', url: 'https://fred.stlouisfed.org/', what: 'UST yields, 3M bill, curve, breakevens, Baa–10Y, ICE BofA spreads, CP–fed funds, S&P 500, Nasdaq, VIX, STLFSI4 and NFCI (benchmarks), broad USD, WTI, Brent, Henry Hub, OVX', terms: 'Public CSV. S&P and ICE BofA series remain the owners’ copyright.' },
  { name: 'Frankfurter (ECB)', url: 'https://frankfurter.dev/', what: '30 currencies vs USD, daily', terms: 'Open source, no key' },
  { name: 'CoinGecko', url: 'https://www.coingecko.com/en/api', what: 'BTC, ETH, PAXG (gold history)', terms: 'Public API; attribution to CoinGecko' },
  { name: 'gold-api.com', url: 'https://gold-api.com/', what: 'Spot gold (XAU/USD)', terms: 'Free real-time endpoint, no key' },
  { name: 'GDELT', url: 'https://www.gdeltproject.org/', what: 'Daily event files: tone, conflict, stress share, per country', terms: 'Open; cite the GDELT Project' },
  { name: 'World Bank', url: 'https://data.worldbank.org/', what: 'WDI, debt statistics (IDS) and governance (WGI), ~250 economies', terms: 'CC BY 4.0' },
  { name: 'IMF WEO', url: 'https://www.imf.org/external/datamapper/', what: 'Government debt, fiscal balance, current account, inflation, growth', terms: 'DataMapper API, no key; World Bank used if unreachable' },
  { name: 'BIS', url: 'https://data.bis.org/', what: 'Credit-to-GDP gap, ~44 economies', terms: 'Public SDMX API, no key' },
  { name: 'UN Comtrade', url: 'https://comtradeplus.un.org/', what: 'Corridor goods imports', terms: 'Public preview endpoint, no key' },
  { name: 'Central banks', url: 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm', what: 'Fed, ECB, BoE, BoJ and RBI decision dates', terms: 'Official pages, read every run and validated' },
];

export function SourcesPage({ health, snapshot, mode }: { health: HealthPayload | null; snapshot: Snapshot | null; mode: Mode }) {
  return (
    <section className="focus-page document-page sources-page">
      <div className="focus-page-copy">
        <h2>Sources</h2>
        <p>Checked {ageText(health?.generated_at)} · all free, no keys</p>
      </div>
      <div className="sources-layout">
        <DataHealthPanel health={health} mode="dense" snapshot={snapshot} />
        <section className="panel">
          <div className="panel-title"><h2>Registry</h2></div>
          <div className="source-registry">
            {REGISTRY.map((r) => (
              <article key={r.name}>
                <a href={r.url} target="_blank" rel="noreferrer"><strong>{r.name}</strong> <ExternalLink size={12} /></a>
                <p>{r.what}</p>
                <small>{r.terms}</small>
              </article>
            ))}
          </div>
        </section>
      </div>
      {snapshot && (
        <section className="panel">
          <div className="panel-title"><h2>Indicators</h2><span>{snapshot.indicators.filter((i) => i.available).length}</span></div>
          <IndicatorTable indicators={snapshot.indicators} />
          {mode === 'dense' && (snapshot.source_status.errors as string[] | undefined)?.length ? (
            <details className="muted-note"><summary>Last-run fetch messages</summary><ul>{(snapshot.source_status.errors as string[]).map((e) => <li key={e}>{e}</li>)}</ul></details>
          ) : null}
        </section>
      )}
    </section>
  );
}

