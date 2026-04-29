"""
交易面板 — FastAPI Web 仪表盘
实时查看账户总览、决策历史、经验库、当前状态
"""
import json, os, sys, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from fastapi import FastAPI, Request
    from fastapi.responses import HTMLResponse, JSONResponse
    import uvicorn
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

app = FastAPI(title="AI Trading Agent Dashboard")


def _get_db_stats() -> dict:
    """获取数据库统计"""
    from db import get_conn
    conn = get_conn()
    
    stats = {}
    tables = ["decision_snapshots", "experience_library", "rule_feedback",
              "market_conditions_log", "trade_records"]
    for t in tables:
        try:
            stats[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except:
            stats[t] = 0
    
    # 最新决策快照
    rows = conn.execute("""
        SELECT symbol, direction, conviction, verdict, pnl_pct, created_at
        FROM decision_snapshots ORDER BY created_at DESC LIMIT 10
    """).fetchall()
    stats["recent_decisions"] = [dict(r) for r in rows]
    
    # 胜率统计
    row = conn.execute("""
        SELECT 
            COUNT(*) as total,
            SUM(CASE WHEN verdict='correct' THEN 1 ELSE 0 END) as correct,
            SUM(CASE WHEN verdict='wrong' THEN 1 ELSE 0 END) as wrong,
            SUM(CASE WHEN verdict='partial' THEN 1 ELSE 0 END) as partial,
            SUM(CASE WHEN pnl_pct IS NOT NULL THEN pnl_pct ELSE 0 END) as total_pnl
        FROM decision_snapshots WHERE verdict IS NOT NULL
    """).fetchone()
    stats["verdict_stats"] = dict(row) if row else {}
    
    # 经验库标签分布
    rows = conn.execute("SELECT tags, usage_count, successful_hits, quality_score FROM experience_library ORDER BY usage_count DESC LIMIT 10").fetchall()
    stats["top_experiences"] = [dict(r) for r in rows]
    
    # 场景标签分布
    rows = conn.execute("SELECT scene_tags, COUNT(*) as cnt FROM decision_snapshots WHERE scene_tags IS NOT NULL AND scene_tags != '[]' GROUP BY scene_tags ORDER BY cnt DESC LIMIT 10").fetchall()
    stats["scene_tags_distribution"] = [dict(r) for r in rows]
    
    # 经验质量统计
    row = conn.execute("SELECT AVG(quality_score) as avg_quality, SUM(CASE WHEN is_valid=1 THEN 1 ELSE 0 END) as valid_cnt, SUM(CASE WHEN is_valid=0 THEN 1 ELSE 0 END) as invalid_cnt FROM experience_library").fetchone()
    stats["experience_quality"] = dict(row) if row else {}
    
    # 市场日志最新
    row = conn.execute("SELECT * FROM market_conditions_log ORDER BY timestamp DESC LIMIT 5").fetchall()
    stats["market_log"] = [dict(r) for r in row]
    
    conn.close()
    return stats


# ========== API 路由 ==========

@app.get("/api/stats")
async def api_stats():
    return JSONResponse(_get_db_stats())


@app.get("/api/decisions")
async def api_decisions(limit: int = 50):
    from db import get_conn
    conn = get_conn()
    rows = conn.execute("""
        SELECT * FROM decision_snapshots
        ORDER BY created_at DESC LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return JSONResponse([dict(r) for r in rows])


@app.get("/api/experiences")
async def api_experiences(limit: int = 50):
    from db import get_conn
    conn = get_conn()
    rows = conn.execute("""
        SELECT * FROM experience_library
        WHERE is_valid = 1
        ORDER BY (successful_hits + 1.0) / NULLIF(usage_count + 1, 0) DESC
        LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return JSONResponse([dict(r) for r in rows])


# ========== 主页面 ==========

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI Trading Agent 面板</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
               background: #0f1117; color: #e4e5ea; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; }
        .header { display: flex; justify-content: space-between; align-items: center;
                  padding: 16px 0; border-bottom: 1px solid #2a2d36; margin-bottom: 24px; }
        .header h1 { font-size: 24px; color: #f0b90b; }
        .header .status { font-size: 13px; color: #848e9c; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
                gap: 16px; margin-bottom: 24px; }
        .card { background: #1e2028; border-radius: 12px; padding: 20px;
                border: 1px solid #2a2d36; }
        .card h3 { font-size: 14px; color: #848e9c; margin-bottom: 8px; }
        .card .value { font-size: 28px; font-weight: 600; }
        .card .sub { font-size: 13px; color: #848e9c; margin-top: 4px; }
        .table { width: 100%; border-collapse: collapse; }
        .table th { text-align: left; padding: 8px 12px; font-size: 12px; color: #848e9c;
                    border-bottom: 1px solid #2a2d36; }
        .table td { padding: 8px 12px; font-size: 14px; border-bottom: 1px solid #1a1c24; }
        .tag { display: inline-block; padding: 2px 8px; border-radius: 4px;
               font-size: 12px; margin: 2px; }
        .tag-long { background: #0b3b2c; color: #0ecb81; }
        .tag-short { background: #3b1a1a; color: #f6465d; }
        .tag-hold { background: #2a2d36; color: #848e9c; }
        .verdict-correct { color: #0ecb81; }
        .verdict-wrong { color: #f6465d; }
        .verdict-partial { color: #f0b90b; }
        .nav { display: flex; gap: 8px; margin-bottom: 16px; }
        .nav button { padding: 8px 16px; border-radius: 8px; border: 1px solid #2a2d36;
                      background: #1e2028; color: #e4e5ea; cursor: pointer; font-size: 14px; }
        .nav button.active { background: #f0b90b; color: #0f1117; border-color: #f0b90b; }
        .hidden { display: none; }
        .last-update { font-size: 12px; color: #848e9c; margin-top: 8px; text-align: right; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🤖 Trading Agent</h1>
            <div class="status">上次更新: <span id="updateTime">-</span></div>
        </div>
        
        <div class="nav">
            <button class="active" onclick="switchTab('overview')">概览</button>
            <button onclick="switchTab('decisions')">决策历史</button>
            <button onclick="switchTab('experiences')">经验库</button>
            <button onclick="switchTab('market')">市场日志</button>
        </div>
        
        <div id="overview">
            <div class="grid" id="statsGrid"></div>
            <div class="card">
                <h3>最新决策</h3>
                <table class="table">
                    <thead><tr>
                        <th>时间</th><th>币种</th><th>方向</th><th>信心</th><th>判定</th><th>盈亏</th>
                    </tr></thead>
                    <tbody id="recentDecisions"></tbody>
                </table>
            </div>
        </div>
        
        <div id="decisions" class="hidden">
            <div class="card">
                <h3>全部决策</h3>
                <table class="table">
                    <thead><tr>
                        <th>时间</th><th>币种</th><th>方向</th><th>信心</th><th>判定</th><th>盈亏%</th><th>入场价</th><th>止损</th><th>推理</th>
                    </tr></thead>
                    <tbody id="allDecisions"></tbody>
                </table>
            </div>
        </div>
        
        <div id="experiences" class="hidden">
            <div class="grid" id="expStatsGrid"></div>
            <div class="card">
                <h3>经验库</h3>
                <table class="table">
                    <thead><tr>
                        <th>币种</th><th>教训</th><th>根因</th><th>使用次数</th><th>有效命中</th><th>标签</th>
                    </tr></thead>
                    <tbody id="experienceList"></tbody>
                </table>
            </div>
        </div>
        
        <div id="market" class="hidden">
            <div class="card">
                <h3>市场日志</h3>
                <table class="table">
                    <thead><tr>
                        <th>时间</th><th>币种</th><th>价格</th><th>RSI</th><th>资金费率</th><th>多空比</th><th>F&G</th>
                    </tr></thead>
                    <tbody id="marketLog"></tbody>
                </table>
            </div>
        </div>
    </div>
    
    <script>
        function switchTab(name) {
            document.querySelectorAll('.nav button').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('#overview,#decisions,#experiences,#market').forEach(d => d.classList.add('hidden'));
            document.getElementById(name).classList.remove('hidden');
            document.querySelector(\`.nav button[onclick*="\${name}"]\`).classList.add('active');
        }
        
        function timeAgo(ts) {
            if (!ts) return '-';
            const now = Math.floor(Date.now() / 1000);
            const diff = now - ts;
            if (diff < 60) return diff + 's前';
            if (diff < 3600) return Math.floor(diff/60) + 'm前';
            if (diff < 86400) return Math.floor(diff/3600) + 'h前';
            return new Date(ts*1000).toLocaleString('zh-CN');
        }
        
        function tag(s) {
            if (s === 'long' || s === 'BUY') return '<span class="tag tag-long">做多</span>';
            if (s === 'short' || s === 'SELL') return '<span class="tag tag-short">做空</span>';
            return '<span class="tag tag-hold">持有</span>';
        }
        
        function verdictHtml(v) {
            if (!v) return '-';
            const cls = 'verdict-' + v;
            const labels = {correct: '✅ 正确', wrong: '❌ 错误', partial: '⚠️ 部分'};
            return '<span class="' + cls + '">' + (labels[v] || v) + '</span>';
        }
        
        function loadData() {
            fetch('/api/stats').then(r => r.json()).then(data => {
                document.getElementById('updateTime').textContent = new Date().toLocaleString();
                
                const s = data.verdict_stats || {};
                const total = s.total || 0;
                const wr = total > 0 ? ((s.correct || 0) / total * 100).toFixed(1) : '0.0';
                
                const eq = data.experience_quality || {};
                const avgQ = eq.avg_quality ? eq.avg_quality.toFixed(0) : '-';
                const validE = eq.valid_cnt || 0;
                const invalidE = eq.invalid_cnt || 0;
                
                document.getElementById('statsGrid').innerHTML = 
                    '<div class="card"><h3>决策总数</h3><div class="value">' + (data.decision_snapshots || 0) + '</div></div>' +
                    '<div class="card"><h3>胜率</h3><div class="value">' + wr + '%</div><div class="sub">' + (s.correct||0) + '✅ / ' + (s.wrong||0) + '❌</div></div>' +
                    '<div class="card"><h3>经验库</h3><div class="value">' + validE + '</div><div class="sub">有效, ' + invalidE + '已淘汰</div></div>' +
                    '<div class="card"><h3>经验质量</h3><div class="value">' + avgQ + '</div><div class="sub">平均分</div></div>';
                
                const recent = (data.recent_decisions || []).slice(0, 10);
                document.getElementById('recentDecisions').innerHTML = recent.map(d =>
                    '<tr><td>' + timeAgo(d.created_at) + '</td><td>' + (d.symbol || '') + '</td>' +
                    '<td>' + tag(d.direction) + '</td><td>' + (d.conviction || '-') + '</td>' +
                    '<td>' + verdictHtml(d.verdict) + '</td><td>' + (d.pnl_pct ? d.pnl_pct.toFixed(1) + '%' : '-') + '</td></tr>'
                ).join('');
            });
            
            fetch('/api/decisions?limit=30').then(r => r.json()).then(data => {
                document.getElementById('allDecisions').innerHTML = data.map(d =>
                    '<tr><td>' + timeAgo(d.created_at) + '</td><td>' + (d.symbol || '') + '</td>' +
                    '<td>' + tag(d.direction) + '</td><td>' + (d.conviction || '-') + '</td>' +
                    '<td>' + verdictHtml(d.verdict) + '</td><td>' + (d.pnl_pct ? d.pnl_pct.toFixed(1) : '-') + '</td>' +
                    '<td>' + (d.entry_price || '-') + '</td><td>' + (d.stop_loss || '-') + '</td>' +
                    '<td style="font-size:12px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + (d.reasoning || '').substring(0, 80) + '</td></tr>'
                ).join('');
            });
            
            fetch('/api/experiences?limit=30').then(r => r.json()).then(data => {
                document.getElementById('experienceList').innerHTML = data.map(e =>
                    '<tr><td>' + (e.symbol || '-') + '</td><td style="max-width:200px">' + (e.lesson || '').substring(0, 60) + '</td>' +
                    '<td style="max-width:150px;font-size:12px">' + (e.root_cause || '').substring(0, 40) + '</td>' +
                    '<td>' + (e.usage_count || 0) + '</td><td>' + (e.successful_hits || 0) + '</td>' +
                    '<td style="font-size:11px">' + (e.tags || '') + '</td></tr>'
                ).join('');
            });
            
            fetch('/api/stats').then(r => r.json()).then(data => {
                const log = data.market_log || [];
                document.getElementById('marketLog').innerHTML = log.map(m =>
                    '<tr><td>' + timeAgo(m.timestamp) + '</td><td>' + (m.symbol || '') + '</td>' +
                    '<td>' + (m.price || '-') + '</td><td>' + (m.rsi_14 || '-') + '</td>' +
                    '<td>' + (m.funding_rate || '-') + '%</td><td>' + (m.long_short_ratio || '-') + '</td>' +
                    '<td>' + (m.fear_greed || '-') + '</td></tr>'
                ).join('');
            });
        }
        
        loadData();
        setInterval(loadData, 30000);
    </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse(HTML_TEMPLATE)


def run_dashboard(host: str = "0.0.0.0", port: int = 8899):
    """启动面板"""
    if not HAS_FASTAPI:
        print("[dashboard] ⚠️ 需要安装: pip install fastapi uvicorn")
        print("[dashboard] 面板服务略过")
        return
    
    print(f"[dashboard] 📊 面板启动: http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    run_dashboard()
