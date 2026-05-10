"""
dashboard/server.py — FastAPI + WebSocket real-time dashboard
GET /           → HTML dashboard
GET /api/signal → latest signal JSON
GET /api/news   → latest news JSON
WS  /ws         → real-time push (signal changes, news, alerts)
"""
import json
import asyncio
import logging
from datetime import datetime
from pathlib  import Path
from typing   import Set

import redis.asyncio as aioredis
import uvicorn
from fastapi              import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses    import HTMLResponse, JSONResponse
from fastapi.staticfiles  import StaticFiles

from core.config import CFG, STATE

log = logging.getLogger("dashboard")
app = FastAPI(title="USDBASE Dashboard", version="2.0")

# ── WebSocket Manager ─────────────────────────────────────────────────────────
class WSManager:
    def __init__(self):
        self.connections: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.connections.add(ws)

    def disconnect(self, ws: WebSocket):
        self.connections.discard(ws)

    async def broadcast(self, message: dict):
        dead = set()
        for ws in self.connections:
            try:
                await ws.send_json(message)
            except Exception:
                dead.add(ws)
        self.connections -= dead


manager = WSManager()


# ── Redis subscriber (push events to WebSocket clients) ──────────────────────
async def redis_listener():
    try:
        r = aioredis.from_url(CFG.redis_url, decode_responses=True)
        ps = r.pubsub()
        await ps.subscribe("usdbase:events")
        async for msg in ps.listen():
            if msg["type"] == "message":
                try:
                    data = json.loads(msg["data"])
                    await manager.broadcast(data)
                except Exception:
                    pass
    except Exception as e:
        log.error(f"Redis listener error: {e}")


@app.on_event("startup")
async def startup():
    asyncio.create_task(redis_listener())


# ── API Endpoints ─────────────────────────────────────────────────────────────
@app.get("/api/signal")
async def get_signal():
    signal = STATE.get_signal()
    return JSONResponse(signal or {"signal": "NEUTRAL", "conviction": 0})


@app.get("/api/news")
async def get_news():
    return JSONResponse(STATE.get_news())


@app.get("/api/alerts")
async def get_alerts():
    return JSONResponse(STATE.get_alerts())


@app.get("/api/health")
async def health():
    return JSONResponse({
        "status": "ok",
        "heartbeats": STATE.get_heartbeats(),
        "redis": STATE.ping(),
        "timestamp": datetime.now().isoformat(),
    })


@app.get("/api/report")
async def get_report():
    path = Path(CFG.reports_dir) / "latest_report.md"
    if path.exists():
        return JSONResponse({"content": path.read_text(encoding="utf-8")})
    return JSONResponse({"content": "No report yet"})


# ── WebSocket ─────────────────────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        # Send current state immediately on connect
        signal = STATE.get_signal()
        news   = STATE.get_news()
        if signal:
            await ws.send_json({"type": "signal", "data": signal})
        if news:
            await ws.send_json({"type": "news",   "data": news[:5]})

        while True:
            # Keep connection alive
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)


