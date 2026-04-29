"""
主入口 — OpenClaw cron 调度
运行方式: python3 main.py --task analysis --symbol ETHUSDT
         python3 main.py --task review
         python3 main.py --task optimize
"""
import argparse, json, sys, os, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import SYMBOLS, TRADING
from db import init_db, get_conn
from polymarket_listener import scan_events, check_signals


def init():
    """初始化数据库"""
    print("[init] Initializing database...")
    init_db()
    print("[init] Done")


def run_analysis(symbol: str = None):
    """
    执行一轮分析循环
    如果 symbol 指定，只分析单个币种；否则分析所有配置币种
    """
    from decision_engine import run_analysis
    
    targets = [symbol] if symbol else SYMBOLS
    results = []
    
    for sym in targets:
        sym = sym.strip()
        if not sym:
            continue
        print(f"[analysis] === {sym} ===")
        result = run_analysis(sym)
        if result:
            results.append(result)
    
    # 汇总通知
    if results:
        _notify_analysis(results)
    
    return results


def run_cycle():
    """
    完整交易轮：
    1. 对所有币种做分析
    2. 检查已有持仓
    3. 输出摘要
    """
    print("[cycle] Starting full trading cycle...")
    
    # 分析
    results = run_analysis()
    
    # 检查持仓
    check_positions()
    
    print(f"[cycle] Complete: {len(results)} analyses")
    return results


def run_cold_start_task():
    """执行冷启动"""
    from cold_start import run_cold_start
    print("[cold_start] Starting...")
    results = run_cold_start()
    print(f"[cold_start] Done: {results}")
    return results


def run_polymarket_scan():
    """扫描 Polymarket"""
    events = scan_events(limit=10)
    if events:
        print(f"[polymarket] 扫描到 {len(events)} 个事件")
        for e in events[:3]:
            print(f"  事件: {e['title'][:50]}... ({len(e['outcomes'])} 个盘口)")
    
    # 检测显著变化
    changes = check_signals(events, _last_polymarket.get("events", []))
    if changes:
        print(f"[polymarket] 检测到 {len(changes)} 个变化")
        for c in changes[:3]:
            print(f"  {c['type']}: {c.get('diff','')}%")
    
    _last_polymarket["events"] = events
    return events

_last_polymarket = {"events": []}


def run_quality_audit_task():
    """执行经验质量审计"""
    from quality import run_quality_audit
    from db import get_conn
    conn = get_conn()
    result = run_quality_audit(conn, dry_run=True)
    conn.close()
    print(f"[quality] 经验审计: 总计{result['total']}, 保留{result['keep']}, 建议淘汰{result['discard']}")
    return result


def run_pattern_discovery_task():
    """执行失败模式发现"""
    from pattern_discovery import run_pattern_discovery
    from db import get_conn
    conn = get_conn()
    result = run_pattern_discovery(conn, dry_run=True)
    conn.close()
    print(f"[patterns] 发现 {result['total_patterns']} 个模式, 其中 {result['warnings']} 个需要关注")
    for p in result.get('patterns', []):
        if p.get('severity') == 'warning':
            print(f"  🔴 {p['failure_reason']} x{p['frequency']}次")
    return result


def run_price_alerts_task():
    """检查价格突变"""
    from price_alerts import run_alert_check
    alerts = run_alert_check()
    if alerts:
        for a in alerts:
            sev = "🚨" if a["severity"] == "critical" else "⚠️"
            print(f"  {sev} {a['symbol']} {a['change_pct']:+.2f}% (5分钟{a['type']})")
    else:
        print("[price_alerts] 无显著异常")
    return alerts


