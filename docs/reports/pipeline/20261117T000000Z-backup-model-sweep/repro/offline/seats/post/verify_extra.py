"""검증 자리 표본을 늘립니다. 후보 단계 단위(P 와 검색 후보)에서 가설을 더 만들어 제품 검증 입력 모양으로 렌더하고,
제품 지시문(meeting/relation-verify)·스키마로 luna(medium)를 불러 rel.jsonl 과 같은 모양(call=link_verify_x)으로 남깁니다.

가설: luna 또는 sol 이 후보 단계에서 고른 후보(그 관계), 그리고 둘 다 없음이라 한 P 의 첫 검색 후보(「이어짐」) 일부.
워크트리 env 에서: uv run python verify_extra.py
"""
import json, random, re, sys
from pathlib import Path

sys.path.insert(0, "/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep")
sys.path.insert(0, str(Path(__file__).parent))
import dec, rel_seats as R
from benchmarks.meeting_links.data import EXPERIMENT_HOME, _load_json
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output

HERE = Path(__file__).parent
OUTF = HERE / "rel.jsonl"
BATCH = 10
NEG = 120


def past_index():
    """본문 → (근거 줄들). 이전 회의 명제의 근거를 제품처럼 앞 3줄·220자로 자릅니다(앞선 노트 화자는 비어 '?')."""
    idx = {}
    for f in ("series", "series-ops"):
        for s in _load_json(EXPERIMENT_HOME / f):
            for m in s.meetings:
                lines = {u.sequence: u.text for u in m.inputs.utterances}
                for p in m.inputs.proposals:
                    idx[p.content.strip()] = [f"#{q} ?: {lines[q][:220]}" for q in p.sequences[:3] if q in lines]
    return idx


def main():
    us = R.units_candidate(); idx = past_index()
    hyps = []
    for u in us:
        for who in ("luna", "sol"):
            c = u.get(who)
            if c and c != "없음":
                hyps.append((u, c, u[f"{who}_fate"]))
    neg = [u for u in us if u.get("luna") == "없음" and u.get("sol") == "없음"]
    random.Random(5).shuffle(neg)
    hyps += [(u, sorted(u["cands"])[0], "이어짐") for u in neg[:NEG]]
    seen, blocks = set(), []
    for u, c, fate in hyps:
        head = u["cands"][c]  # "(KIND, date) content"
        m = re.match(r"\((\w+)(?:, [\d-]+)?\) (.*)$", head)
        if not m or (u["key"], c) in seen: continue
        seen.add((u["key"], c))
        ev = idx.get(m.group(2).strip(), [])
        p_lines = u["p_block"].split("\n")
        kind = re.match(r"P \((\w+)\) (.*)$", p_lines[0])
        b = [f"가설 관계: {fate}", f"  현재 회의 명제 ({kind.group(1)}) {kind.group(2)}", *[f"  {l}" for l in p_lines[1:]],
             f"  이전 회의 명제 {head}", *[f"    근거 {e}" for e in ev]]
        blocks.append(b)
    random.Random(3).shuffle(blocks)
    calls = []
    for i in range(0, len(blocks), BATCH):
        part = blocks[i:i + BATCH]
        rendered = "\n".join(f"H{n} {b[0]}\n" + "\n".join(b[1:]) for n, b in enumerate(part, start=1))
        calls.append((rendered, relation_pair_output(len(part))))
    print("가설", len(blocks), "호출", len(calls), flush=True)
    have = {json.loads(l)["rendered"] for l in open(OUTF)}
    todo = [(r, s) for r, s in calls if r not in have]

    def one(x):
        r, s = x
        res = dec.llm("openai/gpt-6-luna", "meeting/relation-verify", r, s.model_json_schema(), s.__name__, "medium")
        return {"call": "link_verify_x", "prompt": "meeting/relation-verify", "model": "openai/gpt-6-luna", "effort": "medium",
                "rendered": r, "schema": s.model_json_schema(), "schema_name": s.__name__, **res}
    import concurrent.futures as cf
    with open(OUTF, "a") as f, cf.ThreadPoolExecutor(5) as ex:
        for rec in ex.map(one, todo):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
    print("완료", len(todo))


if __name__ == "__main__":
    main()
