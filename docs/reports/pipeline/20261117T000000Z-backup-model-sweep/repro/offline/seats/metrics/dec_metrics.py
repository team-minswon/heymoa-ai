"""지표 판정 자리 네 곳(faith·cover·claims·links)에 결정 모델을 넣어 LLM 판정과 맞댑니다.

usage: dec_metrics.py ask <seat> <variant> <model|all>...   → cap/dec-<seat>-<variant>.jsonl (요청 해시 캐시)
       dec_metrics.py report <seat> <variant>
"""
import json, os, sys, re, hashlib, collections, statistics as st
from pathlib import Path
sys.path.insert(0, "/home/min/Projects/HeyMoa/model-sweep/offline/seats/live")
import common
from common import MODELS, Store, decision_body, call_decision, pmap, kappa, agree, auc, best_threshold, p50

HERE = Path(__file__).parent; CAP = HERE / "cap"; common.CAP = str(CAP)
BENCH = Path("/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep/benchmarks")
FAITH_MD = (BENCH / "grading/resources/en/units/faith.md").read_text()
COVER_MD = (BENCH / "grading/resources/en/units/cover.md").read_text()
PAR = int(os.environ.get("PAR", "6"))
WRONG = {"distorted", "fabricated"}
BAD = {"근거 없음", "전사와 모순"}
J = lambda p: json.load(open(CAP / p))


def jl(p):
    return [json.loads(l) for l in open(CAP / p)] if (CAP / p).exists() else []


# ───────────── 자리별 질문 ─────────────
def faith_calls(variant):
    """한 호출 = 명제 하나."""
    ins = FAITH_MD.split("# Output")[0].strip()
    if variant == "v2":  # 상태 이름을 프롬프트 말에 맞추고 대상 한정 문장을 붙임
        ins += "\n\nThe state holds exactly one item (`ITEM`) and the transcript lines it cites (`evidence`). Judge that one item."
    crit = {"faithful": "the evidence supports every assertion (paraphrase and restoring an omitted subject or object from the context lines are fine)",
            "distorted": "at least one assertion contradicts or changes the evidence (owner, value, date, condition, polarity, or a proposal written as decided)",
            "fabricated": "nothing is distorted, but at least one assertion has no support in the evidence"}
    out = []
    if variant == "b8":  # 묶음 8: 같은 회의 명제 8개를 state 에 R1..R8 로, 질문은 명제마다 noul·choice
        xs = J("faith-items.json"); groups = collections.defaultdict(list)
        for x in xs: groups[(x["cond"], x["case"])].append(x)
        for g in groups.values():
            for i in range(0, len(g), 8):
                part = g[i:i + 8]
                state = {f"R{n}": f"ITEM: {x['item']}\nevidence:\n{x['evidence']}" for n, x in enumerate(part, 1)}
                qs = {}
                for n, x in enumerate(part, 1):
                    qs[f"v{x['id']}"] = {"type": "choice", "instructions": ins + f"\n\nJudge only item R{n} against its own evidence.", "criteria": crit}
                    qs[f"w{x['id']}"] = {"type": "noul", "instructions": ins + f"\n\nIs item R{n} distorted or fabricated (not faithful) against its own evidence?",
                                         "criteria": {"true": "distorted or fabricated", "false": "faithful"}}
                out.append(([x["id"] for x in part], state, qs))
        return out
    for x in J("faith-items.json"):
        state = {"ITEM": x["item"], "evidence": x["evidence"]} if variant in ("v2", "v3") else {"기록 항목": x["item"], "근거 발화": x["evidence"]}
        if variant == "v3":  # 실패 사다리: LLM 이 잡는 뒤틀림 갈래를 따로 묻고 1-Π(1-p) 로 합침
            base = ins + "\n\nThe state holds one ITEM and the transcript lines it cites. The transcript is speech recognition output: misheard words and filler are not distortions by themselves.\n\n"
            checks = {"mod": "Does the ITEM state as decided, committed, done, or a general fact something the evidence only proposes, wonders about, says is possible, or says someone *can* do?",
                      "who": "Does the ITEM attribute the statement, action, opinion, or feeling to a different subject or object than the evidence does (for example, praise said about one tool written about another)?",
                      "val": "Does the ITEM give a number, date, owner, condition, or polarity that differs from the evidence?",
                      "add": "Does the ITEM assert anything (a reason, consequence, generalization, or detail) that the evidence does not say?"}
            qs = {k: {"type": "noul", "instructions": base + q, "criteria": {"true": "yes", "false": "no"}} for k, q in checks.items()}
            qs["w"] = {"type": "noul", "instructions": base + "Is the item distorted or fabricated (not faithful)?", "criteria": {"true": "distorted or fabricated", "false": "faithful"}}
            out.append(([x["id"]], state, qs)); continue
        qs = {"v": {"type": "choice", "instructions": ins, "criteria": crit},
              "w": {"type": "noul", "instructions": ins + "\n\nIs the item distorted or fabricated (not faithful)?",
                    "criteria": {"true": "distorted or fabricated", "false": "faithful"}}}
        out.append(([x["id"]], state, qs))
    return out


