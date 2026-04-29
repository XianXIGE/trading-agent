"""
回测器 — 用历史K线数据回测策略效果
验证 Hermes 的历史分析信号在实际价格走势中的表现
"""
import json, time, os, sys
from typing import List, Dict, Optional
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_data import get_klines, compute_rsi


class Backtester:
    """
    回测引擎
    用 Hermes 分析策略在历史数据上的表现
    """
    
    def __init__(self, initial_balance: float = 1000.0, maker_fee: float = 0.02, taker_fee: float = 0.04):
        self.balance = initial_balance
        self.initial_balance = initial_balance
        self.maker_fee = maker_fee / 100
        self.taker_fee = taker_fee / 100
        self.trades = []
        self.equity_curve = []
    
    def run(self, symbol: str, days: int = 30, interval: str = "1h") -> dict:
        """
        运行一次完整回测，遍历历史数据模拟交易
        
        逻辑：
        1. 加载历史K线
        2. 每隔 X 小时模拟一次分析信号
        3. 如果信号是 long/short，模拟开仓+设置止损
        4. 跟踪24小时看结果
        """
        klines = get_klines(symbol, interval, days * 24)
        if not klines or len(klines) < 50:
            return {"error": "数据不足", "symbol": symbol}
        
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
        
        print(f"[backtest] {symbol}: {len(candles)} 根K线 ({days}天)")
        
        # 检查频率：每6小时检查一次
        step = 6
        results = []
        
        for i in range(20, len(candles) - 24, step):
            batch = candles[i - 20:i + 1]
            future = candles[i + 1:i + 25]
            
            current = batch[-1]
            
            # 计算技术指标
            closes = [c["close"] for c in batch]
            rsi = compute_rsi(closes)
            volume_avg = sum(c["volume"] for c in batch) / len(batch)
            volume_ratio = current["volume"] / volume_avg if volume_avg > 0 else 1
            change_24h = (current["close"] - batch[0]["close"]) / batch[0]["close"] * 100
            
            # 简单信号生成
            signal = self._simple_signal(rsi, change_24h, volume_ratio)
            
            if signal["action"] == "hold":
                continue
            
            # 模拟开仓
            entry_price = current["close"]
            stop_loss = signal.get("stop_loss")
            target = signal.get("target")
            pnl_24h = None
            
            # 24小时内是否触发止损或止盈
            for fc in future[:24]:
                if signal["action"] == "long":
                    if stop_loss and fc["low"] <= stop_loss:
                        pnl_24h = (stop_loss - entry_price) / entry_price * 100 - self.taker_fee * 100
                        break
                    elif target and fc["high"] >= target:
                        pnl_24h = (target - entry_price) / entry_price * 100 - self.taker_fee * 100
                        break
                else:  # short
                    if stop_loss and fc["high"] >= stop_loss:
                        pnl_24h = (entry_price - stop_loss) / entry_price * 100 - self.taker_fee * 100
                        break
                    elif target and fc["low"] <= target:
                        pnl_24h = (entry_price - target) / entry_price * 100 - self.taker_fee * 100
                        break
            
            # 没触止损/止盈，取24小时后收盘价
            if pnl_24h is None:
                exit_price = future[23]["close"]
                if signal["action"] == "long":
                    pnl_24h = (exit_price - entry_price) / entry_price * 100 - self.taker_fee * 100
                else:
                    pnl_24h = (entry_price - exit_price) / entry_price * 100 - self.taker_fee * 100
            
            self.balance *= (1 + pnl_24h / 100 * 0.1)  # 假设只用10%仓位
            
            results.append({
                "time": current["time"],
                "action": signal["action"],
                "entry": entry_price,
                "pnl_24h": round(pnl_24h, 2),
                "rsi": rsi,
                "reason": signal["reason"],
            })
        
        # 统计
        wins = sum(1 for r in results if r["pnl_24h"] > 0)
        losses = sum(1 for r in results if r["pnl_24h"] <= 0)
        total = len(results)
        
        report = {
            "symbol": symbol,
            "period": f"{days}天",
            "interval": interval,
            "total_signals": total,
            "wins": wins,
            "losses": losses,
            "win_rate": round(wins / max(total, 1) * 100, 1),
            "final_balance": round(self.balance, 2),
            "return_pct": round((self.balance - self.initial_balance) / self.initial_balance * 100, 1),
            "avg_pnl": round(sum(r["pnl_24h"] for r in results) / max(total, 1), 2),
            "max_win": round(max((r["pnl_24h"] for r in results), default=0), 2),
            "max_loss": round(min((r["pnl_24h"] for r in results), default=0), 2),
            "trades": results[-20:] if total > 0 else [],
        }
        
        return report
    
    def _simple_signal(self, rsi: float, change_24h: float, volume_ratio: float) -> dict:
        """
        简单信号生成规则
        后期可以替换为 Hermes 分析结果
        """
        if rsi < 30 and change_24h < -3:
            # 超卖 + 跌 → 反弹预期
            return {
                "action": "long",
                "stop_loss": 0,  # 动态止损
                "target": 0,
                "reason": f"RSI={rsi:.0f}超卖,24h跌{change_24h:.1f}%"
            }
        elif rsi > 70 and change_24h > 5:
            # 超买 + 涨 → 过热
            return {
                "action": "short",
                "stop_loss": 0,
                "target": 0,
                "reason": f"RSI={rsi:.0f}超买,24h涨{change_24h:.1f}%"
            }
        return {"action": "hold", "reason": "无信号"}


def run_backtest(symbol: str = "ETHUSDT", days: int = 60) -> dict:
    """快捷回测"""
    bt = Backtester()
    return bt.run(symbol, days)


if __name__ == "__main__":
    import json
    result = run_backtest("ETHUSDT", 30)
    print(json.dumps(result, indent=2, ensure_ascii=False))
