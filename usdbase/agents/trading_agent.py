"""
agents/trading_agent.py — Smart Trading Agent
Rules Engine → News Sentiment → LLM Confirmation → Signal
"""
import json
from datetime import datetime
from typing import Optional
from core.llm    import LLM
from core.config import CFG, STATE
from scrapers.news_scraper import get_news_sentiment_bias


# ─── Rules Engine ────────────────────────────────────────────────────────────
class RulesEngine:
    """Deterministic rules — always runs first, never hallucinates"""

    def evaluate(self, d: dict) -> dict:
        dxy   = float(d.get("dxy")   or 100)
        vix   = float(d.get("vix")   or 20)
        curve = float(d.get("yield_curve") or 0)
        hy    = float(d.get("hy_spread") or 3.5)
        sp500 = float(d.get("sp500") or 5000)

        score  = 0
        rules  = []
        regime = "RISK_ON"

        # ── DXY ──────────────────────────────────────────────────────────────
        if dxy > 104:
            score += 3; rules.append(f"DXY={dxy:.1f} > 104 → strong USD")
        elif dxy > 102:
            score += 2; rules.append(f"DXY={dxy:.1f} > 102 → USD bullish")
        elif dxy > 100:
            score += 1; rules.append(f"DXY={dxy:.1f} > 100 → mild USD")
        elif dxy < 96:
            score -= 3; rules.append(f"DXY={dxy:.1f} < 96 → weak USD")
        elif dxy < 98:
            score -= 2; rules.append(f"DXY={dxy:.1f} < 98 → USD bearish")
        elif dxy < 100:
            score -= 1; rules.append(f"DXY={dxy:.1f} < 100 → mild USD bear")

        # ── VIX ──────────────────────────────────────────────────────────────
        if vix > 30:
            score -= 3; regime = "RISK_OFF"; rules.append(f"VIX={vix:.1f} > 30 → extreme fear")
        elif vix > 25:
            score -= 2; regime = "RISK_OFF"; rules.append(f"VIX={vix:.1f} > 25 → risk-off")
        elif vix > 20:
            score -= 1; rules.append(f"VIX={vix:.1f} 20-25 → caution")
        elif vix < 15:
            score += 2; rules.append(f"VIX={vix:.1f} < 15 → complacency/risk-on")
        else:
            score += 1; rules.append(f"VIX={vix:.1f} < 20 → risk-on")

        # ── Yield Curve ───────────────────────────────────────────────────────
        if curve < -0.5:
            score -= 2; regime = "RISK_OFF"; rules.append(f"Curve={curve:.2f} deeply inverted → recession signal")
        elif curve < 0:
            score -= 1; rules.append(f"Curve={curve:.2f} inverted → caution")
        elif curve > 0.5:
            score += 1; rules.append(f"Curve={curve:.2f} normal → healthy")

        # ── HY Credit Spread ──────────────────────────────────────────────────
        if hy > 6:
            score -= 2; rules.append(f"HY={hy:.2f} wide → credit stress")
        elif hy > 4.5:
            score -= 1; rules.append(f"HY={hy:.2f} elevated")
        elif hy < 3:
            score += 1; rules.append(f"HY={hy:.2f} tight → risk appetite")

        # ── Translate score to signal ─────────────────────────────────────────
        if score >= 4:
            signal, conviction = "BULLISH", min(10, 6 + (score - 4))
        elif score >= 2:
            signal, conviction = "BULLISH", 5
        elif score <= -4:
            signal, conviction = "BEARISH", min(10, 6 + (-score - 4))
        elif score <= -2:
            signal, conviction = "BEARISH", 5
        else:
            signal, conviction = "NEUTRAL", max(3, 4 + score)

        return {
            "signal":     signal,
            "conviction": conviction,
            "regime":     regime,
            "score":      score,
            "rules":      rules,
            "dxy": dxy, "vix": vix, "curve": curve,
        }


