"""
实盘执行引擎 — 接入 Binance/OKX API 执行真实交易
"""
import json, time, os, sys, hmac, hashlib, urllib.request
from typing import Optional, Dict, List
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import TRADING


class BinanceExecutor:
    """
    币安合约实盘执行器
    使用 API Key 签名认证，支持市价/限价开仓平仓
    """
    
    def __init__(self, api_key: str = "", api_secret: str = ""):
        self.api_key = api_key or os.environ.get("BINANCE_API_KEY", "")
        self.api_secret = api_secret or os.environ.get("BINANCE_API_SECRET", "")
        self.base_url = "https://fapi.binance.com"
        
        if not self.api_key or not self.api_secret:
            print("[executor] ⚠️ Binance API Key 未配置，交易将仅写入数据库（模拟模式）")
            self._dry_run = True
        else:
            self._dry_run = False
    
    def _sign(self, params: dict) -> str:
        query_string = urlencode(params)
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            query_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return query_string + f"&signature={signature}"
    
    def _request(self, method: str, path: str, params: dict = None) -> Optional[dict]:
        if self._dry_run:
            return None
        
        import urllib.request as req_lib
        params = params or {}
        params["timestamp"] = int(time.time() * 1000)
        query = self._sign(params)
        url = f"{self.base_url}{path}?{query}"
        
        request = req_lib.Request(url, method=method)
        request.add_header("X-MBX-APIKEY", self.api_key)
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        
        try:
            with req_lib.urlopen(request, timeout=10) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            print(f"[executor] API Error: {e}")
            return None
    
    def get_account_balance(self) -> Optional[float]:
        """获取USDT账户余额"""
        data = self._request("GET", "/fapi/v2/account")
        if data and "assets" in data:
            for asset in data["assets"]:
                if asset["asset"] == "USDT":
                    return float(asset["walletBalance"])
        return None
    
    def get_position(self, symbol: str) -> Optional[dict]:
        """获取单个币种持仓"""
        data = self._request("GET", "/fapi/v2/positionRisk", {"symbol": symbol})
        if data and len(data) > 0:
            pos = data[0]
            if float(pos.get("positionAmt", 0)) != 0:
                return {
                    "symbol": pos["symbol"],
                    "amount": float(pos["positionAmt"]),
                    "entry_price": float(pos["entryPrice"]),
                    "mark_price": float(pos["markPrice"]),
                    "pnl": float(pos["unRealizedProfit"]),
                    "leverage": int(pos["leverage"]),
                    "direction": "long" if float(pos["positionAmt"]) > 0 else "short",
                }
        return None
    
    def open_position(self, symbol: str, side: str, usdt_amount: float,
                      leverage: int = 2, reduce_only: bool = False) -> Optional[dict]:
        """
        开仓
        side: "BUY"(开多) / "SELL"(开空)
        usdt_amount: 使用USDT金额
        """
        if self._dry_run:
            return {"dry_run": True, "symbol": symbol, "side": side, "amount": usdt_amount}
        
        # 先设置杠杆
        self._request("POST", "/fapi/v1/leverage", {"symbol": symbol, "leverage": leverage})
        
        # 获取当前价格计算数量
        ticker = self._request("GET", "/fapi/v1/ticker/price", {"symbol": symbol})
        if not ticker:
            return None
        price = float(ticker["price"])
        quantity = round(usdt_amount / price, 3)
        
        if quantity < 0.001:
            print(f"[executor] 数量太小: {quantity}")
            return None
        
        order = {
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
            "quantity": quantity,
            "reduceOnly": "true" if reduce_only else "false",
        }
        
        result = self._request("POST", "/fapi/v1/order", order)
        if result:
            print(f"[executor] ✅ {side} {symbol} {quantity}@~${price}")
        return result
    
    def close_position(self, symbol: str, direction: str) -> Optional[dict]:
        """
        平仓
        direction: "long" -> 卖出平多, "short" -> 买入平空
        """
        close_side = "SELL" if direction == "long" else "BUY"
        return self.open_position(symbol, close_side, 0, reduce_only=True)
    
    def set_stop_loss(self, symbol: str, direction: str, stop_price: float) -> Optional[dict]:
        """设置止损单"""
        side = "SELL" if direction == "long" else "BUY"
        order = {
            "symbol": symbol,
            "side": side,
            "type": "STOP_MARKET",
            "stopPrice": round(stop_price, 2),
            "closePosition": "true",
        }
        return self._request("POST", "/fapi/v1/order", order)
    
    def set_take_profit(self, symbol: str, direction: str, target_price: float,
                        quantity_pct: float = 0.25) -> Optional[dict]:
        """设置止盈单"""
        side = "SELL" if direction == "long" else "BUY"
        order = {
            "symbol": symbol,
            "side": side,
            "type": "LIMIT",
            "timeInForce": "GTC",
            "price": round(target_price, 2),
            "quantity": str(round(quantity_pct, 3)),
        }
        return self._request("POST", "/fapi/v1/order", order)


class OKXExecutor:
    """OKX 合约执行器（简化版）"""
    
    def __init__(self, api_key: str = "", secret_key: str = "", passphrase: str = ""):
        self.api_key = api_key or os.environ.get("OKX_API_KEY", "")
        self.secret_key = secret_key or os.environ.get("OKX_SECRET_KEY", "")
        self.passphrase = passphrase or os.environ.get("OKX_PASSPHRASE", "")
        self.base_url = "https://www.okx.com"
        
        if not all([self.api_key, self.secret_key, self.passphrase]):
            print("[executor] ⚠️ OKX API 未完整配置")
            self._dry_run = True
        else:
            self._dry_run = False


def execute_decision(snapshot_id: str, decision: dict, exchange: str = "binance") -> Optional[dict]:
    """
    执行交易决策的统一入口
    从决策快照中提取交易参数 -> 通过对应交易所执行
    """
    from db import get_conn, get_snapshot_by_id
    
    conn = get_conn()
    snap = get_snapshot_by_id(conn, snapshot_id)
    conn.close()
    
    if not snap:
        print(f"[execute] 快照不存在: {snapshot_id}")
        return None
    
    action = snap["direction"]
    if action not in ("long", "short"):
        return None
    
    executor = (OKXExecutor() if exchange == "okx" else BinanceExecutor())
    
    # 模拟模式：只更新数据库状态，不真正下单
    if executor._dry_run:
        print(f"[execute] 📝 模拟交易: {snap['symbol']} {action}")
        return {
            "status": "simulated",
            "symbol": snap["symbol"],
            "action": action,
            "entry_price": snap["entry_price"],
            "stop_loss": snap["stop_loss"],
            "target": snap["target_price"],
        }
    
    # 实盘模式
    side = "BUY" if action == "long" else "SELL"
    result = executor.open_position(
        symbol=snap["symbol"],
        side=side,
        usdt_amount=snap.get("position_size", TRADING.MAX_POSITION_PCT_PER_TRADE),
    )
    
    if result:
        # 设置止损
        if snap.get("stop_loss"):
            executor.set_stop_loss(snap["symbol"], action, snap["stop_loss"])
        # 记录到数据库
        from db import get_conn, insert_trade
        conn = get_conn()
        insert_trade(conn, {
            "snapshot_id": snapshot_id,
            "symbol": snap["symbol"],
            "direction": action,
            "entry_price": snap["entry_price"],
            "entry_time": int(time.time()),
            "quantity": 0,
            "tags": json.dumps(["live"]),
        })
        conn.close()
    
    return result
