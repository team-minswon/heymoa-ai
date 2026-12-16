"""운영 회의 23개(ops2-ko-meeting-gold-holdout-23)로 안건 자리 입력을 만듭니다. 과금 없음.

- final: 회의 뒤 확정(agenda/settle, luna medium)의 재생 캡처(cap/final-replay.jsonl)를 그대로 씁니다
- live: 회의 중 확정(agenda/settle, luna none) — 회의 절반·끝 두 시점의 명제(근거 발화 포함, 새로 확정)
- closing: 회의 끝 마무리(live/agenda_close, luna none) — 전사 전체 + 명제(근거 줄 번호만)
렌더는 제품의 `render_settle_request` 와 같고, final 캡처와 글자 단위로 대조해 확인합니다.
"""
import json, glob, os, re
from common import CAP, prompt

DS = "/home/min/Projects/HeyMoa/fr-datasets/samples/ops2-ko-meeting-gold-holdout-23"


def text_of(sse):
    for line in sse.split("\n"):
        if line.startswith("data: ") and '"response.completed"' in line:
            r = json.loads(line[6:])["response"]
            return "".join(c["text"] for o in r["output"] if o["type"] == "message" for c in o["content"] if c["type"] == "output_text")


def meeting(path):
    d = json.load(open(path))
    seq = {u["id"]: u["sequence"] for u in d["utterances"]}
    text = {u["sequence"]: u["text"] for u in d["utterances"]}
    spk = {u["sequence"]: u.get("speaker") for u in d["utterances"]}
    props = []
    for p in d["proposals"]:
        ev = sorted(seq[c["segmentId"]] for c in p["citations"] if c["segmentId"] in seq)
        if not ev: continue
        props.append({"kind": p["kind"], "content": p["content"], "ev": ev, "ev_text": (f"[{spk[ev[-1]]}] " if spk[ev[-1]] else "") + text[ev[-1]]})
    props.sort(key=lambda p: p["ev"][-1])  # 제품: 마지막 근거 순 (안정 정렬)
    return d["name"], [(u["sequence"], u["text"]) for u in d["utterances"]], props


def render(props, transcript=None):
    rows = [f"P{n} ({p['kind']}) {p['content']} — 근거 줄 {', '.join(map(str, p['ev']))}" + ("" if transcript else f" {p['ev_text']}")
            for n, p in enumerate(props, 1)]
    parts = []
    if transcript: parts.append("전사:\n" + "\n".join(f"{s} {t}" for s, t in transcript))
    parts.append("요약:\n" + "\n".join(rows))
    return "\n\n".join(parts)


def head(name):
    t = prompt(name); m = re.search(r"\{\{\s*input\s*\}\}", t)
    return (t[:m.start()] if m else t).rstrip()


def main():
    finals = {}
    for l in open(f"{CAP}/final-replay.jsonl"):
        r = json.loads(l); q = json.loads(r["req"])
        if "회의의 핵심 안건을 확정" in q["input"][0]["content"]:
            finals[q["input"][1]["content"]] = {"system": q["input"][0]["content"], "luna": json.loads(text_of(r["resp"])), "format": q["text"]["format"]}
    out, matched = [], 0
    for path in sorted(glob.glob(f"{DS}/*.json")):
        mid, transcript, props = meeting(path)
        user = render(props)
        f = finals.get(user)
        matched += f is not None
        half = [p for p in props if p["ev"][-1] <= transcript[len(transcript) // 2][0]]
        out.append({"meeting": mid, "props": props, "transcript": transcript,
                    "final": f and {"user": user, **f},
                    "live": [{"cut": "half", "user": render(half), "n": len(half)}, {"cut": "end", "user": user, "n": len(props)}],
                    "closing": {"user": render(props, transcript)}})
    fmt = next(iter(finals.values()))["format"]
    json.dump({"settle_system": next(iter(finals.values()))["system"], "close_system": head("live/agenda_close"),
               "format": fmt, "meetings": out}, open(f"{CAP}/agenda-inputs.json", "w"), ensure_ascii=False)
    print(f"회의 {len(out)} · final 캡처와 렌더 일치 {matched}/{len(finals)} · 명제 {sum(len(m['props']) for m in out)}")
    print("settle 지시문이 yml 과 같은가:", head("agenda/settle") == next(iter(finals.values()))["system"])


if __name__ == "__main__":
    main()
