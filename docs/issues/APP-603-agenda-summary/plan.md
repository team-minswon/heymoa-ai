# 안건 경계·병렬 해석 회의 Summary 1단계 — 구현 순서

- 이슈: [APP-603](https://linear.app/minswon/issue/APP-603)
- spec: docs `docs/app-603/meeting-summary:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-603/spec.md` @ `b8d4a9f`
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립` ← `dev`
- APP 브랜치: `feat/app-603/agenda-summary` ← `pro-48/명제-관계-온톨로지-재정립`
- 병합: APP → PRO 는 검사 넷과 피어 리뷰 뒤 squash(`merge-worktree.sh`), PRO → `dev` 는 PRO-48 의 다른 APP 이 들어온 뒤 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. SUMMARY 결과 필드(clusters·headline·lead·paragraphs)만 채운다. 확인한 것: `application/dto/meeting_analysis/summary.py::SummaryResult.__post_init__`(headline·lead 는 클러스터 순번을 가리키고 단락은 클러스터마다 하나), `SummaryParagraph.require_within`(참조·미결 수가 클러스터 안), server `MeetingReviewSummaryFactory.kt:33·59`(RELATIONS 결과 필수, SUMMARY 관계 키는 RELATIONS 안), `ReceiveMeetingAnalysisCallbackService.kt:51-54`(RELATIONS 실패는 분석 실패) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 품질·경계·실패율은 exp 실행 기록(`lanes/meeting_modules`)과 판정 산출(`validate/`)에서 잰 것이다. 시간은 Codex 로 잰 것이고 운영 모델 값은 같은 설정 두 모델 비율(약 3배)로 추정했다 — 마지막 관문에서 게이트웨이로 잰다. 운영 성공 run 20초~1분 45초는 `meeting-analysis.yml` 주석의 운영 기록이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 호출자는 `meeting_generation.py::MeetingGeneration._summary`·`generate_regions` 둘, 조립은 `infrastructure/container/lanes.py::build_meeting_analysis` 하나, 벤치마크 `benchmarks/meeting/run.py::analyze_meeting` 가 같은 조립을 쓴다. 마이그레이션 없음(결과는 기존 보관 경로). 테스트 더블: `tests/doubles/` 에는 MeetingGenerator 대역이 없고, 가짜 generator 는 `tests/unit/application/meeting_analysis/test_generation.py` 안에 있다. 새 port 의 가짜는 같은 자리에 둔다 |
| 되돌리기 | 복구 비용은 얼마인가 | 설정 스위치 `MEETING_AGENDA_SUMMARY_ENABLED` 를 끄면 현행 경로다. 결과는 파생 데이터라 지울 것이 없고 server·web 변경이 없어 순서가 없다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 사용자 지시(사람 확인 없이, 계열 둘 이상·세 회차·5%p·첫 시도 실패 1%)로 판정해 닫았다. spec 의 열린 질문은 모두 닫혔다: 결정 종합은 해석과 동시(품질 +0.2%p [−1.4, +1.9]), 최종 조합 품질은 두 계열 비열등, 우리 회의 과분할은 67→27 안건. 운영 모델 시간은 정책 값 고르기라 성공 기준으로 옮겼고 이 plan 의 마지막 관문에서 잰다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/policies/meeting_analysis.py` | 영역별 모델·시간·요약 한도 정책 | `AgendaSummaryPolicy`(짧은 구간 하한·안건 상한·단위 시간·동시 실행 수·종합 병렬 여부·도입 결정 상한·도입 후보 합의 신호 거르기)를 더하고, `MeetingAnalysisPolicy` 에 호출 자리 셋(`agenda_segmentation`·`agenda_reading`·`decision_synthesis`, 시도 시간 60초)을 더한다 |
| `src/heymoa/infrastructure/policies/loading.py` | `call_sites` 가 기동 검증에 모델 자리를 낸다 | 위 호출 자리 셋을 더한다 |
| `src/heymoa/infrastructure/policies/meeting-analysis.yml` | 위 정책 값 | `agenda_summary:` 절. 값은 exp 채택값에서 옮기고 근거 한 줄 |
| `src/heymoa/infrastructure/config/settings.py` | `LIVE_RELATIONS_ENABLED` 등 런타임 스위치 | `MEETING_AGENDA_SUMMARY_ENABLED`(새 경로), `MEETING_SUMMARY_RELATIONS_ENABLED`(관계 해석) 두 스위치, 기본값 꺼짐 |
| `src/heymoa/application/services/meeting_agendas.py` | (신규) | 명제 정렬, 모델 경계 → 짧은 구간 병합 → 상한 분할 → `ClusterSet`. 관계 ON 이면 안건 안쪽 관계만 붙인다. 순수 함수 |
| `src/heymoa/application/services/meeting_units.py` | (신규) | 3단계: 단위 병렬 실행기(동시 실행 상한·단위 시간·실패 시 대체 값·사유). **7단계가 지운다** — 같은 일을 그래프의 Send·`max_concurrency` 가 한다 |
| `src/heymoa/application/services/meeting_agenda_summary.py` | (신규) | 해석·종합 결과 → `SummaryResult` 조립. 종합의 명제 근거를 안건 순번으로 옮기고, 실패 단위는 결정적 대체(명제 나열·안건 제목)로 채운다. 7단계부터 실행 순서는 그래프가 갖고 여기는 순수 함수만 남는다 |
| `src/heymoa/application/services/meeting_agenda_readings.py` | (신규) | 모델 출력 번호 → 명제 되돌리기, 해석 실패의 결정적 대체, 실패 사유 분류. 7단계부터 모델을 부르지 않는다 |
| `src/heymoa/application/services/meeting_lead_candidates.py` | (신규) | 결정 종합에 싣는 도입 후보를 합의 신호로 고른다. 정책으로 끌 수 있다 |
| `src/heymoa/application/dto/meeting_analysis/agenda.py` | (신규) | 세 호출이 port 를 건너는 입력·초안(우리 말) |
| `src/heymoa/application/interfaces/meeting_analysis.py` | `MeetingGenerator` port | 4단계: 새 port `AgendaSummaryGenerator`(모델 세 호출) — 기존 port 를 넓히지 않는다. 7단계: application 이 부르는 port 는 `AgendaSummarizer`(안건 요약 한 번) 하나가 되고, 모델 세 호출의 모양은 그래프 쪽으로 옮긴다 |
| `src/heymoa/infrastructure/agent/analysis/agenda_graph.py` | (신규, 7단계) | `LangGraphAgendaSummarizer`. 경계 → 해석(Send)·종합 → 조립 그래프. 노드는 application 함수만 부른다 |
| `src/heymoa/application/services/meeting_generation.py` | 영역을 RELATIONS → EVALUATION → SUMMARY 순으로 돈다 | 새 경로가 켜지면 SUMMARY 를 그 경로로. 관계 해석 OFF 면 SUMMARY 를 RELATIONS 와 동시에 시작하고 결과만 영역 순서로 내보내며, RELATIONS 실패는 지금처럼 SUMMARY 를 같은 사유로 닫는다 |
| `src/heymoa/infrastructure/agent/analysis/agenda.py` | (신규) | 세 호출의 프롬프트 렌더·동적 enum 스키마·파싱·명제 번호 제거 |
| `src/heymoa/infrastructure/policies/prompts.yml` | 영역 프롬프트 폴백 | `meeting/agenda-segmentation`·`meeting/agenda-reading`·`meeting/decision-synthesis` 세 항목(exp 프롬프트 옮김) |
| `src/heymoa/infrastructure/container/lanes.py` | `build_meeting_analysis` | 스위치에 따라 새 generator 와 경로를 꽂는다 |
| `src/heymoa/infrastructure/observability/meeting_analysis.py` | 영역 결과 지표 | 안건 요약의 단계별 대체 사유와 결론이 갈린 안건 수를 로그·지표로 그린다 |
| `benchmarks/meeting/run.py` | 제품 조립으로 영역을 돈다 | 설정으로 새 경로를 켤 수 있게 해 exp 시제품 대신 제품 코드로 잰다 |
| `tests/unit/application/meeting_analysis/…` | 기존 요약 테스트와 가짜 generator(`test_generation.py`) | 새 서비스 불변식·실패 주입·동시 실행 테스트, 새 port 의 가짜 |

배치는 `harness/current/rules/writing-code.md` 의 표를 따른다: 경계 병합·분할은 정책 값을 읽는 순서라 application, 프롬프트·스키마는 모델에게 편한 형식이라 infrastructure, 안건은 경계를 넘는 우리 말이라 기존 `MeetingCluster` 를 그대로 쓴다(새 DTO 를 만들지 않는다).

## 순서

```mermaid
flowchart LR
    S1["1 정책·스위치"] --> S2["2 안건 나누기"]
    S1 --> S3["3 단위 병렬 실행기"]
    S1 --> S4["4 port·모델 어댑터"]
    S2 --> S5["5 안건 요약 조립"]
    S3 --> S5
    S4 --> S5
    S5 --> S6["6 영역 실행에 꽂기<br/>관계 OFF 는 RELATIONS 와 동시"]
    S6 --> S6G["7 안건 요약을<br/>LangGraph 서브그래프로"]
    S6G --> S7["8 벤치마크로 제품 코드 재기"]
    S7 --> G["마지막 관문<br/>검사 넷 · 짝 검사 · 운영 모델 시간"]
```

2·3·4 는 서로 기대지 않아 순서를 바꿔도 된다. 5 부터는 앞 단계가 모두 있어야 한다.

### 1. 안건 요약 정책과 스위치

- 바꾸는 것: `meeting_analysis.py` 정책, `meeting-analysis.yml` 절(exp 채택값: 짧은 구간 하한 3, 안건 상한 12, 동시 실행 16, 종합 병렬, 단위 시간 상한 60초), `settings.py` 두 스위치
- 검증: `uv run pytest -q tests/unit/infrastructure/policies tests/unit/infrastructure/config -n 4 -m "not eval and not integration and not e2e and not benchmark"`
- 되돌리기: 이 커밋만 revert

### 2. 안건 나누기 서비스

- 바꾸는 것: `meeting_agendas.py` 와 단위 테스트(짧은 구간 병합, 상한 분할, 관계 ON 안쪽 관계, 빈 회의, 모델 경계 실패 대체)
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis/test_meeting_agendas.py`
- 되돌리기: 신규 파일이라 revert 로 원상복구

### 3. 단위 병렬 실행기

- 바꾸는 것: `meeting_units.py` 와 테스트(동시 실행 상한, 단위 시간 초과 → 대체 값·사유, 취소 전파)
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis/test_meeting_units.py`
- 되돌리기: 신규 파일

### 4. port 와 모델 어댑터

- 바꾸는 것: `AgendaSummaryGenerator` port, `infrastructure/agent/analysis/agenda.py`, `prompts.yml` 세 항목
- 검증: `uv run pytest -q tests/unit/infrastructure/agent -k agenda` 와 `tests/unit/infrastructure/agent/test_output_schemas.py`(strict 스키마)
- 되돌리기: port 에 부르는 곳이 아직 없어 revert 로 원상복구

### 5. 안건 요약 조립

- 바꾸는 것: `meeting_agenda_summary.py` 와 테스트(`SummaryResult` 불변식 통과, 종합 근거 → 안건 순번, 해석·종합·경계 실패 대체, 명제 번호·대체 주어·내부 용어 제거, 도입 후보를 합의 신호로 고르고 한 사람 낭독 구간·회의 진행 결정을 빼기, 미결을 적기 전에 회의 전체에서 답한 명제 찾기, 안건 조각 사이 결론 충돌 검사)
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis -k agenda`
- 되돌리기: 부르는 곳이 아직 없다

### 6. 영역 실행에 꽂기

- 바꾸는 것: `meeting_generation.py`(경로 선택, OFF 경로 동시 시작·순서 보존·RELATIONS 실패 전파), `lanes.py` 조립
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis tests/unit/infrastructure/container -n 4 -m "not eval and not integration and not e2e and not benchmark"`, 그리고 짝 검사 `uv run pytest -m "pair and not eval"`(server 검증 통과 확인)
- 되돌리기: 스위치 기본값 꺼짐이라 배포돼도 동작이 같다. 커밋 revert 로 원상복구

### 7. 안건 요약을 LangGraph 서브그래프로

- 근거: 호출이 여럿이거나 병렬·분기·사람 대기가 있는 흐름은 LangGraph 그래프로 짠다는 사용자 결정([ADR](../../decisions/2026-10-01-dag-flows-use-langgraph.md))
- 바꾸는 것: `infrastructure/agent/analysis/agenda_graph.py`(경계 → 해석 Send·종합 → 조립, 동시 실행 상한은 run config `max_concurrency`), application port `AgendaSummarizer`, `meeting_agenda_summary.py`·`meeting_agenda_readings.py` 를 노드가 부르는 순수 함수로, `meeting_units.py` 와 그 테스트 삭제(동시 상한·단위 시간 초과 → 대체·사유·취소 전파는 그래프 테스트로 옮긴다), `AgendaRoute`·`lanes.py` 조립, `docs/design/agent-graphs.md`
- 검증: 검사 넷 전체와 짝 검사(스위치 꺼짐·안건 경로 켬)
- 되돌리기: 커밋 revert 로 6단계 상태
- 추가(짝 검사 뒤 사용자 지시 "터지지 않는 구조"): 모델 출력의 틀린 항목은 그 항목만 버린다 — 근거 칸 `minItems` 를 빼고, 범위 밖 경계·근거 번호와 근거가 빈 문장을 하나씩 버리고 단계별 버린 수를 관측한다. 남는 것이 없을 때만 지금처럼 단위를 대체로 채운다

### 8. 벤치마크로 제품 코드 재기와 결과물 펼쳐 보기

- 바꾸는 것: `benchmarks/meeting/run.py` 가 새 경로를 켤 수 있게. exp 의 AMI·우리 회의 정의를 제품 경로로 한 회차씩(구독 모델), 품질은 요약 손실 판정으로 exp 최종 조합과 같은지 본다. **결과물을 사람이 읽는 모양으로 펼친다**: exp 의 렌더러(`benchmarks/meeting_modules/render.py`)를 제품 결과(`SummaryResult`)도 읽게 옮기고, 표시 검사(명제 번호·대체 주어·내부 용어·자투리 단락·결론과 미결 모순·같은 대상 결론 둘·lead 상한)를 모든 회의에 돌린다. **결과물 전수 검토**: AMI 20회의(두 경로)와 우리 회의 15회의를 다섯 비즈니스 목표(논의·결정·할 일·미결·읽기)로 원문 대조해 읽고, 문제마다 입력 기원을 가른다. exp 의 검토 기록(`validate/content-review/`)이 기준선이다. 작은·중간·큰 회의 하나씩은 구현자가 직접 읽는다. 발견은 `docs/issues/APP-603-agenda-summary/review.md` 에 적는다
- 도입 후보 합의 신호 거르기는 실험으로 검증하지 않은 규칙이라 정책 값으로 켠 것과 끈 것을 같은 회차에서 맞대고, 도입 결정 손실과 표시 검사를 비교한다
- 검증: `uv run pytest -q -m "benchmark and not eval" tests/unit/benchmarks`, AMI·우리 회의 한 회차 실행, 표시 검사 전부 0(lead 상한 초과 0), 전수 검토에서 요약 단계가 만든 문제가 exp 기준선(우리 회의 31건·AMI 새 구조만 10건) 이하이고 현행 경로보다 많지 않다, 발견이 review.md 에 있다
- 되돌리기: 벤치마크 코드만
- 실행 기록(10-01): 렌더러·표시 검사·전수 검토는 커밋하지 않는 실행기(`validate/app603-product/driver/`)로 AMI 20·우리 회의 15 를 켬·끔 네 회차 돌려 마쳤다. 전체 손실은 두 조건 모두 5%p 비열등, 표시 검사 넷 0, 거르기는 실제 할 일을 버려 기본 끔. 렌더러를 `benchmarks/` 로 옮기는 것은 APP-781(내용 갈래)이 같은 결과물을 다시 잴 때 한다

## 마지막 관문

6~8 단계가 끝난 뒤 검사 넷 전문(`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`)과 짝 검사를 한 번 통째로 돌린다. 그리고 **운영 모델(게이트웨이)로 AMI 20회의와 우리 회의 15회의 한 회차**를 돌려 Summary 시간 p95 가 1분 안팎인지 잰다. 같은 실행의 결과물을 다시 펼쳐 표시 검사와 세 회의 직접 읽기를 한 번 더 한다 — 운영 모델은 구독 모델과 문체·길이가 달라 표시 문제가 새로 날 수 있다. **지표가 통과해도 펼쳐 본 결과물에 문제가 있으면 관문을 통과하지 않는다.** 넘으면 정책의 동시 실행 수부터 조정하고 다시 잰다. 이 레포는 PR 을 쓰므로 CI 가 한 번 더 막지만, 운영 모델 시간과 짝 검사는 CI 가 돌리지 않으므로 여기서 잰다.

## 안 하는 것

- 실시간 lane 명제 분류(DECISION 을 팀 합의로 좁히기·진행 잡음·담당 대체 주어) — 전수 검토 문제의 약 70% 원천, APP-600 후속 이슈로 먼저 하기를 권한다
- 관계 lane(RELATIONS)의 명제 폭발 대응 — APP-601
- 회의 사이 선·명제 운명·프로젝트 줄기 — 독립 정답을 세운 뒤 별도 이슈
- coverage·claim 근거·안건 객체 같은 새 필드 — APP-606 뒤 2단계
- exp 시제품 코드(`benchmarks/meeting_modules/`)의 정리 — 실험 브랜치에 남긴다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
