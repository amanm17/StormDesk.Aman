// Shapes of the static JSON the pipeline writes to public/data/.

export type Mode = 'clean' | 'dense';
export type View = 'dashboard' | 'globe' | 'trade' | 'scenario' | 'charts';
export type Page = 'workbench' | 'guide' | 'sources';

export type Backtest = {
  days: number; since?: string; mae_model: number; mae_no_change: number;
  pinball_model?: number; pinball_no_change_band?: number; coverage_80_raw?: number; coverage_80?: number;
  dm_stat?: number | null; dm_p?: number | null;
};
export type ForecastBand = {
  mean: number; low: number; high: number; weather: string; horizon_days?: number;
  quantiles?: Record<string, number>; p_storm?: number; backtest?: Backtest;
};
export type Forecast = {
  available: boolean;
  current?: number;
  method?: string;
  '1w'?: ForecastBand;
  '2w'?: ForecastBand;
  '1m'?: ForecastBand;
  direction?: 'worsening' | 'easing' | 'steady';
  backtest?: Backtest;
};

export type AssetClass = {
  key: string;
  title: string;
  score: number;
  weather: string;
  confidence: number;
  weight_in_global: number;
  core?: boolean;
  share_of_index?: number | null;
  driver: string;
  source: string;
  delta_5d: number | null;
  series: (number | null)[];
  members: { key: string; label: string; stress: number | null }[];
  forecast: Forecast | null;
};

export type Indicator = {
  key: string;
  label: string;
  asset_class: string;
  available: boolean;
  role?: 'core' | 'side' | 'benchmark' | 'outlook';
  source?: string;
  source_id?: string;
  direction?: 'up' | 'down' | 'abs';
  transform?: 'pct' | 'diff';
  unit?: string;
  freq?: string;
  weight?: number;
  note?: string;
  date?: string;
  value?: number;
  display?: string;
  change_1d?: number | null;
  change_20d?: number | null;
  z?: number | null;
  P?: number | null;
  M?: number | null;
  V?: number | null;
  C?: number | null;
  N?: number | null;
  level_percentile?: number | null;
  stress?: number | null;
  stress_5d_ago?: number | null;
  weather?: string;
  confidence?: number;
  freshness?: number;
  age_days?: number | null;
  reliability?: number;
  completeness?: number;
  fetch?: string;
  values?: (number | null)[];
  value_dates?: string[];
  stress_series?: (number | null)[];
};

export type Alert = { severity: 'high' | 'medium' | 'low'; category: string; date: string; text: string; key?: string | null };

export type ScenarioStep = { shock: number; global: number; global_stressed?: number; classes: Record<string, number> };
export type Scenario = { id: string; label: string; unit: string; note: string; driver?: string; base_global: number; steps: ScenarioStep[] };
export type Replay = {
  id: string; label: string; start: string; end: string; global_then: number | null; global_if_today: number;
  classes: Record<string, number>; markets: number;
};
export type Scenarios = { grids: Scenario[]; replays: Replay[]; method: string };

export type EventItem = {
  date: string; region: string; source: string; event: string; importance: number;
  days_until: number; event_pressure: number; weather: string;
};
export type EventRisk = {
  generated_at: string; source: string; reviewed_on: string; calendar_sources: Record<string, string>;
  event_risk_score: number; event_weather: string; top_events: EventItem[]; all_upcoming_events: EventItem[];
  needs_update: boolean; model_note: string;
};

export type TapeItem = {
  key: string; label: string; value: number; display: string; change: number | null; change_unit: string;
  date: string; source: string; weather: string; direction?: 'up' | 'down' | 'abs';
};

export type WeatherBand = { low: number; high: number; label: string; meaning: string };

