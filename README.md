# StormDesk by Aman

By Aman Mishra.

A free, open-data **financial weather radar**. StormDesk turns about thirty public market and news
signals into one 0–100 Global Financial Weather Index, scores nine asset classes, rates 250 countries
and 14 trade corridors, projects stress a week and a month ahead, and lets you stress-test shocks.

> Fully free. No paid API, no API key, no subscription. Data refreshes four times a day in GitHub
> Actions and deploys on Cloudflare's free plan, the same setup as HStat.India.

| Weather | Score | Meaning |
|---|---|---|
| Clear | 0–20 | Normal conditions |
| Cloudy | 21–40 | Mild pressure |
| Rain | 41–60 | Visible stress in one or more areas |
| Storm Watch | 61–75 | Elevated and may be spreading |
| Severe Storm | 76–90 | Multiple systems under significant pressure |
| Hurricane | 91–100 | Extreme, systemic conditions possible |

---

## How it works

```
GitHub Actions (4× a day)
  └─ python -m pipeline.run
       ├─ fetch    FRED CSV · Frankfurter (ECB) · CoinGecko · GDELT daily files · World Bank · UN Comtrade preview
       ├─ store    data/history/*.csv   (each series' full history, committed to git)
       ├─ score    indicator → asset class → global index (+ contagion)
       ├─ model    forecast · regime · alerts · scenarios · countries · corridors · events · data health
       └─ write    public/data/*.json
  └─ git commit + push  ──►  Cloudflare builds (npm run build) and deploys dist/
Browser reads the static JSON. No backend, no keys in the browser.
```

### Scoring (model 3.0, CISS-style)

```
Indicator stress = mean of expanding-window ranks of its raw measures
CISS             = (w∘s)' C (w∘s)     six core segments, equal weights, C = EWMA correlation (λ 0.93/week)
Global score     = CISS expanding percentile mapped to the bands (50/75/90/95/99th percentiles)
```

- Raw measures: spread or implied-vol level; drawdown from the 2-year high and realised vol for prices;
  size of the 20-day move and realised vol for yields and major FX. Ranks never use later data.
- Core segments: funding, bonds, credit, equities, FX, commodities. Crypto, news and trade are side
  gauges. STLFSI4 and NFCI are validation benchmarks, not inputs.
- Forecast: quantile ensemble on the logit score with conformal 80% bands; rolling-origin backtest.
- Regime: 3-state Markov switching on the weekly CISS (filtered probabilities only).
- Countries: IMF-style external, fiscal, credit and macro blocks + currency, exposure and news.
- Corridors: 0.40 endpoints + 0.60 √(exposure × hazard), with GDELT bilateral tone and coercion events.

Validation (history from 2000): Lehman 100, Covid 98, 2022 rate shock 81, 2023 bank stress 58,
Aug 2024 49, Apr 2025 51; weekly correlation 0.67 with STLFSI4 and 0.72 with NFCI since 2003.
Full detail is in the site's Guide.

### Data sources (all free, keyless)

