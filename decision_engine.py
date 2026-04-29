"""
决策引擎 — 调用 Hermes 分析市场 + 生成决策
"""
import json, time, os, sys
from typing import List, Dict, Optional

# 将父目录加入路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import TRADING, LLM, SYMBOLS
from market_data import collect_market_snapshot
from db import get_conn, insert_snapshot, search_experiences, get_recent_stats

# OpenClaw 子进程调用：通过 exec 调用 Hermes
# 提示词模板路径
TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")


def load_template(name: str, **kwargs) -> str:
    """加载提示词模板并填充变量"""
    path = os.path.join(TEMPLATE_DIR, name)
    with open(path, "r", encoding="utf-8") as f:
        template = f.read()
    return template.format(**kwargs)


def call_hermes(prompt: str) -> Optional[dict]:
    """
    通过 Hermes CLI 调用 DeepSeek 分析。
    hermes 必须在 PATH 中（已验证位于 /root/.local/bin/hermes）
    """
    import subprocess, tempfile, uuid, re
    
    try:
        # 用唯一临时文件避免冲突
        tmp_path = f'/tmp/hermes_call_{uuid.uuid4().hex}.txt'
        with open(tmp_path, 'w') as f:
            f.write(prompt)
        
        result = subprocess.run(
            ["hermes", "-z", "@" + tmp_path],
            capture_output=True, text=True, timeout=180,
        )
        output = result.stdout.strip()
        
        if not output:
            print(f"[decision_engine] Hermes returned empty output")
            stderr = result.stderr.strip()
            if stderr:
                print(f"[decision_engine] Hermes stderr: {stderr[:200]}")
            return None
        
        # 提取 JSON —— 优先从 json 代码块提取
        json_match = re.search(r'\`\`\`json\s*\n?(.*?)\n?\s*\`\`\`', output, re.DOTALL)
        if json_match:
            json_str = json_match.group(1).strip()
        else:
            # 直接在文本中搜索第一个 { 到最后一个 }
            start = output.find("{")
            end = output.rfind("}") + 1
            if start >= 0 and end > start:
                json_str = output[start:end]
            else:
                print(f"[decision_engine] No JSON in Hermes output: {output[:200]}")
                return None
        
        return json.loads(json_str)
        
    except subprocess.TimeoutExpired:
        print("[decision_engine] Hermes call timed out (180s)")
        return None
    except FileNotFoundError:
        print("[decision_engine] Hermes CLI not found")
        return None
    except json.JSONDecodeError as e:
        print(f"[decision_engine] JSON parse error: {e}")
        return None
    except Exception as e:
        print(f"[decision_engine] Hermes call failed: {e}")
        return None
    finally:
        try: os.unlink(tmp_path)
        except: pass


def build_experience_context(experiences: List[dict]) -> str:
    """构建经验上下文文本"""
    if not experiences:
        return "暂无相关经验参考。"
    
    lines = ["## 过往相关经验（按相关性排序）"]
    for i, exp in enumerate(experiences, 1):
        tags = json.loads(exp["tags"]) if isinstance(exp.get("tags"), str) else []
        tag_str = ", ".join(tags[:5])
        lines.append(
            f"\n### 经验 #{i}\n"
            f"教训: {exp['lesson']}\n"
            f"根因: {exp['root_cause']}\n"
            f"改进: {exp['improvement']}\n"
            f"标签: [{tag_str}]\n"
            f"调用次数: {exp['usage_count']}, 有效: {exp['successful_hits']}"
        )
    return "\n".join(lines)


def build_market_context(symbol: str, snapshot: dict) -> str:
    """构建市场数据上下文"""
    return json.dumps(snapshot, indent=2, ensure_ascii=False)


