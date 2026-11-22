"""Jev 거름 지시문 변형: 운영 그대로(j0) · A 버릴 이유를 물음 · B 한 가지씩 따로 물음 · C 2단(애매한 것만 luna).

usage: jev_variants.py ask <variant> [model...]   → cap/dec-jev-<variant>.jsonl
       jev_variants.py report
기준: 교사 sol 의 정밀 판정(DROP 이면 버릴 명제). 같은 입력 263문항(precision_dec.calls).
"""
import re, sys, json, hashlib, collections, yaml
from common import Store, decision_body, call_decision, pmap, kappa, auc, best_threshold
import precision_dec as P

LIVE = yaml.safe_load(open("/home/min/Projects/HeyMoa/heymoa-ai/src/heymoa/infrastructure/policies/live.yml"))["judge"]
CRIT = LIVE["criteria"]
TOP = ["typesafe/jev-1.13", "perplexity/pplx-decider-v1.2", "liquid/d1.2-ultra", "nace-ai/drex-max", "baseten/mammoth-1"]

# A: 버릴 이유를 직접 묻습니다. 참이 「버린다」라 점수가 곧 버림 확률입니다.
A_INS = ("앞 단계가 방금 말해진 발화에서 뽑은 명제입니다. 놓치지 않는 쪽으로 뽑아 잡음이 섞여 있습니다. "
         "발화 [{evidence}] 에 비추어, 이 명제를 회의 기록에서 빼야 할 이유가 분명히 있습니까?\n명제({label}): 「{content}」")
A_DROP = {
    "DECISION": "참석자가 고르거나 받아들인 말이 발화에 없다. 회의 운영 안내(쉬는 시간·다음 모임·실습 진행), 이미 정해진 일정·규정을 알리는 말, 받아들이는 말이 없는 남의 제안·조언, 투표 중 한 사람의 선호, 후보 나열이거나, 명제가 발화에 없는 내용을 덧붙였다.",
    "ACTION_ITEM": "누가 할지가 발화에 없다. 담당 없는 절차 설명·조언·실습 안내·회의 진행 안내이거나, 명제가 발화에 없는 내용을 덧붙였다.",
    "ISSUE": "이 팀이 지금 안고 있는 문제가 아니다. 다른 회사나 지난 경험의 일화, 아직 생기지 않은 우려·가정, 답을 얻고 끝난 질문, 잡담이거나, 명제가 발화에 없는 내용을 덧붙였다.",
}
A_KEEP = "빼야 할 이유가 분명하지 않다. 애매하면 남긴다. 잘못 뺀 결정·할 일은 아무도 다시 찾지 못한다."

# B: 한 물음에 한 가지만 묻습니다. 근거(종류마다 하나)와 덧붙임(공통)을 따로 묻고, 둘 중 하나라도 걸리면 버립니다.
B_CORE = {
    "DECISION": ("발화 [{evidence}] 에서 참석자가 「{content}」를 고르거나 받아들였습니까?",
                 "고르거나 받아들였다. '~로 갑시다'·'~하시면 되고'처럼 말끝이 부드러워도, 질문에 답하며 이 팀의 방향을 밝혀도 받아들인 것이다.",
                 "제안·조언·선호만 있고 받아들이는 말이 없다. 또는 회의 운영 안내이거나 이미 정해진 것을 알리는 말이다."),
    "ACTION_ITEM": ("발화 [{evidence}] 에 「{content}」를 누가 할지 드러납니까?",
                    "할 사람이 드러난다. 스스로 맡거나, 진행자가 맡기거나, 회의 뒤 결과물을 만들거나 전하겠다고 했다.",
                    "할 사람이 없다. 일반 절차 설명·조언·실습 안내·회의 진행 안내다."),
    "ISSUE": ("발화 [{evidence}] 에서 「{content}」가 이 팀이 지금 안고 있는 문제나 막힘입니까?",
              "이 팀·이 제품에 지금 있는 문제·막힘·불명확한 점이거나, 필요하지만 아직 없는 것, 회의가 풀기로 남긴 물음이다.",
              "다른 회사나 지난 경험의 일화, 아직 생기지 않은 우려, 답을 얻고 끝난 질문, 잡담이다."),
}
B_ADD = ("명제 「{content}」가 발화 [{evidence}] 에 없는 내용을 덧붙였습니까?",
         "발화에 없는 대상·수치·담당·기한·이유를 덧붙였거나, '할 수 있다'를 '한다'로 바꾸는 것처럼 뜻을 세게 바꿨다.",
         "발화의 뜻을 그대로 옮겼다. 말을 줄이거나 다듬은 것은 덧붙임이 아니다.")


def state_of(c):
    win, batch, _ = P.items(c)
    lines = []
    for txt in (win, batch):
        for l in txt.split("\n"):
            m = re.match(r"^\[(\d+)\] (.*)$", l)
            if m: lines.append({"sequence": int(m.group(1)), "text": m.group(2)})
    return {"transcript": lines}


