"""담당·기한 자리(meeting/assignments). capture.py items 의 luna 호출 위에서 할 일마다 담당을 choice 로 묻습니다.

  items_seat.py teacher | ask <variant> <모델|all>... | report <variant>...
"""
import hashlib, json, sys
from pathlib import Path

import dec, generic

HERE = dec.HERE
CAP = HERE / "items.jsonl"
TEACH = HERE / "out/items-teacher-sol.jsonl"
NONE = "없음"


def h(s): return hashlib.sha256(s.encode()).hexdigest()[:16]


def calls():
    return {h(r["rendered"]): r for r in map(json.loads, open(CAP)) if "output" in r}


def teacher():
    C = calls()
    done, errs = dec.cached(TEACH, list(C), lambda k: dec.llm("openai/gpt-6-sol", C[k]["prompt"], C[k]["rendered"], C[k]["schema"], C[k]["schema_name"], "medium"), par=5)
    print("teacher", len(done), "실패", errs, f"${sum(r.get('cost', 0) for r in done.values()):.3f}")


def _label(a):
    if a is None: return None
    s = a.get("assignee")
    if not s: return NONE
    if s.get("speaker") is not None: return f"S{s['speaker']}"
    if s.get("participant") is not None: return f"Q{s['participant']}"
    return NONE


def units():
    C = calls()
    T = {r["key"]: r for r in map(json.loads, open(TEACH))} if TEACH.exists() else {}
    us = []
    for ck, r in C.items():
        x = json.loads(r["rendered"])
        utt = {u["number"]: u for u in x["utterances"]}
        sp = {s["number"]: s["name"] for s in x["speakers"]}
        opts = {f"S{n}": f"{name} — 회의에서 말한 사람" for n, name in sp.items()}
        opts |= {f"Q{p['number']}": f"{p['name']} — 말하지 않은 참여자" for p in x["participants"]}
        lo = {a["action_item"]: a for a in r["output"].get("assignments", [])}
        so = {a["action_item"]: a for a in (T.get(ck, {}).get("output") or {}).get("assignments", [])} if ck in T else None
        for it in x["action_items"]:
            win = "\n".join(f"#{n}{'*' if n in it['citations'] else ''} {sp.get(utt[n]['speaker'], '?') if utt[n]['speaker'] is not None else '?'}: {utt[n]['text']}" for n in it["window"] if n in utt)
            body = f"분석일(오늘): {x['analysis_date']}\n할 일: {it['content']}\n근거 발화(*는 할 일의 인용 발화):\n{win}"
            ref = {"luna": _label(lo.get(it["number"])), "sol": _label(so.get(it["number"])) if so is not None else None}
            # 기한 유무
            ref_due = {"luna": (lo.get(it["number"]) or {}).get("due") is not None if it["number"] in lo else None,
                       "sol": (so.get(it["number"]) or {}).get("due") is not None if so is not None and it["number"] in so else None}
            us.append({"key": h(body + json.dumps(opts, ensure_ascii=False)), "call": ck, "body": body, "opts": opts, "refs": ref, "due": ref_due})
    return [u for u in {u["key"]: u for u in us}.values() if u["opts"]]  # 화자 표가 비면 담당은 늘 없음이라 뺍니다


INSTR = {
    "v1": ("이 할 일의 담당을 고릅니다. 발화에서 맡겠다고 하거나 맡긴 사람이 분명할 때만 그 사람을 고르고, 발언자라는 이유만으로 담당으로 보지 않습니다. "
           "담당이 분명하지 않으면 없음입니다."),
    "full": dec.PROMPTS["meeting/assignments"].split("기한은 YYYY")[0].strip() + "\n\n이 할 일 하나의 담당을 선택지에서 고릅니다. 선택지 S 는 speakers, Q 는 participants 입니다.",
    "v2": ("이 할 일을 누가 맡았는지 고릅니다. 판단 기준: (1) 누군가 '제가 하겠다/할게요'처럼 스스로 맡았다 (2) 다른 사람이 특정인에게 맡겼고 거절이 없다. "
           "둘 중 하나가 발화로 분명할 때만 그 사람입니다. 할 일을 제안·언급·설명한 사람이라는 이유만으로는 담당이 아닙니다. '우리가', '팀이'처럼 특정인이 없으면 없음입니다. "
           "발화의 화자 이름과 선택지 이름이 같은 사람입니다."),
}


def question(u, variant):
    crit = dict(u["opts"]) | {NONE: "담당이 발화로 분명하지 않다"}
    q = {"who": {"type": "choice", "instructions": INSTR[variant], "criteria": crit}}
    if variant == "v2":
        q["due"] = {"type": "noul", "instructions": "이 할 일의 기한(날짜·요일·'다음 주까지' 같은 상대 표현)이 발화에서 분명히 정해졌습니까?", "criteria": {"true": "기한이 정해졌다", "false": "기한이 없거나 불분명하다"}}
    return {"할 일과 발화": u["body"]}, q


def probs(u, r, variant): return r["answers"]["who"]["probabilities"]


if __name__ == "__main__":
    if sys.argv[1] == "teacher": teacher(); sys.exit()
    us = units()
    if sys.argv[1] == "ask":
        generic.ask("items", us, question, sys.argv[2], dec.MODELS if sys.argv[3:] == ["all"] else sys.argv[3:])
    else:
        print(len(us), "할 일"); print(generic.baseline(us, "luna", "sol", False))
        du = [dict(u, refs=u["due"]) for u in us]
        print("기한 유무", generic.baseline(du, "luna", "sol", True))
        for v in sys.argv[2:]:
            generic.report_choice("items", us, probs, NONE, v, ["sol", "luna"], "sol")
            if v == "v2":
                generic.report_binary("items", du, lambda u, r, v: r["answers"]["due"]["noul"], v, ["sol", "luna"], "sol")