# ─── Trading Agent ────────────────────────────────────────────────────────────
class TradingAgent:
    """
    3-layer decision:
    1. Rules Engine (deterministic)
    2. News Sentiment (real-time)
    3. LLM Confirmation (reasoning)
    """

    def __init__(self):
        self.rules = RulesEngine()

    def analyze(self, market_data: dict, news: list = None) -> dict:
        timestamp = datetime.now().isoformat()
        d = self._flatten(market_data)

        # ── Layer 1: Rules ────────────────────────────────────────────────────
        rules_result = self.rules.evaluate(d)
        print(f"      [Agent] Rules: {rules_result['signal']} ({rules_result['conviction']}/10) | score={rules_result['score']}")

        # ── Layer 2: News Sentiment ───────────────────────────────────────────
        news_bias = get_news_sentiment_bias(news or [])
        print(f"      [Agent] News : {news_bias['bias']} ({news_bias['count']} items)")

        # Adjust conviction based on news alignment
        news_adjustment = 0
        if news_bias["count"] >= 5:
            if news_bias["bias"] == rules_result["signal"].lower():
                news_adjustment = +1   # news confirms rules
            elif news_bias["bias"] != "neutral" and news_bias["bias"] != rules_result["signal"].lower():
                news_adjustment = -1   # news contradicts rules

        adjusted_conviction = max(0, min(10, rules_result["conviction"] + news_adjustment))

        # ── Layer 3: LLM Confirmation ─────────────────────────────────────────
        llm_result = {}
        if LLM.available():
            llm_result = self._llm_confirm(d, rules_result, news_bias)
            print(f"      [Agent] LLM  : {llm_result.get('signal','?')} — {llm_result.get('reasoning','')[:60]}")
        else:
            print(f"      [Agent] LLM  : unavailable — rules only")

        # ── Final Signal (rules-first, LLM adjusts intensity only) ────────────
        final_signal     = rules_result["signal"]   # rules always win
        final_conviction = adjusted_conviction

        # LLM can lower conviction if it strongly disagrees
        if llm_result:
            llm_sig = llm_result.get("signal", final_signal)
            if llm_sig != final_signal and llm_result.get("conviction", 5) >= 7:
                final_conviction = max(3, final_conviction - 2)
                print(f"      [Agent] LLM disagrees → conviction reduced to {final_conviction}")

        # ── Trade Ideas ──────────────────────────────────────────────────────
        trades = self._generate_trades(final_signal, d, rules_result["regime"])

        result = {
            "timestamp":       timestamp,
            "signal":          final_signal,
            "conviction":      final_conviction,
            "regime":          rules_result["regime"],
            "rules_score":     rules_result["score"],
            "rules_triggered": rules_result["rules"],
            "news_bias":       news_bias,
            "llm_reasoning":   llm_result.get("reasoning", "Rules-based only"),
            "key_drivers":     rules_result["rules"][:3],
            "trade_ideas":     trades,
            "carry":           "USD favorable" if d.get("dxy", 100) > 100 else "USD unfavorable",
            "risk_notes":      self._risk_notes(d, rules_result["regime"]),
        }

        # Cache in Redis
        try:
            STATE.set_signal(result)
            STATE.heartbeat("agent")
        except Exception:
            pass

        return result

    def _llm_confirm(self, d: dict, rules: dict, news: dict) -> dict:
        prompt = (
            f"Rules signal: {rules['signal']} conviction={rules['conviction']}\n"
            f"News bias: {news['bias']} ({news.get('top_headline','')[:80]})\n"
            f"DXY={d.get('dxy')} VIX={d.get('vix')} CURVE={d.get('yield_curve')} "
            f"EURUSD={d.get('eur_usd')} USDJPY={d.get('usd_jpy')}\n"
            f'{{"signal":"BULLISH","conviction":6,"reasoning":"One sentence."}}'
        )
        try:
            return LLM.call_json(prompt, max_tokens=150, retries=2)
        except Exception:
            return {}

    def _generate_trades(self, signal: str, d: dict, regime: str) -> list:
        trades = []
        dxy    = d.get("dxy", 100)
        vix    = d.get("vix", 20)

        if signal == "BULLISH":
            if d.get("eur_usd", 1.1) > 1.05:
                trades.append({"pair": "EUR/USD", "direction": "SHORT",
                                "reason": f"USD bullish, DXY={dxy:.1f}",
                                "sl_pips": 50, "tp_pips": 100})
            if d.get("gbp_usd", 1.25) > 1.20:
                trades.append({"pair": "GBP/USD", "direction": "SHORT",
                                "reason": "USD strength vs GBP",
                                "sl_pips": 50, "tp_pips": 100})
            if d.get("usd_jpy", 145) < 155:
                trades.append({"pair": "USD/JPY", "direction": "LONG",
                                "reason": "USD/JPY upside on USD strength",
                                "sl_pips": 50, "tp_pips": 120})

        elif signal == "BEARISH":
            if d.get("eur_usd", 1.1) < 1.15:
                trades.append({"pair": "EUR/USD", "direction": "LONG",
                                "reason": f"USD weak, DXY={dxy:.1f}",
                                "sl_pips": 50, "tp_pips": 100})
            if d.get("gold", 2000) > 0:
                trades.append({"pair": "XAU/USD", "direction": "LONG",
                                "reason": "Gold as USD hedge",
                                "sl_pips": 200, "tp_pips": 500})

        # Risk-off overlay
        if regime == "RISK_OFF" and vix > 25:
            trades = [t for t in trades if t["pair"] not in ["AUD/USD", "NZD/USD"]]
            trades.append({"pair": "USD/CHF", "direction": "LONG",
                           "reason": "Risk-off CHF demand",
                           "sl_pips": 40, "tp_pips": 80})

        return trades[:3]   # max 3 ideas

    def _risk_notes(self, d: dict, regime: str) -> list:
        notes = []
        vix = d.get("vix", 20)
        if vix > 25:
            notes.append(f"High volatility VIX={vix:.1f} — reduce position size")
        if regime == "RISK_OFF":
            notes.append("Risk-off regime — prefer safe havens JPY/CHF/Gold")
        if d.get("yield_curve", 0) < 0:
            notes.append("Inverted yield curve — recession risk elevated")
        if not notes:
            notes.append("Standard risk environment")
        return notes

    @staticmethod
    def _flatten(market_data: dict) -> dict:
        data = {item["indicator"]: item["value"]
                for item in market_data.get("data", [])
                if item.get("value") is not None}
        return {
            "dxy":         data.get("DXY_INDEX"),
            "vix":         data.get("VIX_SPOT") or data.get("VIX"),
            "yield_curve": data.get("YIELD_CURVE"),
            "hy_spread":   data.get("HY_CREDIT_SPREAD"),
            "fed_rate":    data.get("FED_FUNDS_RATE"),
            "yield_10y":   data.get("US_10Y_YIELD"),
            "yield_2y":    data.get("US_2Y_YIELD"),
            "cpi":         data.get("CPI"),
            "core_pce":    data.get("CORE_PCE"),
            "gdp":         data.get("GDP"),
            "unemployment":data.get("UNEMPLOYMENT"),
            "nfp":         data.get("NFP_JOBS"),
            "sp500":       data.get("SP500"),
            "eur_usd":     data.get("EUR_USD"),
            "usd_jpy":     data.get("USD_JPY"),
            "gbp_usd":     data.get("GBP_USD"),
            "gold":        data.get("GOLD_FUTURES"),
            "oil":         data.get("OIL_WTI"),
        }


AGENT = TradingAgent()
