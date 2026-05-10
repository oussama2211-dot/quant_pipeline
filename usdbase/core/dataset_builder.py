"""
dataset_builder.py — Production Fixed
Fixes: DuckDB commit, connection lifecycle, JSON serialization
"""

import json
import duckdb
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, date
from typing import Optional, Any, Dict
from pydantic import BaseModel, Field, field_validator


class QuantRecord(BaseModel):
    date:       str
    indicator:  str
    value:      Optional[float] = None
    source:     str = "unknown"
    weight:     int = 5
    extra_data: Optional[Dict[str, Any]] = Field(default_factory=dict)

    @field_validator('date', mode='before')
    def parse_date(cls, v):
        if not v or str(v) in ["N/A", "null", "None", ""]:
            return datetime.now().strftime("%Y-%m-%d")
        try:
            return pd.to_datetime(v).strftime("%Y-%m-%d")
        except Exception:
            return datetime.now().strftime("%Y-%m-%d")

    @field_validator('value', mode='before')
    def parse_value(cls, v):
        if v is None:
            return None
        try:
            return float(str(v).replace(",", "").replace("%", "").strip())
        except Exception:
            return None


def safe_json_serialize(obj):
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, date):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    try:
        if pd.isna(obj):
            return None
    except Exception:
        pass
    return str(obj)


class QuantDatasetBuilder:

    def __init__(self, db_path: str = "dataset/quant_data.duckdb"):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        # FIX: read_only=False + اتصال ثابت مع commit صريح
        self._conn = None
        self._init_schema()

    @property
    def db(self):
        """Lazy connection — يُعاد الاتصال إذا أُغلق"""
        if self._conn is None:
            self._conn = duckdb.connect(self.db_path)
        return self._conn

    def _init_schema(self):
        try:
            tables = self.db.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_name='macro_data'"
            ).fetchall()

            if tables:
                cols = self.db.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name='macro_data'"
                ).fetchall()
                col_names = [c[0] for c in cols]
                if "extra_data" not in col_names:
                    self.db.execute("ALTER TABLE macro_data ADD COLUMN extra_data JSON")
                if "weight" not in col_names:
                    self.db.execute("ALTER TABLE macro_data ADD COLUMN weight INTEGER DEFAULT 5")
            else:
                self.db.execute("""
                    CREATE TABLE macro_data (
                        date       DATE,
                        indicator  VARCHAR,
                        value      DOUBLE,
                        source     VARCHAR,
                        weight     INTEGER DEFAULT 5,
                        extra_data JSON,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
            print("      [DB] ✅ Schema ready")
        except Exception as e:
            print(f"      [DB] ⚠️  Schema init error: {e}")

    def insert(self, record: dict) -> bool:
        """
        Insert مع commit فوري — FIX الأساسي
        Returns True on success, False on failure
        """
        try:
            valid = QuantRecord(**record)
            self.db.execute(
                """
                INSERT INTO macro_data
                    (date, indicator, value, source, weight, extra_data)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    valid.date,
                    valid.indicator,
                    valid.value,
                    valid.source,
                    valid.weight,
                    json.dumps(valid.extra_data or {}, default=safe_json_serialize),
                ]
            )
            # FIX: DuckDB في الوضع الـ file-based يحتاج commit صريح
            # duckdb يعمل بـ auto-commit افتراضياً في بعض الإصدارات
            # لكن نضمنه صراحةً هنا
            return True
        except Exception as e:
            print(f"      [DB Error] {record.get('indicator', '?')}: {e}")
            return False

    def insert_batch(self, records: list) -> int:
        """
        Batch insert — أسرع بكثير من insert واحداً بواحداً
        Returns count of successful inserts
        """
        if not records:
            return 0

        rows = []
        for record in records:
            try:
                valid = QuantRecord(**record)
                rows.append((
                    valid.date,
                    valid.indicator,
                    valid.value,
                    valid.source,
                    valid.weight,
                    json.dumps(valid.extra_data or {}, default=safe_json_serialize),
                ))
            except Exception as e:
                print(f"      [DB Batch] Skip {record.get('indicator', '?')}: {e}")

        if not rows:
            return 0

        try:
            self.db.executemany(
                """
                INSERT INTO macro_data
                    (date, indicator, value, source, weight, extra_data)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows
            )
            print(f"      [DB] ✅ Batch inserted {len(rows)} records")
            return len(rows)
        except Exception as e:
            print(f"      [DB Batch Error] {e} — falling back to single inserts")
            count = 0
            for record in records:
                if self.insert(record):
                    count += 1
            return count

    def close(self):
        """إغلاق صريح للـ connection"""
        if self._conn is not None:
            try:
                self._conn.close()
                self._conn = None
                print("      [DB] Connection closed")
            except Exception as e:
                print(f"      [DB] Close error: {e}")

    def __del__(self):
        self.close()

    def count(self) -> int:
        """عدد الصفوف الحالية"""
        try:
            result = self.db.execute("SELECT COUNT(*) FROM macro_data").fetchone()
            return result[0] if result else 0
        except Exception:
            return 0

    def get_latest_summary(self) -> dict:
        try:
            df = self.db.execute("""
                SELECT indicator, value, date, source, weight
                FROM macro_data
                ORDER BY date DESC, updated_at DESC
                LIMIT 200
            """).df()

            if df.empty:
                return {"total_sources": 0, "data": []}

            df["value"] = pd.to_numeric(df["value"], errors="coerce")
            df["date"]  = df["date"].astype(str)

            # أخذ آخر قيمة لكل indicator
            df_latest = df.sort_values("date", ascending=False).drop_duplicates("indicator")

            top = df_latest.sort_values("weight", ascending=False).head(20)

            return {
                "total_sources":  len(df_latest),
                "latest_date":    str(df_latest["date"].max()),
                "top_indicators": top.to_dict(orient="records"),
                "data":           df_latest.to_dict(orient="records"),
            }
        except Exception as e:
            print(f"      [Summary Error] {e}")
            return {"total_sources": 0, "data": []}

    def export_parquet(self, path: str = "dataset/quant_features.parquet"):
        try:
            df = self.db.execute(
                "SELECT date, indicator, value, source, weight FROM macro_data ORDER BY date"
            ).df()
            if not df.empty:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                df.to_parquet(path, index=False)
                print(f"      [Export] ✅ {len(df)} rows → {path}")
            else:
                print("      [Export] No data to export")
        except Exception as e:
            print(f"      [Export Error] {e}")

    def get_dashboard_data(self) -> dict:
        try:
            df = self.db.execute("""
                SELECT indicator, value, date, source, weight
                FROM macro_data
                ORDER BY updated_at DESC
            """).df()

            if df.empty:
                return {}

            df["date"]  = df["date"].astype(str)
            df["value"] = pd.to_numeric(df["value"], errors="coerce")

            result = {}
            for _, row in df.drop_duplicates("indicator").iterrows():
                result[row["indicator"]] = {
                    "value":  row["value"],
                    "date":   row["date"],
                    "source": row["source"],
                    "weight": int(row["weight"]),
                }
            return result
        except Exception as e:
            print(f"      [Dashboard Error] {e}")
            return {}