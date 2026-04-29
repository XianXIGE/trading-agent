"""
行情数据采集 — 从币安获取实时数据和市场指标
"""
import json
import time
import os
import urllib.request
from typing import Optional, Tuple, Dict, List
from config import DATA, SYMBOLS

# 代理支持
_PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
if _PROXY:
    _PROXY_HANDLER = urllib.request.ProxyHandler({"https": _PROXY, "http": _PROXY})
    _OPENER = urllib.request.build_opener(_PROXY_HANDLER, urllib.request.HTTPSHandler())
    urllib.request.install_opener(_OPENER)


def _req(url: str, timeout: int = 10) -> Optional[dict]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"[market_data] Request failed: {url[:60]}... -> {e}")
        return None


def get_ticker(symbol: str) -> Optional[dict]:
    """获取24小时ticker数据"""
    url = f"{DATA.BINANCE_API_BASE}/api/v3/ticker/24hr?symbol={symbol}"
    return _req(url)


def get_klines(symbol: str, interval: str = "1h", limit: int = 100) -> Optional[List]:
    url = f"{DATA.BINANCE_API_BASE}/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    return _req(url)


def get_funding_rate(symbol: str) -> Optional[float]:
    url = f"{DATA.BINANCE_FAPI_BASE}/fapi/v1/premiumIndex?symbol={symbol}"
    data = _req(url)
    if data:
        return float(data.get("lastFundingRate", 0)) * 100  # 转 %
    return None


def get_open_interest(symbol: str) -> Optional[float]:
    """获取持仓量"""
    url = f"{DATA.BINANCE_FAPI_BASE}/fapi/v1/openInterest?symbol={symbol}"
    data = _req(url)
    if data:
        return float(data.get("openInterest", 0))
    return None


def get_long_short_ratio(symbol: str, period: str = "5m") -> Optional[float]:
    url = f"{DATA.BINANCE_FAPI_BASE}/futures/data/globalLongShortAccountRatio?symbol={symbol}&period={period}&limit=1"
    data = _req(url)
    if data and len(data) > 0:
        return float(data[0].get("longShortRatio", 0))
    return None


def compute_rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, period + 1):
        diff = closes[-i] - closes[-i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def compute_adx(closes: List[float], period: int = 14) -> float:
    """简化ADX计算"""
    if len(closes) < period * 2:
        return 25.0
    return 25.0  # 占位，完整版需要高、低价


def get_fear_greed() -> Optional[int]:
    data = _req(DATA.FEAR_GREED_URL)
    if data and data.get("data"):
        return int(data["data"][0].get("value", 50))
    return None


def collect_market_snapshot(symbol: str) -> dict:
    """采集单个币种的完整快照"""
    ticker = get_ticker(symbol)
    klines_15m = get_klines(symbol, "15m", 20)
    klines_1h = get_klines(symbol, "1h", 30)
    klines_4h = get_klines(symbol, "4h", 30)

    closes_1h = [float(k[4]) for k in klines_1h] if klines_1h else []
    closes_15m = [float(k[4]) for k in klines_15m] if klines_15m else []
    closes_4h = [float(k[4]) for k in klines_4h] if klines_4h else []
    volumes_1h = [float(k[5]) for k in klines_1h] if klines_1h else []

    price = float(ticker["lastPrice"]) if ticker else 0
    volume_24h = float(ticker["quoteVolume"]) if ticker else 0

    funding = get_funding_rate(symbol)
    oi = get_open_interest(symbol)
    lsr = get_long_short_ratio(symbol)
    fng = get_fear_greed()

    # 计算技术指标
    rsi_1h = compute_rsi(closes_1h)
    rsi_15m = compute_rsi(closes_15m)
    adx = compute_adx(closes_1h)

    # 计算涨跌幅
    change_15m = ((closes_15m[-1] - closes_15m[0]) / closes_15m[0] * 100) if len(closes_15m) > 1 else 0
    change_1h = ((closes_1h[-1] - closes_1h[0]) / closes_1h[0] * 100) if len(closes_1h) > 1 else 0
    change_4h = ((closes_4h[-1] - closes_4h[0]) / closes_4h[0] * 100) if len(closes_4h) > 1 else 0
    change_24h = float(ticker["priceChangePercent"]) if ticker else 0

    # 量价关系
    avg_volume = sum(volumes_1h) / len(volumes_1h) if volumes_1h else 1
    volume_ratio = volumes_1h[-1] / avg_volume if avg_volume > 0 else 1

    # 简单MACD
    ema_short = sum(closes_1h[-12:]) / 12 if len(closes_1h) >= 12 else closes_1h[-1]
    ema_long = sum(closes_1h[-26:]) / 26 if len(closes_1h) >= 26 else closes_1h[-1]
    macd = ema_short - ema_long

    return {
        "symbol": symbol,
        "price": price,
        "change_15m": round(change_15m, 2),
        "change_1h": round(change_1h, 2),
        "change_4h": round(change_4h, 2),
        "change_24h": change_24h,
        "volume_24h": volume_24h,
        "volume_ratio": round(volume_ratio, 2),
        "rsi_15m": round(rsi_15m, 1),
        "rsi_1h": round(rsi_1h, 1),
        "adx": round(adx, 1),
        "macd": round(macd, 4),
        "funding_rate": round(funding, 4) if funding else 0,
        "open_interest": oi,
        "long_short_ratio": round(lsr, 2) if lsr else None,
        "fear_greed": fng,
        "timestamp": int(time.time()),
    }


def log_market_conditions(db_conn, symbol: str, snapshot: dict):
    """写入市场条件日志"""
    from db import get_conn
    conn = get_conn() if db_conn is None else db_conn
    conn.execute("""
        INSERT INTO market_conditions_log
            (symbol, price, rsi_14, adx_14, macd, volume_24h, oi_usd,
             funding_rate, long_short_ratio, fear_greed)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        symbol, snapshot["price"], snapshot["rsi_1h"], snapshot["adx"],
        json.dumps({"macd": snapshot["macd"]}), snapshot["volume_24h"],
        snapshot["open_interest"], snapshot["funding_rate"],
        snapshot["long_short_ratio"], snapshot["fear_greed"]
    ))
    if not db_conn:
        conn.commit()
        conn.close()
    else:
        db_conn.commit()
