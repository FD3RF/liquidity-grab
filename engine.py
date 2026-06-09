#!/usr/bin/env python3
"""
Liquidity Grab v2 — 3-Patch Final
📌 补丁1: 3-5根K线内必须收回(慢收回=不做)
📌 补丁2: 没收回=真崩盘(绝不追)
📌 补丁3: 每天最多2单, 连亏2单就停
"""
import time, requests
from collections import deque
from datetime import datetime, timezone

URL = "https://fapi.binance.com"
INST = "ETHUSDT"
LOG = open("/opt/trading-master/v1_scalp.log", "a")

def log(*a):
    s = " ".join(str(x) for x in a)
    print(s); LOG.write(s+"\n"); LOG.flush()

def klines(i, n):
    r = requests.get(f"{URL}/fapi/v1/klines?symbol={INST}&interval={i}&limit={n}", timeout=10)
    if r.status_code != 200: return []
    return [{"h": float(k[2]), "l": float(k[3]), "c": float(k[4])} for k in r.json()]

def price_now():
    r = requests.get(f"{URL}/fapi/v1/ticker/price?symbol={INST}", timeout=5)
    return float(r.json()["price"]) if r.status_code == 200 else 0

def find_swings(k, lookback=20):
    """找前期显著高低点(靶子)"""
    if len(k) < lookback: return None, None
    window = k[-lookback:-3]  # 排除最近3根(可能正在形成)
    highs = sorted([c["h"] for c in window], reverse=True)
    lows = sorted([c["l"] for c in window])
    # 取前3个显著的高/低点
    targets_high = highs[:3]
    targets_low = lows[:3]
    return targets_low, targets_high

def check_wick(current, entry_price, wick_extreme, side):
    """检测插针: 价格穿透靶子后快速收回"""
    if side == "LONG":
        # 做多: 跌穿支撑位(插针)后收回
        penetrated = wick_extreme < entry_price
        recovered = current > entry_price  # 价格回到靶子上方
        return penetrated and recovered
    else:
        # 做空: 涨穿阻力位(插针)后收回
        penetrated = wick_extreme > entry_price
        recovered = current < entry_price
        return penetrated and recovered

log("=" * 50)
log("LIQUIDITY GRAB v2 — 3-Patch Final")
log("📌 补丁1: 25min内必须强力收回(慢=放弃)")
log("📌 补丁2: 没收回=真崩盘(绝不追)")
log("📌 补丁3: 每天2单, 连亏2单停")
log("=" * 50)

# State
balance = 100.0
pos = None
pending = None  # 等待插针的挂单
trades = 0; wins = 0
max_trades = 2   # 📌 补丁3: 每天最多2单
max_consec = 2    # 连亏2单就停
daily_pnl = 0; daily_date = ""
consec_loss = 0

# 靶子缓存
targets_low = deque(maxlen=3)
targets_high = deque(maxlen=3)
last_target_check = 0
wick_lowest = 0  # 追踪本次插针最低点
wick_highest = 0

