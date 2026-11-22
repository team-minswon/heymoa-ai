"""안건 자리(소속 choice · 상태 noul)를 결정 모델로 묻고 luna·sol 과 맞댑니다.

usage: agenda_dec.py ask <variant> <model>...   → cap/dec-agenda-<variant>.jsonl (요청 캐시)
       agenda_dec.py report <variant>
variant: v1 기본 | v2 요약 한 줄을 지시에 싣고 안건 설명에 소속 대표를 붙임 | v3 v2 + 전사 대신 근거 발화만(closing)
"""
import json, sys, re, collections, statistics as st
from common import CAP, MODELS, Store, decision_body, call_decision, pmap, kappa, agree, auc, best_threshold, p50

OUT_DESC = "회의 운영(시작·소개·순서 안내·기록 담당·다음 회의 일정·마무리)이나 회의 목적과 무관한 대화라서 어느 안건에도 속하지 않는다"
CHUNKS = {"v1": 24}  # drex-max 는 한 호출 16 문항까지라 v2 부터 16


def p_lines(user):
    return {m.group(1): m.group(0) for m in re.finditer(r"^(P\d+) .*$", user, re.M)}


def instances():
    I = json.load(open(f"{CAP}/agenda-llm.json"))
    return [x for x in I if x["luna"] and x["luna"]["agendas"] and x.get("sol")]


def questions(x, variant):
    """(질문 키, 질문, 정답 정보) 목록과 state."""
    ag = x["luna"]["agendas"]; lines = p_lines(x["user"])
    lmem = {m["p"]: m["agenda"] for m in x["luna"]["members"]}
    smem = {m["p"]: m["agenda"] for m in x["sol"]["members"]}
    sst = {s["id"]: s["status"] for s in x["sol"]["statuses"]}
    by_ag = collections.defaultdict(list)
    for p, a in lmem.items():
        if p in lines: by_ag[a].append(lines[p])
    user = x["user"]
    if variant == "v3" and x["seat"] == "closing":
        user = user.split("\n\n요약:\n", 1)[1]
        user = "요약:\n" + user
    state = {"회의 요약 목록": user, "확정된 안건": "\n".join(f"안건 {a['id']}. {a['title']}" for a in ag)}
    qs = []
    if x["seat"] in ("live", "final", "closing"):
        for p, line in lines.items():
            if p not in lmem or p not in smem: continue
            crit = {f"안건 {a['id']}": a["title"] + (f" — 예: {by_ag[a['id']][-1][:120]}" if variant != "v1" and by_ag[a['id']] else "") for a in ag}
            crit["안건 밖"] = OUT_DESC
            ins = (f"요약 {p}은(는) 「확정된 안건」 중 어느 안건에 속합니까? 요약의 내용이 그 안건이 결과를 내려고 다루는 일을 향하면 그 안건입니다. "
                   "앞서 다룬 일로 돌아온 요약은 나온 시점과 상관없이 그 일의 안건입니다. 회의 운영이나 회의 목적과 무관한 대화일 때만 안건 밖입니다.")
            if variant != "v1": ins += f"\n판정할 요약: {line}"
            qs.append((f"m_{p}", {"type": "choice", "instructions": ins, "criteria": crit},
                       {"kind": "member", "p": p, "luna": lab(lmem[p]), "sol": lab(smem[p])}))
    for a in ag:
        if a["id"] not in sst: continue
        mem = "\n".join(by_ag[a["id"]][:8]) or "(소속 요약 없음)"
        ins = (f"안건 {a['id']} 「{a['title']}」은(는) 입력이 끝난 시점에 결과가 정해졌거나 보고·공유가 끝났습니까? "
               "이 안건의 결과를 결정 기록장에 한 줄로 적을 수 있으면 예, 아직 정하지 못했거나 이어서 다뤄야 하면 아니오입니다.")
        if variant != "v1": ins += f"\n이 안건에 속한 요약:\n{mem}"
        qs.append((f"s_{a['id']}", {"type": "noul", "instructions": ins,
                                    "criteria": {"true": "결과가 정해졌거나 보고·공유가 끝났다(DONE)", "false": "아직 결과가 없거나 더 다뤄야 한다(OPEN)"}},
                   {"kind": "status", "id": a["id"], "luna": a["status"] == "DONE", "sol": sst[a["id"]] == "DONE"}))
    return state, qs


def lab(a):
    return "안건 밖" if a is None else f"안건 {a}"


