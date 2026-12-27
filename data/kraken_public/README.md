# Kraken public measurement dataset

Run from the repository root on a network-connected machine:

```bash
python tools/collect_kraken_public.py --pairs XBTUSD,ETHUSD,SOLUSD --intervals 60,1440 --out data/kraken_public
python tools/analyze_kraken_public.py --data data/kraken_public
```

This uses only Kraken Spot public `Ticker` and `OHLC` GET endpoints. It accepts no API keys, does not call private/account/trading endpoints, and does not place orders. The collector stores raw-derived normalized candle CSVs, ticker snapshots, a manifest, and SHA-256 checksums. It intentionally excludes the still-forming OHLC candle. Hourly data covers up to about 30 days and daily data up to about 720 days, subject to market listing history. Kraken documents these endpoint limits and the public/no-auth nature of the data: https://docs.kraken.com/exchange/guides/general/historical-data

`measurements.json` contains descriptive close-to-close log-return statistics, annualized realized volatility (24/7 bar assumption), historical tail loss, close-to-close max drawdown, intrabar range, volume, and daily cross-asset return correlations. These are measurements, not forecasts, a strategy backtest, or evidence of net profitability. The folder contains no fabricated market observations; the dataset is created only after a successful live public API collection.
