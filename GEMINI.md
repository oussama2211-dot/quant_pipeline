# USDBASE Quant Pipeline — Gemini Instructions

This project is a sophisticated quantitative trading and macro data pipeline focused on the US Dollar (USD). It combines deterministic financial rules with real-time news sentiment and LLM-based reasoning (Qwen) to provide actionable trading signals and macro reports.

## Project Overview

*   **Architecture:** Hybrid Microservices (FastAPI + Celery + Redis + TimescaleDB + Ollama).
*   **Data Sources:** FRED (Economic indicators), Yahoo Finance (Market prices), Alpha Vantage (Technical/Macro indicators), RSS Feeds (Reuters, CNBC, FXStreet).
*   **Storage:** 
    *   `dataset/quant_data.duckdb`: Primary local analytic storage.
    *   `dataset/quant_features.parquet`: Exported features for ML/Backtesting.
    *   `PostgreSQL (TimescaleDB)`: Production time-series data storage.
    *   `Redis`: State management, alert queuing, and Celery broker.
*   **Analysis Engine (Trading Agent):**
    1.  **Rules Engine:** Deterministic evaluation of DXY, VIX, Yield Curve, and HY Spreads.
    2.  **News Sentiment:** Real-time RSS sentiment analysis.
    3.  **LLM Layer:** Qwen 3.5 (0.8b) via Ollama for reasoning confirmation and report generation.

## Core Components

*   `main_pipeline.py`: Root entry point for a single-run pipeline execution.
*   `scheduler.py`: APScheduler-based master for the monolithic service (News every 5m, Data/Signal every 15m, Report hourly).
*   `dataset_builder.py`: DuckDB abstraction layer for data ingestion and summary generation.
*   `qwen_analyzer.py` / `core/llm.py`: Interface for Ollama/Qwen interactions, including "think-tag" stripping and JSON parsing.
*   `agents/trading_agent.py`: Implementation of the 3-layer signal logic.
*   `dashboard/server.py`: FastAPI server with WebSocket support for the real-time dashboard.
*   `workers/`: Celery worker definitions for distributed task processing.

## Building and Running

### Prerequisites
*   Python 3.10+
*   Redis server
*   Ollama (with `qwen3.5:0.8b` pulled)
*   API Keys (FRED, Alpha Vantage) in `.env`

### Local Execution (Simpler)
```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Start the pipeline scheduler
python scheduler.py

# 3. Start the live dashboard
python dashboard/server.py
```

### Docker Execution (Production-grade)
```bash
# Start the full stack
docker-compose -f docker/docker-compose.yml up -d

# Pull the model in the container
docker exec usdbase_ollama ollama pull qwen3.5:0.8b
```

## Development Conventions

*   **Data Models:** Uses Pydantic for data validation (`QuantRecord`).
*   **Async/Await:** Heavily relies on `asyncio` for I/O bound tasks (scrapers, API).
*   **LLM Prompting:** Uses highly structured, minimal prompts for the 0.8b model to ensure reliable JSON output.
*   **Database:** DuckDB is used for fast local writes/reads. Ensure `builder.close()` is called to prevent DB locking.
*   **Logging:** Centralized logging in `logs/` via `scheduler.log`.

## Directory Structure

*   `api/`: FastAPI routes and schemas for the microservices API.
*   `core/`: Shared configuration, security, and client wrappers (Redis, LLM).
*   `dataset/`: Storage for DuckDB and Parquet files.
*   `docker/`: Production Docker configuration.
*   `models/`: SQLAlchemy/SQLModel definitions for PostgreSQL.
*   `reports/`: Generated macro reports (latest and dated).
*   `scrapers/`: Individual modules for news and market data extraction.
*   `workers/`: Celery task and app definitions.
*   `usdbase/`: Contains the primary service-oriented implementation of the pipeline.

## Usage for Gemini

When working on this project:
1.  **Data Schema:** Always refer to `dataset_builder.py` for the DuckDB schema (`macro_data` table).
2.  **Signal Logic:** Modify `agents/trading_agent.py` to adjust the Rules Engine or conviction scoring.
3.  **Scrapers:** New data sources should be added to `config/sources.yaml` and implemented as a new scraper in the root or `scrapers/`.
4.  **Dashboard:** The live dashboard is embedded in `dashboard/server.py` as a static string for simplicity.
