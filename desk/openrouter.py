"""Last backup for the AI View (24 Dec 2026, his choice): NVIDIA's free Nemotron models on OpenRouter, asked only when
every Gemini model has failed. Free models come and go, so a missing one is skipped. Free providers may keep or train on
what they are sent: his own trades are taken out first (PRIVATE_KEYS)."""

from __future__ import annotations

import json
import threading
import time

import requests

from .gemini import BUSY

URL = "https://openrouter.ai/api/v1/chat/completions"
# Nemotron 3.5 Lightning was tried on 24 Dec 2026 and left out: it explained a bear put spread the wrong way round.
MODELS = ["nvidia/nemotron-3.5-super-vl:free"]
# Thinking is off: on the real prompt it used the whole answer limit (390 s, cut off); without it 40-77 s (24 Dec 2026).
PRIVATE_KEYS = ("his_index_trades",)


def _json(text: str) -> dict:
    """The answer's JSON object, also when the model wraps it in text or a code fence."""
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("no JSON in the answer")
    return json.loads(text[i:j + 1])


def _post(key: str, body: dict, end: float) -> tuple[int, bytes]:
    """OpenRouter keeps a slow request alive with blank lines, so a normal timeout never fires: the call runs in a
    background thread that is given up at `end`."""
    box: dict = {}

    def run():
        try:
            r = requests.post(URL, headers={"Authorization": f"Bearer {key}", "X-Title": "F&O Desk"}, json=body, timeout=(15, 120))
            box["r"] = (r.status_code, r.content)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(1.0, end - time.time()))
    if "e" in box:
        raise box["e"]
    if "r" not in box:
        raise TimeoutError("too slow")
    return box["r"]


def ask(key: str, prompt: str, system: str, deadline: float, good=lambda res: True) -> tuple[dict, str]:
    errors = []
    for n, m in enumerate(MODELS):
        left = deadline - time.time()
        if left < 20:
            errors.append(f"{m}: out of time ({BUSY})")
            break
        end = time.time() + (left * 0.6 if n < len(MODELS) - 1 else left)      # leave time for the next model
        try:
            code, raw = _post(key, {"model": m, "temperature": 0.3, "max_tokens": 16384, "reasoning": {"enabled": False},
                                    "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": prompt + "\n\nAnswer with the JSON object only."}]}, end)
            j = json.loads(raw.decode("utf-8", "replace").strip() or "{}")
            if code != 200 or j.get("error"):
                raise RuntimeError(f"HTTP {code} {str((j.get('error') or {}).get('message', ''))[:140]}")
            res = _json(((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            if not good(res):
                raise ValueError("the answer does not have the asked structure")
            u = j.get("usage") or {}
            print(f"  {m}: tokens in {u.get('prompt_tokens')}, out {u.get('completion_tokens')}")
            return res, m
        except Exception as e:  # noqa: BLE001
            # marked BUSY whatever the reason: a failed backup must not turn a busy hour into a failed run
            err = f"{m}: {type(e).__name__} {str(e)[:160]} ({BUSY})".replace(" | ", " ")
            errors.append(err)
            print("  " + err)
    raise RuntimeError(" | ".join(errors))
