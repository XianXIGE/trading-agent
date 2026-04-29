"""
冷启动 — 回放历史K线数据，让Agent积累初始经验
在正式上线前，先用过去1-2个周期的历史数据跑一遍完整分析→复盘循环
"""
import json, time, os, sys, random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_data import get_klines
from db import get_conn, get_unreviewed_snapshots, update_snapshot_verdict, insert_experience

# 冷启动配置
COLD_START_SYMBOLS = ["ETHUSDT", "BTCUSDT"]
COLD_START_DAYS = 60  # 回放60天
COLD_START_INTERVAL = "1h"
BATCH_SIZE = 6  # 每批模拟6小时（等于一个分析轮和复盘周期）


def run_cold_start():
    """
    冷启动主循环：
    对每个币种，按时间顺序回放历史K线：
    1. 取一批K线做"分析"（模拟当时的市场状态）
    2. 构建模拟决策
    3. 取下一批K线（24小时后）做"回访+复盘"
    
    这样不需要 Hermes 也能生成初始决策→复盘的经验闭环
    """
    print("[cold_start] 开始冷启动...")
    conn = get_conn()
    
    try:
        for symbol in COLD_START_SYMBOLS:
            print(f"\n[cold_start] === {symbol} ===")
            _run_symbol_cold_start(conn, symbol)
        
        # 统计
        exp_count = conn.execute("SELECT COUNT(*) FROM experience_library").fetchone()[0]
        snap_count = conn.execute("SELECT COUNT(*) FROM decision_snapshots").fetchone()[0]
        print(f"\n[cold_start] ✅ 完成!")
        print(f"  决策快照: {snap_count}")
        print(f"  经验库: {exp_count}")
        
        return {"snapshots": snap_count, "experiences": exp_count}
    
    finally:
        conn.close()


def _run_symbol_cold_start(conn, symbol: str):
    """单个币种的冷启动"""
    # 获取历史K线
    klines = get_klines(symbol, COLD_START_INTERVAL, COLD_START_DAYS * 24)
    if not klines or len(klines) < 48:
        print(f"[cold_start] {symbol}: 数据不足 ({len(klines) if klines else 0})")
        return
    
    candles = []
    for k in klines:
        candles.append({
            "time": int(k[0]) // 1000,
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "volume": float(k[5]),
        })
    
    print(f"[cold_start] {symbol}: 已加载 {len(candles)} 根K线")
    
    # 按模拟扫描点遍历
    step = BATCH_SIZE  # 每次前进6小时
    scan_results = []
    
    for i in range(0, len(candles) - 48, step):
        batch = candles[i:i + 24]  # 24小时做分析窗口
        future = candles[i + 24:i + 48]  # 之后24小时做结果验证
        
        if len(batch) < 24 or len(future) < 24:
            break
        
        # 模拟分析
        current = batch[-1]
        prev = batch[0]
        
        # 计算技术指标（仅使用到当前点的数据）
        rsi = _calc_rsi([c["close"] for c in batch])
        change_24h = (current["close"] - prev["close"]) / prev["close"] * 100
        volume_avg = sum(c["volume"] for c in batch) / len(batch)
        volume_ratio = current["volume"] / volume_avg if volume_avg > 0 else 1
        
        # 模拟生成简单信号
        signal = _generate_synthetic_signal(current["close"], rsi, change_24h, volume_ratio)
        
        if signal.get("action") in ("long", "short"):
            # 记录模拟决策快照
            from db import insert_snapshot
            snap_data = {
                "symbol": symbol,
                "direction": signal["action"],
                "entry_price": current["close"],
                "target_price": signal.get("target"),
                "stop_loss": signal.get("stop_loss"),
                "position_size": signal.get("position_pct", 10),
                "conviction": signal.get("conviction", 50),
                "market_temp": json.dumps({"fng": random.randint(10, 90)}),
                "technical_snapshot": json.dumps({
                    "rsi_14": rsi,
                    "change_24h": change_24h,
                    "volume_ratio": volume_ratio,
                    "price": current["close"],
                }),
                "reasoning": signal.get("reasoning", "冷启动模拟决策"),
                "experience_ids": "[]",
                "scene_tags": json.dumps([]),
                "scene_summary": f"RSI={rsi:.0f} 24h变化={change_24h:.1f}% 音量比={volume_ratio:.1f}",
            }
            # 补全必填字段
            for field in ["orderbook_snapshot", "smart_money_flow", "macro_snapshot", "polymarket_snapshot"]:
                if field not in snap_data:
                    snap_data[field] = "{}"
            
            snap_id = insert_snapshot(conn, snap_data)
            
            scan_results.append({
                "snap_id": snap_id,
                "action": signal["action"],
                "entry": current["close"],
                "entry_time": current["time"],
            })
    
    # 模拟回访（扫描结束后，按时间戳对比24小时后的价格）
    _simulate_reviews(conn, symbol, candles, scan_results)
    
    print(f"[cold_start] {symbol}: 生成 {len(scan_results)} 次模拟交易")


