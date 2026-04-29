"""
回顾 + 复盘器 — 24h回访 + 深度复盘
"""
import json, time, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import get_conn, get_unreviewed_snapshots, update_snapshot_verdict, insert_experience
from config import TRADING, TEMPLATE_DIR


def run_review():
    """
    每日回访：检查24小时前的所有决策 → 标记正确/错误 → 触发深度复盘
    """
    conn = get_conn()
    try:
        snapshots = get_unreviewed_snapshots(conn, hours_ago=24)
        if not snapshots:
            print("[review] No unreviewed snapshots found")
            return {"reviewed": 0, "debriefs": 0, "experiences": 0}
        
        results = {"reviewed": 0, "correct": 0, "wrong": 0, "partial": 0, "debriefs": 0, "experiences": 0}
        
        for snap in snapshots:
            # 获取当前价格
            current_price = _get_price(snap["symbol"])
            if not current_price:
                continue
            
            # 判定正确/错误
            verdict, pnl_pct = _determine_verdict(snap, current_price)
            
            update_snapshot_verdict(
                conn, snap["id"], verdict, current_price,
                pnl_pct=pnl_pct,
                max_fav=pnl_pct if pnl_pct and pnl_pct > 0 else 0,
                max_adv=abs(pnl_pct) if pnl_pct and pnl_pct < 0 else 0,
            )
            
            results["reviewed"] += 1
            results[verdict] = results.get(verdict, 0) + 1
            
            # 如果判断错误 → 触发深度复盘
            if verdict in ("wrong", "partial"):
                debrief_result = run_debrief(conn, snap)
                if debrief_result:
                    results["debriefs"] += 1
                    if debrief_result.get("experience_id"):
                        results["experiences"] += 1
        
        print(f"[review] Done: {json.dumps(results)}")
        return results
        
    finally:
        conn.close()


def run_debrief(conn, snapshot: dict) -> Optional[dict]:
    """
    深度复盘：将决策快照+实际结果发给 Hermes → 产出一条经验
    """
    from decision_engine import call_hermes
    
    # 构建复盘提示词
    prompt = _build_debrief_prompt(snapshot)
    
    result = call_hermes(prompt)
    if not result:
        print(f"[debrief] {snapshot['symbol']}: Hermes returned no result")
        return None
    
    # 解析复盘结果
    lesson = result.get("lesson", "")
    root_cause = result.get("root_cause", "")
    improvement = result.get("improvement", "")
    scenario_text = result.get("scenario_text", "")
    tags = result.get("tags", [snapshot["symbol"]])
    if isinstance(tags, list):
        tags = json.dumps(tags)
    
    # 写入经验库
    exp_data = {
        "source_snapshot_id": snapshot["id"],
        "lesson": lesson,
        "root_cause": root_cause,
        "improvement": improvement,
        "symbol": result.get("symbol", snapshot["symbol"]),
        "rsi_zone": result.get("rsi_zone"),
        "market_regime": result.get("market_regime"),
        "macro_context": result.get("macro_context"),
        "failure_reason": result.get("failure_reason"),
        "success_type": None,
        "scenario_text": scenario_text,
        "tags": tags,
    }
    exp_id = insert_experience(conn, exp_data)
    
    # 如果有规则建议，写入 feedback
    rule_suggestions = result.get("rule_suggestions", [])
    if rule_suggestions:
        from db import insert_feedback
        for sug in rule_suggestions:
            insert_feedback(conn, {
                "rule_name": sug.get("rule", "unknown"),
                "current_value": sug.get("current", 0),
                "suggested_value": sug.get("suggested", 0),
                "reason": sug.get("reason", ""),
                "decision_id": snapshot["id"],
            })
    
    print(f"[debrief] {snapshot['symbol']}: Experience saved (id={exp_id[:8]}...)")
    return {"experience_id": exp_id, "lesson": lesson, "feedbacks": len(rule_suggestions)}


def _build_debrief_prompt(snapshot: dict) -> str:
    """构建复盘提示词"""
    snap_json = json.dumps(snapshot, indent=2, ensure_ascii=False, default=str)
    
    return f"""你是一位专业的加密货币交易复盘分析师。
以下是你在 {int(time.time()) - snapshot.get('created_at', 0)} 秒前做出的一笔交易决策及其结果。

## 决策快照
```json
{snap_json}
```

## 复盘要求
请严格按照以下JSON格式输出，对这笔交易进行结构化深度复盘：

{{
    "lesson": "一句话经验教训",
    "root_cause": "失败根因分析（具体到哪个信号/因素判断失误）",
    "improvement": "下次遇到类似场景的改进方案",
    "scenario_text": "完整的场景描述（用于后续检索匹配）",
    "tags": ["{snapshot['symbol']}", "rsi_zone", "market_regime", "failure_reason"],
    "symbol": "{snapshot['symbol']}",
    "rsi_zone": "oversold|neutral|overbought",
    "market_regime": "trending|ranging|volatile|crisis",
    "macro_context": "pre_fomc|tariff|none",
    "failure_reason": "主要失败原因描述",
    "rule_suggestions": [
        {{"rule": "min_conviction", "current": 65, "suggested": 70, "reason": "为什么要调整"}}
    ]
}}
"""


def _get_price(symbol: str) -> Optional[float]:
    """获取当前价格"""
    from market_data import get_ticker
    ticker = get_ticker(symbol)
    if ticker:
        return float(ticker["lastPrice"])
    return None


def _determine_verdict(snapshot: dict, current_price: float) -> tuple:
    """
    判定：对比预测方向与实际价格方向
    返回 (verdict, pnl_pct)
    """
    entry = snapshot.get("entry_price")
    if not entry or entry == 0:
        return ("partial", 0)
    
    change = (current_price - entry) / entry * 100
    
    if snapshot["direction"] == "long":
        pnl = change
        if pnl > 2:
            return ("correct", pnl)
        elif pnl < -2:
            return ("wrong", pnl)
        else:
            return ("partial", pnl)
    elif snapshot["direction"] == "short":
        pnl = -change
        if pnl > 2:
            return ("correct", pnl)
        elif pnl < -2:
            return ("wrong", pnl)
        else:
            return ("partial", pnl)
    else:
        return ("partial", 0)