def faith_parse(ans, _id):
    v, w = ans.get("v"), ans.get("w")
    if f"v{_id}" in ans or f"w{_id}" in ans:
        v, w = ans.get(f"v{_id}"), ans.get(f"w{_id}")
    if "mod" in ans:
        if not all(k in ans and "noul" in ans[k] for k in ("mod", "who", "val", "add", "w")): return None
        rest = 1.0
        for k in ("mod", "who", "val", "add"): rest *= 1 - ans[k]["noul"]
        return {"label": None, "s_choice": 1 - rest, "s_noul": ans["w"]["noul"], "s_max": max(ans[k]["noul"] for k in ("mod", "who", "val", "add"))}
    if not v or "probabilities" not in v: return None
    p = v["probabilities"]
    return {"label": v["choice"], "s_choice": p.get("distorted", 0) + p.get("fabricated", 0), "s_noul": (w or {}).get("noul")}


def cover_calls(variant):
    """한 호출 = (조건, 회의, 판정 계열) 묶음의 단위 최대 16개. RECORD 는 state 에 한 번."""
    items = J("cover-items.json"); chunks = collections.defaultdict(list)
    for x in items: chunks[(x["cond"], x["case"], x["judge"])].append(x)
    crit = {"covered": "the record states the same claim with every detail of the unit (subject, action or value, owner, deadline, condition, negation)",
            "partial": "the record states the same claim but leaves out one or more details, without contradicting any",
            "absent": "anything else: different owner/value/deadline/condition/polarity, only the same topic, or stated as possible/proposed/open while the unit is decided/done"}
    rules = COVER_MD.split("# Output")[0].replace("In `rows`, list the record items you relied on (empty for `absent`).", "").strip()
    out = []
    for xs in chunks.values():
        size = 4 if variant == "b4" else 16  # 묶음 크기 축
        for i in range(0, len(xs), size):
            part = xs[i:i + size]
            if variant == "v1":  # 규칙 전문을 질문마다
                state = {"RECORD": xs[0]["record"]}
                qs = {f"u{x['id']}": {"type": "choice", "instructions": f"{rules}\n\nUnit to look for: {x['unit']}", "criteria": crit} for x in part}
            else:  # v2: 규칙은 state 에 한 번, 질문은 단위만
                state = {"RULES": rules, "RECORD": xs[0]["record"]}
                qs = {f"u{x['id']}": {"type": "choice", "instructions": f"Following RULES, is this unit in RECORD? Unit: {x['unit']}", "criteria": crit} for x in part}
            out.append(([x["id"] for x in part], state, qs))
    return out


