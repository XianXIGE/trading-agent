"""
经验质量评分 — 跟踪每条经验的实际效果 → 自动淘汰低质量经验
"""
import json, time, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def evaluate_experience_quality(conn) -> dict:
    """
    评估经验库中每条经验的质量
    评分维度：
    - 调用次数 (权重0.15)
    - 调用后决策正确率 (权重0.50)
    - 创建时间新鲜度 (权重0.15)
    - 标签完整度 (权重0.20)
    
    标记 is_valid=0 的条件:
    - 调用 ≥ 5 次 且 正确率 < 25%
    - 创建超过 30 天且从未调用过
    """
    rows = conn.execute("""
        SELECT id, lesson, source_snapshot_id, usage_count, successful_hits,
               created_at, tags, is_valid
        FROM experience_library
    """).fetchall()
    
    now = time.time()
    DAY = 86400
    results = []
    
    for row in rows:
        exp = dict(row)
        usage = exp.get("usage_count", 0) or 0
        hits = exp.get("successful_hits", 0) or 0
        age_days = (now - (exp.get("created_at", now))) / DAY
        
        # 正确率
        accuracy = hits / max(usage, 1)
        
        # 标签完整度
        try:
            tags = json.loads(exp["tags"]) if isinstance(exp.get("tags"), str) else []
        except:
            tags = []
        tag_score = min(len(tags) / 6, 1.0)  # 6个标签满配
        
        # 新鲜度
        freshness = max(0, 1 - age_days / 60)
        
        # 综合评分 (0-100)
        quality = (
            min(usage / 10, 1) * 15 +   # 调用次数
            accuracy * 50 +               # 正确率
            freshness * 15 +              # 新鲜度
            tag_score * 20                # 标签完整度
        )
        
        # 自动淘汰判定
        should_keep = True
        reason = ""
        
        if usage >= 5 and accuracy < 0.25:
            should_keep = False
            reason = f"调用{usage}次,正确率{accuracy:.0%}<25%"
        elif age_days > 30 and usage == 0:
            should_keep = False
            reason = f"创建{age_days:.0f}天,从未调用"
        elif quality < 15 and usage >= 2:
            should_keep = False
            reason = f"综合评分{quality:.0f}<15"
        
        results.append({
            **exp,
            "accuracy": round(accuracy, 2),
            "quality": round(quality, 1),
            "age_days": round(age_days, 1),
            "should_keep": should_keep,
            "disqualify_reason": reason,
        })
    
    return results


def run_quality_audit(conn, dry_run: bool = True) -> dict:
    """执行经验质量审计"""
    evaluations = evaluate_experience_quality(conn)
    
    total = len(evaluations)
    keep = sum(1 for e in evaluations if e["should_keep"])
    discard = sum(1 for e in evaluations if not e["should_keep"])
    
    if not dry_run and discard > 0:
        for e in evaluations:
            if not e["should_keep"]:
                conn.execute("UPDATE experience_library SET is_valid = 0 WHERE id = ?", (e["id"],))
                print(f"  🗑️ 淘汰: {e['lesson'][:50]}... 原因: {e['disqualify_reason']}")
        conn.commit()
    
    return {
        "total": total,
        "keep": keep,
        "discard": discard,
        "avg_quality": round(sum(e["quality"] for e in evaluations) / max(total, 1), 1),
        "is_dry_run": dry_run,
    }


def get_top_experiences(conn, limit: int = 10) -> list:
    """获取最高质量的经验"""
    rows = conn.execute("""
        SELECT id, lesson, root_cause, improvement, symbol, tags,
               (successful_hits + 1.0) / NULLIF(usage_count + 1, 0) as accuracy,
               usage_count, successful_hits
        FROM experience_library
        WHERE is_valid = 1 AND usage_count > 0
        ORDER BY accuracy DESC, usage_count DESC
        LIMIT ?
    """, (limit,)).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    from db import get_conn
    conn = get_conn()
    result = run_quality_audit(conn, dry_run=True)
    print(json.dumps(result, indent=2))
    conn.close()
