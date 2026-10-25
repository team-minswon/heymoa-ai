# 최종 요약 영어 벤치마크 — 구현 순서

- 이슈: [APP-1301](https://linear.app/minswon/issue/APP-1301) — 부모 [APP-1297](https://linear.app/minswon/issue/APP-1297)
- spec: docs `origin/docs/app-1297/english-benchmark:projects/PRO-66-웹-국제화/spec/APP-1297/APP-1301/spec.md` @ `04fb4dc` (spec 파일의 마지막 변경 `3d767fc`)
- 프로젝트 브랜치: `pro-66/웹-국제화` ← `dev`
- APP 브랜치: `feat/app-1301/summary-english-benchmark` ← `feat/app-1297/english-benchmark`(10-25 APP-1300 squash `baf93bbbf` 위로 다시 얹음)
- 병합: 이 브랜치 → `feat/app-1297/english-benchmark` 는 squash(PR 없음, `merge-worktree.sh`). 부모가 하위 셋을 다 받은 뒤 `pro-66/웹-국제화` 로 squash, 그다음 `dev` 로 PR(rebase). 합치기 전에 최신 부모로 rebase 하고 검증을 다시 돈다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**base 를 부모가 아니라 APP-1300 브랜치로 잡았다.** 이 축의 0단계가 APP-1300 이 만든 것 셋에 기댄다.
번역 명령 `translate`, 샘플 데이터셋까지 올리는 `storage upload-dataset`, 그리고 입력 단위의 원천인
`ami-en-live-gold-{tune-28,holdout-12}` 카드(gold-v1)다. APP-1300 이 부모로 squash 되면 이 브랜치는
부모 위로 rebase 한다. 그때 APP-1300 커밋은 squash 본으로 바뀌어 충돌 없이 빠진다.

```mermaid
flowchart LR
    subgraph 코드
      C1[1 언어 경계 코드] --> C5[5 끝까지 확인]
      C2[2 요약 정답 카드 생성] --> C5
      C3[3 영어 요약 판정 자원] --> C5
      C4[4 대체 발생·paired 요약 지표] --> C5
    end
    subgraph 데이터·실험
      D6[6 번역 셋 55]
      D7[7 요약 정답 카드 gold-v1]
      D8[8 번역 기준선] --> D9[9 개선 ≤6회] --> D10[10 확정 en/summary.yml]
    end
    C2 --> D7
    D6 & D7 & C5 --> D8
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 서버 계약을 건드리지 않는다. 운영 경로에서 바뀌는 곳은 요약 후처리(`summary_text.py`)와 모델 입력 머리(`rendering/meeting_summary.py`)다. 한국어 묶음에서는 머리 문구가 바이트 그대로이고 후처리 규칙도 같아, 운영(늘 `ko`)의 동작은 바뀌지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | `clean_summary_text` 는 한글·한자가 없고 라틴 단어가 둘 이상이거나 `.!?` 로 끝나는 문장을 지운다(`summary_text.py:_is_english_sentence`). 그래서 영어 요약이 통째로 비고 `prose.py:_clean_required_text` 가 `ValueError` 를 내 대체로 간다 — spec 의 그림과 같다. 대체 제목 `안건 {n}` 은 두 곳(`agenda_summary.py:build_fallback_section`, `agenda_graph.py:_fallback_section`)에 있다. 번역 대상 79건은 smoke 6 · edge 27 · proposal 22 · long 24 로 셌다(`expect/` 는 long 만 21). 실시간 정답 40회의(튜닝 28 · 보류 12)는 색인상 **모두** `has_summary` 라 요약 카드도 같은 28·12 가 된다. gold-v1 단위는 튜닝 쪽만 1242개이고 일치 단위가 sol 498 · Sonnet 447 이다 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | `clean_summary_text` 호출자는 셋(`prose.py`, `agendas/model_io.py:_agenda_title`, `agenda_graph.py:_fallback_section`). 조립 자리는 운영 `container/analysis_lanes.py:build_meeting_analysis` 와 벤치마크 `benchmarks/meeting/run.py:analyze_meeting`, `benchmarks/experiment/workflows/project.py` 셋이다. 언어는 `load_policies(language=…)` 에만 있고 `Policies` 에 남지 않아, `Policies.language` 를 더해 조립 자리가 읽게 한다. preflight 의 영어 문구 검사(`benchmarks/languages/calls.py:called_phrases`)에 새 요약 문구 이름을 더한다. **`display_text` 는 바꾸지 않는다** — 한국어 표(대체 주어·`묶음`·`명제`)는 한글에만 맞아 영어 글에서는 아무것도 하지 않고, 영어 대체 주어를 지울 표는 spec 이 정하지 않았다. 언어별 표를 고른 것과 결과가 같다. 영어 요약에 `Speaker A` 같은 주어가 새는지는 8단계 기준선의 실패 사례에서 본다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드 단계는 커밋 revert 로 끝난다. S3 에 올린 번역 셋·요약 정답 카드는 지울 수 없지만 버전(`tr-v1`·`gold-v1`)과 지문이 달라 섞이지 않는다. 운영 영향은 10단계 `en/summary.yml` 뿐이고 운영은 아직 영어를 고르지 않는다(APP-1298) |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 둘 다 「기준선·분할을 보고 정한다」라 해당 단계에서 멈추고 묻는다. 분할은 실시간 축이 정해(28·12) 열린 질문 2 는 8단계에서 `n_min` 과 대조만 하면 된다. **spec 이 정하지 않은 카드 모양 넷이 남아 7단계 앞에서 묻는다**(아래 7단계) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `infrastructure/policies/loading.py` | `Policies` 에 언어가 없다 | `language` 필드. `load_policies` 가 채운다 |
| `infrastructure/agent/analysis/outputs/summary_text.py` | 영어 문장을 늘 지운다 | `clean_summary_text(text, language)`. 회의 언어와 다른 문자 체계의 문장만 지운다 |
| `infrastructure/agent/analysis/outputs/prose.py`, `agendas/model_io.py` | 거르기에 언어가 없다 | `to_draft(language)`, `to_summary_answer(…, language=)` |
| `infrastructure/rendering/meeting_summary.py` | 머리가 한국어로 박혀 있다 | 머리를 `SummaryPhrases` 로 받는다 |
| `infrastructure/agent/analysis/phrases.py` | (신규) | `SummaryPhrases`: 입력 머리 여섯, 대체 제목 형식, 회의 언어. `LivePhrases` 와 같은 모양 |
| `infrastructure/agent/analysis/meeting.py`, `agenda_graph.py` | 머리·대체 제목·언어가 없다 | `SummaryPhrases` 를 주입받는다 |
| `application/services/meeting_analysis/agenda/agenda_summary.py` | `build_fallback_section` 이 `안건 {n}` 을 만든다 | 대체 제목을 인자로 받는다 |
| `infrastructure/policies/phrases/{ko,en}.yml` | `en` 에 확정 문구가 없다 | `summary/*` 키를 두 파일에, `agenda/*` 를 `en` 에 |
| 조립 셋, `benchmarks/languages/calls.py` | | `SummaryPhrases.from_phrases(policies.phrases, policies.language)` |
| `benchmarks/meeting/gold.py` | (신규, 2단계) | 실시간 정답 카드 → 요약 정답 카드. 7단계 결정 뒤 |
| `benchmarks/grading/resources/en/` | 요약 판정 자원이 없다 | `rubrics/meeting-summary.yaml`, 주장 판정 영어 지시문, 핵심 이해 판정(3단계) |
| `benchmarks/meeting/subjects.py`, `meeting/claims.py` | 판정 입력 머리·`화자 미상`·`회의 끝` 이 한국어 | `JudgeText` 로 옮긴다(3단계) |
| `benchmarks/report/comparison/paired.py` | 실시간 지표까지 | 정보 손실·근거 없는 문장 비율(4단계) |
| `src/heymoa/infrastructure/policies/prompts/en/summary.yml` | (없음) | 10단계에서 네 키 |

**배치 결정.** `SummaryPhrases` 는 문구와 회의 언어를 함께 든다. 둘 다 언어마다 정해지는 요약 경로의 자원이고,
생성기와 요약 그래프가 같은 묶음을 받으면 인자가 하나로 준다. 대체 제목 형식은 application 이 문구를 모르게
인자로 넘긴다. 요약 정답 카드 생성은 데이터셋을 만드는 일이라 lane 폴더(`benchmarks/meeting/`)에 둔다.

## 순서

### 1. 요약 언어 경계 코드

- 바꾸는 것: 위 표의 `Policies.language` ~ 조립 셋. 영어 문구는 모델 입력 머리라 영어 지시문(8단계)이 이 이름을 그대로 가리킨다
- 검증: `uv run pytest -n 4 tests/unit -k "summary_text or prose or settle or agenda or meeting_summary or phrases or policies"`. `The team agreed to launch on Friday.` 가 `en` 에서 남고 `ko` 에서 지워지는지, 한글만 있는 문장이 `en` 에서 지워지는지, 기존 한국어 사례 전부, 한국어 머리 렌더가 바뀌기 전과 바이트 같은지, 영어 대체 제목
- 되돌리기: revert 하나

### 2. 요약 정답 카드 생성

- 바꾸는 것: `benchmarks/meeting/gold.py` 와 명령. 실시간 정답 카드의 store·`units.parquet`·색인을 읽어 회의마다 smoke 모양 샘플(`utterances` = AMI 발화, `proposals` = 일치 단위)을 쓰고, 색인에 AMI 참조와 `content_sha` 를 붙인다
- 검증: `uv run pytest -n 4 -m "benchmark and not eval" -k meeting_gold`. 일치 단위만 명제가 되는지, 샘플 바이트와 `content_sha` 가 맞는지, `load_cases` 와 `load_references` 가 같은 `case_id` 로 찾는지
- 되돌리기: revert 하나
- **7단계의 결정이 먼저다.** 모양이 정해지지 않은 채 쓰면 다시 쓴다

### 3. 영어 요약 판정 자원

- 바꾸는 것: `resources/en/rubrics/meeting-summary.yaml`, 주장 판정 지시문(`decomposition`·`label`·`coverage`) 영어판과 언어별 선택, `subjects.py` 머리·`PROPOSAL_KIND_LABELS`, `claims.py` 의 `화자 미상`·`REFERENCE_POINT`, 핵심 이해 판정(`judge_core.py` 이식)
- 검증: `uv run pytest -n 4 -m "benchmark and not eval" -k "claims or judge_text or rubric or language"`
- 되돌리기: revert 하나
- 판정 지시문은 판정 프롬프트 절차(외부 자료 → 초안 → 피어 리뷰 → 윤문)를 거친다. 무인으로 확정하지 않는다

### 4. 대체 발생과 paired 요약 지표

- 바꾸는 것: 기록의 `agenda`(segmentation·readings·overview·dropped_readings)에서 대체를 채점 전에 세는 층, `paired.py` 에 정보 손실·근거 없는 문장 비율
- 검증: `uv run pytest -n 4 -m "benchmark and not eval" -k "fallback or paired"`
- 되돌리기: revert 하나

### 5. 끝까지 확인

- 하는 것: 회의 하나로 `run`(record) → `grade` → `report`. 대체 발생 0, 안건 제목이 `Agenda N` 이 아님, headline·abstract 가 비지 않음

### 6. 번역 셋 55

- 하는 것: `translate` 로 셋을 옮긴다(smoke 6 · edge 27 · proposal 22, 끝에 `-en`). **상위 spec 4-2 가 요약 축에 넣은 `synthetic-long-meeting-cases-24` 는 채팅 케이스(`turns`·도구 기대, `chat-agent-pool-201` 의 원천)라 요약 실행기가 읽지 못한다.** 채팅 축(APP-1302)으로 옮기도록 spec 을 고친다. 자동 검사를 다 넘은 셋만 `samples/` 에 커밋하고 `storage upload-dataset` 으로 올린다. 사람 검토로 빠진 케이스가 있는 셋은 올리지 않고 남긴다
- 산출: `-en` 카드 넷과 본문, 지문

### 7. 요약 정답 카드 gold-v1

- **묻는 것(spec 이 정하지 않은 모양):** ① 일치 단위가 두 계열에 한 벌씩 있다(sol 쪽 498 · Sonnet 쪽 447, 서로 짝). 어느 쪽 문장을 명제로 쓰나 ② 단위의 sequence 가 최대 26개다. 운영 명제의 인용은 3개까지(`MAX_CITATIONS`)라 그대로 옮기면 운영에 없는 입력 모양이 된다 ③ `final_state: withdrawn` 단위(2개)의 명제 상태 ④ 인용 role(`SUPPORTS` 로 둘지)
- **10-25 사용자 결정.** ① sol 쪽 일치 단위 문장(천장이 높은 계열, 한 계열만 써서 중복 없음) ② 인용은 3개로 자른다 — 첫·가운데·마지막 발화 ③ 철회 단위는 운영처럼 닫힌(철회) 명제 ④ role 은 `SUPPORTS`. 샘플은 회의 id 하나에 케이스 하나. 영어 입력 머리·대체 제목 `Agenda {n}`·번역 셋 화자 로마자화는 초안 그대로
- 산출: `ami-en-meeting-gold-tune-28` · `ami-en-meeting-gold-holdout-12`, `storage upload-dataset`

### 8. 번역 기준선

- 하는 것: sol 이 네 키(`agenda/settle`, `meeting/agenda-prose`, `meeting/meeting-overview`, `meeting/agenda-chain`)를 번역하고 Claude 가 문장 단위 대조·윤문. 판정기를 앵커로 검증한 뒤 `kind: baseline` 실행. 학생은 OpenRouter 실험 키, 금액은 승인 뒤. 기준선을 보고 채택 최소 개선 폭을 묻는다(열린 질문 1)

### 9. 정확도 개선

- 하는 것: 원인 하나에 키 하나. 확정 키는 다른 키와 같은 후보에서 고치지 않는다. 최대 6번

### 10. 확정

- 바꾸는 것: `prompts/en/summary.yml`. 주입 없는 영어 replay 가 2단계 후보와 같은 산출을 내는지

## 마지막 관문

10단계 뒤, 부모 브랜치로 합치기 전에 검증 전문을 한 번 돈다. 이 브랜치는 PR 을 열지 않으므로 CI 가 돌지 않는다.
그래서 이 관문이 부모로 가기 전의 유일한 관문이다. 그 뒤 피어 리뷰(Codex) 한 번과
`uv run pytest -m "benchmark and not eval"` 을 함께 본다.

## 안 하는 것

- 실시간 → 요약 연결 측정, `RELATIONS`·`ITEM_ENRICHMENT` 영어 지시문, `summary_loss` 정의 완화, 이전 회의 입력: spec 범위 밖
- `display_text` 의 영어 대체 주어 표: 8단계 실패 사례에 나올 때 연다
- 번역 도구·정답 생성의 구독 호출을 공용 자리로 옮기는 일: APP-1300 plan 과 같은 이유