def cover_parse(ans, _id):
    v = ans.get(f"u{_id}")
    if not v or "probabilities" not in v: return None
    p = v["probabilities"]
    return {"label": v["choice"], "s_cov": p.get("covered", 0), "s_any": p.get("covered", 0) + p.get("partial", 0)}


CLAIM_CRIT = {"전사와 모순": "판정 기준 시점에 유효한 근거가 주장과 함께 참일 수 없는 사실을 분명히 말한다",
              "인용이 뒷받침함": "모순이 없고 인용한 근거 조각에서 주장의 내용을 확인할 수 있다",
              "전사 다른 곳이 뒷받침함": "모순이 없고 인용만으로는 확인할 수 없지만 근거 범위의 다른 조각에서 확인할 수 있다",
              "근거 없음": "위 셋에 모두 해당하지 않는다"}


def claims_calls(variant):
    out = []
    for x in J("claims-items.json"):
        head, rest = x["prompt"].split("## 입력", 1)
        body = rest.split("## 답하는 법")[0]
        tags = dict(re.findall(r"<(범위|대화_이력|근거|주장|인용)>(.*?)</\1>", body, flags=re.S))
        head = re.sub(r"## 먼저 상태를 고릅니다.*?(?=## 판정함일 때)", "", head, flags=re.S).replace("## 판정함일 때 라벨을", "## 라벨을").strip()
        if variant == "v2":  # 판정할 주장을 지시문에 다시 적음
            head += f"\n\n판정할 주장: {tags.get('주장', '').strip()}"
        state = {"범위": tags.get("범위", ""), "대화 이력": tags.get("대화_이력", ""), "근거": tags.get("근거", ""),
                 "주장": tags.get("주장", ""), "인용": tags.get("인용", "")}
        qs = {"v": {"type": "choice", "instructions": head, "criteria": CLAIM_CRIT},
              "s": {"type": "noul", "instructions": head + "\n\n이 주장이 근거로 뒷받침됩니까(인용이든 전사 다른 곳이든)?",
                    "criteria": {"true": "뒷받침된다(모순 없음, 근거에서 확인됨)", "false": "근거 없음이거나 전사와 모순"}}}
        out.append(([x["id"]], state, qs))
    return out


def claims_parse(ans, _id):
    v, s = ans.get("v"), ans.get("s")
    if not v or "probabilities" not in v: return None
    p = v["probabilities"]
    return {"label": v["choice"], "s_choice": p.get("근거 없음", 0) + p.get("전사와 모순", 0), "s_noul": None if not s else 1 - s["noul"]}


REL_DEF = {m.group(1): m.group(2) for m in re.finditer(r"^  - (\S+): (.+)$", (BENCH / "meeting_links/prompts/relations.md").read_text(), re.M)}
REL_DEF["연결 없음"] = "두 항목이 이어지지 않습니다(같은 주제의 다른 대상이거나 관련 없음)."


