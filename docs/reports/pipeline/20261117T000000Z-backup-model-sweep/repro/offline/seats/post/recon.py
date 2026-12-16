"""삭제 뒤 재연결 자리: 연결 지도 holdout 의 안건·두 판정 정답으로 「중간 회의를 지운」 요청을 만들어 제품 지시문으로 luna·sol 을 돌립니다.

워크트리 env 에서: uv run python recon.py build | run <모델> | units
단위: (뒤 회의 안건, 지운 회의보다 앞 회의 안건) 쌍. 정답은 두 판정(codex·sonnet)이 둘 다 같은 줄기라 한 것(엄격), 갈리면 뺍니다.
"""
import hashlib, json, sys, os
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, "/home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep")
sys.path.insert(0, str(Path(__file__).parent))
from tsidpy import TSID
from benchmarks.meeting_links.data import EXPERIMENT_HOME, _load_json
from heymoa.application.dto.note_reconnection import Agenda, Evidence, Group, Meeting, NoteReconnection, Proposal, Scope
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.server.schemas.note_reconnections import ReconnectionInputBody, ReconnectionResultBody

HERE = Path(__file__).parent
RUNS = [HERE / "maprun/20261109-121138-map-holdout", HERE / "maprun/20261109-123314-map-ops-holdout"]
INP = HERE / "out/recon-inputs.jsonl"
MAX_PRED_MEETINGS = 3


def tsid(s): return TSID(int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big") % (1 << 62)).to_string()


def build():
    series = {s.id: s for f in ("series", "series-ops") for s in _load_json(EXPERIMENT_HOME / f)}
    rows = []
    for run in RUNS:
        raw = json.loads((run / "agendas.json").read_text()); saved = raw["agendas"]
        judg = {j["key"]: j for j in map(json.loads, open(run / "judgments.jsonl"))}
        for sid in raw["series"]:
            ms = [m for m in series[sid].meetings if saved.get(m.inputs.meeting_id)]
            for k in range(1, len(ms) - 1):
                succ = ms[k + 1]; preds = ms[max(0, k - MAX_PRED_MEETINGS):k]
                meetings, keymap = [], {}
                for idx, m in enumerate([*preds, succ]):
                    mid = m.inputs.meeting_id; lines = {u.sequence: u.text for u in m.inputs.utterances}
                    props = {p.id: p for p in m.inputs.proposals}
                    ags = [a for a in saved[mid] if a["members"]]
                    used = [pid for a in ags for pid in a["members"] if pid in props]
                    started = datetime.fromisoformat(m.date).replace(tzinfo=UTC).replace(hour=idx)
                    meetings.append(Meeting(tsid(mid), started, None,
                        tuple(Proposal(pid, 1, ProposalKind(props[pid].kind), props[pid].content, ProposalStatus.OPEN,
                                       tuple(Evidence(s, lines[s][:220]) for s in props[pid].sequences[:3] if s in lines)) for pid in dict.fromkeys(used)),
                        tuple(Agenda(tsid(a["key"]), a["ordinal"], a["title"], tuple(p for p in a["members"] if p in props)) for a in ags)))
                    for a in ags: keymap[tsid(a["key"])] = a["key"]
                scope = lambda m: Scope(tsid(m.inputs.meeting_id), (), tuple(tsid(a["key"]) for a in saved[m.inputs.meeting_id] if a["members"]))
                req = NoteReconnection(tsid(f"{sid}#{k}"), tsid(sid), "0" * 64,
                                       (Group(tsid(f"{sid}#{k}#g"), tuple(scope(m) for m in preds), (scope(succ),)),), tuple(meetings))
                rendered = ReconnectionInputBody.from_input(req).model_dump_json()
                pairs = []
                for a in saved[succ.inputs.meeting_id]:
                    if not a["members"]: continue
                    j = judg.get(a["key"])
                    for m in preds:
                        for b in saved[m.inputs.meeting_id]:
                            if not b["members"]: continue
                            g = None
                            if j:
                                s1, s2 = b["key"] in j["sonnet"]["same"], b["key"] in j["codex"]["same"]
                                g = s1 if s1 == s2 else None
                            pairs.append({"succ": a["key"], "pred": b["key"], "gold": g})
                rows.append({"id": f"{sid}#{k}", "rendered": rendered, "keymap": keymap, "pairs": pairs, "chars": len(rendered)})
    INP.parent.mkdir(exist_ok=True)
    INP.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    print("요청", len(rows), "쌍", sum(len(r["pairs"]) for r in rows), "정답 있는 쌍", sum(p["gold"] is not None for r in rows for p in r["pairs"]),
          "양성", sum(p["gold"] is True for r in rows for p in r["pairs"]), "최대 글자", max(r["chars"] for r in rows))


def run(model):
    import dec
    rows = {r["id"]: r for r in map(json.loads, open(INP)) if r["chars"] < 80000}  # 큰 요청 셋은 sol 비용 때문에 뺍니다
    schema = ReconnectionResultBody.model_json_schema()
    done, errs = dec.cached(HERE / f"out/recon-{model.replace('/', '_')}.jsonl", list(rows),
                            lambda k: dec.llm(model, "meeting/deletion-reconnection", rows[k]["rendered"], schema, "NoteDeletionReconnection", "medium"), par=4)
    print(model, len(done), "실패", errs, f"${sum(r.get('cost', 0) for r in done.values()):.3f}")


if __name__ == "__main__":
    {"build": build, "run": lambda: run(sys.argv[2])}[sys.argv[1]]()
