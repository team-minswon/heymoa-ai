"""안건 이어짐 자리(meeting/agenda-chain). 연결 지도 holdout 을 제품 relink 로 다시 돌려 캡처한 luna 호출 위에서 잽니다.

  agenda_seat.py teacher | ask <variant> <모델|all>... | report <variant>...
단위: (이번 안건 B, 후보 A) 쌍 → 같은 줄기 noul. 정답은 두 판정(codex·sonnet)이 같은 답을 낸 쌍.
B 단위 「바로 앞 단계」는 noul 로 같은 줄기라 본 후보 중 가장 늦은 것(코드)으로 냅니다 — 정답도 같은 방식입니다.
"""
import hashlib, json, re, sys
from pathlib import Path

import dec, generic

HERE = dec.HERE
CAP = HERE / "agenda.jsonl"
TEACH = HERE / "out/agenda-teacher-sol.jsonl"
RUNS = [HERE / "maprun/20261109-121138-map-holdout", HERE / "maprun/20261109-123314-map-ops-holdout"]


def h(s): return hashlib.sha256(s.encode()).hexdigest()[:16]


def calls():
    """비용 때문에 호출 40 개(B 약 120)만 씁니다. 판정 정답이 있는 호출에서 무작위로 고릅니다."""
    import random
    allc = {h(r["rendered"]): r for r in map(json.loads, open(CAP)) if "output" in r}
    ks = sorted(allc); random.Random(13).shuffle(ks)
    return {k: allc[k] for k in ks[:40]}


def teacher():
    C = calls()
    done, errs = dec.cached(TEACH, list(C), lambda k: dec.llm("openai/gpt-6-sol", C[k]["prompt"], C[k]["rendered"], C[k]["schema"], C[k]["schema_name"], "low"), par=5)
    print("teacher", len(done), "실패", errs, f"${sum(r.get('cost', 0) for r in done.values()):.3f}")


def _index():
    """(제목, 회의 안 순서) → 안건 키 후보와 정답."""
    idx, gold = {}, {}
    for run in RUNS:
        raw = json.loads((run / "agendas.json").read_text())
        for mid, ags in raw["agendas"].items():
            for a in ags: idx.setdefault((a["title"].strip(), a["ordinal"]), []).append(a["key"])
        for j in map(json.loads, open(run / "judgments.jsonl")): gold[j["key"]] = j
    return idx, gold


def parse(rendered):
    pool_txt, rest = rendered.split("[이번 안건]")
    here_txt, chain_txt = rest.split("[이미 이어진 사슬]")
    pool = {m.group(1): m.group(2).strip() for m in re.finditer(r"^(A\d+)\n(.*?)(?=^A\d+\n|\Z)", pool_txt.replace("[후보 안건]\n", ""), re.M | re.S)}
    heres = {}
    for m in re.finditer(r"^(B\d+)\n(.*?)(?=^B\d+\n|\Z)", here_txt, re.M | re.S):
        body = m.group(2).strip(); cm = re.search(r"\n\s*후보: (.*)$", body)
        heres[m.group(1)] = (body[: cm.start()] if cm else body, re.findall(r"A\d+", cm.group(1)) if cm else [])
    return pool, heres, chain_txt.strip()


def _key(sketch, idx):
    t = re.search(r"^제목: (.*)$", sketch, re.M); o = re.search(r"(\d+)번째 안건", sketch)
    ks = idx.get((t.group(1).strip(), int(o.group(1))), []) if t and o else []
    return ks[0] if len(ks) == 1 else None


def _order(sketch):
    m = re.search(r"회의 (\d+)차 · (\d+)번째", sketch); return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _grades(out):
    return {(p["b"], p["a"]): p["grade"] for p in (out or {}).get("pairs", [])}


def units():
    C = calls(); idx, gold = _index()
    T = {r["key"]: r for r in map(json.loads, open(TEACH))} if TEACH.exists() else {}
    us = []
    for ck, r in C.items():
        pool, heres, _ = parse(r["rendered"])
        lg = _grades(r["output"]); sg = _grades(T[ck]["output"]) if ck in T else None
        for b, (bs, cands) in heres.items():
            bk = _key(bs, idx); j = gold.get(bk)
            for a in cands:
                ak = _key(pool[a], idx)
                g = None
                if j and ak:
                    s1, s2 = ak in j["sonnet"]["same"], ak in j["codex"]["same"]
                    g = s1 if s1 == s2 else None
                us.append({"key": h(bs + "||" + pool[a]), "b": bs, "a": pool[a], "bkey": bk or h(bs), "akey": ak, "order": _order(pool[a]),
                           "refs": {"gold": g, "luna": lg.get((b, a), "무관") != "무관" if (b, a) in lg else None,
                                    "sol": None if sg is None or (b, a) not in sg else sg[(b, a)] != "무관"},
                           "grades": {"luna": lg.get((b, a)), "sol": (sg or {}).get((b, a))}, "jgold": j})
    return list({u["key"]: u for u in us}.values())


