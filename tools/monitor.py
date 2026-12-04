#!/usr/bin/env python3
"""Public-market monitor for BTC, ETH and SOL. No exchange account or API key required."""
import json, math, os, time, urllib.request, urllib.error
from datetime import datetime, timezone

BASES = ["https://data-api.binance.vision", "https://api.binance.com"]
ASSETS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
FRAMES = {"1h": 0.20, "4h": 0.40, "1d": 0.40}
OUT = "monitor-state.json"

def get_json(path):
    last = None
    for base in BASES:
        try:
            req = urllib.request.Request(base + path, headers={"User-Agent": "IndicatorMonitor/2.0"})
            with urllib.request.urlopen(req, timeout=18) as res:
                return json.loads(res.read().decode("utf-8"))
        except Exception as exc:
            last = exc
    raise RuntimeError("Binance data unavailable: " + str(last))

def ema(values, period):
    if not values: return []
    alpha = 2.0 / (period + 1)
    out, prev = [], values[0]
    for value in values:
        prev = value if not out else alpha * value + (1-alpha) * prev
        out.append(prev)
    return out

def sma(values, period):
    return [sum(values[i-period+1:i+1])/period if i >= period-1 else None for i in range(len(values))]

def rsi(values, period=14):
    if len(values) <= period: return None
    gains, losses = [], []
    for i in range(1, len(values)):
        d = values[i]-values[i-1]
        gains.append(max(d, 0)); losses.append(max(-d, 0))
    ag = sum(gains[:period])/period
    al = sum(losses[:period])/period
    for i in range(period, len(gains)):
        ag = (ag*(period-1)+gains[i])/period
        al = (al*(period-1)+losses[i])/period
    if al == 0: return 100.0
    return 100 - 100/(1+ag/al)

def atr(candles, period=14):
    trs=[]
    for i,c in enumerate(candles):
        prev = candles[i-1][4] if i else c[1]
        trs.append(max(c[2]-c[3], abs(c[2]-prev), abs(c[3]-prev)))
    if len(trs) < period: return None
    value=sum(trs[:period])/period
    for tr in trs[period:]: value=(value*(period-1)+tr)/period
    return value

def frame_analysis(symbol, interval):
    raw=get_json("/api/v3/klines?symbol="+symbol+"&interval="+interval+"&limit=260")
    # Exclude the currently forming candle: scores are based on closed candles only.
    raw=raw[:-1]
    candles=[{"time":int(x[0]//1000),"open":float(x[1]),"high":float(x[2]),"low":float(x[3]),"close":float(x[4]),"volume":float(x[5])} for x in raw]
    closes=[c["close"] for c in candles]
    e12,e21=ema(closes,12),ema(closes,21)
    e26=ema(closes,26)
    macd=[a-b for a,b in zip(e12,e26)]
    sig=ema(macd,9)
    hist=macd[-1]-sig[-1]
    s200=sma(closes,200)[-1]
    r=rsi(closes)
    price=closes[-1]
    # A bounded technical score, not a probability or a forecast.
    points=[]
    points.append(1 if e12[-1] > e21[-1] else -1)
    points.append(1 if price > e21[-1] else -1)
    if s200 is not None: points.append(1 if price > s200 else -1)
    points.append(1 if hist > 0 else -1)
    if r is not None:
        points.append(1 if 52 <= r <= 68 else (-1 if r < 42 or r > 78 else 0))
    raw_score=50 + (sum(points)/len(points))*50
    return {
      "interval":interval,"price":price,"ema12":e12[-1],"ema21":e21[-1],"sma200":s200,
      "rsi14":r,"macdHist":hist,"atr14":atr(raw),"score":round(raw_score),
      "trend":"Bullish" if raw_score >= 60 else ("Bearish" if raw_score <= 40 else "Mixed"),
      "candles":[{"time":c["time"],"close":c["close"]} for c in candles[-100:]]
    }

def build_asset(name, symbol):
    frames={tf:frame_analysis(symbol,tf) for tf in FRAMES}
    score=round(sum(frames[tf]["score"]*weight for tf,weight in FRAMES.items()))
    price=frames["1h"]["price"]
    day=get_json("/api/v3/ticker/24hr?symbol="+symbol)
    change=float(day.get("priceChangePercent",0))
    direction="buy" if score>=65 else ("sell" if score<=35 else "neutral")
    strength=("Strong buy" if score>=80 else "Buy setup" if score>=65 else "Strong sell" if score<=20 else "Sell setup" if score<=35 else "Wait")
    atr_value=frames["4h"]["atr14"] or price*0.015
    risk=1.5*atr_value
    if direction=="buy":
        stop=price-risk; targets=[price+risk*1.5,price+risk*2.5]
    elif direction=="sell":
        stop=price+risk; targets=[price-risk*1.5,price-risk*2.5]
    else:
        stop=None; targets=[]
    reasons=[]
    for tf in ("1d","4h","1h"):
        f=frames[tf]
        reasons.append(tf+": "+f["trend"]+" trend; RSI "+(str(round(f["rsi14"],1)) if f["rsi14"] is not None else "n/a"))
    return {
      "name":name,"symbol":symbol,"price":price,"change24h":change,"score":score,
      "signal":strength,"direction":direction,"frames":frames,"entry":price,
      "stop":stop,"targets":targets,"riskUnit":risk,"reasons":reasons
    }

def main():
    assets={}
    errors={}
    for name,symbol in ASSETS.items():
        try: assets[name]=build_asset(name,symbol)
        except Exception as exc: errors[name]=str(exc)
    state={
      "schema":2,"updatedAt":datetime.now(timezone.utc).isoformat(),
      "monitor":"GitHub Actions scheduled scan (5-minute cadence)",
      "assets":assets,"errors":errors,
      "disclaimer":"Scores are rule-based technical summaries, not probabilities or guarantees. Signals are decision support, not instructions to trade."
    }
    with open(OUT,"w",encoding="utf-8") as f: json.dump(state,f,separators=(",",":"))
    print("Updated",len(assets),"assets; errors:",errors)

if __name__=="__main__": main()
