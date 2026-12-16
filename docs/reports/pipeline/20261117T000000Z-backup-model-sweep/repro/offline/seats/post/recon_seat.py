"""삭제 뒤 재연결 자리의 결정 모델 측정. recon.py build·run 뒤에 씁니다.

  recon_seat.py ask <variant> <모델|all>... | report <variant>...
"""
import json, random, sys
from pathlib import Path

import dec, generic

HERE = dec.HERE


def _agendas(rendered):
    body = json.loads(rendered); A = {}
    for m in body["meetings"]:
        P = {p["proposalId"]: p for p in m["proposals"]}
        for a in m["agendas"]:
            A[a["agendaId"]] = {"date": m["startedAt"][:10], "title": a["title"],
                                "lines": [f"({P[p]['kind']}) {P[p]['content']}" for p in a["proposalIds"] if p in P]}
    return A


def _edges(out):
    if not out: return None
    if out.get("status") != "SUCCEEDED": return None
    return {(l["source"]["agendaId"], l["target"]["agendaId"]) for g in out.get("groups", []) for l in g.get("agendaLinks", [])}


def sketch(a):
    return "\n".join([f"날짜: {a['date']}", f"제목: {a['title']}", *[f"  - {x}" for x in a["lines"][:12]]])


def units():
    rows = [r for r in map(json.loads, open(HERE / "out/recon-inputs.jsonl")) if r["chars"] < 80000]
    luna = {r["key"]: r for r in map(json.loads, open(HERE / "out/recon-openai_gpt-6-luna.jsonl")) if "err" not in r}
    sol = {r["key"]: r for r in map(json.loads, open(HERE / "out/recon-openai_gpt-6-sol.jsonl")) if "err" not in r}
    us = []
    for row in rows:
        inv = {v: k for k, v in row["keymap"].items()}; A = _agendas(row["rendered"])
        le = _edges(luna.get(row["id"], {}).get("output")); se = _edges(sol.get(row["id"], {}).get("output"))
        for p in row["pairs"]:
            s, t = inv[p["succ"]], inv[p["pred"]]
            us.append({"key": f"{row['id']}|{p['succ']}|{p['pred']}", "succ": A[s], "pred": A[t],
                       "refs": {"gold": p["gold"], "luna": None if le is None else (s, t) in le, "sol": None if se is None else (s, t) in se}})
    pos = [u for u in us if any(u["refs"].values())]
    neg = [u for u in us if u not in pos]; random.Random(11).shuffle(neg)
    return pos + neg[: max(0, 360 - len(pos))]


INSTR = {
    "same": ("뒤 회의의 안건이 앞 회의 안건과 같은 구체적 대상을 다루며 겹치는 논점이 제목·소속 명제에서 확인됩니까? "
             "같은 단어·상위 주제·같은 프로젝트라는 사실만으로는 아니오입니다. 지시 대상이 불명확하거나 근거가 부족하면 아니오입니다."),
    "chain": ("두 안건이 같은 논의 줄기입니까? 같은 구체적인 대상·기능·문제를 다루며 맥락이 겹치면 같은 줄기입니다. 같은 대상의 다른 측면이나 "
              "재논의·재검토·상태 확인·보고도 같은 줄기이고, 정기적으로 되풀이되는 같은 절차도 회차가 달라도 한 줄기입니다. "
              "회의 전체의 제품·프로젝트·분야를 함께 다룬다는 사실, 진행 안건과 내용 안건, 부수적인 한 문장만 겹치는 경우는 같은 줄기가 아닙니다."),
}


def question(u, variant):
    v = variant.split("+")[0]
    if v == "full":
        text = dec.PROMPTS["meeting/deletion-reconnection"].split("명제의 같은 구체적 논점")[0].strip()
        return ({"뒤 회의 안건(successor)": sketch(u["succ"]), "앞 회의 안건(predecessor)": sketch(u["pred"])},
                {"link": {"type": "noul", "instructions": text + "\n\n# 이 질문\n이 successor 안건에서 이 predecessor 안건으로 agendaLinks 간선을 반환해야 합니까?", "criteria": {"true": "간선을 반환한다", "false": "연결하지 않는다"}}})
    state = {"뒤 회의 안건": sketch(u["succ"]), "앞 회의 안건": sketch(u["pred"])}
    return state, {"link": {"type": "noul", "instructions": INSTR[v], "criteria": {"true": "같은 구체 논점을 공유해 잇는다", "false": "다른 사안이거나 근거가 부족하다"}}}


def score(u, r, variant): return r["answers"]["link"]["noul"]


if __name__ == "__main__":
    us = units()
    if sys.argv[1] == "ask":
        generic.ask("recon", us, question, sys.argv[2], dec.MODELS if sys.argv[3:] == ["all"] else sys.argv[3:])
    else:
        print(generic.baseline(us, "luna", "sol", True)); print(generic.baseline(us, "luna", "gold", True)); print(generic.baseline(us, "sol", "gold", True))
        for v in sys.argv[2:]: generic.report_binary("recon", us, score, v, ["gold", "sol", "luna"], "gold")
