"""묶음 크기 축: 한 결정 호출에 단위 N 개를 질문 N 개로 묶었을 때 κ·비용·지연이 어떻게 바뀌나(안건 이어짐·삭제 재연결 자리).

  pack.py ask <seat> <N> <모델>... | report <seat>
결과 파일은 단위 하나짜리와 같은 모양(키별 줄, cost·s 는 호출값 ÷ N)이라 optimize.py 가 <variant>@N 으로 읽습니다.
"""
import json, sys, statistics as st, concurrent.futures as cf

import dec, generic
import agenda_seat as A, recon_seat as C

SEAT = {"agenda": (A, "strict", lambda u: (u["b"], u["a"])), "recon": (C, "same", lambda u: (C.sketch(u["succ"]), C.sketch(u["pred"])))}


def ask(seat, n, models):
    mod, v, parts = SEAT[seat]; us = mod.units()
    base = (A.INSTR if seat == "agenda" else C.INSTR)[v]
    chunks = [us[i:i + n] for i in range(0, len(us), n)]
    for m in models:
        p = generic.path(seat, f"{v}@{n}", m)
        done = {json.loads(l)["key"] for l in open(p)} if p.exists() else set()
        todo = [c for c in chunks if not all(u["key"] in done for u in c)]

        def one(chunk):
            state = {}; qs = {}
            for i, u in enumerate(chunk, start=1):
                x, y = parts(u)
                state[f"쌍{i}"] = f"[뒤·이번 안건]\n{x}\n\n[앞 안건]\n{y}"
                qs[f"q{i}"] = {"type": "noul", "instructions": f"쌍{i} 에 대해 답합니다. " + base, "criteria": {"true": "같은 사안이다", "false": "다른 사안이다"}}
            r = dec.decide(m, state, qs)
            if "err" in r: return [{"key": u["key"], "err": r["err"]} for u in chunk]
            return [{"key": u["key"], "answers": {"same" if seat == "agenda" else "link": r["answers"][f"q{i}"]}, "s": r["s"], "cost": r["cost"] / len(chunk)}
                    for i, u in enumerate(chunk, start=1)]
        with open(p, "a") as f, cf.ThreadPoolExecutor(3) as ex:
            for rows in ex.map(one, todo):
                for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        R = generic.load(seat, f"{v}@{n}", m)
        print(seat, n, m, len(R), "실패", len(us) - len(R), f"${sum(r['cost'] for r in R.values()):.4f}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "ask": ask(sys.argv[2], int(sys.argv[3]), sys.argv[4:])