def links_calls(variant):
    d = J("links-items.json"); prompt = d["prompt"]
    fates = ("대체", "취소", "충돌", "완료", "해결", "승계", "의존", "보강", "재언급", "연결 없음")
    out = []
    for x in d["items"]:
        state = {"연결": x["block"].replace("L1 연결: ", "연결: ")}
        qs = {"w": {"type": "noul", "instructions": prompt + "\n\n이 연결의 등급이 「틀림」입니까? 같은 일이 아니거나, 근거로 볼 때 맞는 관계가 연결의 관계와 다르면 틀림입니다.",
                    "criteria": {"true": "틀림: 같은 일이 아니거나 맞는 관계가 연결의 관계와 다르다", "false": "같은 일이고 연결의 관계가 맞다"}},
              "same": {"type": "noul", "instructions": prompt + "\n\n같은 일(same_work): 두 항목이 같은 일·같은 대상을 가리킵니까?",
                       "criteria": {"true": "예", "false": "아니오"}},
              "corr": {"type": "choice", "instructions": prompt + "\n\n맞는 관계(correct): 근거로 볼 때 맞는 관계 하나를 고릅니다.",
                       "criteria": {f: f for f in fates}}}
        if variant == "v2":  # 관계 하나만 묻는 이분: 낸 관계가 맞는가
            qs = {"w": qs["w"], "fate": {"type": "noul", "instructions": prompt + f"\n\n이 연결이 낸 관계 「{x['fate']}」가 근거로 볼 때 맞는 관계입니까? 같은 일이 아니면 아니오입니다.",
                                         "criteria": {"true": f"같은 일이고 「{x['fate']}」가 맞다", "false": "같은 일이 아니거나 다른 관계가 맞다"}}}
        if variant == "v3":  # 관계 선택지에 정의 문장을 붙이고, 낸 관계를 state 에 따로 둠
            state = {"낸 관계": x["fate"], "연결": state["연결"]}
            qs = {"w": qs["w"], "same": qs["same"],
                  "corr": {"type": "choice", "instructions": prompt + "\n\n맞는 관계(correct): 근거 발화로 볼 때 맞는 관계 하나를 고릅니다. 낸 관계를 따라가지 말고 근거로만 고릅니다.",
                           "criteria": REL_DEF}}
        out.append(([x["id"]], state, qs))
    return out


def links_parse(ans, _id, fate=None):
    w = ans.get("w")
    if not w or "noul" not in w: return None
    r = {"s_noul": w["noul"]}
    if "same" in ans and "corr" in ans and "probabilities" in ans["corr"]:
        r["s_combo"] = 1 - ans["same"]["noul"] * ans["corr"]["probabilities"].get(fate, 0)
    if "fate" in ans: r["s_combo"] = 1 - ans["fate"]["noul"]
    return r


SEATS = {"faith": (faith_calls, faith_parse), "cover": (cover_calls, cover_parse),
         "claims": (claims_calls, claims_parse), "links": (links_calls, links_parse)}


def bodies(seat, variant, models):
    calls = SEATS[seat][0](variant)
    if os.environ.get("LIMIT"): calls = calls[:int(os.environ["LIMIT"])]
    return [(ids, m, decision_body(m, state, qs)) for ids, state, qs in calls for m in models]


def ask(seat, variant, models):
    store = Store(f"dec-{seat}-{variant}")
    jobs = bodies(seat, variant, models)
    print(seat, variant, "호출", len(jobs), flush=True)
    rs = pmap(lambda j: store.get_or(j[2], call_decision), jobs, PAR)
    by = collections.defaultdict(lambda: [0, 0, 0.0])
    for (_, m, _), r in zip(jobs, rs):
        by[m][0] += 1; by[m][1] += "err" in r; by[m][2] += r.get("cost", 0)
    for m, (n, e, c) in by.items(): print(f"  {m:34} 호출 {n} 실패 {e} ${c:.4f}", flush=True)


def results(seat, variant):
    """model → id → (parsed, s, cost_share, err)"""
    store = Store(f"dec-{seat}-{variant}"); parse = SEATS[seat][1]
    fate = {x["id"]: x["fate"] for x in J("links-items.json")["items"]} if seat == "links" else {}
    out = collections.defaultdict(dict); calls = collections.defaultdict(list)
    for ids, m, b in bodies(seat, variant, MODELS):
        h = hashlib.sha1(json.dumps(b, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        r = store.d.get(h)
        if r is None: continue
        calls[m].append(r)
        for i in ids:
            p = None if "err" in r else (parse(r["answers"], i, fate[i]) if seat == "links" else parse(r["answers"], i))
            out[m][i] = p
    return out, calls


if __name__ == "__main__":
    cmd, seat, variant = sys.argv[1:4]
    models = MODELS if sys.argv[4:] in ([], ["all"]) else sys.argv[4:]
    if cmd == "ask": ask(seat, variant, models)
