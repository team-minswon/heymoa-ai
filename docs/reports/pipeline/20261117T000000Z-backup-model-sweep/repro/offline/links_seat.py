"""회의 간 연결 검증 자리: luna 검증을 통과한 연결에 결정 모델의 예/아니오를 물어 판정자 등급과 맞댑니다.
정답: Sonnet 판정 등급이 「틀림」이면 음성. 결정 모델은 근거 발화 없이 명제 문장만 봅니다(luna 검증보다 불리)."""
import json, os, sys, time, statistics as st, urllib.request, concurrent.futures as cf
KEY = os.environ["HEYMOA_EXPERIMENT_KEY"]
R = os.path.expanduser("~/heymoa-experiments/cross-meeting-links/runs/")
rows = [json.loads(l) for d in ("20261109-130112-lk2-base-t1", "20261109-133306-lk2-base-t2", "20261110-191749-lkh-base-h1", "20261110-192817-lkh-base-h2") for l in open(R + d + "/links.jsonl")]
SAME = ("동일한 결정 사항·작업·질문·문제 하나입니까? 같은 주제의 다른 대상이면 아니오입니다. 같은 부품·속성·수치, 같은 사람이 맡은 같은 작업, "
        "같은 장소·회차·기간을 다룰 때만 같은 대상입니다.")
REL = {"승계": "현재 명제가 같은 대상을 후속 논의합니까? 부분 해결이나 명시적 대체 없는 새 결정은 해당할 수 있습니다. 실행·구체화·중복·재언급·완료 보고만이면 아니오입니다.",
       "해결": "현재 명제로 앞 질문·이슈 전체에 팀이 답하거나 해결 방안을 확정했습니까? 일부 해결·제안·검토·보류만으로는 아니오입니다.",
       "충돌": "두 내용을 동시에 그대로 따를 수 없습니까? 실행·구체화만으로는 아니오입니다.",
       "대체": "앞 결정을 더는 따르지 않고 구체적인 다른 방안으로 대체하기로 팀이 정했다는 명시적 근거가 있습니까?",
       "취소": "앞 결정이나 할 일을 하지 않기로 팀이 정했습니까?"}
def ask(m, r):
    state = {"앞선 회의 항목": f"[{r['past_kind']}] {r['past_text']}", "현재 회의 명제": f"[{r['kind']}] {r['text']}"}
    q = {"same": {"type": "noul", "instructions": SAME, "criteria": {"true": "같은 구체 사안 하나다", "false": "같은 주제의 다른 대상이거나 다른 속성·작업·기간이다"}},
         "rel": {"type": "noul", "instructions": REL[r["fate"]], "criteria": {"true": f"「{r['fate']}」 관계가 성립한다", "false": "성립하지 않는다"}}}
    body = {"model": m, "state": state, "questions": q, "provider": {"data_collection": "deny"}}
    req = urllib.request.Request("https://openrouter.ai/api/alpha/decisions", json.dumps(body).encode(), {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    t = time.time()
    try:
        d = json.load(urllib.request.urlopen(req, timeout=60)); a = d["answers"]
        return {"same": a["same"]["noul"], "rel": a["rel"]["noul"], "s": time.time() - t, "cost": d.get("usage", {}).get("cost") or 0}
    except Exception as e:
        return {"err": repr(e)[:100]}
def auc(pos, neg):
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))
good = [r["grade"] != "틀림" for r in rows]
print(f"연결 {len(rows)} · 판정자 「틀림」 {good.count(False)} ({good.count(False)/len(rows):.0%}) — luna 검증은 이 연결을 모두 통과시켰습니다")
if __name__ == "__main__":
  for m in sys.argv[1:]:
      with cf.ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda r: ask(m, r), rows))
      ok = [(g, x) for g, x in zip(good, res) if "err" not in x]
      if not ok: print(m, "실패", res[0]); continue
      score = lambda x: min(x["same"], x["rel"])
      pos = [score(x) for g, x in ok if g]; neg = [score(x) for g, x in ok if not g]
      # 문턱 0.5 로 거르면: 남는 연결의 틀림 비율, 버린 맞는 연결
      kept = [g for g, x in ok if score(x) >= 0.5]
      print(f"{m:32} AUC={auc(pos, neg):.2f}  0.5로 거르면 남는 {len(kept):3}/{len(ok)} 중 틀림 {kept.count(False)/max(1,len(kept)):.0%} · 맞는데 버림 {sum(1 for g,x in ok if g and score(x)<0.5)}  지연p50={st.median(x['s'] for _,x in ok):.2f}s 실패={len(res)-len(ok)} 비용=${sum(x['cost'] for _,x in ok):.4f}")
