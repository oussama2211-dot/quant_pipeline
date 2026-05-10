"""
core/llm.py — Unified Qwen client (think=false, retry, JSON extraction)
"""
import re
import json
import time
import requests
from typing import Optional
from core.config import CFG


class QwenClient:

    def __init__(self):
        self.base      = CFG.ollama_url
        self.model     = CFG.model
        self.chat_url  = f"{self.base}/api/chat"
        self.gen_url   = f"{self.base}/api/generate"

    def available(self) -> bool:
        try:
            r = requests.get(f"{self.base}/api/tags", timeout=5)
            models = [m["name"] for m in r.json().get("models", [])]
            return self.model in models
        except Exception:
            return False

    def call(self, prompt: str, system: str = "", max_tokens: int = 600, timeout: int = 120) -> str:
        """
        /api/chat مع think=false — الطريقة الصحيحة لـ Qwen 3.5
        """
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        # ── محاولة 1: chat + think=false ──────────────────────────────────────
        try:
            r = requests.post(self.chat_url, json={
                "model":   self.model,
                "think":   False,
                "stream":  False,
                "messages": messages,
                "options": {"temperature": 0.0, "num_predict": max_tokens, "num_ctx": 2048},
            }, timeout=timeout)
            r.raise_for_status()
            result = r.json().get("message", {}).get("content", "")
            if result and len(result.strip()) > 5:
                return self._clean(result)
        except Exception:
            pass

        # ── محاولة 2: generate + large budget ─────────────────────────────────
        try:
            full_prompt = f"{system}\n\n{prompt}" if system else prompt
            r = requests.post(self.gen_url, json={
                "model":   self.model,
                "prompt":  full_prompt,
                "stream":  False,
                "options": {"temperature": 0.0, "num_predict": max_tokens + 1500, "num_ctx": 4096},
            }, timeout=timeout + 60)
            r.raise_for_status()
            result = r.json().get("response", "")
            return self._clean(result)
        except Exception as e:
            raise RuntimeError(f"Qwen call failed: {e}")

    def call_json(self, prompt: str, system: str = "", max_tokens: int = 500, retries: int = 3) -> dict:
        """Call + extract JSON — with retries"""
        sys_prompt = system or "You are a JSON API. Output only valid JSON. No text. No markdown."
        last_error = None

        for attempt in range(retries):
            try:
                raw    = self.call(prompt, system=sys_prompt, max_tokens=max_tokens)
                result = self._extract_json(raw)
                return result
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    time.sleep(2)

        raise ValueError(f"JSON extraction failed after {retries} attempts: {last_error}")

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
        text = re.sub(r"Thinking\.+\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"Thinking Process:.*?\.\.\.done thinking\.", "", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"```(?:json)?\s*", "", text)
        text = re.sub(r"```\s*$", "", text)
        # إذا يوجد { → اقطع كل ما قبله
        first = text.find("{")
        if first > 5:
            before = text[:first]
            if not any(c in before for c in ["#", "-", "*"]):   # ليس markdown
                text = text[first:]
        return text.strip()

    @staticmethod
    def _extract_json(text: str) -> dict:
        if not text:
            raise ValueError("Empty response")
        # 1. direct parse
        try:
            return json.loads(text.strip())
        except Exception:
            pass
        # 2. first { to last }
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e > s:
            try:
                return json.loads(text[s:e+1])
            except Exception:
                pass
        # 3. fix missing braces
        if s != -1:
            cand = text[s:]
            diff = cand.count("{") - cand.count("}")
            if diff > 0:
                cand += "}" * diff
            try:
                return json.loads(cand)
            except Exception:
                pass
        raise ValueError(f"No JSON in: {text[:200]}")


# Singleton
LLM = QwenClient()
