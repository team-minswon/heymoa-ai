"""자리 공통: 결정 모델·LLM 호출, 결과 캐시, 지표."""
import json, os, re, time, statistics as st, urllib.request, urllib.error, concurrent.futures as cf
from pathlib import Path

import yaml

HERE = Path(__file__).parent
KEY = os.environ["HEYMOA_EXPERIMENT_KEY"]
WT = Path("/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep/src/heymoa/infrastructure/policies/prompts/ko")
PROMPTS = {**yaml.safe_load(open(WT / "analysis.yml")), **yaml.safe_load(open(WT / "summary.yml"))}
MODELS = ["typesafe/jev-1.13", "typesafe/jev-1.14", "liquid/d1.2-ultra", "morph/reflex", "perplexity/pplx-decider-v1.2",
          "cloudflare/clef", "google/gemini-decision-1", "microsoft/microsoft-decision-1", "baseten/mammoth-1",
          "nace-ai/drex-max", "openai/gpt-6-luna-decisions"]
PAR = int(os.environ.get("PAR", "6"))


def _post(url, body, timeout):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def decide(model, state, questions, timeout=90):
    body = {"model": model, "state": state, "questions": questions, "provider": {"data_collection": "deny"}}
    err = None
    for attempt in range(3):
        t = time.time()
        try:
            d = _post("https://openrouter.ai/api/alpha/decisions", body, timeout)
            return {"answers": d["answers"], "s": time.time() - t, "cost": (d.get("usage") or {}).get("cost") or 0}
        except urllib.error.HTTPError as e:
            err = f"HTTP{e.code} {e.read().decode()[:200]}"
            if e.code not in (429, 500, 502, 503, 504): break
        except Exception as e:
            err = repr(e)[:200]
        time.sleep(2 * (attempt + 1))
    return {"err": err}


def llm(model, prompt_key, rendered, schema, name, effort="medium", timeout=180, providers=("openai", "azure")):
    """제품과 같은 지시문(system)·입력(human)·json_schema 로 부릅니다."""
    text = PROMPTS[prompt_key].replace("{{input}}", "").strip()
    body = {"model": model, "messages": [{"role": "system", "content": text}, {"role": "user", "content": rendered}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": False}},
            "reasoning": {"effort": effort}, "provider": {"only": list(providers)}, "usage": {"include": True}}
    err = None
    for attempt in range(3):
        t = time.time()
        try:
            d = _post("https://openrouter.ai/api/v1/chat/completions", body, timeout)
            return {"output": json.loads(d["choices"][0]["message"]["content"]), "s": time.time() - t,
                    "cost": (d.get("usage") or {}).get("cost") or 0}
        except urllib.error.HTTPError as e:
            err = f"HTTP{e.code} {e.read().decode()[:200]}"
            if e.code not in (429, 500, 502, 503, 504): break
        except Exception as e:
            err = repr(e)[:200]
        time.sleep(2 * (attempt + 1))
    return {"err": err}


def cached(path, keys, fn, par=PAR):
    """keys 마다 fn(key) 를 부르고 path(jsonl) 에 {key, ...} 로 이어 씁니다. 이미 있는(실패 아닌) 키는 건너뜁니다."""
    path = Path(path)
    done = {}
    if path.exists():
        for l in open(path):
            r = json.loads(l)
            if "err" not in r: done[r["key"]] = r
    todo = [k for k in keys if k not in done]
    if todo:
        with open(path, "a") as f, cf.ThreadPoolExecutor(par) as ex:
            for k, r in zip(todo, ex.map(fn, todo)):
                r = {"key": k, **r}
                f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
                if "err" not in r: done[k] = r
    errs = len(todo) - sum(1 for k in todo if k in done)
    return done, errs


# ── 지표 ──
def auc(scores, labels):
    pos = [s for s, y in zip(scores, labels) if y]; neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg: return None
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def kappa(a, b):
    n = len(a)
    if n == 0: return None
    po = sum(x == y for x, y in zip(a, b)) / n
    cats = set(a) | set(b)
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in cats)
    return (po - pe) / (1 - pe) if pe < 1 else None


def best_threshold(scores, labels):
    """κ 가 가장 높은 문턱과 그 정확도·κ. 양성이 드물어 정확도로 고르면 「전부 음성」 문턱이 뽑히기 때문입니다."""
    best = (None, 0.5, -2)
    for t in sorted(set(scores)):
        pred = [s >= t for s in scores]
        k = kappa(pred, list(labels))
        if k is not None and k > best[2]:
            best = (sum(p == y for p, y in zip(pred, labels)) / len(labels), t, k)
    return best if best[2] != -2 else (None, 0.5, None)


def cv_kappa(scores, labels, folds=2):
    """문턱을 반쪽에서 고르고 다른 반쪽에서 잰 κ 의 평균(같은 표본으로 문턱을 고른 낙관을 덜어냅니다)."""
    ks = []
    for f in range(folds):
        tr = [(s, y) for i, (s, y) in enumerate(zip(scores, labels)) if i % folds != f]
        te = [(s, y) for i, (s, y) in enumerate(zip(scores, labels)) if i % folds == f]
        _, t, _ = best_threshold([s for s, _ in tr], [y for _, y in tr])
        k = kappa([s >= t for s, _ in te], [y for _, y in te])
        if k is not None: ks.append(k)
    return sum(ks) / len(ks) if ks else None


def agree(a, b):
    return sum(x == y for x, y in zip(a, b)) / len(a) if a else None


def p50(xs):
    return st.median(xs) if xs else None


def fmt(x, d=2):
    return "-" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))
