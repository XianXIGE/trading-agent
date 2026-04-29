"""
自我进化交易 Agent — 系统配置
所有参数集中管理，方便规则优化器动态调整
"""
import os
from pathlib import Path

# === 路径 ===
BASE_DIR = Path(__file__).parent
DB_PATH = os.getenv("TRADING_DB_PATH", str(BASE_DIR / "data" / "trading.db"))
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
TEMPLATE_DIR = BASE_DIR / "templates"

# === 交易参数 ===
SYMBOLS = os.getenv("TRADING_SYMBOLS", "ETHUSDT,BTCUSDT,SOLUSDT,DOGEUSDT,1000PEPEUSDT").split(",")

# === OpenClaw 通知 ===
NOTIFY_CHANNEL = os.getenv("NOTIFY_CHANNEL", "openclaw-weixin")
NOTIFY_TARGET = os.getenv("NOTIFY_TARGET", "o9cq80447V5jFxBV3NiqIHqLaKtk@im.wechat")

# === 主分析轮（交易日 9:00 13:00 17:00 21:00 1:00 5:00）===
ANALYSIS_HOURS = [1, 5, 9, 13, 17, 21]

# === 决策参数（规则优化器可修改）===
class TRADING:
    # 核心门槛
    MIN_CONVICTION_THRESHOLD = 65          # 最小 Conviction 分数才开仓
    MAX_POSITION_PCT_PER_TRADE = 15        # 单笔仓位占净值%
    MAX_TOTAL_POSITIONS = 3                # 最大同时持仓数
    MAX_DAILY_TRADES = 3                   # 每日最大交易次数

    # 止损风控
    STOP_LOSS_ATR_MULTIPLIER = 1.8         # ATR 止损倍数
    STOP_LOSS_FIXED_PCT = 2.5              # 固定止损%
    TRAILING_STOP_ACTIVATE_PCT = 0.8       # 浮盈超此比例激活移动止损
    TRAILING_STOP_CALLBACK_PCT = 1.5       # 移动止损回撤比例

    # 止盈
    TAKE_PROFIT_LEVELS = [
        (0.5, 0.25),   # 浮盈0.5R, 平25%
        (1.0, 0.25),   # 浮盈1.0R, 再平25%
        (1.5, 0.25),   # 浮盈1.5R, 再平25%
        (2.0, 0.25),   # 浮盈2.0R, 平剩余
    ]

    # 复盘中止
    MAX_CONSECUTIVE_LOSSES = 4             # 连续亏损超过此数，自动暂停交易
    COOLDOWN_AFTER_LOSS_MINUTES = 120      # 止损后冷却时间
    DAILY_LOSS_LIMIT_PCT = 8.0             # 日亏损上限%

    # 经验调用
    MAX_EXPERIENCES_TO_LOAD = 5            # 每次注入的TOP经验数

    # 标记(用于反馈循环)
    WIN_RATE_DOWNGRADE_THRESHOLD = 0.45    # 胜率低于此值时收紧规则
    WIN_RATE_UPGRADE_THRESHOLD = 0.55      # 胜率高于此值时放松规则


# === 数据采集 ===
class DATA:
    BINANCE_API_BASE = "https://api.binance.com"
    BINANCE_FAPI_BASE = "https://fapi.binance.com"
    FEAR_GREED_URL = "https://api.alternative.me/fng/"
    POLYMARKET_API = "https://gamma-api.polymarket.com"

    # 分析周期
    INTERVALS = {
        "short": "15m",
        "medium": "1h",
        "long": "4h",
    }


# === LLM ===
class LLM:
    # Hermes 配置（走 OpenClaw 调用链）
    MODEL = os.getenv("TRADING_LLM_MODEL", "deepseek/deepseek-chat")

    # 提示词模板
    TEMPLATE_ANALYSIS = TEMPLATE_DIR / "analysis_prompt.txt"
    TEMPLATE_DEBRIEF = TEMPLATE_DIR / "debrief_prompt.txt"
