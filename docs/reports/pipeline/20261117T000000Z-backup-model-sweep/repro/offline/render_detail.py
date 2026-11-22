"""units-detail.jsonl 여럿을 회의별 한 장 HTML 로 펼칩니다. usage: render_detail.py <out.html> <detail.jsonl>..."""
import html, json, sys, collections

rows = [json.loads(l) for f in sys.argv[2:] for l in open(f)]
by_case = collections.defaultdict(dict)
for r in rows:
    by_case[r["case_id"]][r["condition"]] = r
conds = sorted({r["condition"] for r in rows}, key=lambda c: (c != "luna", c))
E = html.escape
MARK = {"COVERED": ("담김", "ok"), "PARTIAL": ("일부", "part"), "ABSENT": ("놓침", "miss"), None: ("빠짐", "na")}


def cell(v):
    t, c = MARK.get(v, (str(v), "na"))
    return f'<td class="{c}">{t}</td>'


out = ["""<!doctype html><meta charset="utf-8"><title>실시간 파일럿 전건</title><style>
body{font:14px/1.5 system-ui,sans-serif;margin:16px;max-width:1400px;background:#fff;color:#111}
table{border-collapse:collapse;width:100%;margin:8px 0 20px}td,th{border:1px solid #ddd;padding:4px 6px;vertical-align:top}
th{background:#f4f4f4;position:sticky;top:0}.ok{background:#dff3df}.part{background:#fff3c4}.miss{background:#f8d7d7}.na{background:#eee}
.wrong{background:#f8d7d7}.core{font-weight:600}details{margin:4px 0 12px}h2{border-top:3px solid #333;padding-top:8px}
.sum td{text-align:center}</style>"""]
tot = collections.defaultdict(collections.Counter)
for case, cm in sorted(by_case.items()):
    for c, r in cm.items():
        for u in r.get("units", []):
            if u["core"] and u["agreed"]:
                tot[c][u["verdict"]] += 1; tot[c]["n"] += 1
        tot[c]["props"] += len(r.get("proposals", [])); tot[c]["wrong"] += sum(p["wrong"] for p in r.get("proposals", []))
out.append("<h1>실시간 파일럿 전건 — 정답 단위 대조</h1><p>핵심 단위는 두 계열이 일치한 core 단위만 셉니다. 명제의 틀림은 두 판정 계열이 모두 틀렸다고 본 것입니다.</p>")
out.append('<table class="sum"><tr><th>조건</th><th>핵심 단위</th><th>담김</th><th>일부</th><th>놓침</th><th>핵심½</th><th>명제</th><th>틀림</th></tr>')
for c in conds:
    t = tot[c]; n = t["n"] or 1
    out.append(f"<tr><td>{E(c)}</td><td>{t['n']}</td><td>{t['COVERED']}</td><td>{t['PARTIAL']}</td><td>{t["ABSENT"]}</td>"
               f"<td>{(t['COVERED']+.5*t['PARTIAL'])/n:.3f}</td><td>{t['props']}</td><td>{t['wrong']} ({t['wrong']/max(t['props'],1)*100:.1f}%)</td></tr>")
out.append("</table>")
for case, cm in sorted(by_case.items()):
    out.append(f"<h2>회의 {E(case)}</h2>")
    base = next(iter(cm.values()))
    units = base.get("units", [])
    out.append("<h3>정답 단위 (굵게 = 핵심)</h3><table><tr><th>#</th><th>정답 단위</th><th>종류</th>" + "".join(f"<th>{E(c)}</th>" for c in conds) + "</tr>")
    for i, u in enumerate(units):
        cls = ' class="core"' if u["core"] else ""
        cells = "".join(cell((cm.get(c, {}).get("units") or [{}] * len(units))[i].get("verdict") if cm.get(c, {}).get("units") else None) for c in conds)
        agreed = "" if u["agreed"] else " <small>(한 계열만)</small>"
        out.append(f"<tr><td>{i+1}</td><td{cls}>{E(u['content'])}{agreed}</td><td>{E(u['kind'])}</td>{cells}</tr>")
    out.append("</table>")
    for c in conds:
        r = cm.get(c)
        if not r:
            continue
        ps = r.get("proposals", [])
        w = sum(p["wrong"] for p in ps)
        out.append(f"<details><summary><b>{E(c)}</b> 명제 {len(ps)}개 · 틀림 {w}</summary><table><tr><th>#</th><th>종류</th><th>명제</th><th>판정</th></tr>")
        for i, p in enumerate(ps):
            cls = ' class="wrong"' if p["wrong"] else ""
            out.append(f"<tr{cls}><td>{i+1}</td><td>{E(str(p['kind']))}</td><td>{E(str(p['content']))}</td><td>{E(', '.join(f'{k}:{v}' for k,v in p['verdicts'].items()))}</td></tr>")
        out.append("</table></details>")
open(sys.argv[1], "w").write("\n".join(out))
print(sys.argv[1])
