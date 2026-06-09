#!/usr/bin/env python3
"""Liquidity Grab v3 — 去重+超时出场"""
import time, requests
from datetime import datetime

URL = "https://fapi.binance.com"
INST = "ETHUSDT"

def fetch(i, n):
    a = []; e = None; r = n
    while r > 0:
        b = min(r, 1000)
        u = f"{URL}/fapi/v1/klines?symbol={INST}&interval={i}&limit={b}"
        if e: u += f"&endTime={e}"
        for _ in range(3):
            try:
                d = requests.get(u, timeout=15).json()
                if not d: r = 0; break
                bars = [{"ts": k[0]/1000, "o": float(k[1]), "h": float(k[2]),
                         "l": float(k[3]), "c": float(k[4])} for k in d]
                a = bars + a; e = int(d[0][0]) - 1; r -= len(bars)
                break
            except: time.sleep(0.3)
        else: break
    return a

print("Fetching data...")
k5 = fetch("5m", 8640)
k1h = fetch("1h", 720)
print(f"5m: {len(k5)} | 1H: {len(k1h)}")

def h1_dir(ts):
    recent = [k for k in k1h if k["ts"] <= ts]
    if len(recent) < 24: return "CHOP"
    m = len(recent) // 2
    h1, h2 = max(k["h"] for k in recent[:m]), max(k["h"] for k in recent[m:])
    l1, l2 = min(k["l"] for k in recent[:m]), min(k["l"] for k in recent[m:])
    if h2 > h1 and l2 > l1: return "BULL"
    if h2 < h1 and l2 < l1: return "BEAR"
    return "CHOP"

def targets(k, idx):
    if idx < 40: return [], []
    w = k[idx-40:idx-3]
    hi = sorted(set(round(c["h"], 1) for c in w), reverse=True)[:3]
    lo = sorted(set(round(c["l"], 1) for c in w))[:3]
    return lo, hi

trades = []
balance = 100.0
daily_trades = 0; daily_date = ""
used = set()

i = 80
while i < len(k5) - 50:
    now = k5[i]; ts = now["ts"]; p = now["c"]
    
    day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    if day != daily_date:
        daily_date = day; daily_trades = 0; used.clear()
    
    if daily_trades >= 5: i += 1; continue
    
    h1 = h1_dir(ts)
    if h1 == "CHOP": i += 1; continue
    
    lo, hi = targets(k5, i)
    hunted = False; target = 0; side = ""
    
    if h1 == "BULL":
        for t in lo:
            if abs(p - t) / t < 0.005 and t not in used:
                hunted = True; target = t; side = "LONG"; break
    else:
        for t in hi:
            if abs(p - t) / t < 0.005 and t not in used:
                hunted = True; target = t; side = "SHORT"; break
    
    if not hunted: i += 1; continue
    used.add(target)
    
    # Wait for wick + recovery (max 5 candles)
    wick = p; recovered = False; rj = -1
    for j in range(1, 6):
        if i + j >= len(k5): break
        c = k5[i + j]
        if side == "LONG":
            if c["l"] < wick: wick = c["l"]
            if wick < target and c["c"] > target:
                recovered = True; rj = j; break
        else:
            if c["h"] > wick: wick = c["h"]
            if wick > target and c["c"] < target:
                recovered = True; rj = j; break
    
    if not recovered: i += 1; continue
    
    # Entry
    entry_p = k5[i + rj]["c"]
    if side == "LONG":
        sl_p = wick * 0.998
        risk = entry_p - sl_p
        tp_p = entry_p + risk * 2
    else:
        sl_p = wick * 1.002
        risk = sl_p - entry_p
        tp_p = entry_p - risk * 2
    
    # Walk forward: SL/TP/Timeout(4h=48 bars)
    exit_p = 0; reason = "TIMEOUT"
    for j in range(rj + 1, rj + 49):
        if i + j >= len(k5): exit_p = k5[-1]["c"]; break
        c = k5[i + j]
        exit_p = c["c"]
        if side == "LONG":
            if c["l"] <= sl_p: exit_p = sl_p; reason = "SL"; break
            if c["h"] >= tp_p: exit_p = tp_p; reason = "TP"; break
        else:
            if c["h"] >= sl_p: exit_p = sl_p; reason = "SL"; break
            if c["l"] <= tp_p: exit_p = tp_p; reason = "TP"; break
    
    if exit_p == 0: exit_p = entry_p  # fallback
    
    # PnL
    pnl_pct = ((exit_p/entry_p-1)*100) if side == "LONG" else ((1-exit_p/entry_p)*100)
    
    risk_amt = balance * 0.02
    ru = abs(entry_p - sl_p)
    sz = risk_amt / ru if ru > 0 else 0.01
    pd = sz * abs(entry_p - exit_p)
    if pnl_pct < -0.01: pd = -pd
    balance += pd
    daily_trades += 1
    
    trades.append({
        "ts": datetime.fromtimestamp(ts).strftime("%m-%d %H:%M"),
        "side": side, "target": round(target, 1), "wick": round(wick, 1),
        "entry": round(entry_p, 1), "exit": round(exit_p, 1),
        "sl": round(sl_p, 1), "tp": round(tp_p, 1),
        "pnl%": round(pnl_pct, 2), "pnl$": round(pd, 2),
        "reason": reason, "bars": rj, "h1": h1, "bal": round(balance, 2)
    })
    
    # 📌 去重: 跳过后面的N根K线, 避免重复抓同一个插针
    i += rj + 50