export type Snapshot = {
  schema_version: string;
  generated_at: string;
  as_of: string;
  product: { name: string; byline: string; full_name: string };
  global: {
    score: number; weather: string; band_raw?: string; confidence: number; ciss: number; systemic_share: number; breadth: number;
    delta_5d: number; delta_20d: number; dominant: { key: string; title: string; score: number; share?: number };
    percentile: number; history_start: string; percentile_since_2015: number;
  };
  regime: {
    name: string; why: string; since?: string; driver?: string; driver_why?: string; note?: string;
    probabilities?: Record<string, number>;
    states?: Record<string, { mean_ciss: number; mean_percentile: number; sd: number; share_of_weeks: number }>;
  };
  validation?: {
    benchmarks: Record<string, { name: string; weeks: number; since: string; pearson: number; spearman: number }>;
    episodes: { label: string; start: string; end: string; peak: number; peak_date: string; band: string }[];
    share_of_days: Record<string, number>; median_score: number;
  };
  forecast: Forecast;
  correlation: { avg_abs_corr: number; percentile: number; series: (number | null)[] };
  scores: Record<string, number | null>;
  asset_classes: AssetClass[];
  indicators: Indicator[];
  market_tape: TapeItem[];
  alerts: Alert[];
  history: {
    dates: string[]; global: (number | null)[]; classes: Record<string, (number | null)[]>;
    correlation: (number | null)[]; regimes: { date: string; regime: string }[];
  };
  long_history: { dates: string[]; global: number[]; stlfsi?: (number | null)[]; nfci?: (number | null)[]; regime?: (string | null)[] };
  scenarios: Scenarios;
  event_risk: EventRisk;
  source_status: Record<string, unknown>;
  methodology: {
    version: string; indicator_formula: string; global_formula: string; band_percentiles: Record<string, string>;
    hysteresis_points: number; core_segments: string[]; confidence_formula: string;
    source_reliability: Record<string, number>; weather_bands: WeatherBand[]; history_from: string;
  };
};

export type Country = {
  iso2?: string; iso3: string; name: string; capital?: string | null; lat: number; lng: number;
  region?: string; subregion?: string; population?: number; flag?: string;
  stress: number; weather: string; confidence: number; confidence_label: string;
  components: {
    fundamentals: number | null; fast: number | null; exposure: number | null; currency: number | null; news: number | null;
    block_external?: number; block_fiscal?: number; block_credit?: number; block_macro?: number;
  };
  indicators?: Record<string, { value: number; year: string; source?: string }>;
  data_quality: 'ok' | 'thin';
  currency?: string | null;
  news?: { score: number; tone_7d: number; conflict_7d: number; events_7d: number } | null;
  drivers: string[];
  source: string;
};
export type CountryPayload = { generated_at: string; source: string; note: string; weights: Record<string, number>; countries: Country[] };

export type Corridor = {
  id: string; from: string; to: string; commodity: string; commodity_class: string; rationale: string; hs_codes: string | null;
  from_name: string; to_name: string; from_lat: number; from_lng: number; to_lat: number; to_lng: number;
  origin_stress: number; destination_stress: number; channel_stress: number; dependency: number;
  exposure?: number; hazard?: number;
  bilateral?: { score: number; goldstein_30d: number; coercion_pct_30d: number; events_30d: number; basis: string } | null;
  trade_value_usd: number | null; trade_year: number | null; share_of_importer_imports: number | null;
  stress: number; weather: string; confidence: number; drivers: string[]; model: string;
};
export type CorridorPayload = { generated_at: string; source: string; note: string; corridor_count: number; trade_score: number | null; corridors: Corridor[] };

export type HealthSource = {
  key: string; label: string; url?: string; cadence?: string; status: string; health: string; confidence: number;
  fetched_at?: string; latest_observation?: string | null; oldest_age_days?: number | null;
  series_live: number; series_cached: number; series_failed: number; note: string; errors: string[]; layer_type: string;
};
export type HealthPayload = {
  generated_at: string;
  summary: { live_count: number; proxy_or_partial_count: number; blocked_or_missing_count: number; average_confidence: number; overall_health: string };
  sources: HealthSource[];
  legend: Record<string, string>;
};

export type RefreshStatus = {
  last_attempt: string;
  last_outcome: 'success' | 'failure' | 'cancelled' | string;
  last_success: string | null;
  consecutive_failures: number;
  run_url: string | null;
  expected_interval_hours: number;
  degraded_sources: string[];
};
