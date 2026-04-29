"""
模式发现器 — 检测重复失败模式 → 自动提高防错门槛
"""
import json, time, os, sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import TRADING


def find_failure_patterns(conn) -> list:
    """
    扫描失败经验，聚类出频发失败模式
    返回模式列表，每个模式包含威胁等级和建议的规则调整
    """
    rows = conn.execute("""
        SELECT el.*, ds.reasoning, ds.symbol, ds.market_temp,
               ds.technical_snapshot, ds.smart_money_flow
        FROM experience_library el
        JOIN decision_snapshots ds ON el.source_snapshot_id = ds.id
        WHERE el.is_valid = 1 AND ds.verdict IN ('wrong', 'partial')
        ORDER BY el.created_at DESC
    """).fetchall()
    
    if not rows:
        return []
    
    # 聚类：按 (failure_reason, rsi_zone, market_regime) 分组
    clusters = {}
    
    for row in rows:
        exp = dict(row)
        failure = exp.get("failure_reason", "unknown")
        rsi = exp.get("rsi_zone", "unknown")
        regime = exp.get("market_regime", "unknown")
        
        key = f"{failure}|{rsi}|{regime}"
        
        if key not in clusters:
            clusters[key] = {
                "failure_reason": failure,
                "rsi_zone": rsi,
                "market_regime": regime,
                "count": 0,
                "symbols": set(),
                "examples": [],
            }
        
        clusters[key]["count"] += 1
        clusters[key]["symbols"].add(exp.get("symbol", "?"))
        
        if len(clusters[key]["examples"]) < 3:
            clusters[key]["examples"].append({
                "lesson": exp.get("lesson", "")[:60],
                "symbol": exp.get("symbol", ""),
            })
    
    # 分析模式
    patterns = []
    for key, cluster in clusters.items():
        count = cluster["count"]
        symbols = list(cluster["symbols"])
        
        # 模式严重度
        severity = "info"
        rule_adjustment = None
        
        if count >= 3:
            severity = "warning"
            # 自动生成规则调整
            if "追高" in cluster.get("failure_reason", "") or cluster.get("rsi_zone") in ("overbought", "deep_overbought"):
                rule_adjustment = {
                    "rule": "MAX_ENTRY_CHANGE_15M",
                    "current": TRADING.MAX_ENTRY_CHANGE_15M,
                    "suggested": min(TRADING.MAX_ENTRY_CHANGE_15M - 0.5, 0.5),
                    "reason": f"在{cluster['rsi_zone']}区域追高失败{count}次, 建议收窄入场涨幅限制",
                }
            elif "趋势反转" in cluster.get("failure_reason", "") or "逆势" in cluster.get("root_cause" if '_' not in str(cluster) else '', ""):
                rule_adjustment = {
                    "rule": "MIN_CONVICTION_THRESHOLD",
                    "current": TRADING.MIN_CONVICTION_THRESHOLD,
                    "suggested": TRADING.MIN_CONVICTION_THRESHOLD + 5,
                    "reason": f"趋势判断失误{count}次, 建议提高conviction门槛",
                }
            elif "入场时机" in cluster.get("failure_reason", ""):
                rule_adjustment = {
                    "rule": "MAX_DAILY_TRADES",
                    "current": TRADING.MAX_DAILY_TRADES,
                    "suggested": max(TRADING.MAX_DAILY_TRADES - 1, 1),
                    "reason": f"入场时机不佳{count}次, 建议减少每日交易次数",
                }
        
        patterns.append({
            "failure_reason": cluster["failure_reason"],
            "rsi_zone": cluster["rsi_zone"],
            "market_regime": cluster["market_regime"],
            "frequency": count,
            "severity": severity if count >= 3 else "info",
            "symbols": symbols[:5],
            "rule_adjustment": rule_adjustment,
        })
    
    # 按频率降序排列
    patterns.sort(key=lambda p: p["frequency"], reverse=True)
    return patterns


def apply_auto_adjustments(conn, patterns: list, dry_run: bool = True) -> list:
    """
    根据发现的模式自动调整规则参数
    返回所有调整的列表
    """
    from db import get_conn, insert_feedback
    
    adjustments = []
    
    for p in patterns:
        if p["severity"] != "warning" or not p.get("rule_adjustment"):
            continue
        
        adj = p["rule_adjustment"]
        
        # 生成规则反馈记录
        if not dry_run:
            feedback_id = insert_feedback(conn, {
                "rule_name": adj["rule"],
                "current_value": adj["current"],
                "suggested_value": adj["suggested"],
                "reason": adj["reason"],
                "decision_id": None,
            })
            adjustments.append({**adj, "feedback_id": feedback_id})
        else:
            adjustments.append({**adj, "status": "dry_run"})
        
        print(f"  📐 建议调整: {adj['rule']}: {adj['current']} -> {adj['suggested']}")
        print(f"     原因: {adj['reason']}")
    
    return adjustments


def run_pattern_discovery(conn, dry_run: bool = True) -> dict:
    """运行一次完整的模式发现"""
    print("[pattern_discovery] 扫描重复失败模式...")
    patterns = find_failure_patterns(conn)
    
    if not patterns:
        print("[pattern_discovery] 数据不足，无模式发现")
        return {"patterns": [], "adjustments": [], "total_patterns": 0}
    
    print(f"[pattern_discovery] 发现 {len(patterns)} 个模式:")
    for p in patterns[:5]:
        emoji = "🔴" if p["severity"] == "warning" else "⚪"
        print(f"  {emoji} [{p['failure_reason']}] x{p['frequency']}次 (RSI:{p['rsi_zone']}, 状态:{p['market_regime']})")
    
    adjustments = apply_auto_adjustments(conn, patterns, dry_run)
    
    return {
        "total_patterns": len(patterns),
        "warnings": sum(1 for p in patterns if p["severity"] == "warning"),
        "adjustments": adjustments,
        "patterns": patterns[:5],
    }


if __name__ == "__main__":
    from db import get_conn
    conn = get_conn()
    result = run_pattern_discovery(conn, dry_run=True)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    conn.close()
