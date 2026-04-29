"""
数据库层 — SQLite
包含所有表的创建 + CRUD 操作
"""
import sqlite3
import json
import time
from pathlib import Path
from typing import Optional, List, Dict, Any
from config import DB_PATH

# 确保目录存在
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

# ========== 初始化 ==========

SCHEMA_SQL = """
-- 1. 决策快照
CREATE TABLE IF NOT EXISTS decision_snapshots (
    id              TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    created_at      INTEGER NOT NULL DEFAULT (strftime('%s','now')),
    reviewed_at     INTEGER,
    symbol          TEXT NOT NULL,
    direction       TEXT NOT NULL CHECK(direction IN ('long','short','close','hold')),
    entry_price     REAL,
    target_price    REAL,
    stop_loss       REAL,
    position_size   REAL,
    conviction      INTEGER NOT NULL CHECK(conviction BETWEEN 1 AND 100),
    market_temp     TEXT,
    technical_snapshot TEXT,
    orderbook_snapshot TEXT,
    smart_money_flow TEXT,
    macro_snapshot  TEXT,
    polymarket_snapshot TEXT,
    reasoning       TEXT NOT NULL,
    experience_ids  TEXT,
    scene_tags      TEXT,             -- 场景标签 (JSON array)
    scene_summary   TEXT,             -- 场景摘要
    verdict         TEXT CHECK(verdict IN ('correct','partial','wrong',NULL)),
    actual_price    REAL,
    pnl_pct         REAL,
    max_favorable   REAL,
    max_adverse     REAL,
    closed_at       INTEGER
);

-- 2. 经验库
CREATE TABLE IF NOT EXISTS experience_library (
    id              TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    created_at      INTEGER NOT NULL DEFAULT (strftime('%s','now')),
    source_snapshot_id TEXT REFERENCES decision_snapshots(id),
    lesson          TEXT NOT NULL,
    root_cause      TEXT NOT NULL,
    improvement     TEXT NOT NULL,
    symbol          TEXT,
    rsi_zone        TEXT CHECK(rsi_zone IN ('oversold','neutral','overbought',NULL)),
    market_regime   TEXT CHECK(market_regime IN ('trending','ranging','volatile','crisis',NULL)),
    macro_context   TEXT,
    failure_reason  TEXT,
    success_type    TEXT,
    scenario_text   TEXT NOT NULL,
    embedding       BLOB,
    quality_score   REAL DEFAULT 50.0, -- 经验质量评分 0-100
    accuracy        REAL DEFAULT 0,     -- 调用后决策正确率
    is_valid        INTEGER DEFAULT 1,
    usage_count     INTEGER DEFAULT 0,
    successful_hits INTEGER DEFAULT 0,
    tags            TEXT
);

-- 3. 规则反馈
CREATE TABLE IF NOT EXISTS rule_feedback (
    id              TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    created_at      INTEGER NOT NULL DEFAULT (strftime('%s','now')),
    rule_name       TEXT NOT NULL,
    current_value   REAL NOT NULL,
    suggested_value REAL,
    reason          TEXT NOT NULL,
    decision_id     TEXT REFERENCES decision_snapshots(id),
    status          TEXT DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','auto_adjusted')),
    reviewed_at     INTEGER,
    win_rate_before REAL,
    win_rate_after  REAL
);

-- 4. 市场状态日志
CREATE TABLE IF NOT EXISTS market_conditions_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       INTEGER NOT NULL DEFAULT (strftime('%s','now')),
    symbol          TEXT NOT NULL,
    price           REAL,
    rsi_14          REAL,
    adx_14          REAL,
    macd            TEXT,
    volume_24h      REAL,
    oi_usd          REAL,
    funding_rate    REAL,
    long_short_ratio REAL,
    fear_greed      INTEGER,
    polymarket_odds TEXT,
    macro_events    TEXT
);

-- 5. 交易记录（实际成交）
CREATE TABLE IF NOT EXISTS trade_records (
    id              TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    snapshot_id     TEXT REFERENCES decision_snapshots(id),
    symbol          TEXT NOT NULL,
    direction       TEXT NOT NULL,
    entry_price     REAL,
    exit_price      REAL,
    quantity        REAL,
    entry_time      INTEGER,
    exit_time       INTEGER,
    pnl_usdt        REAL,
    pnl_pct         REAL,
    max_favorable   REAL,
    max_adverse     REAL,
    closed_reason   TEXT CHECK(closed_reason IN ('tp','sl','manual','trailing',NULL)),
    tags            TEXT
);

-- 6. 统计汇总（用于快速检索规则优化器的输入）
CREATE TABLE IF NOT EXISTS weekly_stats (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start      TEXT NOT NULL,
    total_trades    INTEGER DEFAULT 0,
    wins            INTEGER DEFAULT 0,
    losses          INTEGER DEFAULT 0,
    win_rate        REAL DEFAULT 0,
    total_pnl       REAL DEFAULT 0,
    avg_conviction  REAL DEFAULT 0,
    max_drawdown    REAL DEFAULT 0,
    created_at      INTEGER DEFAULT (strftime('%s','now'))
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_snaps_created ON decision_snapshots(created_at);
CREATE INDEX IF NOT EXISTS idx_snaps_symbol ON decision_snapshots(symbol);
CREATE INDEX IF NOT EXISTS idx_snaps_reviewed ON decision_snapshots(reviewed_at);
CREATE INDEX IF NOT EXISTS idx_exp_symbol ON experience_library(symbol);
CREATE INDEX IF NOT EXISTS idx_exp_regime ON experience_library(market_regime);
CREATE INDEX IF NOT EXISTS idx_exp_tags ON experience_library(tags);
CREATE INDEX IF NOT EXISTS idx_mcl_ts ON market_conditions_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_trade_entry ON trade_records(entry_time);
CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade_records(symbol);
"""


