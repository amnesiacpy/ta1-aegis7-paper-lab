# TA-1 AEGIS-7 v0.5.1 — Kraken public market measurement run

**Run date:** 2026-12-26 (UTC)  
**Scope:** Kraken Spot public market data only; unauthenticated; read-only.  
**Result:** collector and analytics implemented and tested; live collection blocked by this execution environment's DNS/network restriction.

## What is implemented

- `tools/collect_kraken_public.py`: calls only the Kraken public `Ticker` and `OHLC` GET endpoints for XBTUSD, ETHUSD and SOLUSD. It accepts no API key or secret, has an endpoint allowlist, uses a polite delay, excludes the unfinished OHLC candle, and writes normalized hourly/daily CSVs, ticker snapshots, UTC coverage metadata and SHA-256 hashes.
- `tools/analyze_kraken_public.py`: calculates close-to-close log returns, sample volatility per bar, 24/7 annualized realized volatility, annualized geometric return estimate, empirical return quantiles, historical 95% tail loss and expected shortfall, close-to-close maximum drawdown, intrabar range, mean base volume, zero-volume bars and daily cross-asset return correlations.
- `data/kraken_public/README.md`: run instructions, data scope and interpretation limits.

## Collection attempt and evidence boundary

A direct request to `https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=60` failed at DNS resolution (`Could not resolve host: api.kraken.com`). Therefore **zero live Kraken candles or ticker observations were collected in this runtime**. No market values have been synthesized or inferred, and no volatility/return estimates are reported as observed results. The dataset folder intentionally contains instructions only until a successful collection occurs.

## Kraken source constraints

Kraken states that its public REST market-data endpoints require no authentication. The Spot OHLC endpoint provides up to 720 completed candles plus the currently forming candle; the collector excludes the forming candle. Kraken's historical OHLCVT files provide longer market history, but are a separate bulk-download workflow. References:

- https://docs.kraken.com/exchange/guides/general/historical-data
- https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data

## Reproduce on a network-connected machine

```bash
python tools/collect_kraken_public.py --pairs XBTUSD,ETHUSD,SOLUSD --intervals 60,1440 --out data/kraken_public
python tools/analyze_kraken_public.py --data data/kraken_public
```

Expected outputs include `btc_1h.csv`, `btc_1d.csv` (and corresponding ETH/SOL files), ticker JSON snapshots, `manifest.json`, and `measurements.json`. Hourly history is limited to roughly 30 days and daily history to roughly 720 days by the REST OHLC rolling window, subject to listing history. For older data, use Kraken's published OHLCVT archives.

## Validation performed here

- Full offline test suite: **193 passed**.
- `python -m ta1 --version`: `0.5.1`.
- `python -m ta1 doctor`: `ok=true`, static deployment, live trading disabled, derivatives disabled, no private modules present.
- Two new tests cover incomplete-candle exclusion and return/volatility calculations using mocked deterministic fixtures. Mock data is test-only and is not included as a market dataset.

## Interpretation

These measurements are descriptive diagnostics, not a strategy backtest, forecast, or profitability claim. Annualization assumes continuous 24/7 bars. Missing intervals, market microstructure, spread, fees, slippage, funding (not applicable to Spot candles), survivorship/listing history and regime shifts must be addressed before using the data in a strategy evaluation. Correlation calculations use timestamp intersections and close-to-close daily returns.
