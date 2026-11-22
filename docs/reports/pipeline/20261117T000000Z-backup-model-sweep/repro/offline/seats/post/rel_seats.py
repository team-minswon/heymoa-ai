"""회의 간 연결 세 자리(verify · pairs · candidate)를 캡처한 luna 호출 위에서 잽니다.

  rel_seats.py teacher                    # 캡처한 호출을 같은 입력·스키마로 sol(medium)에 다시 묻습니다
  rel_seats.py ask <seat> <variant> <모델|all>...
  rel_seats.py report <seat> [variant...]
seat: verify | pairs | candidate
"""
import hashlib, json, random, re, sys, statistics as st
from collections import Counter
from pathlib import Path

import dec

HERE = dec.HERE
CAP = HERE / "rel.jsonl"
OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
SEAT_CALL = {"verify": ("link_verify", "link_verify_x"), "pairs": ("relation_pairs",), "candidate": ("link_candidate",)}
TEACHER = "openai/gpt-6-sol"


def h(s): return hashlib.sha256(s.encode()).hexdigest()[:16]


def calls():
    out = {}
    for l in open(CAP):
        r = json.loads(l)
        if "output" in r: out[h(r["rendered"])] = r
    return out


# ── 조건표(제품 domain/value_objects/meeting_link.py 와 같음) ──
CONDS = {"RESOLVES": ("same_target", "team_decided", "closed"),
         "SUPERSEDES": ("same_target", "team_decided", "incompatible", "replaces"),
         "CANCELS": ("same_target", "team_decided", "cancels"),
         "CONFLICTS_WITH": ("same_target", "incompatible"),
         "SUCCEEDS": ("same_target", "continues")}
QUESTIONS = ("same_target", "team_decided", "incompatible", "replaces", "cancels", "closed", "continues")


def accepts(fate, src, tgt):
    if tgt in ("QUESTION", "ISSUE"): return src == "DECISION" and fate in ("RESOLVES", "SUCCEEDS")
    if src == "DECISION" and tgt == "ACTION_ITEM": return fate == "CANCELS"
    if src != tgt or src not in ("DECISION", "ACTION_ITEM"): return False
    if fate == "SUPERSEDES": return src == "DECISION"
    return fate in ("CANCELS", "CONFLICTS_WITH", "SUCCEEDS")


def fate_of(ans, src, tgt):
    for f, cs in CONDS.items():
        if accepts(f, src, tgt) and all(ans.get(c) == "예" for c in cs): return f
    return None


def link_score(p, src, tgt):
    """조건 확률로 만든 연결 점수: 허용 관계마다 필요한 조건의 최솟값, 그중 최댓값."""
    vals = [min(p[c] for c in cs) for f, cs in CONDS.items() if accepts(f, src, tgt)]
    return max(vals) if vals else 0.0


def fate_from_p(p, src, tgt, t=0.5):
    for f, cs in CONDS.items():
        if accepts(f, src, tgt) and all(p[c] >= t for c in cs): return f
    return None


SRC = re.compile(r"(?:현재 회의 명제|뒤 명제 \[현재 회의\]) \((\w+)")
TGT = re.compile(r"(?:이전 회의 명제|프로젝트 승격 항목|앞 항목 \[[^\]]*\]) \((\w+)")


def blocks(rendered):
    out, cur = [], None
    for line in rendered.split("\n"):
        m = re.match(r"^H(\d+)(?: |$)", line)
        if m:
            cur = [line]; out.append(cur)
        elif cur is not None:
            cur.append(line)
    return ["\n".join(b) for b in out]


def answers_by_h(output):
    return {a["h"]: a for a in output.get("answers", [])} if isinstance(output, dict) else {}