def _simulate_reviews(conn, symbol: str, candles: list, scan_results: list):
    """模拟回访：找到每个快照24小时后的价格，判定正确/错误，生成经验"""
    reviews_done = 0
    
    for sr in scan_results:
        entry_time = sr["entry_time"]
        entry_price = sr["entry"]
        
        # 找24小时后(1440分钟后)的K线
        target_time = entry_time + 86400  # 24小时后
        future_candle = None
        for c in candles:
            if c["time"] >= target_time:
                future_candle = c
                break
        
        if not future_candle:
            continue
        
        future_price = future_candle["close"]
        
        # 判定
        if sr["action"] == "long":
            pnl = (future_price - entry_price) / entry_price * 100
            if pnl > 2:
                verdict = "correct"
            elif pnl < -2:
                verdict = "wrong"
            else:
                verdict = "partial"
        else:  # short
            pnl = (entry_price - future_price) / entry_price * 100
            if pnl > 2:
                verdict = "correct"
            elif pnl < -2:
                verdict = "wrong"
            else:
                verdict = "partial"
        
        update_snapshot_verdict(conn, sr["snap_id"], verdict, future_price, pnl)
        
        # 错误决策 → 生成经验
        if verdict in ("wrong", "partial"):
            _generate_cold_experience(conn, sr["snap_id"], symbol, sr["action"],
                                      entry_price, future_price, pnl, verdict)
        
        reviews_done += 1
    
    print(f"[cold_start] {symbol}: 回访 {reviews_done} 次, 生成经验...")


def _generate_cold_experience(conn, snap_id: str, symbol: str, direction: str,
                               entry: float, exit_price: float, pnl: float, verdict: str):
    """根据冷启动数据生成一条经验"""
    
    # 构建场景
    rsi = _calc_rsi_simple()
    regime = "trending" if abs(pnl) > 5 else "ranging"
    
    lesson = f"{symbol} {'做多' if direction == 'long' else '做空'}失败: 24h后盈亏{pnl:.1f}%"
    
    if direction == "long" and pnl < 0:
        failure_reason = "趋势反转或追高"
        root_cause = "在涨幅后追多，未考虑回调风险"
        improvement = "避免在24h涨幅>3%后追多，等待回调或确认趋势延续"
    elif direction == "short" and pnl < 0:
        failure_reason = "逆势做空"
        root_cause = "在上升趋势中逆势做空"
        improvement = "确认趋势反转信号后再入场做空，不逆强势趋势"
    else:
        failure_reason = "入场时机不佳"
        root_cause = "入场后价格短期未朝预期方向移动"
        improvement = "提高conviction门槛，等待更确定信号"
    
    tags = json.dumps([symbol, rsi, regime, failure_reason])
    scenario_text = f"{symbol} 在{rsi}区域，市场{regime}状态，{failure_reason}"
    
    from db import insert_experience
    insert_experience(conn, {
        "source_snapshot_id": snap_id,
        "lesson": lesson,
        "root_cause": root_cause,
        "improvement": improvement,
        "symbol": symbol,
        "rsi_zone": rsi,
        "market_regime": regime,
        "macro_context": "none",
        "failure_reason": failure_reason,
        "success_type": None,
        "scenario_text": scenario_text,
        "tags": tags,
    })


def _calc_rsi(closes: list, period: int = 14) -> str:
    """简化RSI计算，只返回区间"""
    if len(closes) < period + 1:
        return "neutral"
    gains, losses = [], []
    for i in range(1, period + 1):
        diff = closes[-i] - closes[-i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        rsi = 100
    else:
        rsi = 100 - (100 / (1 + avg_gain / avg_loss))
    if rsi < 30:
        return "oversold"
    elif rsi > 70:
        return "overbought"
    return "neutral"


def _calc_rsi_simple() -> str:
    """随机模拟RSI区间"""
    return random.choices(
        ["oversold", "neutral", "overbought"],
        weights=[0.2, 0.6, 0.2]
    )[0]


def _generate_synthetic_signal(price: float, rsi: str, change_24h: float,
                                volume_ratio: float) -> dict:
    """
    根据简单规则生成模拟信号
    后期可以让 Hermes 处理真实的信号生成
    """
    conviction = 50
    action = "hold"
    reasoning = ""
    
    # 简单规则引擎
    if rsi == "oversold" and change_24h < -3:
        # 超卖 + 大跌 → 做多信号
        conviction = 55 + random.randint(0, 15)
        action = "long"
        stop_loss = price * 0.97
        target = price * 1.05
        reasoning = f"RSI超卖({rsi})，24h跌幅{change_24h:.1f}%，超卖反弹预期"
    elif rsi == "overbought" and change_24h > 5 and volume_ratio > 1.5:
        # 超买 + 大涨 + 放量 → 过热警惕
        conviction = 60 + random.randint(0, 10)
        action = "short"
        stop_loss = price * 1.04
        target = price * 0.93
        reasoning = f"RSI超买({rsi})，24h涨幅{change_24h:.1f}%且放量，回调风险"
    elif change_24h < -8:
        # 急跌 → 反转预期
        conviction = 50
        action = "long" if random.random() > 0.5 else "hold"
        stop_loss = price * 0.95
        target = price * 1.08
        reasoning = f"24h急跌{change_24h:.1f}%，可能超卖反弹"
    elif change_24h > 8:
        # 急涨 → 追高风险
        conviction = 55
        action = "short" if random.random() > 0.6 else "hold"
        stop_loss = price * 1.05
        target = price * 0.92
        reasoning = f"24h急涨{change_24h:.1f}%，过热回调风险"
    
    if action in ("long", "short"):
        return {
            "action": action,
            "conviction": min(conviction, 85),
            "stop_loss": stop_loss,
            "target": target,
            "position_pct": random.randint(5, 15),
            "reasoning": reasoning,
        }
    
    return {"action": "hold", "conviction": 40, "reasoning": "无明显信号"}
