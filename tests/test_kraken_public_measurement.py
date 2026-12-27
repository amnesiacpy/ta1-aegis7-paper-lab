import csv, json
from pathlib import Path
from tools.collect_kraken_public import collect
from tools.analyze_kraken_public import metrics

def test_collector_excludes_current_incomplete_candle(tmp_path, monkeypatch):
    calls=[]
    def fake(endpoint, params, timeout=20):
        calls.append(endpoint)
        if endpoint=="Ticker": return {"XXBTZUSD":{"b":["99"],"a":["101"],"c":["100"],"v":["1","2"],"o":"95","h":["105","106"],"l":["90","89"]}}
        return {"XXBTZUSD":[[100,"10","12","9","11","10.5","5",7],[160,"11","13","10","12","11.5","6",8],[220,"12","14","11","13","12.5","7",9]],"last":160}
    monkeypatch.setattr("tools.collect_kraken_public.get_json",fake)
    m=collect(tmp_path,["XBTUSD"],["60"],1.0)
    rows=list(csv.DictReader((tmp_path/"btc_1h.csv").open()))
    assert len(rows)==2 and int(rows[-1]["timestamp"])==160
    assert m["pairs"]["XBTUSD"]["intervals"]["1h"]["excluded_incomplete_candle"]==1
    assert "Ticker" in calls and "OHLC" in calls

def test_metrics_calculates_return_and_volatility():
    rows=[{"timestamp":str(i*86400),"close":str(c),"high":str(c*1.02),"low":str(c*.98),"volume":"10"} for i,c in enumerate([100,101,99,102,104])]
    m=metrics(rows,"1d")
    assert m["bars"]==5 and m["returns"]==4
    assert m["sample_total_return"]>0
    assert m["annualized_volatility"]>0