def run_review():
    """执行每日回顾""
    from reviewer import run_review
    results = run_review()
    _notify_review(results)
    return results
    """执行每日回顾"""
    from reviewer import run_review
    results = run_review()
    _notify_review(results)
    return results


def check_positions():
    """
    检查已有持仓：止损、止盈、移动止损
    """
    conn = get_conn()
    try:
        open_positions = conn.execute("""
            SELECT * FROM decision_snapshots
            WHERE verdict IS NULL AND direction IN ('long','short')
            AND entry_price IS NOT NULL
        """).fetchall()
        
        if not open_positions:
            print("[check_positions] No open positions")
            return
        
        for pos in open_positions:
            p = dict(pos)
            from market_data import get_ticker
            ticker = get_ticker(p["symbol"])
            if not ticker:
                continue
            
            current_price = float(ticker["lastPrice"])
            entry = p["entry_price"]
            change = (current_price - entry) / entry * 100
            
            # 多空方向计算盈亏
            pnl = change if p["direction"] == "long" else -change
            sl = p.get("stop_loss")
            
            status = "正常"
            action = None
            
            # 止损检查
            if sl and p["direction"] == "long" and current_price <= sl:
                status = "止损触发"
                action = "close"
            elif sl and p["direction"] == "short" and current_price >= sl:
                status = "止损触发"
                action = "close"
            
            # 移动止损检查
            target = p.get("target_price")
            if target and pnl > 0:
                trailing_activate = TRADING.TRAILING_STOP_ACTIVATE_PCT
                if pnl >= entry * trailing_activate / 100:
                    status = "移动止损已激活"
            
            print(f"[check_positions] {p['symbol']} {p['direction']}: ${current_price} "
                  f"(entry=${entry}, pnl={pnl:.2f}%, {status})")
        
        conn.commit()
    finally:
        conn.close()


def optimize():
    """
    周规则优化：
    1. 统计 pending feedback
    2. 统计胜率
    3. 自动调整规则参数
    """
    from db import get_pending_feedback, get_recent_stats
    
    conn = get_conn()
    try:
        feedbacks = get_pending_feedback(conn)
        stats = get_recent_stats(conn, days=7)
        
        print(f"[optimize] Pending feedbacks: {len(feedbacks)}")
        print(f"[optimize] Weekly stats: {json.dumps(stats)}")
        
        adjustments = []
        
        # 胜率逻辑
        win_rate = stats.get("win_rate", 0)
        if win_rate < TRADING.WIN_RATE_DOWNGRADE_THRESHOLD:
            # 胜率低 → 收紧
            TRADING.MIN_CONVICTION_THRESHOLD = min(TRADING.MIN_CONVICTION_THRESHOLD + 5, 90)
            adjustments.append(f"min_conviction: {TRADING.MIN_CONVICTION_THRESHOLD + 5} -> {TRADING.MIN_CONVICTION_THRESHOLD} (胜率{win_rate:.0%})")
        elif win_rate > TRADING.WIN_RATE_UPGRADE_THRESHOLD:
            # 胜率高 → 可以稍微放松
            pass
        
        # 处理 feedback
        for fb in feedbacks:
            print(f"[optimize] Feedback: {fb['rule_name']} -> {fb.get('suggested_value')}: {fb['reason'][:50]}")
        
        if adjustments:
            _notify_text(f"🔄 本周规则调整:\n" + "\n".join(adjustments))
        
        return {"feedbacks": len(feedbacks), "adjustments": adjustments}
    finally:
        conn.close()


def _notify_analysis(results: list):
    """推送分析结果到 OpenClaw 通知通道"""
    lines = ["📊 **交易分析报告**\n"]
    for r in results:
        emoji = {"long": "🟢", "short": "🔴", "hold": "⚪", "close": "🔚"}.get(r.get("action", "hold"), "❓")
        lines.append(f"{emoji} {r['symbol']}: {r.get('action','?')} (conviction={r.get('conviction','?')})")
        if r.get("reasoning"):
            lines.append(f"   {r['reasoning'][:100]}...")
    _notify_text("\n".join(lines))


def _notify_review(results: dict):
    lines = ["📋 **每日复盘报告**\n"]
    lines.append(f"✅ 正确: {results.get('correct', 0)}")
    lines.append(f"⚠️ 部分正确: {results.get('partial', 0)}")
    lines.append(f"❌ 错误: {results.get('wrong', 0)}")
    lines.append(f"📝 新经验: {results.get('experiences', 0)}")
    _notify_text("\n".join(lines))


def _notify_text(text: str):
    """通过 OpenClaw 推送消息到 Telegram/微信"""
    from subprocess import run
    try:
        run(["openclaw", "message", "--channel", "openclaw-weixin",
             "--send", f"o9cq80447V5jFxBV3NiqIHqLaKtk@im.wechat",
             "--message", text], timeout=10)
    except Exception as e:
        print(f"[notify] Failed: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Trading Agent")
    parser.add_argument("--task", required=True, choices=["init", "analysis", "cycle", "review", "check", "optimize", "cold_start", "polymarket", "backtest", "dashboard", "serve", "quality_audit", "pattern_discovery", "price_alerts"])
    parser.add_argument("--symbol", default=None)
    parser.add_argument("--port", type=int, default=8899)
    
    args = parser.parse_args()
    
    if args.task == "init":
        init()
    elif args.task == "analysis":
        run_analysis(args.symbol)
    elif args.task == "cycle":
        run_cycle()
    elif args.task == "review":
        run_review()
    elif args.task == "check":
        check_positions()
    elif args.task == "optimize":
        optimize()
    elif args.task == "cold_start":
        run_cold_start_task()
    elif args.task == "polymarket":
        run_polymarket_scan()
    elif args.task == "quality_audit":
        run_quality_audit_task()
    elif args.task == "pattern_discovery":
        run_pattern_discovery_task()
    elif args.task == "price_alerts":
        run_price_alerts_task()
    elif args.task == "backtest":
        from backtest import run_backtest
        result = run_backtest(args.symbol or "ETHUSDT", 30)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.task == "dashboard" or args.task == "serve":
        from dashboard import run_dashboard
        run_dashboard(host="0.0.0.0", port=args.port)
    else:
        print(f"Unknown task: {args.task}")
        sys.exit(1)
