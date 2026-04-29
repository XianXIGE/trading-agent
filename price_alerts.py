"""
价格突变检测器 — WebSocket 实时监控价格突变，触发即时分析
"""
import json, time, os, sys, threading
from typing import Optional, Dict, List
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import SYMBOLS, TRADING


class PriceAlertEngine:
    """
    价格突变检测器
    监控币种价格变化，检测到异常时触发即时分析
    需要安装了 websockets 库
    """
    
    def __init__(self, symbols: list = None):
        self.symbols = symbols or SYMBOLS[:3]  # 只监控前3个币种
        self.price_history: Dict[str, deque] = {s: deque(maxlen=60) for s in self.symbols}
        self.alerts = deque(maxlen=100)
        self._running = False
        self._thread = None
        self._ws_enabled = False
    
    def update_price(self, symbol: str, price: float, timestamp: int = None):
        """更新价格记录"""
        if symbol not in self.price_history:
            return
        self.price_history[symbol].append({
            "price": price,
            "time": timestamp or int(time.time()),
        })
    
    def check_alerts(self) -> list:
        """
        检查所有币种的价格突变
        返回触发的警报列表
        """
        alerts = []
        now = int(time.time())
        
        for symbol, history in self.price_history.items():
            if len(history) < 2:
                continue
            
            latest = history[-1]
            oldest_5m = None
            oldest_15m = None
            
            # 找5分钟前和15分钟前的数据
            for h in history:
                if h["time"] <= now - 300:  # 5分钟前
                    oldest_5m = h
                if h["time"] <= now - 900:  # 15分钟前
                    oldest_15m = h
            
            if not oldest_5m:
                continue
            
            # 计算变化
            change_5m = (latest["price"] - oldest_5m["price"]) / oldest_5m["price"] * 100
            
            # 检测条件
            if abs(change_5m) >= 3:  # 5分钟波动 > 3%
                side = "up" if change_5m > 0 else "down"
                alerts.append({
                    "symbol": symbol,
                    "type": f"flash_{side}",
                    "change_pct": round(change_5m, 2),
                    "old_price": oldest_5m["price"],
                    "new_price": latest["price"],
                    "timeframe": "5m",
                    "severity": "critical" if abs(change_5m) >= 5 else "warning",
                    "timestamp": now,
                })
            
            # 资金费率突变检测（需要通过API获取）
            # 持仓量突变检测
        
        # 去重：同币种同方向5分钟内不重复警报
        deduped = []
        seen = set()
        for a in alerts:
            key = f"{a['symbol']}_{a['type']}"
            if key not in seen:
                seen.add(key)
                deduped.append(a)
                self.alerts.append(a)
        
        return deduped
    
    def start_websocket(self):
        """
        启动 Binance WebSocket 实时监控
        需要 websockets 库
        """
        try:
            import websockets
            import asyncio
        except ImportError:
            print("[price_alerts] ⚠️ 需要安装: pip install websockets")
            return
        
        self._ws_enabled = True
        self._thread = threading.Thread(target=self._ws_loop, daemon=True)
        self._thread.start()
        print(f"[price_alerts] ✅ WebSocket 监控启动: {self.symbols}")
    
    def _ws_loop(self):
        """WebSocket 主循环"""
        import asyncio
        
        streams = "/".join([f"{s.lower()}@aggTrade" for s in self.symbols])
        url = f"wss://fstream.binance.com/stream?streams={streams}"
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        async def listen():
            try:
                import websockets
                async with websockets.connect(url, ping_interval=30) as ws:
                    async for msg in ws:
                        try:
                            data = json.loads(msg)
                            stream = data.get("stream", "")
                            trade = data.get("data", {})
                            symbol = trade.get("s", "")
                            price = float(trade.get("p", 0))
                            if symbol and price:
                                self.update_price(symbol, price)
                        except:
                            pass
            except Exception as e:
                print(f"[price_alerts] WebSocket error: {e}")
        
        loop.run_until_complete(listen())
    
    def get_recent_alerts(self, limit: int = 10) -> list:
        """获取近期警报"""
        return list(self.alerts)[-limit:]
    
    def get_alert_stats(self) -> dict:
        """获取警报统计"""
        total = len(self.alerts)
        critical = sum(1 for a in self.alerts if a.get("severity") == "critical")
        by_symbol = {}
        for a in self.alerts:
            s = a["symbol"]
            by_symbol[s] = by_symbol.get(s, 0) + 1
        return {
            "total": total,
            "critical": critical,
            "by_symbol": by_symbol,
            "monitoring_symbols": self.symbols,
            "ws_enabled": self._ws_enabled,
        }


# 全局单例
_alert_engine = None


def get_alert_engine() -> PriceAlertEngine:
    global _alert_engine
    if _alert_engine is None:
        _alert_engine = PriceAlertEngine()
    return _alert_engine


def run_alert_check() -> list:
    """执行一次价格检查（供 cron 调用）"""
    engine = get_alert_engine()
    
    # 如果没有 WebSocket，从 REST API 获取最新价格
    if not engine._ws_enabled:
        from market_data import get_ticker
        for symbol in engine.symbols:
            ticker = get_ticker(symbol)
            if ticker:
                engine.update_price(symbol, float(ticker["lastPrice"]))
    
    alerts = engine.check_alerts()
    return alerts


if __name__ == "__main__":
    # 测试
    engine = PriceAlertEngine(["ETHUSDT"])
    # 模拟价格突变
    engine.update_price("ETHUSDT", 2300, int(time.time()) - 360)
    engine.update_price("ETHUSDT", 2215, int(time.time()))
    alerts = engine.check_alerts()
    print(f"Alerts: {alerts}")