def units_hpair(seat):
    """verify·pairs: H 블록 하나가 단위. luna·sol 의 조건 답과 복원한 관계."""
    C = calls(); T = teacher_load(); SN = sonnet_load()
    us = []
    for ck, r in C.items():
        if r["call"] not in SEAT_CALL[seat]: continue
        la = answers_by_h(r["output"]); sa = answers_by_h(T.get(ck, {}).get("output", {}))
        na = answers_by_h(SN.get(ck, {}).get("output", {}))
        for i, b in enumerate(blocks(r["rendered"]), start=1):
            src = SRC.search(b); tgt = TGT.search(b)
            if not (src and tgt): continue
            src, tgt = src.group(1), tgt.group(1)
            hyp = re.match(r"H\d+ 가설 관계: (\S+)", b) or re.search(r"후보 가설: (\S+)", b)
            u = {"key": h(re.sub(r"^H\d+", "H", b)), "block": re.sub(r"^H\d+", "H", b), "src": src, "tgt": tgt,
                 "hyp": hyp.group(1) if hyp else None, "call": ck, "prod": r["call"] != "link_verify_x"}
            if f"H{i}" in la: u["luna_ans"] = la[f"H{i}"]; u["luna"] = fate_of(la[f"H{i}"], src, tgt)
            if f"H{i}" in sa: u["sol_ans"] = sa[f"H{i}"]; u["sol"] = fate_of(sa[f"H{i}"], src, tgt)
            if f"H{i}" in na: u["son"] = fate_of(na[f"H{i}"], src, tgt)
            us.append(u)
    us = list({u["key"]: u for u in sorted(us, key=lambda u: u.get("prod", True))}.values())  # 제품 호출 답을 우선
    if seat == "pairs":
        keep = pair_calls(C)
        us = [u for u in us if u["call"] in keep]
    return us


def pair_calls(C):
    """쌍 자리는 호출 단위로 고릅니다: luna 연결이 있는 호출 전부 + 나머지 호출을 무작위로, 단위가 320 이 될 때까지."""
    ks = sorted(k for k, r in C.items() if r["call"] == "relation_pairs")
    def has_pos(k):
        r = C[k]; la = answers_by_h(r["output"])
        for i, b in enumerate(blocks(r["rendered"]), start=1):
            src, tgt = SRC.search(b), TGT.search(b)
            if src and tgt and f"H{i}" in la and fate_of(la[f"H{i}"], src.group(1), tgt.group(1)): return True
        return False
    pos = [k for k in ks if has_pos(k)]; rest = [k for k in ks if k not in pos]
    random.Random(7).shuffle(rest)
    keep, n = [], 0
    for k in pos + rest:
        if n >= 320: break
        keep.append(k); n += len(blocks(C[k]["rendered"]))
    return set(keep)


def units_candidate():
    C = calls(); T = teacher_load()
    us = []
    for ck, r in C.items():
        if r["call"] != "link_candidate": continue
        lines = r["rendered"].split("\n")
        past = {m.group(1): l for l in lines if (m := re.match(r"^(C\d+) ", l))}
        ps, cur = [], None
        for l in lines:
            if re.match(r"^P\d+ ", l): cur = [l]; ps.append(cur)
            elif cur is not None and l.strip(): cur.append(l)
        lo = {i["p"]: i for i in r["output"].get("items", [])}
        so = {i["p"]: i for i in T.get(ck, {}).get("output", {}).get("items", [])} if T.get(ck) else {}
        for b in ps:
            p = b[0].split(" ")[0]
            cands = re.findall(r"C\d+", b[-1]) if "검색 후보" in b[-1] else []
            if not cands: continue
            body = "\n".join(x for x in b if "검색 후보" not in x)
            u = {"key": h(body + "|".join(past[c] for c in cands)), "p_block": re.sub(r"^P\d+", "P", body),
                 "cands": {c: past[c][len(c) + 1:] for c in cands}, "call": ck}

            def pick(it):
                if it is None: return None
                return it["c"] if it["fate"] != "새항목" and it["c"] in cands else "없음"
            if p in lo: u["luna"] = pick(lo[p]); u["luna_fate"] = lo[p]["fate"]
            if p in so: u["sol"] = pick(so[p]); u["sol_fate"] = so[p]["fate"]
            us.append(u)
    return list({u["key"]: u for u in us}.values())


def units(seat):
    return units_candidate() if seat == "candidate" else units_hpair(seat)


# ── 교사 ──
def teacher_load():
    p = OUT / "rel-teacher-sol.jsonl"
    return {json.loads(l)["key"]: json.loads(l) for l in open(p)} if p.exists() else {}


SON = "anthropic/claude-sonnet-5"


def sonnet_load():
    p = OUT / "rel-judge-sonnet.jsonl"
    return {json.loads(l)["key"]: json.loads(l) for l in open(p)} if p.exists() else {}


def sonnet():
    """세 번째 계열 라벨: 검증·쌍 호출을 같은 지시문·스키마로 Sonnet(low)에 묻습니다."""
    C = calls(); pk = pair_calls(C)
    keys = [k for k, r in C.items() if r["call"] in ("link_verify", "link_verify_x") or k in pk]
    done, errs = dec.cached(OUT / "rel-judge-sonnet.jsonl", keys,
                            lambda k: dec.llm(SON, C[k]["prompt"], C[k]["rendered"], C[k]["schema"], C[k]["schema_name"], "low",
                                              providers=("anthropic", "google-vertex", "amazon-bedrock")), par=4)
    print("sonnet", len(done), "실패", errs, f"${sum(r.get('cost', 0) for r in done.values()):.3f}")