def run_analysis(symbol: str) -> Optional[dict]:
    """
    执行一次完整的分析循环：
    1. 采集市场数据
    2. 检索经验
    3. 构建提示词
    4. 调用 Hermes
    5. 写入决策快照
    """
    conn = get_conn()
    
    try:
        # 1. 采集
        snapshot = collect_market_snapshot(symbol)
        if not snapshot.get("price"):
            print(f"[analysis] {symbol}: No price data, skipping")
            return None
        
        # 写入市场日志
        from market_data import log_market_conditions
        log_market_conditions(conn, symbol, snapshot)
        
        # 1.5 场景分类（精细标签）
        from scene_classifier import SceneClassifier
        scene = SceneClassifier.classify(snapshot)
        scene_tags = scene["scene_tags"]
        scene_summary = scene["summary"]
        print(f"[analysis] {symbol} 场景: {scene_summary}")
        
        # 2. 检索经验（使用场景标签）
        experiences = search_experiences(
            conn, symbol=symbol, market_regime=scene["regime"],
            rsi_zone=scene["rsi_zone"], scene_tags=scene_tags,
            limit=TRADING.MAX_EXPERIENCES_TO_LOAD
        )
        
        # 3. 统计
        stats = get_recent_stats(conn)
        
        # 4. 构建提示词
        prompt = load_template(
            "analysis_prompt.txt",
            current_time=time.strftime("%Y-%m-%d %H:%M:%S"),
            symbol=symbol,
            market_context=build_market_context(symbol, snapshot),
            scene_summary=scene_summary,
            scene_tags=json.dumps(scene_tags, ensure_ascii=False),
            relevant_experiences=build_experience_context(experiences),
            positions_summary=_get_positions_summary(conn, symbol),
            weekly_stats=json.dumps(stats, ensure_ascii=False),
            min_conviction_threshold=TRADING.MIN_CONVICTION_THRESHOLD,
        )
        
        # 5. 调用 Hermes
        result = call_hermes(prompt)
        if not result:
            print(f"[analysis] {symbol}: Hermes returned no result")
            return None
        
        # 6. 写入决策快照
        exp_ids = json.dumps([e["id"] for e in experiences]) if experiences else "[]"
        
        snap_data = {
            "symbol": symbol,
            "direction": result.get("action", "hold"),
            "entry_price": result.get("entry_zone", {}).get("min") if result.get("action") in ("long", "short") else None,
            "target_price": result.get("target"),
            "stop_loss": result.get("stop_loss"),
            "position_size": result.get("position_pct"),
            "conviction": result.get("conviction", 50),
            "market_temp": json.dumps({"fng": snapshot["fear_greed"]}),
            "technical_snapshot": json.dumps({
                "rsi_14": snapshot["rsi_1h"], "adx": snapshot["adx"],
                "macd": snapshot["macd"], "change_15m": snapshot["change_15m"],
                "change_1h": snapshot["change_1h"], "change_4h": snapshot["change_4h"],
                "volume_ratio": snapshot["volume_ratio"],
            }),
            "orderbook_snapshot": "{}",
            "smart_money_flow": json.dumps({
                "funding_rate": snapshot["funding_rate"],
                "long_short_ratio": snapshot["long_short_ratio"],
            }),
            "macro_snapshot": "{}",
            "polymarket_snapshot": "{}",
            "reasoning": result.get("reasoning", ""),
            "experience_ids": exp_ids,
            "scene_tags": json.dumps(scene_tags),
            "scene_summary": scene_summary,
        }
        snap_id = insert_snapshot(conn, snap_data)
        
        # 7. 更新经验使用计数
        if experiences and result.get("experience_applicable"):
            for exp in result["experience_applicable"]:
                was_success = exp.get("applicable", False)
                from db import increment_experience_usage
                increment_experience_usage(conn, exp.get("id"), was_success)
        
        result["snapshot_id"] = snap_id
        result["symbol"] = symbol
        print(f"[analysis] {symbol}: {result.get('action','?')} (conviction={result.get('conviction','?')})")
        
        return result
        
    finally:
        conn.close()


# _detect_regime / _detect_rsi_zone 已由 SceneClassifier.classify() 替代
# 保留兼容过渡

def _detect_regime(snapshot: dict) -> str:
    try:
        from scene_classifier import SceneClassifier
        return SceneClassifier.classify(snapshot)["regime"]
    except ImportError:
        return "ranging"


def _detect_rsi_zone(snapshot: dict) -> Optional[str]:
    rsi = snapshot.get("rsi_1h", 50)
    if rsi < 30:
        return "oversold"
    elif rsi > 70:
        return "overbought"
    return "neutral"


def _get_positions_summary(conn, current_symbol: str) -> str:
    """获取当前持仓摘要"""
    rows = conn.execute("""
        SELECT symbol, direction, entry_price, position_size, conviction
        FROM decision_snapshots
        WHERE verdict IS NULL AND direction IN ('long','short')
        ORDER BY created_at DESC
        LIMIT 5
    """).fetchall()
    if not rows:
        return "当前无持仓。"
    lines = ["## 当前持仓"]
    for r in rows:
        d = dict(r)
        marker = " ⬅️" if d["symbol"] == current_symbol else ""
        lines.append(f"- {d['symbol']} {d['direction']} @ ${d['entry_price']} ({d['position_size']}%%, conviction={d['conviction']}){marker}")
    return "\n".join(lines)
