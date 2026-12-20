"""Gemini Decisions API client (gemini-decision-1) for fast, zero-output-token closed-set triage."""

from __future__ import annotations

from core.limits import BudgetExhausted, estimate_tokens, get_budget, order_by_room

import json
import random
import threading
import time
from typing import Any, Dict, Optional
import urllib.error
import urllib.request

from core.model import get_api_key

DECISION_MODEL = "gemini-decision-1"
DECISION_MODELS = [DECISION_MODEL, "gemini-decision-2"]
DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
_DEC_LOCK = threading.Lock()
_NEXT_DEC_AT = 0.0
_DEC_INTERVAL_S = 1.5


def _dec_pace_wait() -> None:
    global _NEXT_DEC_AT
    with _DEC_LOCK:
        now = time.monotonic()
        target = max(now, _NEXT_DEC_AT)
        _NEXT_DEC_AT = target + _DEC_INTERVAL_S
        sleep_s = target - now
    if sleep_s > 0:
        time.sleep(sleep_s)


def query_decisions(
    input_text: str,
    questions: Dict[str, Dict[str, Any]],
    key: Optional[str] = None,
    timeout: int = 30,
) -> Optional[Dict[str, Any]]:
    """Call Gemini Decisions API once over shared input_text for closed-set questions.

    `questions` must be a dict keyed by question id:
      - {"type": "noul", "instructions": "..."}
      - {"type": "choice", "instructions": "...", "criteria": {"opt": "desc"}}
    """
    api_key = key or get_api_key()
    if not api_key or not input_text.strip() or not isinstance(questions, dict) or not questions:
        return None

    est_tokens = estimate_tokens(input_text[:60000]) + estimate_tokens(json.dumps(questions))
    for attempt in range(3):
        # Each decision model has its own quota: use the one with room now.
        dec_model = order_by_room("decision", DECISION_MODELS, est_tokens)[attempt % len(DECISION_MODELS)]
        budget = get_budget("decision", dec_model)
        payload = json.dumps({
            "model": dec_model,
            "input": input_text[:60000],
            "questions": questions,
        }).encode("utf-8")
        try:
            budget.acquire(est_tokens)
        except BudgetExhausted:
            continue
        req = urllib.request.Request(
            f"{DECISIONS_URL}?key={api_key}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res = json.load(r)
            budget.add_tokens(int((res.get("usage") or {}).get("total_tokens") or 0) - est_tokens)
            return res
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                budget.cooldown((2 ** (attempt + 2)) + random.uniform(0.3, 1.0))
                continue
            return None
        except Exception:
            if attempt < 2:
                time.sleep(1.0)
                continue
            return None
    return None


def parse_noul_prob(resp: Optional[Dict[str, Any]], qid: str) -> Optional[float]:
    """Extract calibrated probability (0.01..0.99) for a noul question."""
    if not isinstance(resp, dict):
        return None
    answers = resp.get("answers") or {}
    if not isinstance(answers, dict):
        return None
    item = answers.get(qid)
    if not isinstance(item, dict):
        return None
    for k in ("noul", "probability", "yesProbability", "confidence"):
        val = item.get(k)
        if isinstance(val, (int, float)):
            return float(val)
    return None


def parse_choice_top(resp: Optional[Dict[str, Any]], qid: str) -> tuple[Optional[str], float]:
    """Extract winning choice label and probability for a choice question."""
    if not isinstance(resp, dict):
        return None, 0.0
    answers = resp.get("answers") or {}
    if not isinstance(answers, dict):
        return None, 0.0
    item = answers.get(qid)
    if not isinstance(item, dict):
        return None, 0.0
    choice = item.get("choice") or item.get("answer")
    probs = item.get("probabilities") or {}
    if isinstance(choice, str):
        prob = probs.get(choice) if isinstance(probs, dict) else None
        if not isinstance(prob, (int, float)):
            prob = item.get("confidence", 0.0)
        return choice, float(prob) if isinstance(prob, (int, float)) else 0.0
    if isinstance(probs, dict) and probs:
        best_k = max(probs, key=lambda k: float(probs[k]) if isinstance(probs[k], (int, float)) else -1.0)
        return str(best_k), float(probs[best_k])
    return None, 0.0
