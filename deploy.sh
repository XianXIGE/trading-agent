#!/bin/bash
# 自我进化交易 Agent — 部署脚本
# 一键初始化 + Hermes + OpenClaw cron 任务

set -e

BASE_DIR="$(cd "$(dirname "$0")" && pwd)"
echo "[deploy] === 自我进化交易 Agent 部署 ==="
echo "[deploy] 目录: $BASE_DIR"

# 1. 创建目录
mkdir -p "$BASE_DIR/data" "$BASE_DIR/logs"

# 2. 测试 Hermes 可用性
echo "[deploy] 检查 Hermes CLI..."
if command -v hermes &>/dev/null; then
    HERMES_OK=$(timeout 10 hermes -z "Say ok" 2>/dev/null | head -1)
    if [ -n "$HERMES_OK" ]; then
        echo "[deploy] Hermes CLI 正常: $HERMES_OK"
    else
        echo "[deploy] Hermes CLI 可用但响应异常，检查 API Key"
    fi
else
    echo "[deploy] Hermes CLI 未在 PATH 中，分析将使用模拟信号"
    echo "  安装: ln -s ~/.hermes/hermes-agent/.venv/bin/hermes /usr/local/bin/hermes"
fi

# 3. 初始化数据库
echo "[deploy] 初始化数据库..."
cd "$BASE_DIR" && python3 main.py --task init

# 4. 测试数据采集
echo "[deploy] 测试数据采集..."
source /etc/profile.d/proxy.sh 2>/dev/null || true
python3 << 'PYEOF'
from market_data import collect_market_snapshot
s = collect_market_snapshot('ETHUSDT')
if s.get('price'):
    print(f"数据采集正常: ETHUSDT={s['price']} | RSI={s['rsi_1h']} | Funding={s['funding_rate']}%")
else:
    print("数据采集失败（检查代理）")
    exit(1)
PYEOF

# 5. 冷启动
echo "[deploy] 执行冷启动（回放历史数据生成初始经验库）..."
cd "$BASE_DIR" && python3 << 'PYEOF'
from cold_start import run_cold_start
r = run_cold_start()
print(f"冷启动完成: {r}")
PYEOF

# 6. 测试一次完整分析
echo "[deploy] 测试完整分析链路..."
cd "$BASE_DIR" && source /etc/profile.d/proxy.sh 2>/dev/null && python3 << 'PYEOF'
from decision_engine import run_analysis
r = run_analysis('ETHUSDT')
if r:
    print(f"分析链路正常: {r['symbol']} -> {r.get('action','?')} (c={r.get('conviction','?')})")
else:
    print("分析链路异常（网络或Hermes问题）")
PYEOF

# 7. 注册 OpenClaw cron 任务
echo "[deploy] 注册 OpenClaw cron 任务..."

TRY_ADD="openclaw cron add"

# 交易日分析轮
$TRY_ADD --schedule "0 1,5,9,13,17,21 * * 1-5" \
    --task "Trading Analysis" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task cycle" \
    -f 2>/dev/null || echo "  cron: 分析轮"

# 每日复盘
$TRY_ADD --schedule "0 8 * * 1-5" \
    --task "Daily Review" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task review" \
    -f 2>/dev/null || echo "  cron: 复盘"

# 持仓检查
$TRY_ADD --schedule "0 */2 * * 1-5" \
    --task "Position Check" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task check" \
    -f 2>/dev/null || echo "  cron: 持仓检查"

# Polymarket 扫描
$TRY_ADD --schedule "*/10 * * * *" \
    --task "Polymarket Scan" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task polymarket" \
    -f 2>/dev/null || echo "  cron: Polymarket"

# 周优化
$TRY_ADD --schedule "0 22 * * 5" \
    --task "Weekly Optimization" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task optimize" \
    -f 2>/dev/null || echo "  cron: 优化"

# 经验质量审计（每日凌晨）
$TRY_ADD --schedule "0 2 * * *" \
    --task "Experience Quality Audit" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task quality_audit" \
    -f 2>/dev/null || echo "  cron: 质量审计"

# 失败模式发现（每日）
$TRY_ADD --schedule "0 3 * * *" \
    --task "Failure Pattern Discovery" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task pattern_discovery" \
    -f 2>/dev/null || echo "  cron: 模式发现"

# 价格突变监控（每5分钟）
$TRY_ADD --schedule "*/5 * * * *" \
    --task "Price Alerts" \
    --command "cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task price_alerts" \
    -f 2>/dev/null || echo "  cron: 价格警报"

# 8. Dashboard 面板服务（systemd 方式或后台启动）
echo "[deploy] 配置 Dashboard 面板..."
DASHBOARD_SERVICE="/etc/systemd/system/trading-dashboard.service"
if [ ! -f "$DASHBOARD_SERVICE" ]; then
    cat > "$DASHBOARD_SERVICE" << UNIT
[Unit]
Description=AI Trading Agent Dashboard
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$BASE_DIR
ExecStart=/usr/bin/python3 -c \"import sys; sys.path.insert(0, '.'); from dashboard import run_dashboard; run_dashboard(host='0.0.0.0', port=8899)\"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable trading-dashboard --now 2>/dev/null && echo "  ✅ Dashboard 面板已启动: http://localhost:8899" || echo "  ⚠️ 面板服务注册失败，请手动启动"
else
    echo "  ↳ 面板服务已存在"
fi

# 9. 启动面板（如果 systemd 没成功）
if ! systemctl is-active trading-dashboard &>/dev/null; then
    echo "[deploy] 手动启动面板（后台）..."
    cd $BASE_DIR && nohup python3 main.py --task dashboard > logs/dashboard.log 2>&1 &
    sleep 2
    echo "  ✅ 面板已在后台启动: http://localhost:8899"
fi

echo ""
echo "[deploy] ✅ 全系统部署完成!"
echo ""
echo "=== 快速访问 ==="
echo "  交易面板:  http://localhost:8899"
echo "  手动分析:  cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task analysis --symbol ETHUSDT"
echo "  回测:      cd $BASE_DIR && source /etc/profile.d/proxy.sh && python3 main.py --task backtest --symbol ETHUSDT"
echo "  DB查看:    sqlite3 $BASE_DIR/data/trading.db 'SELECT COUNT(*) FROM decision_snapshots;'"
echo ""
echo "=== Cron 任务 (openclaw cron list) ==="
openclaw cron list 2>/dev/null | head -30 || echo "  openclaw not available"
