#!/usr/bin/env python3
"""Collect Kraken Spot public OHLC candles and ticker snapshots. No credentials, no writes."""
from __future__ import annotations
import argparse, csv, hashlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://api.kraken.com/0/public/"
USER_AGENT = "TA-1-AEGIS-7-public-research/0.5.1"
PAIRS = {"XBTUSD": "BTC", "ETHUSD": "ETH", "SOLUSD": "SOL"}
INTERVALS = {"60": "1h", "1440": "1d"}
CANDLE_FIELDS = ["timestamp", "open", "high", "low", "close", "vwap", "volume", "trades"]

def get_json(endpoint: str, params: dict[str, str], timeout: float = 20.0) -> dict:
    if endpoint not in {"OHLC", "Ticker", "Depth"}:
        raise ValueError("endpoint not on public read-only allowlist")
    req = Request(BASE + endpoint + "?" + urlencode(params), headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as r:
        payload = json.loads(r.read().decode("utf-8"))
    if payload.get("error"):
        raise RuntimeError("Kraken API error: " + "; ".join(payload["error"]))
    return payload["result"]

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()

def collect(out: Path, pairs: list[str], intervals: list[str], delay: float) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"schema": "ta1.kraken.public.ohlcv.v1", "source": "Kraken Spot public REST", "authenticated": False,
      "credentials_used": False, "private_endpoints_used": False, "order_endpoints_used": False,
      "collected_at_utc": datetime.now(timezone.utc).isoformat(), "pairs": {}, "limitations": [
      "OHLC returns at most 720 completed candles plus a current incomplete candle; incomplete candle excluded.",
      "OHLC history is a rolling window, not full listing history.", "This is Spot market data, not Kraken Futures data."]}
    for pair in pairs:
        if pair not in PAIRS: raise ValueError(f"unsupported configured pair: {pair}")
        label = PAIRS[pair]
        manifest["pairs"][pair] = {"label": label, "intervals": {}}
        ticker = get_json("Ticker", {"pair": pair})
        tkey, t = next(iter(ticker.items()))
        ticker_doc = {"collected_at_utc": datetime.now(timezone.utc).isoformat(), "pair_key": tkey,
          "bid": float(t["b"][0]), "ask": float(t["a"][0]), "last": float(t["c"][0]),
          "volume_24h_base": float(t["v"][1]), "open_24h": float(t["o"]),
          "high_24h": float(t["h"][1]), "low_24h": float(t["l"][1]),
          "spread_abs": float(t["a"][0])-float(t["b"][0]),
          "spread_bps": (float(t["a"][0])-float(t["b"][0]))/((float(t["a"][0])+float(t["b"][0]))/2)*10000}
        tp = out / f"{label.lower()}_ticker.json"
        tp.write_text(json.dumps(ticker_doc, indent=2) + "\n")
        manifest["pairs"][pair]["ticker"] = {"file": tp.name, "sha256": sha256(tp)}
        for interval in intervals:
            result = get_json("OHLC", {"pair": pair, "interval": interval})
            last_complete = int(result.pop("last"))
            key, rows = next(iter(result.items()))
            completed = [r for r in rows if int(r[0]) <= last_complete]
            completed.sort(key=lambda r: int(r[0]))
            if not completed: raise RuntimeError(f"no completed candles for {pair}/{interval}")
            cp = out / f"{label.lower()}_{INTERVALS[interval]}.csv"
            with cp.open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=CANDLE_FIELDS); w.writeheader()
                for r in completed:
                    w.writerow(dict(zip(CANDLE_FIELDS, [int(r[0]), *[float(x) for x in r[1:7]], int(r[7])])))
            manifest["pairs"][pair]["intervals"][INTERVALS[interval]] = {
              "file": cp.name, "pair_key": key, "rows": len(completed), "first_timestamp": int(completed[0][0]),
              "last_timestamp": int(completed[-1][0]), "excluded_incomplete_candle": len(rows)-len(completed),
              "sha256": sha256(cp)}
            time.sleep(delay)
    mp = out / "manifest.json"
    mp.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="data/kraken_public")
    p.add_argument("--pairs", default="XBTUSD,ETHUSD,SOLUSD")
    p.add_argument("--intervals", default="60,1440", help="Kraken minute intervals; default hourly and daily")
    p.add_argument("--delay", type=float, default=1.1, help="polite delay between OHLC requests")
    a = p.parse_args()
    pairs, intervals = a.pairs.split(","), a.intervals.split(",")
    if a.delay < 1.0: p.error("delay must be at least 1 second")
    if any(x not in INTERVALS for x in intervals): p.error("intervals must be 60 and/or 1440")
    try:
        m = collect(Path(a.out), pairs, intervals, a.delay)
    except Exception as e:
        print(f"COLLECTION FAILED: {e}", file=sys.stderr); return 2
    print(json.dumps({"status":"COLLECTED", "pairs":list(m["pairs"]), "out":str(Path(a.out))}, indent=2))
    return 0
if __name__ == "__main__": raise SystemExit(main())
