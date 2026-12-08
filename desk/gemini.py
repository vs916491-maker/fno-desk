"""Google Gemini client (free tier) shared by the AI View (desk/ai_view.py) and the Friday review (desk/ai_review.py).
Same approach as Global Macro Desk's gmd/ai.py: newest stable Flash first, Flash-Lite as backup, a 429 (that model's
quota) moves on to the next model. Plus the number check: sentences quoting numbers that are not in the data sent
are dropped."""

from __future__ import annotations

import json
import re
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-2.5-flash"]
BUSY = "busy/rate limit"
SKIP_WORDS = ("image", "tts", "audio", "live", "embedding", "aqa", "learnlm", "gemma", "robotics", "computer")


def pick_model(key: str) -> list[str]:
    """Best text 'flash' models this key can use, newest stable first; Flash-Lite as backup."""
    try:
        r = requests.get(f"{API}/models", params={"key": key, "pageSize": 200}, timeout=20)
        names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception:  # noqa: BLE001
        return FALLBACK_MODELS
    flash = [n for n in names if "flash" in n and not any(w in n for w in SKIP_WORDS)]

    def rank(n):
        v = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        ver = float(v.group(1)) if v else 0
        unstable = any(w in n for w in ("preview", "exp"))
        return (not unstable, "lite" not in n, ver, -len(n))
    flash.sort(key=rank, reverse=True)
    full = [n for n in flash if "lite" not in n][:3]
    lite = [n for n in flash if "lite" in n and not any(w in n for w in ("preview", "exp"))][:1]
    picked = full + lite + [m for m in FALLBACK_MODELS if m not in full + lite]
    print("Gemini models to try:", ", ".join(picked))
    return picked


def gemini(key: str, models: list[str], prompt: str, system: str, deadline: float) -> tuple[dict, str]:
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "maxOutputTokens": 16384}}
    errors: list[str] = []
    for m in models:
        for attempt in range(2):
            if time.time() > deadline:
                errors.append(f"{m}: out of time ({BUSY})")
                raise RuntimeError(" | ".join(errors))
            try:
                r = requests.post(f"{API}/models/{m}:generateContent", headers={"x-goog-api-key": key},
                                  json=body, timeout=150)
                if r.status_code in (429, 500, 502, 503, 504):
                    err = f"{m}: HTTP {r.status_code} {BUSY} (try {attempt + 1}) {short_error(r)}"
                    errors.append(err)
                    print("  " + err)
                    if attempt == 0 and r.status_code != 429:
                        time.sleep(15)
                        continue
                    break                       # 429 = this model's quota: go to the next model
                if r.status_code != 200:
                    err = f"{m}: HTTP {r.status_code} {short_error(r)}"
                    errors.append(err)
                    print("  " + err)
                    break
                j = r.json()
                cand = (j.get("candidates") or [{}])[0]
                parts = (cand.get("content") or {}).get("parts") or []
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
                if not text:
                    raise ValueError(f"empty answer (finishReason {cand.get('finishReason')})")
                usage = j.get("usageMetadata") or {}
                print(f"  {m}: tokens in {usage.get('promptTokenCount')}, out {usage.get('candidatesTokenCount')}")
                return json.loads(text), m
            except Exception as e:  # noqa: BLE001
                err = f"{m}: {type(e).__name__} {str(e)[:160]}"
                errors.append(err)
                print("  " + err)
                break
    raise RuntimeError(" | ".join(errors) or "no model answered")


def short_error(r) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:160]
    except Exception:  # noqa: BLE001
        return r.text[:160]


# ---------------------------------------------------------------- number check (as on Global Macro Desk)
NUM = re.compile(r"(?<![\w.])[-+−]?\d[\d,]*(?:\.\d+)?")


def allowed_numbers(obj) -> set[float]:
    out = set()

    def walk(o):
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, (int, float)):
            for v in (o, abs(o)):
                out.update({round(v, 0), round(v, 1), round(v, 2), round(v, 3)})
                out.update({round(v * 100, 0), round(v * 100, 1)})
        elif isinstance(o, str):
            for m in NUM.findall(o):
                try:
                    walk(float(m.replace(",", "").replace("−", "-")))
                except ValueError:
                    pass
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return out


def ok_number(tok: str, allowed: set[float]) -> bool:
    try:
        v = float(tok.replace(",", "").replace("−", "-").lstrip("+"))
    except ValueError:
        return True
    if abs(v) <= 12 and v == int(v):
        return True
    if 1990 <= v <= 2035:
        return True
    # tight for index levels (26,000 -> +/-13 pts) so a made-up level is caught; rounding to 1 decimal still passes
    return any(abs(abs(v) - a) <= max(0.051, abs(a) * 0.0005) for a in allowed)


def clean_text(text, allowed: set[float], removed: list[str]):
    if not isinstance(text, str):
        return text
    keep = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        if [t for t in NUM.findall(sent) if not ok_number(t, allowed)]:
            removed.append(sent)
        else:
            keep.append(sent)
    return " ".join(keep)


def scrub(o, allowed, removed, text_keys):
    if isinstance(o, list):
        return [scrub(v, allowed, removed, text_keys) for v in o]
    if isinstance(o, dict):
        return {k: (clean_text(v, allowed, removed) if k in text_keys else scrub(v, allowed, removed, text_keys)) for k, v in o.items()}
    return o