def get_conn(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str = DB_PATH):
    conn = get_conn(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    conn.close()


# ========== 决策快照 ==========

def insert_snapshot(conn, data: dict) -> str:
    # 显式生成 ID 以便返回
    import uuid
    snap_id = uuid.uuid4().hex
    data["id"] = snap_id
    # 如果 scene_tags 不在 data 中，默认空值
    if "scene_tags" not in data:
        data["scene_tags"] = "[]"
    if "scene_summary" not in data:
        data["scene_summary"] = ""
    conn.execute("""
        INSERT INTO decision_snapshots
            (id, symbol, direction, entry_price, target_price, stop_loss,
             position_size, conviction, market_temp, technical_snapshot,
             orderbook_snapshot, smart_money_flow, macro_snapshot,
             polymarket_snapshot, reasoning, experience_ids,
             scene_tags, scene_summary)
        VALUES
            (:id, :symbol, :direction, :entry_price, :target_price, :stop_loss,
             :position_size, :conviction, :market_temp, :technical_snapshot,
             :orderbook_snapshot, :smart_money_flow, :macro_snapshot,
             :polymarket_snapshot, :reasoning, :experience_ids,
             :scene_tags, :scene_summary)
    """, data)
    conn.commit()
    return snap_id


def get_unreviewed_snapshots(conn, hours_ago: int = 24, limit: int = 20) -> List[dict]:
    cutoff = int(time.time()) - hours_ago * 3600
    rows = conn.execute("""
        SELECT * FROM decision_snapshots
        WHERE created_at <= ? AND verdict IS NULL AND direction IN ('long','short')
        ORDER BY created_at ASC
        LIMIT ?
    """, (cutoff, limit)).fetchall()
    return [dict(r) for r in rows]


def update_snapshot_verdict(conn, snap_id: str, verdict: str, actual_price: float,
                            pnl_pct: float = None, max_fav: float = None,
                            max_adv: float = None):
    conn.execute("""
        UPDATE decision_snapshots
        SET reviewed_at = strftime('%s','now'),
            verdict = ?, actual_price = ?, pnl_pct = ?,
            max_favorable = ?, max_adverse = ?
        WHERE id = ?
    """, (verdict, actual_price, pnl_pct, max_fav, max_adv, snap_id))
    conn.commit()


# ========== 经验库 ==========

def insert_experience(conn, data: dict) -> str:
    cursor = conn.execute("""
        INSERT INTO experience_library
            (source_snapshot_id, lesson, root_cause, improvement,
             symbol, rsi_zone, market_regime, macro_context,
             failure_reason, success_type, scenario_text, tags)
        VALUES
            (:source_snapshot_id, :lesson, :root_cause, :improvement,
             :symbol, :rsi_zone, :market_regime, :macro_context,
             :failure_reason, :success_type, :scenario_text, :tags)
    """, data)
    conn.commit()
    return cursor.lastrowid


def search_experiences(conn, symbol: str = None, market_regime: str = None,
                       rsi_zone: str = None, scene_tags: list = None,
                       limit: int = 10) -> List[dict]:
    """场景标签增强版的经验检索"""
    conditions = ["is_valid = 1"]
    params = {}
    
    if symbol:
        conditions.append("(symbol = :sym OR tags LIKE :tag_pat)")
        params["sym"] = symbol
        params["tag_pat"] = f"%{symbol}%"
    if market_regime:
        conditions.append("market_regime = :regime")
        params["regime"] = market_regime
    if rsi_zone:
        conditions.append("rsi_zone = :rsi")
        params["rsi"] = rsi_zone
    
    # 场景标签匹配（只要命中一个标签就算）
    if scene_tags:
        tag_conditions = []
        for i, tag in enumerate(scene_tags):
            if tag in ("unknown", "balanced", "normal_volume", "normal_vol"):
                continue
            param_name = f"tag{i}"
            tag_conditions.append(f"(tags LIKE :{param_name} OR scenario_text LIKE :{param_name})")
            params[param_name] = f"%{tag}%"
        if tag_conditions:
            conditions.append(f"({' OR '.join(tag_conditions)})")

    where = " AND ".join(conditions) if conditions else "1=1"
    sql = f"""
        SELECT * FROM experience_library
        WHERE {where}
        ORDER BY quality_score DESC, accuracy DESC, usage_count DESC
        LIMIT :lim
    """
    params["lim"] = limit
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def increment_experience_usage(conn, exp_id: str, was_successful: bool = False):
    if was_successful:
        conn.execute("""
            UPDATE experience_library
            SET usage_count = usage_count + 1, successful_hits = successful_hits + 1
            WHERE id = ?
        """, (exp_id,))
    else:
        conn.execute("""
            UPDATE experience_library
            SET usage_count = usage_count + 1
            WHERE id = ?
        """, (exp_id,))
    conn.commit()


# ========== 规则反馈 ==========

def insert_feedback(conn, data: dict) -> str:
    cursor = conn.execute("""
        INSERT INTO rule_feedback
            (rule_name, current_value, suggested_value, reason, decision_id)
        VALUES
            (:rule_name, :current_value, :suggested_value, :reason, :decision_id)
    """, data)
    conn.commit()
    return cursor.lastrowid


def get_pending_feedback(conn, limit: int = 20) -> List[dict]:
    rows = conn.execute("""
        SELECT * FROM rule_feedback
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT ?
    """, (limit,)).fetchall()
    return [dict(r) for r in rows]


# ========== 交易记录 ==========

def insert_trade(conn, data: dict) -> str:
    cursor = conn.execute("""
        INSERT INTO trade_records
            (snapshot_id, symbol, direction, entry_price, exit_price,
             quantity, entry_time, exit_time, pnl_usdt, pnl_pct,
             max_favorable, max_adverse, closed_reason, tags)
        VALUES
            (:snapshot_id, :symbol, :direction, :entry_price, :exit_price,
             :quantity, :entry_time, :exit_time, :pnl_usdt, :pnl_pct,
             :max_favorable, :max_adverse, :closed_reason, :tags)
    """, data)
    conn.commit()
    return cursor.lastrowid


# ========== 统计 ==========

def get_recent_stats(conn, days: int = 7) -> dict:
    """获取最近N天的交易统计"""
    cutoff = int(time.time()) - days * 86400
    row = conn.execute("""
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN pnl_pct > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN pnl_pct <= 0 THEN 1 ELSE 0 END) as losses,
            COALESCE(AVG(pnl_pct), 0) as avg_pnl,
            COALESCE(SUM(pnl_usdt), 0) as total_pnl
        FROM trade_records
        WHERE exit_time >= ?
    """, (cutoff,)).fetchone()
    result = dict(row) if row and row["total"] else {}
    wins = result.get("wins", 0) or 0
    total = result.get("total", 0) or 0
    result["win_rate"] = wins / max(total, 1)
    return result


def get_snapshot_by_id(conn, snap_id: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM decision_snapshots WHERE id = ?", (snap_id,)).fetchone()
    return dict(row) if row else None
