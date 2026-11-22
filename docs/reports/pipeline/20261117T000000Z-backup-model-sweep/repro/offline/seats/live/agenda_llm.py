"""안건 자리의 LLM 기준 답: luna(운영 그대로)와 sol(none, luna 안건 제목을 고정한 소속·상태).

usage: agenda_llm.py   → cap/agenda-llm.json
- live    : agenda/settle, luna none (회의 절반·끝)
- closing : live/agenda_close, luna none (전사 포함)
- final   : agenda/settle, luna medium — 재생 캡처의 답을 그대로 씁니다
sol 은 같은 지시문·입력에 「확정된 안건」 목록을 붙여, 새 안건 없이 소속과 상태만 정합니다(안건 집합을 맞춰야 소속을 견줄 수 있습니다).
"""
import json
from common import CAP, Store, responses, call_responses, pmap

FIX = """

# 이번 호출의 추가 조건

안건은 아래 「확정된 안건」 목록으로 이미 정해졌습니다. 새 안건을 만들거나 제목을 바꾸지 않습니다.
요약마다 이 목록의 안건 번호 하나(어느 안건에도 맞지 않으면 null)를 정하고, 안건마다 회의가 끝난 시점(입력이 끝난 시점)의 상태(`DONE`·`OPEN`)를 정합니다."""

SOL_FMT = {"type": "json_schema", "name": "FixedSettle", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["members", "statuses"],
    "properties": {
        "members": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["p", "agenda"],
                                               "properties": {"p": {"type": "string"}, "agenda": {"type": ["integer", "null"]}}}},
        "statuses": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "status"],
                                                "properties": {"id": {"type": "integer"}, "status": {"type": "string", "enum": ["DONE", "OPEN"]}}}}}}}


def agenda_block(agendas):
    return "확정된 안건:\n" + "\n".join(f"{a['id']}. {a['title']}" for a in agendas)


def main():
    D = json.load(open(f"{CAP}/agenda-inputs.json"))
    luna = Store("agenda-luna"); sol = Store("agenda-sol")
    jobs = []  # (seat, meeting, cut, system, user, effort)
    for m in D["meetings"]:
        for c in m["live"]:
            jobs.append(("live", m["meeting"], c["cut"], D["settle_system"], c["user"], "none"))
        jobs.append(("closing", m["meeting"], "end", D["close_system"], m["closing"]["user"], "none"))
    fmt = D["format"]

    def run_luna(j):
        if j[0] == "final": return None
        return luna.get_or(responses("openai/gpt-6-luna", j[5], j[3], j[4], fmt), call_responses)
    lres = pmap(run_luna, jobs)
    inst = []
    for j, r in zip(jobs, lres):
        inst.append({"seat": j[0], "meeting": j[1], "cut": j[2], "system": j[3], "user": j[4], "luna": r.get("parsed"), "luna_s": r.get("s"), "luna_cost": r.get("cost", 0), "luna_err": r.get("err")})
    for m in D["meetings"]:
        f = m["final"]
        inst.append({"seat": "final", "meeting": m["meeting"], "cut": "end", "system": D["settle_system"], "user": f["user"], "luna": f["luna"], "luna_s": None, "luna_cost": 0})

    def run_sol(x):
        if not x["luna"] or not x["luna"]["agendas"]: return {"skip": True}
        return sol.get_or(responses("openai/gpt-6-sol", "none", x["system"] + FIX, x["user"] + "\n\n" + agenda_block(x["luna"]["agendas"]), SOL_FMT), call_responses)
    sres = pmap(run_sol, inst)
    for x, r in zip(inst, sres):
        x["sol"] = r.get("parsed"); x["sol_cost"] = r.get("cost", 0); x["sol_err"] = r.get("err")
    json.dump(inst, open(f"{CAP}/agenda-llm.json", "w"), ensure_ascii=False)
    for seat in ("live", "closing", "final"):
        xs = [x for x in inst if x["seat"] == seat]
        print(seat, len(xs), "luna 실패", sum(not x["luna"] for x in xs), "sol 실패", sum(bool(x.get("sol_err")) for x in xs),
              f"luna ${sum(x['luna_cost'] for x in xs):.3f} sol ${sum(x['sol_cost'] for x in xs):.3f}")


if __name__ == "__main__":
    main()
