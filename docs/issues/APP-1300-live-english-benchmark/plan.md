# 실시간 영어 벤치마크 — 구현 순서

- 이슈: [APP-1300](https://linear.app/minswon/issue/APP-1300) — 부모 [APP-1297](https://linear.app/minswon/issue/APP-1297)
- spec: docs `origin/docs/app-1297/english-benchmark:projects/PRO-66-웹-국제화/spec/APP-1297/APP-1300/spec.md` @ `04fb4dc`
- 프로젝트 브랜치: `pro-66/웹-국제화` ← `dev`
- APP 브랜치: `feat/app-1300/live-english-benchmark` ← `feat/app-1297/english-benchmark`
- 병합: 이 브랜치 → `feat/app-1297/english-benchmark` 는 squash(PR 없음, `merge-worktree.sh`). 부모가 하위 셋을 다 받은 뒤 `pro-66/웹-국제화` 로 squash, 그다음 `dev` 로 PR(rebase). 합치기 전에 최신 부모로 rebase 하고 검증을 다시 돈다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

코드 단계(1~8)와 데이터·실험 단계(9~14)로 나뉜다. 코드 단계는 각각 커밋 하나이고 단위
테스트로 닫힌다. 데이터·실험 단계는 구독 경로(Codex·Claude)로 돌고, 단계마다 결과를 보고
다음으로 넘어간다.

```mermaid
flowchart LR
    subgraph 코드
      C1[1 모델 입력 문구<br/>phrases] --> C3[3 판정 자원 en]
      C2[2 언어별 정규식 표]
      C4[4 데이터셋 동봉 업로드]
      C5[5 내용 단위 정답 생성] --> C6[6 정답 대조 채점 층] --> C7[7 paired 실시간 지표]
      C8[8 번역 셋 도구]
    end
    subgraph 데이터·실험
      D9[9 gold-v1<br/>1→5→전체 회의]
      D10[10 번역 셋 360]
      D11[11 끝까지 확인<br/>커버리지 보고서]
      D12[12 번역 기준선] --> D13[13 개선 ≤6회] --> D14[14 확정 en/live.yml]
    end
    C1 & C2 & C3 & C4 & C6 & C7 --> D11
    C5 & C4 --> D9
    C8 & C4 --> D10
    D9 & D10 --> D11 --> D12
    D9 -.업로드 뒤.-> N[APP-1301 착수]
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 서버 계약을 건드리지 않는다. 운영 경로가 바뀌는 곳은 정밀 판정 입력 머리·출력 스키마 설명(문구 통로로 옮김, 한국어 바이트 동일)과 정규식 둘(한국어 동작 동일)뿐이다. 운영 프롬프트 등록 대상인 `prompts/` 는 3단계에서 `en/live.yml` 이 더해질 뿐 `ko/` 는 그대로다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 의 표를 코드와 대조했다. `interpretation.py:25` 정규식은 `발화자`·`화자 X` 만, `utterance_text.py:7` 은 `?` 와 한국어 어미만, `precision.py:112-131` 머리와 `근거`, `model_io/output.py:157-194` description 이 한국어, `live/subjects.py:32-57` 판정 입력 머리와 `화자 미상` 이 한국어다. 번역 대상 10개 셋의 카드·`samples/`·`expect/` 를 확인했고 `general-live-ko-30` 의 30건은 `synthetic-live-power-226` 의 부분 집합이라 번역은 한 번만 하고 같은 파일을 쓴다. `ami-meetings-171` 은 store(parquet)만 있고 `- language: en` 이다 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | 정규식 사용처는 `derive_changes`(실시간)와 `screening.py`(답변 규칙) 둘. 회의 뒤 안건의 같은 정규식(`agenda_readings.py:10`)은 실시간이 아니라 범위 밖. 정밀 판정 렌더는 `precision.py` 한 곳, 스키마는 `output.py` 한 곳에서 만든다. 판정자 경로: **구독 판정자(Codex·Claude)는 카세트를 지나지 않아 `grade --replay` 가 거절한다**(`commands/grade.py`). 그래서 spec 을 지문 캐시로 고쳤다(`0442299`). 구독 호출은 `benchmarks/meeting_links/codex.py`·`judge.ask_sonnet`·`cache.JsonCache` 가 이미 있다. 데이터셋 업로드는 지금 실행에 딸린 store 스냅숏만 올리고 카드·색인을 같이 올리는 길이 없다(`storage/archive.py:_upload_snapshot`). 영어 판정 자원은 `resources/en/judge.yaml` 뿐이고 `rubrics/` 가 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드 단계는 커밋 revert 로 끝난다. S3 에 올린 정답·번역 셋은 지울 수 없지만 버전(`gold-vN`·`tr-vN`)과 지문이 달라 섞이지 않는다. 운영 영향은 3단계 `en/live.yml` 뿐이고 운영은 아직 영어를 고르지 않는다(APP-1298) |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 셋 다 「측정을 보고 정한다」로 남은 질문이라 해당 단계에서 멈추고 묻는다: 회의 수·분할 비율은 9단계 회의 5개 뒤, 채택 최소 개선 폭과 「일부」 반영은 12단계 기준선 뒤. 계획 중에 고친 spec 두 곳(판정 재현은 지문 캐시, 문구는 부모의 문구 통로)은 부모 spec·plan 이 이미 정한 것에 맞춘 정정이다 |

**10-22 사용자 결정(9단계 회의 5개 실측 뒤).** ① 정답 일치는 상대 목록에 「담김」과 「일부 담김」을 모두 센다(핵심 천장 담김만 0.51 · 일부까지 0.90, 엇갈림 대부분이 담당 표기·단위 크기 차이). ② AMI 정답은 시나리오 회의 40개, 시리즈 단위 70:30 분할. 지시문은 외부 자료(Purver 등 할 일 네 요소, AMI 결정 주석, ACU·Pyramid 단위 크기 비판) → 초안 → Codex 피어 리뷰(지적 17 중 13 반영) → 다듬기를 거쳤다. 피어 리뷰에서 받지 않은 셋(일부 일치 단위를 공유 부분만 남겨 재판정, 학생 행 원자화 뒤 채점, 충실도에 회의 전체 전사)은 `review.md` 에 남긴다

**10-23 사용자 결정(12단계 기준선 중).** ③ 채택은 튜닝 셋 핵심 단위 회수가 기준선보다 3%p 이상 오르고 틀린 명제 비율이 1%p 넘게 오르지 않을 때다. ④ 회수 주 지표는 「담김」만 세고, 「담김+일부」는 보조로 함께 낸다

**10-23 사용자 결정(13단계 중).** ⑤ 게이트웨이가 사용량 없이 답한 호출은 같은 실행에서 같은 모델로 값을 매긴 가장 비싼 호출 값으로 세고 이어간다. 값을 매길 근거가 없는 첫 호출만 예전처럼 막는다. 밤사이 실행·채점 다섯 번이 응답 하나 때문에 통째로 멈췄다. ⑥ 한 회차 흔들림이 기준선끼리 3.1%p라 후보마다 2회차를 돌려 평균으로 판정하고, 두 회차가 같은 방향일 때만 채택한다

내용 단위 자의 원본(`fidelity.py`·`fidelity_{units,cover,faith}.md`)은 **로컬 `exp/live-link` @ `64dbfe192`
에만 있고 원격 `origin/exp/live-link` 에는 없다.** 5·6단계가 필요한 부분을 옮기므로 그 뒤로는
브랜치에 기대지 않는다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/policies/phrases/{ko,en}.yml` | 안건 렌더 문구만 | `live/precision_*` 머리·`근거`, `live/schema_*` description 키를 더한다. `en.yml` 은 신규 |
| `infrastructure/agent/live/precision.py`, `model_io/output.py` | 문구가 코드에 박혀 있다 | 문구를 주입받는다(부모의 `SettlePhrases` 와 같은 모양). 조립은 `infrastructure/container/` 와 `benchmarks/assembly.py` |
| `application/services/live/interpretation.py`, `domain/value_objects/utterance_text.py` | 한국어 표 하나 | 언어별 표를 두고 함께 적용. 언어 값을 내려보내지 않는다(spec 0-1) |
| `benchmarks/live/subjects.py`, `benchmarks/grading/resources/{ko,en}/judge.yaml` | 판정 입력 머리가 코드에 한국어 | 머리와 `화자 미상` 을 `JudgeText` 로 옮긴다 |
| `benchmarks/grading/resources/en/rubrics/` | (없음) | `live-batch.yaml`·`scale.yaml` 영어판. 보조 지표용 |
| `benchmarks/storage/` | 실행에 딸린 store 스냅숏만 올린다 | `storage upload-dataset <이름>` 로 카드·색인·store·`gold/` 를 함께 올리고, `fetch --dataset` 이 카드·색인까지 받는다(상위 spec 4-1) |
| `benchmarks/live/gold/` | (신규) | 내용 단위 정답 생성: 두 계열 추출, sequence 범위 밖 단위 버림과 그 수, 두 계열 일치 판정(`agreed` 열), `gold/<버전>/units.parquet` 와 카드 작성, 시리즈 단위 분할(시드 고정). **분할마다 카드를 따로 쓴다**(`ami-en-live-gold-tune-<N>`·`ami-en-live-gold-holdout-<N>`) — 실행기가 store 데이터셋에서 케이스를 골라 읽지 못한다(`load_sessions`). 명령 `python -m benchmarks gold live` |
| `benchmarks/grading/models/families.py`, `settings.yml` `unit_judges` | (신규) | 두 계열(sol·Sonnet) 구독 호출과 지문 캐시. 정답 생성·정답 대조·번역이 같이 쓴다 |
| `benchmarks/grading/units/` | (신규) | 회수 판정(`cover.py`, 5단계에서 정답 일치에 먼저 쓴다)과 정답 대조 채점 층: 교차 회수 판정(담김·일부·없음), 틀린 명제(두 계열 모두), 종류 일치, 판정 빠짐 계수. `grade` 가 정답이 있는 실시간 실행에서만 부른다. 결과는 `units.jsonl` |
| `benchmarks/grading/resources/en/units/` | (신규) | 영어 지시문 `extract.md`·`cover.md`·`faith.md` 와 앵커 |
| `benchmarks/report/comparison/paired.py` | 등급·규칙·턴 지표 | 회의별 핵심 회수율·틀린 명제 비율의 회차 중앙값 부호 검정을 더한다 |
| `benchmarks/datasets/translation/` | (신규) | 번역 셋 도구: sol 번역(케이스 파일 단위), 코드 검사(식별자·sequence·인용·키 집합 동일), Sonnet 의미 대조, 기대값 짝 검사, `-en` 카드 작성. APP-1302 도 같은 도구를 쓴다 |
| `src/heymoa/infrastructure/policies/prompts/en/live.yml` | (없음) | 14단계에서 `live/context`·`live/precision` |

**배치 결정.** 정답 생성은 데이터셋을 만드는 일이라 lane 폴더(`benchmarks/live/gold/`)에, 정답 대조는
채점 층이라 `benchmarks/grading/units/` 에 둔다. 기존 주장 판정의 과제 3(`claims/` 포함 판정)을
쓰지 않는 까닭: 그쪽은 판정자 하나가 기준 요약을 분해하고 같은 판정자가 대조한다. 이쪽은 정답이
데이터셋에 고정돼 있고 판정이 교차(자기 단위를 자기가 채점하지 않음)라 흐름이 다르다. 구독
호출과 캐시는 `benchmarks/meeting_links/` 의 것을 그대로 가져다 쓰고 옮기지 않는다.
번역 도구는 세 축이 같이 쓰므로 `benchmarks/datasets/` 아래에 둔다.

## 순서

### 1. 실시간 모델 입력 문구의 언어 통로

- 바꾸는 것: `phrases/ko.yml` 에 정밀 판정 머리·`근거`·스키마 description 키, `en.yml` 신규(영어 초안), `precision.py`·`output.py` 가 문구를 주입받게, 조립 두 곳
- 검증: `uv run pytest tests/unit -k "precision or live_output or phrases or policies"`. 한국어 렌더와 스키마가 바뀌기 전과 바이트 동일한지 단언하는 테스트를 둔다
- 되돌리기: revert 하나

### 2. 언어별 정규식 표

- 바꾸는 것: `interpretation.py` 자리표시 주어(영어: `Speaker A`·`The speaker` 주어를 지우고 첫 글자를 대문자로), `utterance_text.py` 물음(영어: `?`, 문두 조동사·의문사로 시작하는 문장)
- 검증: `uv run pytest tests/unit -k "interpretation or utterance_text or screening"`. 영어 의문문·평서문의 맞는 예와 틀린 예, 한국어 기존 사례가 그대로인지
- 되돌리기: revert 하나

### 3. 영어 판정 자원

- 바꾸는 것: `live/subjects.py` 머리·`화자 미상` 을 `JudgeText` 로, `resources/en/judge.yaml` 키 추가, `resources/en/rubrics/{live-batch,scale}.yaml`
- 검증: `uv run pytest -m "benchmark and not eval" -k "judge_text or rubric or language"` 와 영어 live 정의의 preflight 가 판정 자원 문제를 내지 않는지
- 되돌리기: revert 하나

### 4. 데이터셋 동봉 업로드

- 바꾸는 것: `storage upload-dataset`, `fetch --dataset` 이 카드·색인을 같이 받음
- 검증: `uv run pytest -m "benchmark and not eval" -k storage`. 가짜 S3 로 올리고 빈 폴더에 받아 `load_sessions` 가 읽는지
- 되돌리기: revert 하나. 이미 올린 객체는 남는다

### 5. 내용 단위 정답 생성

- 바꾸는 것: `benchmarks/live/gold/`, `grading/models/families.py`, `grading/units/cover.py`, `resources/en/units/{extract,cover}.md` 초안, `gold` 명령
- 검증: `uv run pytest -m "benchmark and not eval" -k gold`. 가짜 두 계열로 범위 밖 sequence 버림 수, 일치 단위만 정답, 한쪽만 낸 것은 넓은 정답, 시리즈가 두 셋에 걸치지 않음, 같은 입력이면 캐시에서 다시 읽음
- 되돌리기: revert 하나

### 6. 정답 대조 채점 층

- 바꾸는 것: `benchmarks/grading/units/`, `resources/en/units/faith.md`·앵커, `grade` 배선, 보고서 표
- 검증: `uv run pytest -m "benchmark and not eval" -k "units or grade"`. 자기 단위를 자기가 채점하지 않음, 틀린 명제는 둘 다 볼 때만, 판정 빠짐이 있으면 회차 판정 없음, 정답 없는 데이터셋은 층을 건너뜀
- 되돌리기: revert 하나

### 7. paired 실시간 지표

- 바꾸는 것: `paired.py` 에 핵심 회수율·틀린 명제 비율
- 검증: `uv run pytest -m "benchmark and not eval" -k paired`
- 되돌리기: revert 하나

### 8. 번역 셋 도구

- 바꾸는 것: `benchmarks/datasets/translation/`, 번역·의미 대조 지시문, 명령 `python -m benchmarks translate`
- 검증: `uv run pytest -m "benchmark and not eval" -k translation`. 식별자·sequence·키가 하나라도 다르면 거절, 의미 대조 두 번째 걸림은 사람 검토로 빠짐, 원본 파일을 고치지 않음
- 되돌리기: revert 하나

### 9. 정답 gold-v1

- 하는 것: `extract.md` 를 외부 자료 확인 → 초안 → Codex 피어 리뷰 → 윤문으로 확정. 회의 1개 → 5개 → 전체 순으로 생성하며 단계마다 생성 실패율·버린 수·호출 시간·천장을 본다. **회의 5개 뒤 회의 수와 튜닝·보류 비율을 사용자에게 묻는다**(열린 질문 1)
- 산출: 카드 `ami-en-live-gold-<N>`, `gold/gold-v1/units.parquet`, `storage upload-dataset`
- 끝나면: APP-1301 이 착수할 수 있다고 알린다

### 10. 번역 셋 360

- 하는 것: 10개 셋을 번역한다(`general-live-ko-30` 은 power 번역에서 골라 만든다). 기대값 짝 검사를 통과한 것만 `tr-v1` 로 카드를 쓰고 `samples/` 에 커밋한 뒤 올린다
- 산출: `-en` 카드 10개와 본문

### 11. 끝까지 확인과 커버리지 보고서

- 하는 것: 한국어 지시문 + 영어 회의 1개로 `run` → `grade` → `report`. 번역 셋도 같은 식으로 한 번. 판정 빠짐 0·한국어 섞임 0 을 확인하고 커버리지 보고서를 발행한다

**실행 원칙(10-22 사용자 지시).** 학생은 OpenRouter 실험 키로 돈다(구독 학생을 쓰지 않는다). 기계를 다른
세션과 같이 쓰므로 무거운 실행은 한 번에 하나씩 차례로, 기준선·비교는 셋마다 1회차로 돈다. 실시간 실행기는
회의를 4개까지 겹쳐 돈다(`live.concurrent_sessions`).

### 12. 번역 기준선

- 하는 것: sol 이 두 키를 번역하고 Claude 가 문장 단위 대조·윤문. 앵커로 정답 대조 판정을 검증한 뒤 `kind: baseline` 실행, `docs/reports/live/<UTC>-en-live-baseline/` 발행. **기준선을 보고 채택 최소 개선 폭과 「일부」 반영을 사용자에게 묻는다**(열린 질문 2·3)

### 13. 정확도 개선

- 하는 것: 원인 하나에 수정 하나, `kind: comparison` 으로 튜닝 셋 `paired`, 두 반복마다 정답 검증. 최대 6번. 고른 후보는 보류 셋에서 `kind: probe` 한 번

### 14. 확정

- 바꾸는 것: `prompts/en/live.yml`
- 검증: 구독 학생은 녹음이 남지 않아 재생할 수 없다. 그래서 상위 spec 4 의 「운영 동등 실행」(OpenRouter, 유료)을
  여기서 녹음으로 한 번 돈다 — 채택 후보를 주입한 정의로 `mode: record`, 이어서 주입 없는 `language: en` 정의로
  같은 녹음을 `mode: replay` 해 산출이 같은지 본다. **유료라 금액을 정해 사용자 승인을 받은 뒤 띄운다**

## 마지막 관문

14단계 뒤, 부모 브랜치로 합치기 전에 검증 전문을 한 번 돈다. 이 브랜치는 PR 을 열지 않으므로
CI 가 돌지 않는다. 그래서 이 관문이 부모로 가기 전의 유일한 관문이다. 그 뒤 피어 리뷰(Codex)
한 번과 `uv run pytest -m "benchmark and not eval"` 을 함께 본다.

## 안 하는 것

- 회의 뒤 안건의 자리표시 주어 정규식(`agenda_readings.py`): 실시간이 아니다. APP-1301 이 최종 요약 축에서 본다
- 실시간 관계·안건 지시문과 측정 경로, 답변 규칙의 영어 측정, Jev 영어판, trigram 영어 성능: spec 범위 밖
- 구독 호출(`meeting_links/codex.py`·`judge.py`)을 공용 자리로 옮기는 일: 쓰는 곳이 셋 넘게 되면 그때
- 주장 판정(지어냄·인용 정확도) 지시문 `benchmarks/grading/claims/prompts/` 의 영어판: 언어 묶음에 들어 있지 않아 영어 실행에서도 한국어 지시로 돈다. 주 지표(정답 대조)와 무관하므로 보고서에 「주장 판정은 한국어 지시」라고 적고 넘긴다
