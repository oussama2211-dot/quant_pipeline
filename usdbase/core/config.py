"""
core/config.py — Central configuration + Redis state manager
"""
import os
import json
import redis
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # ── Ollama ────────────────────────────────────────────────
    ollama_url:   str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    model:        str = "qwen3.5:0.8b"

    # ── APIs ──────────────────────────────────────────────────
    fred_key:     str = os.getenv("FRED_API_KEY", "")
    av_key:       str = os.getenv("ALPHA_VANTAGE_KEY", "")
    news_key:     str = os.getenv("NEWS_API_KEY", "")

    # ── Redis ─────────────────────────────────────────────────
    redis_url:    str = os.getenv("REDIS_URL", "redis://localhost:6379")

    # ── Schedule (minutes) ───────────────────────────────────
    data_interval:   int = 15    # جلب بيانات كل 15 دقيقة
    signal_interval: int = 15    # تحليل كل 15 دقيقة
    news_interval:   int = 5     # أخبار كل 5 دقائق
    report_interval: int = 60    # تقرير كامل كل ساعة

    # ── Paths ─────────────────────────────────────────────────
    # Project Root (Parent of usdbase/)
    root_dir:     str = str(Path(__file__).parent.parent.parent.absolute())
    
    db_path:      str = str(Path(root_dir) / "dataset" / "quant_data.duckdb")
    reports_dir:  str = str(Path(root_dir) / "reports")
    summaries_dir:str = str(Path(root_dir) / "knowledge" / "summaries")
    books_dir:    str = str(Path(root_dir) / "books")
    logs_dir:     str = str(Path(root_dir) / "logs")


CFG = Config()


class StateManager:
    """
    Redis-backed state — يشارك البيانات بين pipeline / dashboard / agent
    تحسين: صمود في حالة عدم وجود Redis (Standalone mode)
    """
    SIGNAL_KEY   = "usdbase:signal"
    NEWS_KEY     = "usdbase:news:latest"
    PRICES_KEY   = "usdbase:prices"
    ALERTS_KEY   = "usdbase:alerts"
    HEARTBEAT    = "usdbase:heartbeat"

    def __init__(self):
        self._r: Optional[redis.Redis] = None
        self._warned = False

    @property
    def r(self) -> Optional[redis.Redis]:
        if self._r is None:
            try:
                self._r = redis.from_url(CFG.redis_url, decode_responses=True)
                self._r.ping()
            except Exception:
                if not self._warned:
                    print(f"      [State] ⚠️  Redis connection failed ({CFG.redis_url}). Running in Standalone mode.")
                    self._warned = True
                self._r = None
        return self._r

    def ping(self) -> bool:
        try:
            return self.r is not None and self.r.ping()
        except Exception:
            return False

    # ── Signal ────────────────────────────────────────────────────────────────
    def set_signal(self, signal: dict, ttl: int = 3600):
        try:
            if self.r:
                self.r.setex(self.SIGNAL_KEY, ttl, json.dumps(signal))
                self.r.publish("usdbase:events", json.dumps({"type": "signal", "data": signal}))
        except Exception: pass

    def get_signal(self) -> Optional[dict]:
        try:
            if self.r:
                v = self.r.get(self.SIGNAL_KEY)
                return json.loads(v) if v else None
        except Exception: pass
        return None

    # ── Prices ────────────────────────────────────────────────────────────────
    def set_prices(self, prices: dict, ttl: int = 900):
        try:
            if self.r:
                self.r.setex(self.PRICES_KEY, ttl, json.dumps(prices))
                self.r.publish("usdbase:events", json.dumps({"type": "prices", "data": prices}))
        except Exception: pass

    def get_prices(self) -> Optional[dict]:
        try:
            if self.r:
                v = self.r.get(self.PRICES_KEY)
                return json.loads(v) if v else None
        except Exception: pass
        return None

    # ── News ──────────────────────────────────────────────────────────────────
    def set_news(self, news: list, ttl: int = 600):
        try:
            if self.r:
                self.r.setex(self.NEWS_KEY, ttl, json.dumps(news))
                self.r.publish("usdbase:events", json.dumps({"type": "news", "data": news[:3]}))
        except Exception: pass

    def get_news(self) -> list:
        try:
            if self.r:
                v = self.r.get(self.NEWS_KEY)
                return json.loads(v) if v else []
        except Exception: pass
        return []

    # ── Alerts ────────────────────────────────────────────────────────────────
    def push_alert(self, alert: dict):
        try:
            if self.r:
                self.r.lpush(self.ALERTS_KEY, json.dumps(alert))
                self.r.ltrim(self.ALERTS_KEY, 0, 49)
                self.r.publish("usdbase:events", json.dumps({"type": "alert", "data": alert}))
        except Exception: pass

    def get_alerts(self, n: int = 20) -> list:
        try:
            if self.r:
                items = self.r.lrange(self.ALERTS_KEY, 0, n - 1)
                return [json.loads(i) for i in items]
        except Exception: pass
        return []

    # ── Heartbeat ─────────────────────────────────────────────────────────────
    def heartbeat(self, service: str):
        try:
            if self.r:
                from datetime import datetime
                self.r.hset(self.HEARTBEAT, service, datetime.now().isoformat())
        except Exception: pass

    def get_heartbeats(self) -> dict:
        try:
            if self.r:
                return self.r.hgetall(self.HEARTBEAT) or {}
        except Exception: pass
        return {}


STATE = StateManager()