def teacher():
    C = calls()
    pk = pair_calls(C)
    keys = [k for k, r in C.items() if r["call"] in ("link_verify", "link_verify_x", "link_candidate") or k in pk]
    done, errs = dec.cached(OUT / "rel-teacher-sol.jsonl", keys,
                            lambda k: dec.llm(TEACHER, C[k]["prompt"], C[k]["rendered"], C[k]["schema"], C[k]["schema_name"], "low" if k in pk else "medium"), par=4)
    print("teacher", len(done), "실패", errs, f"${sum(r.get('cost', 0) for r in done.values()):.3f}")


# ── 질문 형식 ──
COND_TEXT = {  # 제품 relation-verify 지시문의 질문 정의
    "same_target": "동일한 결정 사항·작업·질문·문제 하나입니까? 같은 주제의 다른 대상이면 아니오입니다. 같은 대상은 같은 구체 사안 하나입니다. 같은 부품·속성·수치, 같은 사람이 맡은 같은 작업, 같은 장소·회차·기간을 다룰 때만 같은 대상입니다. 같은 제품·프로젝트·주제 안에서 다른 속성이나 다른 작업을 다루거나, 다른 장소·다음 회차·다른 기간을 다루면 같은 대상이 아닙니다.",
    "team_decided": "현재 회의 팀이 뒤(현재) 명제를 정했습니까? 외부 조언·개인 제안·검토 요청만이면 아니오입니다.",
    "incompatible": "두 내용을 동시에 그대로 따를 수 없습니까? 실행·구체화만으로는 예가 아닙니다. 앞 항목이 질문·이슈면 아니오입니다.",
    "replaces": "앞 결정을 더는 따르지 않고 구체적인 다른 방안으로 대체하기로 팀이 정했다는 명시적 근거가 있습니까? 새로 결정했다는 사실만으로는 예가 아닙니다. 대신할 방안 없이 하지 않기로만 정했다면 아니오입니다. 앞 항목이 질문·이슈면 아니오입니다.",
    "cancels": "앞 결정이나 할 일을 하지 않기로 팀이 정했습니까? 결정이 앞 할 일을 취소하는 경우도 포함합니다. 앞 항목이 질문·이슈면 아니오입니다.",
    "closed": "앞 질문·이슈 전체에 팀이 답하거나 해결 방안을 확정했습니까? 일부 해결·제안·검토·보류만으로는 예가 아닙니다. 앞 항목이 결정·할 일이면 아니오입니다.",
    "continues": "같은 대상(동일 사안)이고, 같은 대상을 후속 논의한다는 근거가 있습니까? 부분 해결이나 명시적 대체 없는 새 결정은 해당할 수 있습니다. 실행·구체화·중복·재언급·완료 보고만이면 아니오입니다. 앞 작업을 누가·언제·어떻게 수행할지 정하거나 보고한 것만이면 아니오입니다.",
}
LINK_TEXT = ("현재(뒤) 회의 명제가 앞 항목과 같은 구체 사안 하나를 다루고, 근거 발화로 아래 관계 중 하나가 성립합니까? "
             "해결: 앞 질문·이슈 전체에 팀이 답하거나 해결 방안을 확정. 대체: 앞 결정을 더는 따르지 않고 구체적인 다른 방안으로 대체한다는 명시적 근거. "
             "취소: 앞 결정·할 일을 하지 않기로 팀이 정함. 충돌: 두 내용을 동시에 따를 수 없음. "
             "이어짐: 같은 대상을 후속 논의(실행·구체화·중복·재언급·완료 보고·담당/일정 지정만이면 아님). "
             "같은 단어·주제만 같거나 다른 속성·작업·회차·기간이면 아니오입니다. 근거가 없으면 아니오입니다. 가설은 정답이 아닙니다.")
