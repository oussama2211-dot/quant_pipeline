# USDBASE — Production Trading Pipeline

```
┌─────────────────────────────────────────────────────────────┐
│  Data Layer      → FRED + Yahoo Finance + Alpha Vantage     │
│  News Layer      → RSS (Reuters/CNBC/FXStreet) real-time    │
│  Agent Layer     → Rules Engine + News + Qwen LLM           │
│  Storage Layer   → DuckDB + Redis                           │
│  Dashboard       → FastAPI + WebSocket live                 │
│  Scheduler       → APScheduler (5/15/60 min)               │
└─────────────────────────────────────────────────────────────┘
```

## Quick Start (بدون Docker)

```bash
# 1. Install
pip install -r requirements.txt

# 2. Config
cp .env.example .env
# أضف FRED_API_KEY في .env

# 3. Ollama
ollama pull qwen3.5:0.8b

# 4. Redis (Windows)
# حمّل Redis من: https://github.com/microsoftarchive/redis/releases
# أو: winget install Redis.Redis

# 5. تشغيل كل شيء
python scheduler.py          # pipeline + signal + report
python dashboard/server.py   # dashboard على http://localhost:8000
```

## Quick Start (Docker — الأسهل)

```bash
cp .env.example .env
# أضف API keys في .env

docker-compose -f docker/docker-compose.yml up -d

# اسحب النموذج داخل container
docker exec usdbase_ollama ollama pull qwen3.5:0.8b

# Dashboard
open http://localhost:8000
```

## Architecture

```
scheduler.py (APScheduler)
├── job_news()    — كل 5 دقائق
│   └── scrapers/news_scraper.py → RSS feeds → Redis
├── job_data()    — كل 15 دقيقة  
│   ├── fred_scraper.py → DuckDB
│   └── yahoo_scraper.py → DuckDB
├── job_signal()  — كل 15 دقيقة
│   └── agents/trading_agent.py
│       ├── RulesEngine (deterministic)
│       ├── News sentiment (real-time)
│       └── LLM confirmation (Qwen)
│       └── → Redis pub/sub
└── job_report()  — كل ساعة
    └── reports/latest_report.md

dashboard/server.py (FastAPI)
├── GET  /           → Live HTML dashboard
├── GET  /api/signal → Latest signal
├── GET  /api/news   → Latest news
├── WS   /ws         → Real-time push
└── Redis subscriber → broadcast to clients
```

## Signal Logic

```
Layer 1 — Rules Engine (always runs first):
  DXY > 102 AND VIX < 20 → BULLISH +2
  DXY < 98  AND VIX > 25 → BEARISH +2
  Yield curve inverted    → RISK_OFF -1
  HY spread > 6           → stress  -2

Layer 2 — News Sentiment:
  If news confirms rules → conviction +1
  If news contradicts   → conviction -1

Layer 3 — LLM (Qwen, optional):
  Can lower conviction if strongly disagrees
  Cannot override rules signal
```

## Files

```
usdbase/
├── core/
│   ├── config.py          # Config + Redis StateManager
│   └── llm.py             # Qwen client (think=false)
├── agents/
│   └── trading_agent.py   # 3-layer agent
├── scrapers/
│   └── news_scraper.py    # RSS real-time news
├── dashboard/
│   └── server.py          # FastAPI + WebSocket
├── docker/
│   ├── docker-compose.yml
│   └── Dockerfile
├── scheduler.py            # APScheduler master
├── requirements.txt
└── .env.example
```
