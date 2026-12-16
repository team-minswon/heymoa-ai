"""실시간 자리 실험 공통: LLM(Responses)·결정 모델(Decisions) 호출, 디스크 캐시, 지표."""
import json, os, time, hashlib, threading, urllib.request, urllib.error, statistics as st, math
import concurrent.futures as cf

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "cap")
KEY = os.environ.get("HEYMOA_EXPERIMENT_KEY", "")
PROMPTS = "/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep/src/heymoa/infrastructure/policies/prompts/ko"
MODELS = ["typesafe/jev-1.13", "typesafe/jev-1.14", "liquid/d1.2-ultra", "morph/reflex", "perplexity/pplx-decider-v1.2",
          "cloudflare/clef", "google/gemini-decision-1", "microsoft/microsoft-decision-1", "baseten/mammoth-1",
          "nace-ai/drex-max", "openai/gpt-6-luna-decisions"]
_lock = threading.Lock()


def prompt(name):
    import yaml
    return yaml.safe_load(open(f"{PROMPTS}/{'summary' if name.startswith('agenda/') else 'live'}.yml"))[name]


def _post(url, body, timeout=180):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


class Store:
    """요청 해시 → 응답 jsonl. 같은 요청은 다시 사지 않습니다."""
    def __init__(self, name):
        self.path = os.path.join(CAP, name + ".jsonl"); self.d = {}
        if os.path.exists(self.path):
            for l in open(self.path):
                r = json.loads(l); self.d[r["h"]] = r

    def get_or(self, body, fn):
        h = hashlib.sha1(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if h in self.d and "err" not in self.d[h]:
            return self.d[h]
        r = fn(body); r["h"] = h
        with _lock:
            self.d[h] = r
            with open(self.path, "a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return r


def responses(model, effort, system, user, schema, max_tokens=4096, provider=None):
    """Responses API 비스트림 호출. 반환 body(캐시 키)와 호출 함수."""
    body = {"model": model, "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "reasoning": {"effort": effort}, "max_output_tokens": max_tokens, "store": False,
            "text": {"format": schema},
            "provider": provider or {"only": ["openai", "azure"], "data_collection": "deny", "require_parameters": True}}
    return body


def call_responses(body):
    err = None
    for attempt in range(4):
        t = time.time()
        try:
            d = _post("https://openrouter.ai/api/v1/responses", body)
            text = "".join(c.get("text", "") for o in d.get("output", []) if o.get("type") == "message" for c in o["content"])
            try: parsed = json.loads(text)
            except Exception: parsed = None
            return {"parsed": parsed, "text": text[:4000], "s": time.time() - t, "cost": (d.get("usage") or {}).get("cost") or 0, "usage": d.get("usage")}
        except urllib.error.HTTPError as e:
            err = f"HTTP{e.code} {e.read().decode()[:200]}"
            if e.code not in (429, 500, 502, 503, 504): break
        except Exception as e:
            err = repr(e)[:200]
        time.sleep(3 * (attempt + 1))
    return {"err": err}


def decision_body(model, state, questions):
    return {"model": model, "state": state, "questions": questions, "provider": {"data_collection": "deny"}}


def call_decision(body):
    err = None
    for attempt in range(4):
        t = time.time()
        try:
            d = _post("https://openrouter.ai/api/alpha/decisions", body, timeout=120)
            return {"answers": d["answers"], "s": time.time() - t, "cost": (d.get("usage") or {}).get("cost") or 0}
        except urllib.error.HTTPError as e:
            err = f"HTTP{e.code} {e.read().decode()[:200]}"
            if e.code not in (429, 500, 502, 503, 504): break
        except Exception as e:
            err = repr(e)[:200]
        time.sleep(3 * (attempt + 1))
    return {"err": err}


def pmap(fn, xs, n=6):
    with cf.ThreadPoolExecutor(n) as ex:
        return list(ex.map(fn, xs))


def kappa(a, b):
    n = len(a)
    if not n: return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    labs = set(a) | set(b)
    pe = sum((a.count(l) / n) * (b.count(l) / n) for l in labs)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def agree(a, b):
    return sum(x == y for x, y in zip(a, b)) / len(a) if a else float("nan")


def auc(s, y):
    P = [a for a, b in zip(s, y) if b]; N = [a for a, b in zip(s, y) if not b]
    if not P or not N: return float("nan")
    return sum((p > n) + 0.5 * (p == n) for p in P for n in N) / len(P) / len(N)


def best_threshold(s, y):
    """정확도 최대 문턱과 그때의 정확도·κ."""
    best = (0, 0.5, 0)
    for t in sorted(set(s)) + [1.01]:
        pred = [x >= t for x in s]
        acc = agree(pred, list(y))
        if acc > best[0]: best = (acc, t, kappa(pred, list(y)))
    return best


def p50(xs):
    return st.median(xs) if xs else float("nan")


def selftest():
    assert kappa([1, 1, 0, 0], [1, 1, 0, 0]) == 1
    assert abs(auc([0.9, 0.1], [True, False]) - 1) < 1e-9
    assert best_threshold([0.9, 0.8, 0.1], [True, True, False])[0] == 1


if __name__ == "__main__":
    selftest(); print("ok")
