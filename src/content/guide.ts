// Guide chapter index (used by the Guide page and search).
export const GUIDE_CHAPTERS = [
  { id: 'weather', title: 'The weather scale', tags: 'bands clear cloudy rain storm watch severe hurricane metaphor' },
  { id: 'score', title: 'Indicator stress score', tags: 'rank empirical cdf drawdown cmax realised volatility level direction formula P M V' },
  { id: 'classes', title: 'Segments', tags: 'weights members funding bonds credit equities fx commodities crypto news core side benchmark' },
  { id: 'global', title: 'Global index', tags: 'CISS correlation systemic percentile backtest episodes STLFSI NFCI validation' },
  { id: 'confidence', title: 'Confidence', tags: 'freshness reliability completeness fetch thin data' },
  { id: 'outlook', title: 'Outlook', tags: 'forecast quantile regression conformal band backtest diebold mariano next week month' },
  { id: 'regime', title: 'Regimes', tags: 'markov switching hamilton calm elevated high stress risk-off liquidity squeeze' },
  { id: 'alerts', title: 'Alerts', tags: 'rules sigma hysteresis persistence band change outlook odds' },
  { id: 'countries', title: 'Country weather', tags: 'fundamentals imf vulnerability reserves debt fiscal credit gap bis exposure currency news thin data' },
  { id: 'corridors', title: 'Trade corridors', tags: 'exposure hazard goldstein bilateral sanctions comtrade trade index' },
  { id: 'scenarios', title: 'Scenario Lab', tags: 'shock covariance conditional stressed episodes replay stress test' },
  { id: 'events', title: 'Event pressure', tags: 'calendar fomc ecb boe boj rbi decay scraper' },
  { id: 'data', title: 'Data, proxies and refresh', tags: 'sources health status refresh failure banner gold spot gdelt tape colours schedule light after dark terminator' },
] as const;