| Source | Used for | Cadence |
|---|---|---|
| [FRED](https://fred.stlouisfed.org/) public CSV | yields, curve, breakevens, credit spreads, S&P 500, Nasdaq, VIX, stress indices, dollar, oil, gas | daily / weekly |
| [Frankfurter](https://frankfurter.dev/) | ECB reference FX for ~30 currencies | daily |
| [CoinGecko](https://www.coingecko.com/en/api) | Bitcoin, Ether, PAX Gold (gold history) | daily |
| [gold-api.com](https://gold-api.com/) | spot gold, stored each run | every run |
| [GDELT 1.0 daily events](https://www.gdeltproject.org/data.html) | news tone, conflict share, stress-keyword share, per-country news stress | daily |
| [World Bank](https://data.worldbank.org/), [IMF WEO](https://www.imf.org/external/datamapper/), [BIS](https://data.bis.org/) | country fundamentals, credit gap | annual / quarterly (cached 30 days) |
| [UN Comtrade](https://comtradeplus.un.org/) public preview | corridor trade values | annual (cached 30 days) |
| Central banks | Fed, ECB, BoE, BoJ pages and RBI RSS, read every run; `pipeline/calendar_seed.json` is the fallback | every run |

Optional: a free `FRED_API_KEY` GitHub secret adds US CPI / jobs / GDP / PCE release dates to Event Watch.

---

## Interface

- Left nav rail: Dashboard, Globe, Trade, Scenario Lab, Charts, Guide, Sources. `/` focuses search.
- **Light / After Dark**: the globe shows the real day/night terminator for the current moment (subsolar
  point, updated every minute) with city lights on the night side. After Dark is the original navy (red in
  Dense) and faces the night side with a starfield. Light keeps the same navy frame around translucent
  stone panels and faces the sunlit side. Defaults to local time; the choice is remembered.
- **Clean / Dense**: Dense adds component breakdowns, members and extra metrics.

## One-time setup (about 15 minutes)

1. **Create the GitHub repo** `amanm17/StormDesk.Aman` (public or private; both are free for this).
2. **Push** from this folder on your Mac:
   ```bash
   cd ~/Documents/Personal\ Project/StormDesk/StormDesk.Aman
   find .git -name '*.lock' -delete          # clears any stale lock left by the sync
   git remote add origin https://github.com/amanm17/StormDesk.Aman.git
   git push -u origin main
   ```
3. **Allow the bot to commit**: repo → Settings → Actions → General → Workflow permissions →
   *Read and write permissions* → Save.
4. **Let GitHub deploy to Cloudflare** (free). Cloudflare → My Profile → API Tokens → Create Token →
   template *Edit Cloudflare Workers* → copy the token. Then GitHub repo → Settings → Secrets and
   variables → Actions → add `CLOUDFLARE_API_TOKEN` (the token) and `CLOUDFLARE_ACCOUNT_ID`
   (Workers & Pages overview, right-hand column). Every data refresh and every code push now deploys.
5. **On-time refreshes** (free, recommended). GitHub → Settings → Developer settings → Fine-grained
   tokens → new token, only `StormDesk.Aman`, permission *Actions: Read and write*. Then
   `npx wrangler secret put GH_TOKEN` and paste it. The Worker's cron starts the refresh on time;
   GitHub's own schedule stays as a backup.
6. **Run the first refresh**: repo → Actions → *Refresh StormDesk data* → Run workflow (tick *force*).
   After that it runs by itself four times a day (about 07:20, 13:20, 19:20 and 01:20 IST).

## Run locally

```bash
pip install -r requirements.txt
npm install
npm run pipeline        # fetch + score (≈2–5 min; first GDELT backfill downloads 90 days)
npm run dev             # http://127.0.0.1:5173
npm test                # Python unit tests
npm run typecheck && npm run build
```

`npm run pipeline:fast` skips GDELT downloads and reuses stored news history.

## Repository

```
pipeline/                 Python: sources, history store, scoring, analytics, countries, corridors, events, health
  registry.py             every indicator: source, direction, transform, weight
  calendar_seed.json      official central-bank dates (edit twice a year)
data/history/             one CSV per series, grows every run (committed)
data/cache/               World Bank and Comtrade responses (30-day refresh)
public/data/              JSON the site reads (written by the pipeline; do not hand-edit)
src/                      React + TypeScript (Vite), ECharts, Three.js globe
  content/guide.ts        Guide chapter index (page body in src/pages/pages.tsx)
tests/                    scoring unit tests
.github/workflows/        refresh.yml (4× a day), ci.yml (tests, typecheck, build)
docs/                     the two StormDesk primers
```

## Maintenance

- **Calendar**: scraped every run and validated; if a bank changes its page layout, Data Health shows
  the calendar as *Partly live* and the stored dates are used. Fix the parser in `pipeline/calendar_scrape.py`.
- **Failed refresh**: the site shows a banner and the workflow opens a `refresh-failure` issue; the next
  successful run closes it.
- **A source fails**: the pipeline falls back to stored history and Data Health says so; nothing breaks.
- **Inactive repo**: GitHub pauses schedules after 60 days without commits; the bot's refresh commits
  keep it active.

## Limits, stated plainly

- Free data lags: FRED oil prices trail by about a week; World Bank data is annual.
- ICE BofA credit spreads are only free for the last three years; crypto history starts at 365 days and grows.
- Proxies are imperfect: gold history before the spot series uses the PAX Gold token; news stress comes from GDELT tone and link keywords.
- Forecasts project stress levels, not prices. Nothing here is investment advice.

Licence of data belongs to each provider; see the Sources page for attribution terms.
