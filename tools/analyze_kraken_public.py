#!/usr/bin/env python3
"""Compute descriptive return/risk measurements from collected Kraken OHLC CSVs."""
from __future__ import annotations
import argparse, csv, json, math, statistics
from datetime import datetime, timezone
from pathlib import Path

PER_YEAR = {"1h": 365.25*24, "1d": 365.25}
def load(path: Path):
    with path.open(newline="") as f: rows=list(csv.DictReader(f))
    rows.sort(key=lambda r:int(r["timestamp"]))
    return rows

def metrics(rows, interval):
    closes=[float(r["close"]) for r in rows]
    highs=[float(r["high"]) for r in rows]; lows=[float(r["low"]) for r in rows]
    volumes=[float(r["volume"]) for r in rows]
    rets=[math.log(closes[i]/closes[i-1]) for i in range(1,len(closes)) if closes[i]>0 and closes[i-1]>0]
    if len(rets)<2: raise ValueError("at least three positive close observations required")
    n=len(rets); mu=statistics.mean(rets); sd=statistics.stdev(rets)
    sorted_r=sorted(rets)
    def quantile(q):
        x=(n-1)*q; lo=int(x); hi=min(lo+1,n-1); return sorted_r[lo]+(sorted_r[hi]-sorted_r[lo])*(x-lo)
    wealth=1.0; peak=1.0; maxdd=0.0
    for r in rets:
        wealth*=math.exp(r); peak=max(peak,wealth); maxdd=min(maxdd,wealth/peak-1)
    bars=PER_YEAR[interval]
    # Close-to-close return stats; annualization assumes evenly spaced bars.
    return {"bars":len(rows), "returns":n, "start_utc":datetime.fromtimestamp(int(rows[0]["timestamp"]),timezone.utc).isoformat(),
      "end_utc":datetime.fromtimestamp(int(rows[-1]["timestamp"]),timezone.utc).isoformat(),
      "first_close":closes[0], "last_close":closes[-1], "sample_total_return":math.exp(sum(rets))-1,
      "mean_log_return_per_bar":mu, "median_log_return_per_bar":statistics.median(rets),
      "volatility_per_bar_sample":sd, "annualized_volatility":sd*math.sqrt(bars),
      "annualized_geometric_return_estimate":math.exp(mu*bars)-1,
      "return_quantiles_log": {"p01":quantile(.01),"p05":quantile(.05),"p50":quantile(.50),"p95":quantile(.95),"p99":quantile(.99)},
      "historical_var_95_log_loss":-quantile(.05), "historical_expected_shortfall_95_log_loss":-statistics.mean([x for x in rets if x<=quantile(.05)]),
      "max_drawdown_close_to_close":maxdd, "mean_intrabar_range_pct":statistics.mean([(h-l)/c for h,l,c in zip(highs,lows,closes) if c>0]),
      "mean_volume_base_per_bar":statistics.mean(volumes), "zero_volume_bars":sum(v==0 for v in volumes),
      "annualization_assumption":"constant 24/7 bars; descriptive only; not a forecast"}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--data",default="data/kraken_public"); p.add_argument("--out",default="data/kraken_public/measurements.json")
    a=p.parse_args(); root=Path(a.data); results={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"source":"Kraken public Spot OHLC","status":"DESCRIPTIVE_NOT_A_STRATEGY_BACKTEST","assets":{}}
    for file in sorted(root.glob("*_*.csv")):
        stem=file.stem; asset,interval=stem.rsplit("_",1)
        if interval not in PER_YEAR: continue
        results["assets"].setdefault(asset.upper(),{})[interval]=metrics(load(file),interval)
    if not results["assets"]: raise SystemExit("No candle CSVs found. Run collect_kraken_public.py first.")
    # Cross-asset daily return correlations aligned on common timestamps.
    daily={asset:{int(r["timestamp"]):math.log(float(r["close"])) for r in load(root/f"{asset.lower()}_1d.csv")} for asset in results["assets"] if (root/f"{asset.lower()}_1d.csv").exists()}
    corr={}
    names=sorted(daily)
    for i,x in enumerate(names):
      for y in names[i+1:]:
        common=sorted(set(daily[x])&set(daily[y])); rx=[daily[x][t]-daily[x_prev] for t,x_prev in zip(common[1:],common[:-1])]; ry=[daily[y][t]-daily[y_prev] for t,y_prev in zip(common[1:],common[:-1])]
        if len(rx)>2:
          mx,my=statistics.mean(rx),statistics.mean(ry); den=math.sqrt(sum((v-mx)**2 for v in rx)*sum((v-my)**2 for v in ry))
          corr[f"{x}/{y}"]=sum((u-mx)*(v-my) for u,v in zip(rx,ry))/den if den else None
    results["daily_return_correlations"]=corr
    out=Path(a.out); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(results,indent=2)+"\n")
    print(json.dumps({"status":"ANALYZED","assets":list(results["assets"]),"output":str(out)},indent=2))
if __name__=="__main__": main()
