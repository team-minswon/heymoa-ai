# 줄 스키마 — 실측에서 뽑았다

작성: 2026-08-19 · 상태: **확정.** 옛 산출물 약 19,000 줄을 읽어 뽑은 것이다. 지어내지 않았다.

## 어떻게 뽑았나

`legacy/work/experiments/data{,-public}/*.jsonl` 를 계열별로 묶고 키 출현율을 셌다.
**27 계열이 5 종으로 접힌다.**

| 스키마 | 옛 계열 | 표본 | 근거 |
|---|---|---|---|
| `run.json` | `s3-*` | 7,451 | `rec` 판별자가 이미 있었다 — `line` 6,833 · `revision` 12,459 · `step` 10,984 · `meta` 189 |
| `label.json` | `labels-*` · `labels-seq-*` · `classify-on-labels` | 2,080 | `seg`·`seq`·`tlen`·`prompt_hash` **100%** · `sess`·`p`·`act`·`links_to`·`ambiguous` **92.3%** |
| `judge.json` | `j6`~`j11` · `rubric` · `confirmation` · `merge` · `selfcontained` · `minutes` | 2,446 | `prompt_hash` 85.5% · `rep` 73.4%. 나머지는 계열마다 갈린다 → 선택 |
| `trace.json` | `e2e` · `end-to-end` · `sweep` · `gen` · `p8`~`p11` · `h2-context` | 3,386 | `seq` **100%** · `n_aspects`·`lanes`·`roles` 89.6% · `open_now` 84.9% |
| `query.json` | `j10` | 80 | 전부 100%. 다만 ☠ 질의를 정답 보고 썼다 |

## 표준화가 고치는 것

```
① 예약 키가 없었다
   prompt_hash 가 있는 줄과 없는 줄이 섞여 있었다 (trace 계열은 4.7% 만 있다)
   dataset · run · code_rev · tier 는 ★ 어느 줄에도 없었다
   → 출처를 실어 나른다.  사후 매칭으로 되짚지 않는다 (§4)

② 같은 것을 다른 이름으로 불렀다
   session / sess / rec(record)     ·  tlen / text_len  ·  note / note_len
   → 판별자는 rec, 대상 id 는 unit_id 로 통일한다

③ 한 파일에 여러 종류가 섞여 있었다
   s3 계열은 line·revision·step·meta 넷이 한 파일에 있다
   → rec 판별자로 oneOf 를 건다.  종류마다 필수 키가 다르다

④ 모르는 필드가 조용히 사라졌다
   → unevaluatedProperties: false.  ★ 버리지 않고 실패시킨다
     v53 에서 run_s3.py:236 이 모르는 필드를 extra 아래로 넣어
     mention 이 "두 판 다 0" 으로 보였다 (실제로는 169/2,012 줄에 있었다)
```

## 옛 키 → 새 키

| 옛 | 새 | 왜 |
|---|---|---|
| `sess` · `session` | `session` (도메인) + `unit_id` (예약) | 판정 대상 id 를 예약 키가 들고, 도메인 키는 남긴다 |
| `rec`(=record dir) | `src` | `rec` 은 줄 종류 판별자로 쓴다 |
| `tlen` | `tlen` (label) · `text_len` (trace) | 계열마다 다르게 쓰였다. 계열 안에서만 통일한다 |
| `text` · `note` · `content` · `reason` · `q` · `value` | `*_len` | ★ **원문을 안 담는다.** 옛 산출물이 이미 쓰던 관례를 규격으로 올렸다 |
| (없음) | `dataset` · `run` · `code_rev` · `tier` | 새로 강제한다 |

## 비식별은 규칙이 아니라 검사다

`FORBIDDEN_TEXT_KEYS` 에 문자열이 있으면 `PII` 위반이 난다. 카드가
`pii: redacted` 라고 적어 놓고 원문이 남아 있는 경우를 잡는다.

```bash
uv run kg validate datasets/<name>          # ★ 파일당 200 줄 표본
uv run kg validate --all datasets/<name>    # 전수
```

### ★ 검사마다 덮개가 다르다

| 검사 | 덮개 | 왜 |
|---|---|---|
| **④ 원문 잔존** | ★ **언제나 전수** | 한 줄만 새도 깨진 것이다. 그 한 줄이 201 번째면 표본은 못 본다 |
| ⑤ 재배포 금지 · ③ 등급↔근거 · 카드 | 카드 단위 | 줄과 무관하다 |
| 스키마 · 예약 키 · 중첩 봉투 · 줄 등급 | 기본 **200 줄 표본** (`--all` 로 전수) | 위반이 줄마다 같은 모양이라 200 줄이 3,000 줄을 대표한다 |

출력이 덮개를 함께 찍는다 — `✓ elitr-en-queries-2482 (줄 2482 중 200 표본 · 원문 2482 전수)`.

☠ **"✓ 통과" 를 전수 통과로 인용하지 않는다.** 표본판은 `⚠ 표본만 봤습니다` 를 같이 낸다.

> 이 구분이 왜 생겼나 — 처음엔 여덟을 **전부 200 줄 표본**으로 봤다. 그러면 카드가
> `pii: redacted` 라고 적어 놓고 **8% 만 보고 "원문 없음" 이라고 말하는 셈**이 된다.
> `kg validate 통과` 라는 보고가 네 번 나갔고 아무도 덮개를 안 물었다.

### 위반 코드 — 코드에서 뽑은 것

| 코드 | 무엇 | 덮개 |
|---|---|---|
| `CARD` | 카드를 못 읽는다 | 카드 |
| `TIER_EVIDENCE` | 등급 ↔ 근거 불일치 | 카드 |
| `PII_LOCATION` | `pii: raw` 인데 `curated/` 에 파일이 있다 | 카드 |
| `N_MISMATCH` | 카드의 `n` 과 실제 줄 수가 다르다 | 카드 |
| **`PII`** | **원문이 남아 있다** | ★ **전수** |
| **`IDENTITY`** | **사람으로 이어지는 값이 있다** (`participant_id`·`edited_by_user_id`·찬 `principal_id`) | ★ **전수** |
| **`SPEAKER`** | **화자가 익명 클러스터 형식이 아니다** (`?` 는 "모른다" 라 통과) | ★ **전수** |
| `JSON` | 파싱 실패 | 전수 |
| `RESERVED` | 예약 키 누락 | 표본 |
| `NESTED` | 중첩 봉투 사용 | 표본 |
| `TIER_LINE` | 줄 등급이 카드와 다르다 | 표본 |
| `SCHEMA` | JSON Schema 위반 | 표본 |

`tests/test_dataset_validate.py` 가 **일부러 틀린 데이터셋**으로 전부 잡히는 것을 확인한다.

> ☠ 이 표는 손으로 세지 않는다. 검사 수를 세어 적으면 그 수가 실제와 어긋난다 —
> 실제로 어긋나 있었다("여덟을 본다" 라고 쓰고 아홉을 나열했고 실제는 열이었으며,
> 빠진 것이 하필 `PII_LOCATION` 이었다). 코드의 `Violation(` 첫 인자에서 뽑는다.