FATE_KO = {"RESOLVES": "해결", "SUPERSEDES": "대체", "CANCELS": "취소", "CONFLICTS_WITH": "충돌", "SUCCEEDS": "이어짐"}
FATE_DESC = {"RESOLVES": "앞 질문·이슈 전체에 팀이 답하거나 해결 방안을 확정했다",
             "SUPERSEDES": "앞 결정을 더는 따르지 않고 구체적인 다른 방안으로 대체하기로 팀이 명시적으로 정했다",
             "CANCELS": "앞 결정이나 할 일을 하지 않기로 팀이 정했다",
             "CONFLICTS_WITH": "같은 대상인데 두 내용을 동시에 그대로 따를 수 없다",
             "SUCCEEDS": "같은 구체 대상을 후속 논의한다(실행·구체화·중복·재언급·완료 보고만은 아님)"}


def q_hpair(u, variant):
    state = {"판정할 쌍": u["block"]}
    if variant == "link":
        return state, {"link": {"type": "noul", "instructions": LINK_TEXT, "criteria": {"true": "같은 구체 사안이고 관계가 근거로 성립한다", "false": "다른 대상이거나 근거가 없다"}}}
    if variant == "cond":
        return state, {c: {"type": "noul", "instructions": COND_TEXT[c], "criteria": {"true": "예", "false": "아니오 또는 근거 없음"}} for c in QUESTIONS}
    if variant == "choice":
        allowed = [f for f in CONDS if accepts(f, u["src"], u["tgt"])]
        crit = {FATE_KO[f]: FATE_DESC[f] for f in allowed} | {"연결 없음": "다른 대상이거나, 같은 대상이어도 위 관계의 근거가 없다(같은 주제·단어만 같음, 실행·구체화·재언급·완료 보고)"}
        return state, {"fate": {"type": "choice", "instructions": "현재(뒤) 회의 명제가 앞 항목에 대해 갖는 관계를 근거 발화로 고릅니다. 같은 구체 사안 하나일 때만 관계가 있습니다. 가설은 정답이 아닙니다.", "criteria": crit}}
    if variant == "full":  # 운영 지시문 전문
        key = "meeting/relation-pairs" if u["block"].startswith("H\n") or "앞 항목 [" in u["block"] else "meeting/relation-verify"
        text = dec.PROMPTS[key].split("# 출력")[0].strip()
        return state, {"link": {"type": "noul", "instructions": text + "\n\n# 이 질문\n위 기준으로 일곱 질문에 답하면 관계(해결·대체·취소·충돌·이어짐) 중 하나가 성립합니까? 해결은 same_target·team_decided·closed, 대체는 same_target·team_decided·incompatible·replaces, 취소는 same_target·team_decided·cancels, 충돌은 same_target·incompatible, 이어짐은 same_target·continues 가 모두 예일 때만 성립합니다.",
                                "criteria": {"true": "관계 하나가 조건대로 성립한다", "false": "어느 관계도 성립하지 않는다"}}}
    if variant == "same2":  # 두 단계: 같은 대상 + 관계 성립
        return state, {"same_target": {"type": "noul", "instructions": COND_TEXT["same_target"], "criteria": {"true": "같은 구체 사안 하나다", "false": "같은 주제의 다른 대상이다"}},
                       "link": {"type": "noul", "instructions": LINK_TEXT, "criteria": {"true": "관계가 근거로 성립한다", "false": "성립하지 않는다"}}}
    raise KeyError(variant)


CAND_TEXT = ("현재 회의 명제(P)가 이전 회의 항목 후보 가운데 어느 것과 같은 구체 사안 하나를 다루며 관계(충돌·대체·취소·해결·이어짐)를 갖는지 고릅니다. "
             "같은 부품·속성·수치, 같은 사람이 맡은 같은 작업, 같은 장소·회차·기간을 다룰 때만 같은 대상입니다. "
             "단어·주제만 같거나 실행·구체화·중복·재언급·작업 완료 보고만 있는 쌍은 연결하지 않습니다. 같은 대상인지 애매하면 없음입니다. "
             "여러 후보 중에는 현재 명제가 직접 영향을 주는 대상 하나를 고릅니다.")


def q_candidate(u, variant):
    state = {"현재 회의 명제": u["p_block"]}
    if variant == "choice":
        crit = {c: t for c, t in u["cands"].items()} | {"없음": "같은 구체 사안의 후보가 없다"}
        return state, {"pick": {"type": "choice", "instructions": CAND_TEXT, "criteria": crit}}
    if variant == "full":
        crit = {c: t for c, t in u["cands"].items()} | {"없음": "같은 대상의 유효한 후보가 없다(새항목)"}
        text = dec.PROMPTS["meeting/relation-candidate"].split("items에 p, c")[0].strip()
        return state, {"pick": {"type": "choice", "instructions": text + "\n\n이 P 하나에 대해 후보 하나 또는 없음을 고릅니다.", "criteria": crit}}
    if variant == "noul":  # 후보마다 따로 묻고 가장 높은 것을 문턱으로 거릅니다
        return state, {c: {"type": "noul", "instructions": "현재 회의 명제와 이 이전 회의 항목이 같은 구체 사안 하나이고 관계(충돌·대체·취소·해결·이어짐)가 있습니까? 단어·주제만 같거나 실행·구체화·재언급·완료 보고만이면 아니오입니다.\n이전 회의 항목: " + t,
                           "criteria": {"true": "같은 구체 사안이고 관계가 있다", "false": "다른 대상이거나 관계가 없다"}} for c, t in u["cands"].items()}
    raise KeyError(variant)