INSTR = {
    "chain": ("이번 안건 [B]와 앞선 후보 안건 [A]가 같은 논의 줄기입니까? 제목·소속 명제·결론·남은 질문을 함께 읽고 중심 논점을 봅니다. "
              "같은 구체적인 대상·기능·문제를 다루며 맥락이 겹치면 같은 줄기입니다. 같은 대상의 다른 측면·일부·더 큰 범위, 재논의·재검토·상태 확인·보고도 같은 줄기이고, "
              "정기적으로 되풀이되는 같은 절차(매 회차의 선정·보고·리뷰)도 한 줄기입니다. 다음은 근거가 아닙니다: 회의 전체의 제품·프로젝트·연구 주제를 함께 다룬다는 사실, "
              "같은 제도·분야·조직 이름, 진행 안건과 내용 안건, 부수적인 한 문장·배경 언급만 겹치는 경우."),
    "strict": ("이번 안건 [B]와 앞선 안건 [A]가 공유하는 구체 사안(같은 부품·기능·문제·결정 대상)을 내용에서 짚을 수 있습니까? "
               "짚을 수 있으면 예, 큰 범주(같은 제품·프로젝트·분야)만 같으면 아니오입니다. 재논의·상태 보고·같은 절차의 반복도 같은 사안이면 예입니다."),
}


def question(u, variant):
    if variant == "full":
        text = dec.PROMPTS["meeting/agenda-chain"].split("# 시간 순서")[0].strip()
        return ({"이번 안건 [B]": u["b"], "후보 안건 [A]": u["a"]},
                {"same": {"type": "noul", "instructions": text + "\n\n# 이 질문\n[B]와 [A]가 같은 논의 줄기입니까(바로 앞 단계나 이른 단계)? 아니면 무관입니까?", "criteria": {"true": "같은 논의 줄기다", "false": "무관이다"}}})
    return ({"이번 안건 [B]": u["b"], "후보 안건 [A]": u["a"]},
            {"same": {"type": "noul", "instructions": INSTR[variant], "criteria": {"true": "같은 논의 줄기다", "false": "다른 사안이다"}}})


def score(u, r, variant): return r["answers"]["same"]["noul"]


def prev_report(us, variant, t_by_model):
    """B 마다 바로 앞 단계(같은 줄기 중 가장 늦은 후보, 없으면 무관)를 두 판정 정답과 맞댑니다."""
    by_b = {}
    for u in us: by_b.setdefault(u["bkey"], []).append(u)
    rows = []
    for m in dec.MODELS:
        R = generic.load("agenda", variant, m)
        if R is None: continue
        t = t_by_model.get(m, 0.5); hit = n = hl = nl = hs = ns = 0
        for bk, G in by_b.items():
            if not all(u["key"] in R for u in G): continue
            same = [u for u in G if score(u, R[u["key"]], variant) >= t]
            pred = max(same, key=lambda u: u["order"])["akey"] if same else None
            j = G[0]["jgold"]
            if j and j["sonnet"]["previous"] == j["codex"]["previous"] and all(u["akey"] for u in G):
                n += 1; hit += pred == j["sonnet"]["previous"]
            lp = [u["akey"] for u in G if u["grades"]["luna"] == "바로 앞 단계"]
            if all(u["grades"]["luna"] for u in G): nl += 1; hl += pred == (lp[0] if lp else None)
            sp = [u["akey"] for u in G if u["grades"]["sol"] == "바로 앞 단계"]
            if all(u["grades"]["sol"] for u in G): ns += 1; hs += pred == (sp[0] if sp else None)
        rows.append(f"| {m} | {dec.fmt(t)} | {hit}/{n} = {dec.fmt(hit / n if n else None)} | {dec.fmt(hs / ns if ns else None)} (n={ns}) | {dec.fmt(hl / nl if nl else None)} (n={nl}) |")
    print(f"\n#### 바로 앞 단계 일치 ({variant})\n| 모델 | 문턱 | ↔정답 | ↔sol | ↔luna |\n|---|---|---|---|---|\n" + "\n".join(rows))


def llm_prev(us):
    by_b = {}
    for u in us: by_b.setdefault(u["bkey"], []).append(u)
    for who in ("luna", "sol"):
        hit = n = 0
        for G in by_b.values():
            j = G[0]["jgold"]
            if not (j and j["sonnet"]["previous"] == j["codex"]["previous"] and all(u["akey"] for u in G) and all(u["grades"][who] for u in G)): continue
            p = [u["akey"] for u in G if u["grades"][who] == "바로 앞 단계"]
            n += 1; hit += (p[0] if p else None) == j["sonnet"]["previous"]
        print(f"{who} 바로 앞 단계 ↔정답 {hit}/{n} = {dec.fmt(hit / n if n else None)}")


if __name__ == "__main__":
    if sys.argv[1] == "teacher": teacher(); sys.exit()
    us = units()
    if sys.argv[1] == "ask":
        generic.ask("agenda", us, question, sys.argv[2], dec.MODELS if sys.argv[3:] == ["all"] else sys.argv[3:])
    else:
        print(len(us), "쌍, 정답 있는 쌍", sum(u["refs"]["gold"] is not None for u in us), "B", len({u["bkey"] for u in us}))
        for a, b in (("luna", "sol"), ("luna", "gold"), ("sol", "gold")): print(generic.baseline(us, a, b, True))
        llm_prev(us)
        for v in sys.argv[2:]:
            generic.report_binary("agenda", us, score, v, ["gold", "sol", "luna"], "gold")
            tb = {}
            for m in dec.MODELS:
                R = generic.load("agenda", v, m)
                if R is None: continue
                G = [u for u in us if u["key"] in R and u["refs"]["gold"] is not None]
                tb[m] = dec.best_threshold([score(u, R[u["key"]], v) for u in G], [u["refs"]["gold"] for u in G])[1]
            prev_report(us, v, tb)
