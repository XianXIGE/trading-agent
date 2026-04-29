"""
交易面板 v5 — v0.dev 专业设计，纯内嵌
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from fastapi import FastAPI
    from fastapi.responses import HTMLResponse, JSONResponse
    import uvicorn
    HAS_FASTAPI = True
except:
    HAS_FASTAPI = False

app = FastAPI(title="Trading Agent", docs_url=None)

def _stats():
    """获取数据并映射为 v0.dev 设计期望的字段"""
    from db import get_conn
    conn = get_conn()
    r = {}

    # 基础统计
    for t in ["decision_snapshots","experience_library","market_conditions_log"]:
        try: r[t.replace("_","")] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except: r[t.replace("_","")] = 0

    # 快照
    snaps = [dict(x) for x in conn.execute("SELECT * FROM decision_snapshots ORDER BY created_at DESC LIMIT 30").fetchall()]

    # 胜率统计
    vs = conn.execute("""SELECT COUNT(*) as t,
        SUM(CASE WHEN verdict='correct' THEN 1 ELSE 0 END) as c,
        SUM(CASE WHEN verdict='wrong' THEN 1 ELSE 0 END) as w,
        SUM(CASE WHEN verdict='partial' THEN 1 ELSE 0 END) as p,
        SUM(CASE WHEN pnl_pct IS NOT NULL THEN pnl_pct ELSE 0 END) as total_pnl
        FROM decision_snapshots WHERE verdict IS NOT NULL""").fetchone()
    vsd = dict(vs) if vs else {}
    total_reviewed = (vsd.get("t") or 0)
    wins = (vsd.get("c") or 0)
    win_rate = round(wins / max(total_reviewed, 1) * 100, 1)

    # 经验
    exps = [dict(x) for x in conn.execute("SELECT * FROM experience_library WHERE is_valid=1 ORDER BY quality_score DESC LIMIT 30").fetchall()]

    # 市场
    mkt = [dict(x) for x in conn.execute("SELECT * FROM market_conditions_log ORDER BY timestamp DESC LIMIT 5").fetchall()]

    # 经验质量
    eq = conn.execute("SELECT AVG(quality_score) as q, SUM(CASE WHEN is_valid=1 THEN 1 ELSE 0 END) as v, SUM(CASE WHEN is_valid=0 THEN 1 ELSE 0 END) as i FROM experience_library").fetchone()

    # 总盈亏（从经验库统计）
    avg_pnl = 0
    if exps:
        total_usage = sum(e.get("usage_count", 0) or 0 for e in exps)
        total_hits = sum(e.get("successful_hits", 0) or 0 for e in exps)
        avg_pnl = round((total_hits / max(total_usage, 1)) * 100, 1) if total_usage else 0

    conn.close()

    # 映射为 v0.design 期望的字段
    return {
        "total_decisions": len(snaps),
        "win_rate": win_rate,
        "total_experiences": len(exps),
        "avg_pnl": avg_pnl,
        "sharpe_ratio": 1.0,  # placeholder
        "max_drawdown": 0,     # placeholder
        "recent": [
            {
                "symbol": s.get("symbol", "").replace("USDT", "/USDT"),
                "direction": s.get("direction", "hold"),
                "conviction": s.get("conviction", 50),
                "verdict": "win" if s.get("verdict") == "correct" else ("loss" if s.get("verdict") == "wrong" else "pending"),
                "pnl_pct": round(s.get("pnl_pct") or 0, 1),
                "entry_price": s.get("entry_price") or 0,
                "stop_loss": s.get("stop_loss") or 0,
                "scene_summary": s.get("scene_summary") or "",
                "reasoning": (s.get("reasoning") or "")[:200],
            }
            for s in snaps[:20]
        ],
        "experiences": [
            {
                "symbol": e.get("symbol", "").replace("USDT", "/USDT"),
                "lesson": e.get("lesson", ""),
                "root_cause": e.get("root_cause", ""),
                "usage_count": e.get("usage_count", 0) or 0,
                "quality_score": round(e.get("quality_score", 50) or 50),
                "tags": json.loads(e.get("tags") or "[]"),
            }
            for e in exps
        ],
        "market": [
            {
                "symbol": m.get("symbol", "").replace("USDT", "/USDT"),
                "price": m.get("price", 0) or 0,
                "rsi_14": round(m.get("rsi_14", 50) or 50, 1),
                "funding_rate": m.get("funding_rate", 0) or 0,
                "long_short_ratio": round(m.get("long_short_ratio", 1) or 1, 2),
                "fear_greed": m.get("fear_greed", 50) or 50,
            }
            for m in mkt
        ],
        "experience_quality": {
            "overall_score": round((eq[0] or 50)) if eq else 50,
            "accuracy": round(min(wins / max(total_reviewed, 1) * 100, 100)),
            "relevance": 75,
            "diversity": round(min(len(exps) / 2, 100)),
        } if eq else {"overall_score": 50, "accuracy": 0, "relevance": 0, "diversity": 0},
        "performance_history": [
            {"date": "Day 1", "pnl": 0, "win_rate": 50},
        ],
    }

@app.get("/api/stats")
async def api_stats():
    return JSONResponse(_stats())

HTML = """<!DOCTYPE html>
<html lang="zh-CN" class="dark">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Trading Agent</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/recharts@2.12.7/umd/ReCharts.min.js"></script>
<style>
:root{--bg:#f8fafc;--card:#ffffff;--border:#e2e8f0;--text:#0f172a;--muted:#64748b;--muted2:#94a3b8;--primary:#7c3aed;--em:#16a34a;--red:#dc2626;--amber:#d97706;--cyan:#0891b2;--violet:#7c3aed}
.dark,:root.dark{--bg:#09090b;--card:#18181b;--border:#27272a;--text:#fafafa;--muted:#a1a1aa;--muted2:#71717a;--primary:#a78bfa;--em:#22c55e;--red:#ef4444;--amber:#f59e0b;--cyan:#06b6d4;--violet:#a78bfa}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Inter','Geist',sans-serif;background:var(--bg);color:var(--text);min-height:100vh}

/* header */
.hdr{display:flex;align-items:center;justify-content:space-between;padding:0 24px;height:56px;border-bottom:1px solid var(--border);background:rgba(9,9,11,.95);backdrop-filter:blur(10px);position:sticky;top:0;z-index:50}
.hdr .lt{display:flex;align-items:center;gap:10px}
.hdr .lt svg{color:var(--primary)}
.hdr .lt h1{font-size:16px;font-weight:600}
.hdr .rt{display:flex;align-items:center;gap:16px}
.hdr .rt .upd{font-size:13px;color:var(--muted2);display:flex;align-items:center;gap:6px}
.hdr .rt button{background:transparent;border:1px solid var(--border);color:var(--text);padding:6px 10px;border-radius:6px;cursor:pointer;font-size:13px;display:flex;align-items:center;gap:5px}
.hdr .rt button:hover{background:var(--card)}

/* layout */
.w{max-width:1360px;margin:0 auto;padding:24px;display:grid;grid-template-columns:2fr 1fr;gap:24px}
@media(max-width:1024px){.w{grid-template-columns:1fr}}

/* card */
.cd{background:var(--card);border:1px solid var(--border);border-radius:12px;overflow:hidden}
.cdh{padding:14px 20px;display:flex;align-items:center;gap:8px;font-size:14px;font-weight:600;border-bottom:1px solid var(--border)}
.cdb{padding:16px 20px}
.cdb0{padding:0}
.mb20{margin-bottom:20px}

/* stats row */
.sr{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:20px}
.sr .sc{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px 18px;border-left:4px solid var(--primary)}
.sr .sc .l{font-size:12px;color:var(--muted2);margin-bottom:4px;display:flex;align-items:center;gap:5px}
.sr .sc .v{font-size:26px;font-weight:700}
.sr .sc.g{border-left-color:var(--em)}.sr .sc.v{border-left-color:var(--violet)}.sr .sc.c{border-left-color:var(--cyan)}.sr .sc.a{border-left-color:var(--amber)}.sr .sc.r{border-left-color:var(--red)}

/* table */
.t{width:100%;border-collapse:collapse}
.t th{text-align:left;padding:10px 14px;font-size:11px;color:var(--muted2);font-weight:500;border-bottom:1px solid var(--border)}
.t td{padding:9px 14px;font-size:13px;border-bottom:1px solid rgba(39,39,42,.5)}
.t tr:last-child td{border:none}
.t tr:hover td{background:rgba(255,255,255,.02)}
.t .el{max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mono{font-family:'JetBrains Mono',monospace}

/* badges */
.bd{display:inline-flex;align-items:center;gap:4px;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:500;border:1px solid}
.bd-l{background:rgba(34,197,94,.1);color:var(--em);border-color:rgba(34,197,94,.2)}
.bd-s{background:rgba(239,68,68,.1);color:var(--red);border-color:rgba(239,68,68,.2)}
.bd-p{background:rgba(245,158,11,.1);color:var(--amber);border-color:rgba(245,158,11,.2)}
.bd-sm{font-size:10px;padding:1px 6px}

/* progress */
.pb{display:flex;align-items:center;gap:8px}
.pb .bar{flex:1;height:6px;background:rgba(39,39,42,.6);border-radius:999px;overflow:hidden}
.pb .bar .f{height:100%;border-radius:999px;transition:width .4s}

/* empty */
.emp{padding:30px;text-align:center;color:var(--muted2);font-size:14px}

/* side panel */
.sp{display:flex;flex-direction:column;gap:20px}
.sp .mi{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid rgba(39,39,42,.4);font-size:13px}
.sp .mi:last-child{border:none}
.sp .miv{font-family:'JetBrains Mono',monospace;font-weight:600;font-size:15px}
.sp .mg{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:6px 0}
.sp .mg .ig{text-align:center;padding:10px 8px;background:rgba(255,255,255,.02);border-radius:8px}
.sp .mg .ig .n{font-size:18px;font-weight:700;display:block;font-family:'JetBrains Mono',monospace}
.sp .mg .ig .l2{font-size:10px;color:var(--muted2);margin-top:2px}

/* exp quality */
.eq{text-align:center;padding:8px 0}
.eq .big{font-size:40px;font-weight:800;color:var(--primary)}
.eq .lbl{font-size:12px;color:var(--muted2)}
.eq .qs{display:flex;flex-direction:column;gap:10px;padding:12px 0}
.eq .qs .qr{display:flex;justify-content:space-between;font-size:13px;align-items:center;gap:12px}
.eq .qs .qr .ql{color:var(--muted2);min-width:60px}
.eq .qs .qr .qv{min-width:40px;text-align:right;font-weight:600}

/* chart */
.ch{height:200px;padding:8px 4px}

@media(max-width:768px){
.w{padding:12px}.sr{grid-template-columns:1fr 1fr}
}
</style>
</head>
<body>

<div class="hdr">
<div class="lt"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20V10M12 20L9 17M12 20L15 17M6 4v12M6 16l-3-3M6 16l3-3M18 4v8M18 12l-3-3M18 12l3-3"/></svg><h1>交易 Agent 控制台</h1></div>
<div class="rt"><span class="upd"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg><span id="ut">-</span></span><button onclick="tg()" id="tb" style="min-width:32px">🌙</button><button onclick="ld()"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>刷新</button></div>
</div>

<div class="w" id="app">

<!-- Left -->
<div>
<div class="sr" id="sr"></div>

<div class="cd mb20">
<div class="cdh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>决策流水</div>
<div class="cdb0">
<div style="max-height:360px;overflow:auto">
<table class="t">
<thead><tr><th>交易对</th><th>方向</th><th>信心</th><th>结果</th><th>盈亏</th><th style="width:120px">入场/止损</th><th style="width:140px">决策理由</th></tr></thead>
<tbody id="dl"></tbody>
</table>
</div>
</div>
</div>

<div class="cd">
<div class="cdh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20V10M12 20L9 17M12 20L15 17M6 4v12M6 16l-3-3M6 16l3-3M18 4v8M18 12l-3-3M18 12l3-3"/></svg>经验库</div>
<div class="cdb0">
<table class="t">
<thead><tr><th>交易对</th><th>经验教训</th><th>根因</th><th>使用</th><th>质量</th><th>标签</th></tr></thead>
<tbody id="el"></tbody>
</table>
</div>
</div>
</div>

<!-- Right -->
<div class="sp">
<div class="cd"><div class="cdh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="9" y1="21" x2="9" y2="9"/></svg>行情快照</div><div class="cdb" id="ms"></div></div>

<div class="cd"><div class="cdh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>经验质量评估</div><div class="cdb"><div class="eq" id="eq"></div></div></div>

<div class="cd"><div class="cdh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>绩效走势</div><div class="cdb"><div class="ch" id="chartArea"></div></div></div>
</div>
</div>

<script>
// 用原生 SVG 画折线图（替代 Recharts，减少依赖）
function drawLineChart(canvasId, data, color="#a78bfa"){
 const el=document.getElementById(canvasId)
 if(!el||!data.length){if(el)el.innerHTML='<div class="emp">暂无数据</div>';return}
 const w=el.clientWidth||280,h=el.clientHeight||160,p=16
 const values=data.map(d=>d.pnl??0),labels=data.map(d=>d.date||'')
 const mx=Math.max(...values,1),mn=Math.min(...values,-1),rg=mx-mn||1
 const sx=(w-2*p)/(values.length-1),sy=(h-2*p)/rg
 const pts=values.map((v,i)=>`${p+i*sx},${p+(mx-v)*sy}`).join(' ')
 let html=`<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="overflow:visible">`
 html+=`<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round"/>`
 html+=`<polygon points="${pts} ${p+(values.length-1)*sx},${h-p} ${p},${h-p}" fill="${color}10"/>`
 html+=`<text x="${w-4}" y="${p+6}" fill="#71717a" font-size="9" text-anchor="end">${mx.toFixed(1)}</text>`
 html+=`<text x="${w-4}" y="${h-p-2}" fill="#71717a" font-size="9" text-anchor="end">${mn.toFixed(1)}</text>`
 html+=`</svg>`
 el.innerHTML=html
}

function dir(d){
 if(d==='long')return'<span class="bd bd-l"><svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="18 15 12 9 6 15"/></svg>做多</span>'
 if(d==='short')return'<span class="bd bd-s"><svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="6 9 12 15 18 9"/></svg>做空</span>'
 return'<span class="bd" style="border-color:rgba(161,161,170,.2);color:var(--muted2)">持有</span>'
}
function vd(v){
 if(v==='win')return'<span style="color:var(--em)">✅</span>'
 if(v==='loss')return'<span style="color:var(--red)">❌</span>'
 return'<span style="color:var(--amber)">⏳</span>'
}
function rs(v){
 if(v==='win')return'<span class="bd bd-l bd-sm">盈利</span>'
 if(v==='loss')return'<span class="bd bd-s bd-sm">亏损</span>'
 return'<span class="bd bd-p bd-sm">进行中</span>'
}
function ta(t){if(!t)return'';return new Date(t).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
function fg(v){
 if(v<=25)return{color:'var(--red)',label:'极度恐惧',pct:v}
 if(v<=45)return{color:'var(--amber)',label:'恐惧',pct:v}
 if(v<=55)return{color:'#eab308',label:'中性',pct:v}
 if(v<=75)return{color:'var(--em)',label:'贪婪',pct:v}
 return{color:'var(--em)',label:'极度贪婪',pct:v}
}

function ld(){
 fetch('/api/stats').then(r=>r.json()).then(d=>{
  document.getElementById('ut').textContent=ta(Date.now())
  
  // 统计卡片
  document.getElementById('sr').innerHTML=
   '<div class="sc"><div class="l"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>总决策数</div><div class="v">'+(d.total_decisions||0)+'</div></div>'+
   '<div class="sc g"><div class="l"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>胜率</div><div class="v" style="color:var(--em)">'+(d.win_rate||0)+'%</div></div>'+
   '<div class="sc v"><div class="l"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20V10M12 20L9 17M12 20L15 17M6 4v12M6 16l-3-3M6 16l3-3M18 4v8M18 12l-3-3M18 12l3-3"/></svg>经验数</div><div class="v">'+(d.total_experiences||0)+'</div></div>'

  // 决策列表
  const ds=d.recent||[]
  document.getElementById('dl').innerHTML=ds.length?ds.map(x=>
   '<tr><td class="mono" style="font-weight:600">'+(x.symbol||'')+'</td><td>'+dir(x.direction)+'</td>'+
   '<td><div class="pb"><span style="font-size:13px;font-weight:600;min-width:28px">'+(x.conviction||0)+'</span><div class="bar"><div class="f" style="width:'+(x.conviction||0)+'%;background:'+(x.conviction>80?'var(--em)':x.conviction>50?'var(--primary)':'var(--amber)')+'"></div></div></div></td>'+
   '<td>'+vd(x.verdict)+' '+rs(x.verdict)+'</td>'+
   '<td><span style="font-weight:600;'+(x.pnl_pct>0?'color:var(--em)':x.pnl_pct<0?'color:var(--red)':'')+'">'+(x.pnl_pct>0?'+':'')+x.pnl_pct+'%</span></td>'+
   '<td style="font-size:11px"><div class="mono">$'+(x.entry_price||0).toLocaleString()+'</div><div style="color:var(--red)" class="mono">$'+(x.stop_loss||0).toLocaleString()+'</div></td>'+
   '<td style="font-size:11px;color:var(--muted2);max-width:140px" class="el">'+(x.reasoning||'')+'</td></tr>'
  ).join(''):'<tr><td colspan="7" class="emp">暂无决策数据</td></tr>'

  // 经验列表
  const ex=d.experiences||[]
  document.getElementById('el').innerHTML=ex.length?ex.map(e=>{
   const q=e.quality_score||50;let cl='var(--em)';if(q<40)cl='var(--red)';else if(q<70)cl='var(--amber)'
   return '<tr><td>'+(e.symbol||'-')+'</td><td style="max-width:160px" class="el">'+(e.lesson||'').substr(0,50)+'</td><td style="max-width:100px;font-size:11px;color:var(--muted2)" class="el">'+(e.root_cause||'').substr(0,25)+'</td><td>'+(e.usage_count||0)+'</td><td><div class="pb"><span style="font-size:12px;font-weight:600;min-width:26px;color:'+cl+'">'+q+'</span><div class="bar"><div class="f" style="width:'+q+'%;background:'+cl+'"></div></div></div></td><td style="font-size:10px;max-width:80px" class="el">'+(e.tags||[]).join(', ')+'</td></tr>'
  }).join(''):'<tr><td colspan="6" class="emp">暂无经验</td></tr>'

  // 市场快照
  const mk=d.market||[]
  let mh=''
  if(mk.length){mk.forEach(m=>{
   const r=m.rsi_14||50,gc=fg(m.fear_greed||50)
   mh+='<div style="padding:10px 0;border-bottom:1px solid rgba(39,39,42,.4)"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><span style="font-weight:600">'+m.symbol+'</span><span style="font-size:17px;font-weight:700;font-family:JetBrains Mono">$'+m.price.toLocaleString()+'</span></div>'+
    '<div class="mg">'+
    '<div class="ig"><span class="n '+(r>70?'red':r<30?'em':'')+'">'+r+'</span><span class="l2">RSI(14)</span></div>'+
    '<div class="ig"><span class="n '+((m.funding_rate||0)>0.0005?'red':(m.funding_rate||0)<-0.0005?'em':'')+'">'+((m.funding_rate||0)*100).toFixed(3)+'</span><span class="l2">资金费率%</span></div>'+
    '<div class="ig"><span class="n">'+(m.long_short_ratio||1).toFixed(2)+'</span><span class="l2">多空比</span></div>'+
    '<div class="ig"><span class="n" style="color:'+gc.color+'">'+m.fear_greed+'</span><span class="l2">'+gc.label+'</span></div></div>'+
    '<div style="height:4px;background:rgba(39,39,42,.6);border-radius:999px;margin-top:6px;overflow:hidden"><div style="height:100%;width:'+gc.pct+'%;background:'+gc.color+';border-radius:999px;transition:width .4s"></div></div></div>'
  })}else{mh='<div class="emp">暂无数据</div>'}
  document.getElementById('ms').innerHTML=mh

  // 经验质量
  const eq=d.experience_quality||{}
  document.getElementById('eq').innerHTML=
   '<div class="big">'+(eq.overall_score||0)+'</div><div class="lbl">综合得分</div>'+
   '<div style="height:1px;background:var(--border);margin:10px 0"></div>'+
   '<div class="qs">'+
   '<div class="qr"><span class="ql">准确性</span><div class="bar" style="flex:1"><div class="f" style="width:'+(eq.accuracy||0)+'%;background:var(--em)"></div></div><span class="qv" style="color:var(--em)">'+(eq.accuracy||0)+'%</span></div>'+
   '<div class="qr"><span class="ql">相关性</span><div class="bar" style="flex:1"><div class="f" style="width:'+(eq.relevance||0)+'%;background:var(--primary)"></div></div><span class="qv" style="color:var(--primary)">'+(eq.relevance||0)+'%</span></div>'+
   '<div class="qr"><span class="ql">多样性</span><div class="bar" style="flex:1"><div class="f" style="width:'+(eq.diversity||0)+'%;background:var(--cyan)"></div></div><span class="qv" style="color:var(--cyan)">'+(eq.diversity||0)+'%</span></div></div>'

  // 绩效趋势
  const ph=d.performance_history||[]
  if(ph.length>1){
   drawLineChart('chartArea', ph, '#a78bfa')
  }else if(ds.length>0){
   // 从决策数据构造伪绩效点用于演示
   const hist=[]
   ds.slice().reverse().forEach((x,i)=>{
    if(x.pnl_pct!==0)hist.push({date:'#'+(i+1),pnl:x.pnl_pct})
   })
   if(hist.length>1)drawLineChart('chartArea', hist, '#a78bfa')
   else document.getElementById('chartArea').innerHTML='<div class="emp">足够决策后将生成绩效曲线</div>'
  }else{document.getElementById('chartArea').innerHTML='<div class="emp">暂无数据</div>'}
 })
}
function tg(){
 const h=document.documentElement,hc=h.classList.contains('dark')
 h.classList.toggle('dark')
 document.getElementById('tb').textContent=hc?'🌙':'☀️'
 document.cookie='theme='+(hc?'light':'dark')+';path=/;max-age=31536000'
}
// 从cookie恢复主题
const tc=document.cookie.split('; ').find(r=>r.startsWith('theme='))
if(tc){const v=tc.split('=')[1];if(v==='light'){document.documentElement.classList.remove('dark');document.getElementById('tb').textContent='☀️'}}
ld()
setInterval(ld,30000)
</script>
</body></html>
"""

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse(HTML)

def run_dashboard(host="0.0.0.0", port=8899):
    if not HAS_FASTAPI: return print("[dashboard] pip install fastapi uvicorn")
    print(f"[dashboard] https://jarvis-wx.cloud/trading/")
    uvicorn.run(app, host=host, port=port, log_level="warning")

if __name__ == "__main__":
    run_dashboard()