def questions(c, variant):
    qs = {}
    for it in P.items(c)[2]:
        k, f = it["kind"], dict(evidence=it["ev"], content=it["content"])
        if k not in CRIT: continue
        cr = CRIT[k]
        if variant == "j0":
            qs[f"q{it['n']}"] = {"type": "noul", "instructions": LIVE["instruction"].format(label=cr["label"], **f),
                                 "criteria": {"true": cr["holds"], "false": cr["not_holds"]}}
        elif variant == "A":
            qs[f"q{it['n']}"] = {"type": "noul", "instructions": A_INS.format(label=cr["label"], **f),
                                 "criteria": {"true": A_DROP[k], "false": A_KEEP}}
        elif variant == "B":
            q, t, fl = B_CORE[k]
            qs[f"c{it['n']}"] = {"type": "noul", "instructions": q.format(**f), "criteria": {"true": t, "false": fl}}
            q, t, fl = B_ADD
            qs[f"a{it['n']}"] = {"type": "noul", "instructions": q.format(**f), "criteria": {"true": t, "false": fl}}
    return qs


def bodies(c, variant, models):
    st, qs = state_of(c), questions(c, variant)
    keys = list(qs)
    return [decision_body(m, st, {k: qs[k] for k in keys[i:i + 16]}) for i in range(0, len(keys), 16) for m in models]


def ask(variant, models):
    store = Store(f"dec-jev-{variant}")
    jobs = [b for c in P.calls() for b in bodies(c, variant, models)]
    print("호출", len(jobs), flush=True)
    rs = pmap(lambda b: store.get_or(b, call_decision), jobs)
    print("실패", sum("err" in r for r in rs), f"${sum(r.get('cost', 0) for r in rs):.4f}")


def drop_scores(variant, model):
    """문항 → 버림 점수(0~1). 높을수록 버린다."""
    store = Store(f"dec-jev-{variant}"); out = {}
    for ci, c in enumerate(P.calls()):
        ans = {}
        for b in bodies(c, variant, [model]):
            h = hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            r = store.d.get(h) or {}
            for k, v in (r.get("answers") or {}).items():
                if isinstance(v, dict) and "noul" in v: ans[k] = float(v["noul"])
        for it in P.items(c)[2]:
            n = it["n"]
            if variant == "j0" and f"q{n}" in ans: out[(ci, n)] = 1 - ans[f"q{n}"]
            elif variant == "A" and f"q{n}" in ans: out[(ci, n)] = ans[f"q{n}"]
            elif variant == "B" and f"c{n}" in ans and f"a{n}" in ans: out[(ci, n)] = max(1 - ans[f"c{n}"], ans[f"a{n}"])
    return out


def gold():
    sols = Store("precision-sol"); g = {}
    for ci, c in enumerate(P.calls()):
        sv = P.sol_of(sols, c)
        for it in P.items(c)[2]:
            s = P.label(sv.get(it["n"]) if sv else None, it["kind"])
            l = P.label(c["luna"].get(it["n"]) if c["luna"] else None, it["kind"])
            g[(ci, it["n"])] = (s, l, it["kind"])
    return g


def report():
    G = gold()
    keys = [k for k, v in G.items() if v[0] and v[1]]
    sd = [G[k][0] == "DROP" for k in keys]; ld = [G[k][1] == "DROP" for k in keys]
    print(f"문항 {len(keys)} · sol 버림 {sum(sd)} ({sum(sd)/len(keys):.1%}) · luna 버림 {sum(ld)} · luna↔sol 버림 κ {kappa(ld, sd):.3f}")
    best = {}
    for v in ("j0", "A", "B"):
        for m in TOP:
            S = drop_scores(v, m)
            ks = [k for k in keys if k in S]
            if len(ks) < len(keys) * .9: continue
            s = [S[k] for k in ks]; y = [G[k][0] == "DROP" for k in ks]
            acc, t, kp = best_threshold(s, y)
            at05 = [x >= .5 for x in s]
            keep_lost = sum(p and not yy for p, yy in zip(at05, y))
            print(f"  {v:2} {m:30} n={len(ks)} AUC {auc(s, y):.3f} · 0.5 버림 {sum(at05)/len(ks):.1%} κ {kappa(at05, y):.3f} (잘못 버림 {keep_lost}) · 최적 {t:.2f} κ {kp:.3f}")
            if kp > best.get(v, (0,))[0]: best[v] = (kp, m, S)
    # C: 가장 나은 단일의 점수로 확실한 쪽은 결정 모델이, 가운데는 luna 가 정합니다.
    print("C 2단 (가운데 띠는 luna 판정)")
    for v, (_, m, S) in best.items():
        ks = [k for k in keys if k in S]; y = [G[k][0] == "DROP" for k in ks]
        for lo, hi in ((.1, .9), (.2, .8), (.3, .7), (.05, .5)):
            pred, sent = [], 0
            for k in ks:
                x = S[k]
                if x >= hi: pred.append(True)
                elif x <= lo: pred.append(False)
                else: pred.append(G[k][1] == "DROP"); sent += 1
            print(f"  {v:2} {m:30} 띠 {lo:.2f}~{hi:.2f}: luna 로 {sent/len(ks):.0%} · κ {kappa(pred, y):.3f} · 버림 {sum(pred)/len(ks):.1%} (luna 단독 κ {kappa([G[k][1]=='DROP' for k in ks], y):.3f})")


if __name__ == "__main__":
    if sys.argv[1] == "ask": ask(sys.argv[2], sys.argv[3:] or TOP)
    else: report()
