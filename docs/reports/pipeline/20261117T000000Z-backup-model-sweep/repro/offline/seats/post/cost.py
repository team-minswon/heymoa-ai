"""이 일의 실비 합계. 결정·sol·sonnet·직접 부른 luna 는 응답 usage.cost, 제품 경로 luna 캡처는 토큰 × 단가로 셉니다."""
import glob, json, os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
by = defaultdict(float)
for p in glob.glob(f"{HERE}/out/*.jsonl"):
    n = os.path.basename(p)
    if n == "recon-inputs.jsonl": continue
    kind = "결정 모델" if not any(x in n for x in ("teacher", "sonnet", "recon-openai")) else n.rsplit(".", 1)[0]
    for l in open(p):
        r = json.loads(l); by[kind] += r.get("cost") or 0
LUNA = (0.20, 0.02, 1.00)  # 입력·캐시 입력·출력 $/백만 토큰 (pricing.yaml)
for cap in ("rel", "agenda", "items"):
    c = 0.0
    for l in open(f"{HERE}/{cap}.jsonl"):
        r = json.loads(l)
        if r.get("call") == "link_verify_x":
            by["luna 검증 추가(직접)"] += r.get("cost") or 0; continue
        for a in r.get("attempts") or []:
            if not a: continue
            cached = (a.get("input_token_details") or {}).get("cache_read", 0)
            c += ((a["input_tokens"] - cached) * LUNA[0] + cached * LUNA[1] + a["output_tokens"] * LUNA[2]) / 1e6
    by[f"luna 캡처 {cap}(토큰 추정)"] += c
for k, v in sorted(by.items(), key=lambda kv: -kv[1]): print(f"{k:40} ${v:.3f}")
print(f"{'합계':40} ${sum(by.values()):.3f}")