# ── Dashboard HTML ────────────────────────────────────────────────────────────
DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>USDBASE — Live Trading Dashboard</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0a0e1a; color: #e2e8f0; font-family: 'Courier New', monospace; min-height: 100vh; }
  header { background: #0f1629; border-bottom: 1px solid #1e2d4a; padding: 12px 24px; display: flex; justify-content: space-between; align-items: center; }
  header h1 { font-size: 1.1rem; color: #38bdf8; letter-spacing: 0.1em; }
  #status { font-size: 0.75rem; color: #64748b; }
  #status.live { color: #22c55e; }
  .grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; padding: 16px; }
  .card { background: #0f1629; border: 1px solid #1e2d4a; border-radius: 8px; padding: 16px; }
  .card h2 { font-size: 0.7rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 12px; }
  .signal-box { text-align: center; padding: 20px; }
  .signal-text { font-size: 2.5rem; font-weight: bold; letter-spacing: 0.05em; }
  .BULLISH { color: #22c55e; }
  .BEARISH { color: #ef4444; }
  .NEUTRAL { color: #94a3b8; }
  .conviction { font-size: 1rem; color: #94a3b8; margin-top: 8px; }
  .regime-badge { display: inline-block; padding: 2px 10px; border-radius: 4px; font-size: 0.75rem; margin-top: 8px; }
  .RISK_ON  { background: #166534; color: #86efac; }
  .RISK_OFF { background: #7f1d1d; color: #fca5a5; }
  .rule-item { font-size: 0.78rem; color: #94a3b8; padding: 4px 0; border-bottom: 1px solid #1e2d4a; }
  .news-item { padding: 8px 0; border-bottom: 1px solid #1e2d4a; }
  .news-title { font-size: 0.78rem; color: #e2e8f0; }
  .news-meta  { font-size: 0.65rem; color: #475569; margin-top: 3px; }
  .bullish-tag { color: #22c55e; }
  .bearish-tag { color: #ef4444; }
  .neutral-tag { color: #94a3b8; }
  .trade-row { display: grid; grid-template-columns: 1fr 1fr 2fr; gap: 8px; padding: 6px 0; border-bottom: 1px solid #1e2d4a; font-size: 0.78rem; }
  .LONG  { color: #22c55e; }
  .SHORT { color: #ef4444; }
  .alert-item { font-size: 0.75rem; padding: 6px 8px; border-radius: 4px; margin-bottom: 6px; background: #1e2d4a; }
  #reasoning { font-size: 0.78rem; color: #94a3b8; line-height: 1.6; }
  .col-span-2 { grid-column: span 2; }
  .col-span-3 { grid-column: span 3; }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } .col-span-2,.col-span-3 { grid-column: span 1; } }
</style>
</head>
<body>
<header>
  <h1>⚡ USDBASE — LIVE TRADING DASHBOARD</h1>
  <div id="status">● CONNECTING...</div>
</header>

<div class="grid">
  <!-- Signal -->
  <div class="card">
    <h2>📈 Signal</h2>
    <div class="signal-box">
      <div id="signal-text" class="signal-text NEUTRAL">--</div>
      <div id="conviction" class="conviction">Conviction: --/10</div>
      <div id="regime" class="regime-badge RISK_ON">--</div>
      <div id="carry" style="font-size:0.7rem;color:#64748b;margin-top:8px">--</div>
    </div>
  </div>

  <!-- Rules -->
  <div class="card">
    <h2>⚙️ Rules Triggered</h2>
    <div id="rules">--</div>
  </div>

  <!-- Trade Ideas -->
  <div class="card">
    <h2>💹 Trade Ideas</h2>
    <div id="trades">--</div>
  </div>

  <!-- Reasoning -->
  <div class="card col-span-2">
    <h2>🧠 Agent Reasoning</h2>
    <div id="reasoning">Waiting for signal...</div>
  </div>

  <!-- Alerts -->
  <div class="card">
    <h2>🔔 Alerts</h2>
    <div id="alerts">--</div>
  </div>

  <!-- News -->
  <div class="card col-span-3">
    <h2>📰 Real-time Macro News</h2>
    <div id="news">Loading...</div>
  </div>
</div>

<script>
const ws = new WebSocket(`ws://${location.host}/ws`);
let reconnectTimer;

ws.onopen = () => {
  document.getElementById('status').textContent = '● LIVE';
  document.getElementById('status').className = 'live';
  clearTimeout(reconnectTimer);
};

ws.onclose = () => {
  document.getElementById('status').textContent = '● DISCONNECTED';
  document.getElementById('status').className = '';
  reconnectTimer = setTimeout(() => location.reload(), 5000);
};

ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.type === 'signal') updateSignal(msg.data);
  if (msg.type === 'news')   updateNews(msg.data);
  if (msg.type === 'alert')  addAlert(msg.data);
};

function updateSignal(d) {
  const sig = d.signal || 'NEUTRAL';
  const el  = document.getElementById('signal-text');
  el.textContent  = 'USD ' + sig;
  el.className    = 'signal-text ' + sig;
  document.getElementById('conviction').textContent = `Conviction: ${d.conviction}/10`;
  const reg = document.getElementById('regime');
  reg.textContent = d.regime || '--';
  reg.className   = 'regime-badge ' + (d.regime || '');
  document.getElementById('carry').textContent = d.carry || '';
  document.getElementById('reasoning').textContent = d.llm_reasoning || d.reasoning || '--';

  // Rules
  const rules = (d.rules_triggered || d.key_drivers || []);
  document.getElementById('rules').innerHTML = rules.map(r =>
    `<div class="rule-item">▸ ${r}</div>`).join('') || '--';

  // Trades
  const trades = d.trade_ideas || [];
  document.getElementById('trades').innerHTML = trades.map(t =>
    `<div class="trade-row">
       <span>${t.pair}</span>
       <span class="${t.direction}">${t.direction}</span>
       <span style="color:#64748b">${t.reason}</span>
     </div>`
  ).join('') || '<div style="color:#475569">No trades</div>';
}

function updateNews(items) {
  document.getElementById('news').innerHTML = (items||[]).slice(0,10).map(n =>
    `<div class="news-item">
       <div class="news-title">
         <span class="${n.sentiment}-tag">[${(n.sentiment||'').toUpperCase()}]</span>
         <a href="${n.url}" target="_blank" style="color:#e2e8f0;text-decoration:none"> ${n.title}</a>
       </div>
       <div class="news-meta">${n.source} · ${n.published?.slice(0,16)||''}</div>
     </div>`
  ).join('') || 'No news';
}

function addAlert(a) {
  const el  = document.getElementById('alerts');
  const div = document.createElement('div');
  div.className = 'alert-item';
  div.textContent = `🔔 ${a.type}: ${a.from||''} → ${a.to||a.signal||''} (${a.conviction}/10)`;
  el.prepend(div);
  if (el.children.length > 10) el.lastChild.remove();
}

// Initial fetch
fetch('/api/signal').then(r=>r.json()).then(updateSignal);
fetch('/api/news').then(r=>r.json()).then(updateNews);
fetch('/api/alerts').then(r=>r.json()).then(alerts => {
  alerts.forEach(a => addAlert(a));
});
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse(DASHBOARD_HTML)


if __name__ == "__main__":
    uvicorn.run("dashboard.server:app", host="0.0.0.0", port=8000, reload=False)