def ask(variant, models):
    store = Store(f"dec-agenda-{variant}")
    jobs = []
    for x in instances():
        state, qs = questions(x, variant)
        for i in range(0, len(qs), CHUNKS.get(variant, 16)):
            for m in models:
                jobs.append(decision_body(m, state, {k: q for k, q, _ in qs[i:i + CHUNKS.get(variant, 16)]}))
    print("호출", len(jobs), flush=True)
    rs = pmap(lambda b: store.get_or(b, call_decision), jobs)
    print("실패", sum("err" in r for r in rs), "비용", round(sum(r.get("cost", 0) for r in rs), 4))


def report(variant):
    store = Store(f"dec-agenda-{variant}")
    import hashlib
    rows = collections.defaultdict(list)  # (seat, kind, model) → (gold info, answer, s, cost)
    calls = collections.defaultdict(list)
    for x in instances():
        state, qs = questions(x, variant)
        for i in range(0, len(qs), CHUNKS.get(variant, 16)):
            part = qs[i:i + CHUNKS.get(variant, 16)]
            for m in MODELS:
                b = decision_body(m, state, {k: q for k, q, _ in part})
                h = hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                r = store.d.get(h)
                if r is None: continue
                calls[(x["seat"], m)].append(r)
                for k, q, g in part:
                    a = (r.get("answers") or {}).get(k)
                    rows[(x["seat"], g["kind"], m)].append((g, a))
    for seat in ("live", "closing", "final"):
        for kind in ("member", "status"):
            base = None
            print(f"\n## {seat} · {'소속 choice' if kind == 'member' else '상태 noul(DONE)'}")
            for m in MODELS:
                R = rows.get((seat, kind, m))
                if not R: continue
                ok = [(g, a) for g, a in R if a and ("choice" in a or "noul" in a)]
                fail = 1 - len(ok) / len(R)
                gl = [g["luna"] for g, _ in ok]; gs = [g["sol"] for g, _ in ok]
                if base is None:
                    gl0 = [g["luna"] for g, _ in R]; gs0 = [g["sol"] for g, _ in R]
                    print(f"  기준선 luna↔sol n={len(R)} 일치 {agree(gl0, gs0):.3f} κ {kappa(gl0, gs0):.3f}"
                          + (f"  (luna DONE {sum(gl0)/len(gl0):.2f} · sol DONE {sum(gs0)/len(gs0):.2f})" if kind == "status" else
                             f"  (luna 안건 밖 {sum(v == '안건 밖' for v in gl0)/len(gl0):.2f} · sol {sum(v == '안건 밖' for v in gs0)/len(gs0):.2f})"))
                    base = 1
                C = calls[(seat, m)]; lat = p50([c["s"] for c in C if "s" in c]); cost = sum(c.get("cost", 0) for c in C) / max(1, len(R))
                if kind == "member":
                    pr = [a["choice"] for _, a in ok]
                    conf = st.mean(max(a["probabilities"].values()) for _, a in ok) if ok else float("nan")
                    print(f"  {m:32} n={len(ok):4} sol 일치 {agree(pr, gs):.3f} κ {kappa(pr, gs):.3f} · luna 일치 {agree(pr, gl):.3f} κ {kappa(pr, gl):.3f}"
                          f" · 안건 밖 {sum(v == '안건 밖' for v in pr)/max(1,len(pr)):.2f} · 평균확신 {conf:.2f} · 실패 {fail:.2%} · p50 {lat:.2f}s · ${cost*1000:.3f}/천문항")
                else:
                    pr = [a["noul"] for _, a in ok]
                    acc, t, k = best_threshold(pr, gs)
                    extreme = sum(v < 0.05 or v > 0.95 for v in pr) / max(1, len(pr))
                    print(f"  {m:32} n={len(ok):4} AUC sol {auc(pr, gs):.3f} · luna {auc(pr, gl):.3f} · 최적문턱 {t:.2f}(sol 일치 {acc:.3f} κ {k:.3f}) · 0.5문턱 sol 일치 {agree([v >= .5 for v in pr], gs):.3f}"
                          f" · 양끝비율 {extreme:.2f} · 실패 {fail:.2%} · p50 {lat:.2f}s · ${cost*1000:.3f}/천문항")


if __name__ == "__main__":
    if sys.argv[1] == "ask": ask(sys.argv[2], sys.argv[3:] or MODELS)
    else: report(sys.argv[2])
