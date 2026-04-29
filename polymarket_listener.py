"""
Polymarket 监听器 — 扫描 Polymarket 盘口 + 关联代币预期
"""
import json, time, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DATA


def scan_events(limit: int = 20) -> list:
    """
    扫描 Polymarket 热门事件
    返回事件列表，每个包含：标题、盘口赔率、到期时间、关联代币
    """
    import urllib.request
    
    url = f"{DATA.POLYMARKET_API}/events?closed=false&limit={limit}&tag=markets"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            events = json.loads(r.read().decode())
        
        results = []
        for event in events[:limit]:
            # 提取事件信息
            title = event.get("title", "")
            end_date = event.get("endDate", "")
            
            # 提取市场盘口
            markets = event.get("markets", [])
            outcomes = []
            for market in markets:
                outcomes_data = market.get("outcomes", "")
                outcome_prices = market.get("outcomePrices", "")
                
                if outcomes_data and outcome_prices:
                    try:
                        outcome_list = json.loads(outcomes_data) if isinstance(outcomes_data, str) else outcomes_data
                        price_list = json.loads(outcome_prices) if isinstance(outcome_prices, str) else outcome_prices
                        for i, name in enumerate(outcome_list):
                            if i < len(price_list):
                                outcomes.append({
                                    "name": name,
                                    "price": float(price_list[i]) * 100  # 转 %
                                })
                    except (json.JSONDecodeError, ValueError):
                        pass
            
            # 检测关联代币（标题中匹配币种名）
            related_tokens = _detect_related_tokens(title)
            
            if outcomes:
                results.append({
                    "title": title,
                    "end_date": end_date,
                    "outcomes": outcomes,
                    "related_tokens": related_tokens,
                    "scanned_at": int(time.time()),
                })
        
        return results
    
    except Exception as e:
        print(f"[polymarket] Scan failed: {e}")
        return []


def scan_token_odds(token: str) -> dict:
    """
    搜索特定代币在 Polymarket 上的所有相关盘口
    """
    import urllib.request
    from urllib.parse import quote
    
    query = quote(token)
    url = f"{DATA.POLYMARKET_API}/events?tag=markets&limit=10&title={query}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            events = json.loads(r.read().decode())
        
        token_events = []
        for event in events:
            for market in event.get("markets", []):
                outcomes = market.get("outcomes", "")
                prices = market.get("outcomePrices", "")
                if outcomes and prices:
                    try:
                        o_list = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
                        p_list = json.loads(prices) if isinstance(prices, str) else prices
                        token_events.append({
                            "event": event.get("title", ""),
                            "market": market.get("question", ""),
                            "outcomes": [{"name": o_list[i], "probability": float(p_list[i]) * 100}
                                        for i in range(min(len(o_list), len(p_list)))],
                        })
                    except:
                        pass
        
        return {
            "token": token,
            "events": token_events,
            "scanned_at": int(time.time()),
        }
    
    except Exception as e:
        return {"token": token, "events": [], "error": str(e)}


def check_signals(current_events: list, last_events: list) -> list:
    """
    对比两次扫描结果，检测盘口显著变化
    返回变化列表，用于触发即时分析
    """
    changes = []
    
    if not last_events:
        return changes
    
    # 构建当前和上次的索引
    current_map = {}
    for e in current_events:
        current_map[e["title"]] = e
    
    last_map = {}
    for e in last_events:
        last_map[e["title"]] = e
    
    # 检测变化
    for title, current in current_map.items():
        last = last_map.get(title)
        if not last:
            changes.append({"event": title, "type": "new_event", "detail": "新事件出现"})
            continue
        
        for c_outcome in current.get("outcomes", []):
            for l_outcome in last.get("outcomes", []):
                if c_outcome["name"] == l_outcome["name"]:
                    diff = abs(c_outcome["price"] - l_outcome["price"])
                    if diff > 10:  # 盘口变化超过10%
                        changes.append({
                            "event": title,
                            "type": "odds_shift",
                            "outcome": c_outcome["name"],
                            "from": l_outcome["price"],
                            "to": c_outcome["price"],
                            "diff": round(diff, 1),
                        })
    
    return changes


def _detect_related_tokens(title: str) -> list:
    """从事件标题提取关联代币"""
    known_tokens = {
        "ETH": ["ETH", "Ethereum", "以太坊"],
        "BTC": ["BTC", "Bitcoin", "比特币"],
        "SOL": ["SOL", "Solana"],
        "DOGE": ["DOGE", "Dogecoin"],
        "PEPE": ["PEPE"],
        "BNB": ["BNB", "BSC"],
        "ARB": ["ARB", "Arbitrum"],
        "OP": ["OP", "Optimism"],
    }
    
    related = []
    title_lower = title.lower()
    for token, keywords in known_tokens.items():
        for kw in keywords:
            if kw.lower() in title_lower:
                related.append(token)
                break
    
    return related
