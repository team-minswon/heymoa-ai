# v59 — 배포된 제품이 이미 회의 항목을 내고 있었다. 근거는 닿는데 `kind` 가 안 맞는다

날짜: 2026-08-18 · 재료: `public.meeting_items` 370 · `s3-full-armA` · 0 호출

**질문** — 조율자가 `ERD` 를 쓰다 물었다. *"`public.meeting_items` 가 우리 `live.open_event` 와
겹치는지 안 봤습니다. 겹치면 계약이 달라집니다."*

**판정선(실측 전에 박음)** — 근거 세그먼트로 닿는 비율과 `kind` 일치를 따로 낸다.
**둘을 하나로 합치지 않는다** — 오늘 `#4b` 에서 재현과 `kind` 를 곱해야 뜻이 생겼다.

---

## 1. 서버 표는 우리 것과 같은 근거 모형을 쓴다

```
public.meeting_items          370  · note 23/42 · 전부 PROPOSED · origin 'AI'
public.meeting_item_evidence  718  · ★ transcript_segment_id
                                     우리 live.event_evidence 와 같은 축이다
```

**종류가 셋뿐이다.**

```
ACTION_ITEM 149 · DECISION 110 · ★ OVERVIEW 111
                                 ☠ OVERVIEW 는 우리 일곱에 없다
```

## 2. ★ 근거로는 닿는데 `kind` 가 안 맞는다 — 겹치는 20 노트

| 서버 `kind` | 항목 | 우리가 근거로 닿음 |
|---|---|---|
| `ACTION_ITEM` | 145 | 123 = **85%** |
| `DECISION` | 110 | 98 = **89%** |
| `OVERVIEW` | 100 | 90 = **90%** |

```
ACTION_ITEM → ACTION_ITEM   51/123 = 41%
DECISION    → DECISION      31/98  = 32%

★ OVERVIEW → ISSUE 18 · INSIGHT 18      반씩 갈린다
DECISION  → QA 16 · ACTION_ITEM 16 · INSIGHT 14 · ISSUE 14
```

**우리 줄이 같은 대목을 가리키기는 한다. 무엇이라고 부르는지가 다르다.**

## 3. ★ 왜 이게 오늘 다른 어떤 수보다 값이 있나

**우리가 안 만들었다.** 배포된 제품이 낸 것이고, 근거 모형이 같아 직접 비교된다.
`REGULATIONS §1` 이 하루 종일 요구한 *"밖에서 온 잣대"* 에 제일 가깝다.

```
☠ 다만 이것도 AI 산출이다.  정답이 아니라 ★ 두 번째 판이다
   일치 = 타당성이 아니다.  #4b 에서 같은 판을 두 번 돌린 것과 급이 같다
   ★ 다른 점 하나 — 다른 프롬프트 · 다른 파이프라인이라 판 사이 거리가 더 멀다
```

## 4. 제품 결론

```
① ★ OVERVIEW 가 서버 항목의 30% 인데 우리는 그것을 INSIGHT·ISSUE 로 흘리고
   INSIGHT 는 화면에서 통째로 뺀다 (run_s3.py:83 · exclude_kinds)
   → 배포된 제품이 보여 주는 것의 30% 를 우리가 숨기고 있다
   → 과제 6(지식 축 · INSIGHT 100 줄)의 근거가 하나 더 생겼다

② 산출 계약이 "우리가 낸다" 로는 안 된다
   같은 노트에 두 벌이 생긴다.  "서버 것과 어떻게 만나나" 여야 한다
   kind 일치 32~41% 는 우리 #4b(같은 판 두 번 77%)보다 훨씬 낮다

③ 근거 덮개 85~90% 는 높다
   무엇을 짚을지는 두 시스템이 비슷하게 본다.  어떻게 부를지에서 갈린다
```

## 5. 곁가지 — `live.*` 미사용 의심 칸 확인

| 표 | 행 | 쓰는 코드 | 판정 |
|---|---|---|---|
| `live.run` | 8 | `load_s3_to_db.py` | ★ **판 원장.** 여덟 판의 `prompt_hash` 가 여기 있다 |
| `live.live_segment` | 10,946 | `retrieval_sql` · `merge` · `pg_store` | 살아 있음 |
| `live.line_embedding` | 2,012 | `load_embeddings` · `retrieval_sql` | 살아 있음 |
| `live.query_embedding` | 967 | 〃 | 살아 있음 |
| `live.human_confirmation` | **0** | ☠ 없음 | 사람 답이 오면 채울 자리 |
| `open_event.subject_key` | **0/11,641** | — | ☠ 죽은 칸 |

**★ `live.run` 을 못 봐서 오늘 `prompt_hash` 를 파일에서 손으로 뒤졌다.**
그 표를 먼저 봤으면 판 여덟의 해시가 한 번에 나왔다.

## 6. 규약

```
★ 우리 것을 만들기 전에 배포된 것이 이미 무엇을 내고 있는지 본다
  서버가 같은 근거 모형으로 회의 항목을 370 개 내고 있었는데 하루 종일 몰랐다

★ 밖에서 온 비교 대상이라도 그것이 사람인지 기계인지 적는다
  meeting_items 는 origin='AI' 다.  일치해도 타당성이 아니라 두 판의 일치다
```