while True:
    try:
        p = price_now()
        if p <= 0: time.sleep(1); continue
        
        now = datetime.now(timezone.utc).strftime("%H:%M:%S")
        
        # Daily reset
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if daily_date != today:
            daily_date = today; trades = 0; daily_pnl = 0
        
        # Risk limits
        if trades >= max_trades or consec_loss >= max_consec or daily_pnl <= -5:
            time.sleep(30); continue
        
        # ── 找靶子 (每15分钟更新) ──
        if time.time() - last_target_check > 900:
            k15 = klines("15m", 50)
            if len(k15) >= 20:
                lows, highs = find_swings(k15)
                targets_low.clear(); targets_high.clear()
                for lo in lows: targets_low.append(lo)
                for hi in highs: targets_high.append(hi)
                log(f"[TARGETS] {now} 支撑: {[f'{x:.1f}' for x in list(targets_low)]}  阻力: {[f'{x:.1f}' for x in list(targets_high)]}")
            last_target_check = time.time()
        
        # ── 持仓管理 ──
        if pos:
            sl = pos["sl"]; side = pos["side"]; entry = pos["entry"]
            hit_sl = (side=="LONG" and p <= sl) or (side=="SHORT" and p >= sl)
            
            if hit_sl:
                pnl_pct = ((p/entry-1)*100) if side=="LONG" else ((1-p/entry)*100)
                pnl_dollar = pos["sz"] * abs(entry - p)
                if pnl_pct < 0: pnl_dollar = -pnl_dollar
                balance += pnl_dollar; daily_pnl += pnl_dollar; trades += 1
                if pnl_pct > 0: wins += 1; consec_loss = 0
                else: consec_loss += 1
                log(f"[EXIT] {now} {side} {entry:.1f}→{p:.1f} "
                    f"${pnl_dollar:+.2f}({pnl_pct:+.2f}%) SL | "
                    f"bal=${balance:.2f} w={wins}/{trades}")
                pos = None; continue
        
        # ── 追踪插针(挂单中) ──
        if pending:
            side = pending["side"]; target = pending["target"]
            
            if side == "LONG":
                # 追踪最低点
                if p < wick_lowest or wick_lowest == 0:
                    wick_lowest = p
                # 插针收回: 价格跌穿靶子后回到靶子上方
                if wick_lowest < target and p > target:
                    sl = wick_lowest * 0.998
                    sz = (balance * 0.02) / abs(p - sl) if abs(p - sl) > 0 else 0.01
                    log(f"[GRAB] {now} LONG 插针收回! 最低={wick_lowest:.1f} 靶子={target:.1f} 当前={p:.1f}")
                    pos = {"side": "LONG", "entry": p, "sl": sl, "sz": sz,
                           "ts": time.time(), "target": target, "wick": wick_lowest}
                    pending = None; wick_lowest = 0
                    log(f"[ENTRY] {now} LONG @{p:.1f} SL={sl:.1f} sz={sz:.4f} | 猎物: 支撑{target:.1f}的止损盘")
                # 📌 补丁1: 3-5根K线内必须收回 (15-25分钟)
                elif time.time() - pending["ts"] > 1500:
                    log(f"[TIMEOUT] {now} LONG 慢收回, 放弃 @{target:.1f}")
                    pending = None; wick_lowest = 0
            
            else:  # SHORT
                if p > wick_highest or wick_highest == 0:
                    wick_highest = p
                if wick_highest > target and p < target:
                    sl = wick_highest * 1.002
                    sz = (balance * 0.02) / abs(p - sl) if abs(p - sl) > 0 else 0.01
                    log(f"[GRAB] {now} SHORT 插针收回! 最高={wick_highest:.1f} 靶子={target:.1f} 当前={p:.1f}")
                    pos = {"side": "SHORT", "entry": p, "sl": sl, "sz": sz,
                           "ts": time.time(), "target": target, "wick": wick_highest}
                    pending = None; wick_highest = 0
                    log(f"[ENTRY] {now} SHORT @{p:.1f} SL={sl:.1f} sz={sz:.4f} | 猎物: 阻力{target:.1f}的止损盘")
                elif time.time() - pending["ts"] > 1500:
                    log(f"[TIMEOUT] {now} SHORT 慢收回, 放弃 @{target:.1f}")
                    pending = None; wick_highest = 0
            continue
        
        # ── 找猎物: 价格靠近靶子 → 挂单等插针 ──
        if not pos and not pending:
            for tl in list(targets_low):
                dist_pct = abs(p - tl) / tl * 100
                if dist_pct < 0.5:  # 价格在靶子0.5%范围内
                    pending = {"side": "LONG", "target": tl, "ts": time.time(),
                               "entry_zone": p}
                    wick_lowest = p
                    log(f"[HUNT] {now} 价格靠近支撑 {tl:.1f}(当前{p:.1f}) 挂单等插针…")
                    break
            
            if not pending:
                for th in list(targets_high):
                    dist_pct = abs(p - th) / th * 100
                    if dist_pct < 0.5:
                        pending = {"side": "SHORT", "target": th, "ts": time.time(),
                                   "entry_zone": p}
                        wick_highest = p
                        log(f"[HUNT] {now} 价格靠近阻力 {th:.1f}(当前{p:.1f}) 挂单等插针…")
                        break
        
        # Status
        if int(time.time()) % 30 < 3:
            st = f"POS={pos['side']}@{pos['entry']:.1f}" if pos else ("HUNT" if pending else "IDLE")
            log(f"[STAT] {now} ${p:.1f} {st} bal=${balance:.2f} w={wins}/{trades} day=${daily_pnl:+.2f}")
        
        time.sleep(1)
        
    except KeyboardInterrupt: break
    except Exception as e: log(f"ERR: {e}"); time.sleep(10)

LOG.close()