# Results
print(f"\n{'='*85}")
print(f"LIQUIDITY GRAB v3 — 去重 + 超时出场")
print(f"{'='*85}")
print(f"{'#':>3} {'time':<14} {'1H':<5} {'side':<6} {'target':>8} {'wick':>8} {'entry':>8} {'exit':>8} {'PnL%':>8} {'reason':<8}")
print("-"*85)

wins = tps = sls = tos = 0
for i, t in enumerate(trades, 1):
    w = t["pnl%"] > 0
    if w: wins += 1
    if t["reason"] == "TP": tps += 1
    elif t["reason"] == "SL": sls += 1
    else: tos += 1
    tag = "+" if w else ("~" if abs(t["pnl%"]) < 0.05 else "-")
    print(f"{i:>3} {t['ts']:<14} {t['h1']:<5} {t['side']:<6} {t['target']:>8.1f} "
          f"{t['wick']:>8.1f} {t['entry']:>8.1f} {t['exit']:>8.1f} "
          f"{t['pnl%']:>+7.2f}% {t['reason']:<8} {tag}")

if trades:
    total = sum(t["pnl%"] for t in trades)
    wr = wins/len(trades)*100
    tw = sum(t["pnl%"] for t in trades if t["pnl%"]>0)/max(wins,1)
    tl = sum(t["pnl%"] for t in trades if t["pnl%"]<0)/max(len(trades)-wins,1)
    total_dollar = sum(t["pnl$"] for t in trades)
    
    print(f"\n{'='*50}")
    print(f"Total: {len(trades)} unique trades | Win: {wins}/{len(trades)}={wr:.0f}%")
    print(f"PnL%: {total:+.1f}% | AvgWin: {tw:+.2f}% | AvgLoss: {tl:+.2f}%")
    print(f"Balance: ${balance:.2f} (+${balance-100:.2f})")
    print(f"TP: {tps} | SL: {sls} | TIMEOUT: {tos}")
    
    bull = [t for t in trades if t["h1"]=="BULL"]
    bear = [t for t in trades if t["h1"]=="BEAR"]
    if bull:
        bw = sum(1 for t in bull if t["pnl%"]>0)
        print(f"\nBULL(LONG):  {len(bull)} trades win={bw}/{len(bull)} PnL%={sum(t['pnl%'] for t in bull):+.1f}%")
    if bear:
        sw = sum(1 for t in bear if t["pnl%"]>0)
        print(f"BEAR(SHORT): {len(bear)} trades win={sw}/{len(bear)} PnL%={sum(t['pnl%'] for t in bear):+.1f}%")
    
    may = [t for t in trades if "05-" in t["ts"]]
    jun = [t for t in trades if "06-" in t["ts"]]
    if may: print(f"\nMay: {len(may)}t win={sum(1 for t in may if t['pnl%']>0)}/{len(may)} PnL={sum(t['pnl%'] for t in may):+.1f}%")
    if jun: print(f"Jun: {len(jun)}t win={sum(1 for t in jun if t['pnl%']>0)}/{len(jun)} PnL={sum(t['pnl%'] for t in jun):+.1f}%")
else:
    print("\nNo trades found.")