def ask(seat, variant, models):
    us = units(seat)
    qf = q_candidate if seat == "candidate" else q_hpair
    for m in models:
        path = OUT / f"rel-{seat}-{variant}-{m.replace('/', '_')}.jsonl"
        U = {u["key"]: u for u in us}
        done, errs = dec.cached(path, list(U), lambda k: dec.decide(m, *qf(U[k], variant)))
        print(f"{seat}/{variant} {m}: {len(done)} 실패 {errs} ${sum(r['cost'] for r in done.values()):.4f}", flush=True)


# ── 보고 ──
def pred_hpair(u, r, variant, t=0.5):
    a = r["answers"]
    if variant in ("link", "full"): s = a["link"]["noul"]
    elif variant == "cond": s = link_score({c: a[c]["noul"] for c in QUESTIONS}, u["src"], u["tgt"])
    elif variant == "same2": s = min(a["same_target"]["noul"], a["link"]["noul"])
    elif variant == "choice": s = 1 - a["fate"]["probabilities"].get("연결 없음", 0)
    return s


def report(seat, variants):
    us = units(seat)
    print(f"\n# {seat}  단위 {len(us)}")
    if seat == "candidate":
        L = [u for u in us if "luna" in u and "sol" in u]
        print(f"luna↔sol 고른 후보 일치 {dec.agree([u['luna'] for u in L], [u['sol'] for u in L]):.3f} κ={dec.fmt(dec.kappa([u['luna'] for u in L], [u['sol'] for u in L]))} n={len(L)} "
              f"(luna 연결 {sum(u['luna'] != '없음' for u in L)}, sol 연결 {sum(u['sol'] != '없음' for u in L)})")
    else:
        L = [u for u in us if "luna_ans" in u and "sol_ans" in u]
        lb = [u["luna"] is not None for u in L]; sb = [u["sol"] is not None for u in L]
        print(f"luna↔sol 연결 여부 일치 {dec.agree(lb, sb):.3f} κ={dec.fmt(dec.kappa(lb, sb))} n={len(L)}  luna 연결 {sum(lb)} sol 연결 {sum(sb)}  관계까지 일치 {dec.agree([u['luna'] for u in L], [u['sol'] for u in L]):.3f}")
        N = [u for u in L if "son" in u]
        nb = [u["son"] is not None for u in N]
        print(f"sonnet↔sol κ={dec.fmt(dec.kappa(nb, [u['sol'] is not None for u in N]))} sonnet↔luna κ={dec.fmt(dec.kappa(nb, [u['luna'] is not None for u in N]))} n={len(N)} sonnet 연결 {sum(nb)}")
        G2 = [u for u in N if (u["son"] is None) == (u["sol"] is None)]
        print(f"sol∧sonnet 합의 정답 n={len(G2)} 양성 {sum(u['sol'] is not None for u in G2)} · luna 의 κ↔합의 정답 {dec.fmt(dec.kappa([u['luna'] is not None for u in G2], [u['sol'] is not None for u in G2]))} 일치 {dec.fmt(dec.agree([u['luna'] is not None for u in G2], [u['sol'] is not None for u in G2]))}")
    for v in variants:
        print(f"\n## {v}")
        print("| 모델 | n | 실패 | AUC↔sol | 최적문턱 | 일치↔sol | κ↔sol | AUC↔luna | 일치↔luna(같은 문턱) | κ↔luna | p50 s | $/건 |")
        print("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for m in dec.MODELS:
            path = OUT / f"rel-{seat}-{v}-{m.replace('/', '_')}.jsonl"
            if not path.exists(): continue
            R = {}; nerr = 0
            for l in open(path):
                r = json.loads(l)
                if "err" in r: nerr += 1
                else: R[r["key"]] = r
            K = [u for u in us if u["key"] in R]
            nerr = sum(1 for u in us if u["key"] not in R)
            lat = dec.p50([R[u["key"]]["s"] for u in K]); cost = st.mean(R[u["key"]]["cost"] for u in K) if K else 0
            if seat == "candidate":
                row = cand_row(K, R, v)
            else:
                row = hpair_row(K, R, v)
            print(f"| {m} | {len(K)} | {nerr} | {row} | {dec.fmt(lat)} | {cost:.5f} |")


def hpair_row(K, R, v):
    S = [u for u in K if "sol_ans" in u]; Lu = [u for u in K if "luna_ans" in u]
    ss = [pred_hpair(u, R[u["key"]], v) for u in S]; sy = [u["sol"] is not None for u in S]
    a_s = dec.auc(ss, sy); acc, t, k = dec.best_threshold(ss, sy) if S else (None, None, None)
    ls = [pred_hpair(u, R[u["key"]], v) for u in Lu]; ly = [u["luna"] is not None for u in Lu]
    a_l = dec.auc(ls, ly)
    tt = t if t is not None else 0.5
    acc_l = dec.agree([x >= tt for x in ls], ly); k_l = dec.kappa([x >= tt for x in ls], ly)
    k5 = dec.kappa([x >= 0.5 for x in ss], sy); kcv = dec.cv_kappa(ss, sy)
    Cn = [u for u in S if "luna_ans" in u and (u["luna"] is None) == (u["sol"] is None)]
    a_c = dec.auc([pred_hpair(u, R[u["key"]], v) for u in Cn], [u["sol"] is not None for u in Cn])
    G2 = [u for u in S if "son" in u and (u["son"] is None) == (u["sol"] is None)]
    g2s = [pred_hpair(u, R[u["key"]], v) for u in G2]; g2y = [u["sol"] is not None for u in G2]
    a_s = f"{dec.fmt(a_s)} (luna합의 {dec.fmt(a_c)} n={len(Cn)}; sol∧sonnet {dec.fmt(dec.auc(g2s, g2y))} κ교차 {dec.fmt(dec.cv_kappa(g2s, g2y))} n={len(G2)})"
    return f"{dec.fmt(a_s)} | {dec.fmt(t)} | {dec.fmt(acc)} | {dec.fmt(k)} (0.5:{dec.fmt(k5)} 교차:{dec.fmt(kcv)}) | {dec.fmt(a_l)} | {dec.fmt(acc_l)} | {dec.fmt(k_l)}"


def cand_pick(u, r, v, t):
    a = r["answers"]
    if v in ("choice", "full"):
        pr = a["pick"]["probabilities"]; best = max(pr, key=pr.get)
        return best if best == "없음" or pr[best] >= t else "없음", 1 - pr.get("없음", 0)
    pr = {c: a[c]["noul"] for c in u["cands"]}; best = max(pr, key=pr.get)
    return (best if pr[best] >= t else "없음"), pr[best]


def cand_row(K, R, v):
    out = []
    for ref in ("sol", "luna"):
        G = [u for u in K if ref in u]
        y = [u[ref] != "없음" for u in G]
        sc = [cand_pick(u, R[u["key"]], v, 0)[1] for u in G]
        a = dec.auc(sc, y)
        best = max(((dec.kappa([cand_pick(u, R[u["key"]], v, t)[0] for u in G], [u[ref] for u in G]) or -1, t) for t in [i / 20 for i in range(21)]), default=(None, None))
        picks = [cand_pick(u, R[u["key"]], v, best[1])[0] for u in G]
        out += [dec.fmt(a), dec.fmt(best[1]), dec.fmt(dec.agree(picks, [u[ref] for u in G])), dec.fmt(dec.kappa(picks, [u[ref] for u in G]))]
    # 열 순서 맞추기: AUC↔sol | 문턱 | 일치↔sol | κ↔sol | AUC↔luna | 일치↔luna | κ↔luna
    return " | ".join([out[0], out[1], out[2], out[3], out[4], out[6], out[7]])


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "teacher": teacher()
    elif cmd == "sonnet": sonnet()
    elif cmd == "ask":
        ms = dec.MODELS if sys.argv[4:] == ["all"] else sys.argv[4:]
        ask(sys.argv[2], sys.argv[3], ms)
    elif cmd == "report": report(sys.argv[2], sys.argv[3:] or ["link"])
    elif cmd == "units":
        us = units(sys.argv[2]); print(len(us)); print(json.dumps(us[0], ensure_ascii=False, indent=1)[:2000])
