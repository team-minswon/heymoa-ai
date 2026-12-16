"""LLM 판정자 둘째 계열을 같은 입력으로 다시 묻습니다. Sonnet 은 구독(과금 없음), gpt-6-sol 은 OpenRouter(실험 키).

usage (heymoa-ai-exp-model-sweep 에서): uv run python <this> claims|cover|links
결과: cap/llm-<seat>.jsonl  {id, who, answer, cost}
"""
import asyncio, json, os, sys, hashlib, urllib.request
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.meeting_links.judge import ask_sonnet
from benchmarks.meeting_links import judge as JD
from benchmarks.grading.units import cover as CV
from benchmarks.grading.units.layer import _prompts

CAP = Path(__file__).parent / "cap"
KEY = os.environ["HEYMOA_EXPERIMENT_KEY"]
GATE = asyncio.Semaphore(int(os.environ.get("GATE", "3")))
LABEL_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["reason", "status", "label", "evidence_numbers"],
                "properties": {"reason": {"type": "string"}, "status": {"type": "string", "enum": ["판정함", "입력 불충분", "해당 없음"]},
                               "label": {"type": "string", "enum": ["인용이 뒷받침함", "전사 다른 곳이 뒷받침함", "근거 없음", "전사와 모순", "없음"]},
                               "evidence_numbers": {"type": "array", "items": {"type": "integer"}}}}


def done(path):
    return {json.loads(l)["id"] for l in open(path)} if path.exists() else set()


def write(path, rec):
    with open(path, "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")


async def sonnet(system, human, schema):
    """구독 대신 OpenRouter claude-sonnet-5(추론 없음). 구독 CLI 가 묶음당 수 분이라 바꿨습니다."""
    async with GATE:
        a, c = await asyncio.to_thread(_sol, system, human, schema, "medium", "anthropic/claude-sonnet-5")
        COST.append(c)
        return a
COST = []


def _sol(system, human, schema, effort="medium", model="openai/gpt-6-sol"):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": human}]
    body = {"model": model, "messages": msgs,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}},
            "provider": {"data_collection": "deny", "require_parameters": True}, "usage": {"include": True}}
    if model.startswith("openai/"):
        body["reasoning"] = {"effort": effort}; body["provider"]["only"] = ["openai", "azure"]
    for _ in range(3):
        try:
            req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                         {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
            d = json.load(urllib.request.urlopen(req, timeout=300))
            return json.loads(d["choices"][0]["message"]["content"]), (d.get("usage") or {}).get("cost") or 0
        except Exception as e:
            err = repr(e)[:200]
    return None, 0


async def sol(system, human, schema):
    async with GATE:
        return await asyncio.to_thread(_sol, system, human, schema)


async def claims():
    path = CAP / "llm-claims.jsonl"; skip = done(path)
    items = [x for x in json.load(open(CAP / "claims-items.json")) if x["id"] not in skip]

    async def one(x):
        a = await sonnet("", x["prompt"], LABEL_SCHEMA)
        write(path, {"id": x["id"], "who": "sonnet", "answer": a, "cost": COST[-1] if COST else 0})
    await asyncio.gather(*map(one, items))


async def cover():
    path = CAP / "llm-cover.jsonl"; skip = done(path)
    prompt = _prompts().cover
    items = json.load(open(CAP / "cover-items.json"))
    chunks = {}
    for x in items: chunks.setdefault((x["cond"], x["case"], x["judge"]), []).append(x)

    async def one(key, xs):
        cid = "|".join(key)
        if cid in skip: return
        record = xs[0]["record"].split("\n") if xs[0]["record"] != "(empty)" else []
        human = ("RECORD:\n" + (xs[0]["record"]) + "\n\nUNITS:\n" + "\n".join(f"U{n} {x['unit']}" for n, x in enumerate(xs, 1)))
        schema = CV._schema(len(xs), len(record))
        if key[2] == "sol":
            a = await sonnet(prompt, human, schema); cost = COST[-1]
        else:
            a, cost = await sol(prompt, human, schema)
        got = {c["u"]: c["verdict"] for c in (a or {}).get("covers", [])}
        write(path, {"id": cid, "who": "sonnet" if key[2] == "sol" else "sol", "cost": cost,
                     "answer": {x["id"]: got.get(f"U{n}") for n, x in enumerate(xs, 1)}})
    await asyncio.gather(*(one(k, v) for k, v in chunks.items()))


def _links_human(xs):
    return "\n".join(x["block"].replace("L1 연결", f"L{n} 연결", 1) for n, x in enumerate(xs, 1))


def _links_schema(n):
    return {"type": "object", "required": ["grades"], "additionalProperties": False, "properties": {"grades": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["l", "reason", "same_work", "correct", "grade"],
        "properties": {"l": {"type": "string", "enum": [f"L{i}" for i in range(1, n + 1)]}, "reason": {"type": "string"},
                       "same_work": {"type": "string", "enum": ["예", "아니오"]}, "correct": {"type": "string", "enum": list(JD._FATES)},
                       "grade": {"type": "string", "enum": list(JD.GRADES)}}}}}}


async def links():
    path = CAP / "llm-links.jsonl"; skip = done(path)
    items = json.load(open(CAP / "links-items.json"))["items"]
    batches = [items[i:i + 16] for i in range(0, len(items), 16)]

    async def one(who, i, xs):
        cid = f"{who}|{i}"
        if cid in skip: return
        human, schema = _links_human(xs), _links_schema(len(xs))
        a, cost = (await sonnet(JD._PROMPT, human, schema), None) if who == "sonnet" else await sol(JD._PROMPT, human, schema)
        cost = COST[-1] if cost is None else cost
        got = {g["l"]: g for g in (a or {}).get("grades", [])}
        write(path, {"id": cid, "who": who, "cost": cost, "answer": {x["id"]: got.get(f"L{n}") for n, x in enumerate(xs, 1)}})
    await asyncio.gather(*(one(w, i, xs) for w in ("sonnet", "sol") for i, xs in enumerate(batches)))


asyncio.run({"claims": claims, "cover": cover, "links": links}[sys.argv[1]]())
