# 평가 지표·예산과 비교 보고 — 구현 순서

- 이슈: [APP-561](https://linear.app/minswon/issue/APP-561)
- spec: docs `docs/app-561/evaluation-comparison:projects/PRO-46-제품-AI-코드-기반-실험-체계-통합/spec/APP-561/spec.md` @ `f765015`
- 프로젝트 브랜치: `pro-46/제품-AI-코드-기반-실험-체계-통합` ← `dev`
- APP 브랜치: `feat/app-561/evaluation-comparison` ← `pro-46/제품-AI-코드-기반-실험-체계-통합`
- 병합: APP → PRO는 squash(PR 없이 `merge-worktree.sh`, 검사 넷과 피어 리뷰 뒤). PRO → dev는 rebase(PRO-46의 마지막 이슈라 이것이 들어온 뒤 한 번, PR)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 서비스 간 계약을 건드리지 않는다. 게이트웨이 요청·응답은 제품 코드가 만든 바이트를 transport에서 읽기만 하고, 토큰 이름의 정본은 `heymoa/infrastructure/llm/usage.py`의 `normalize`다. 채팅 서버 대역은 지금 `tests/evaluation/chatbot/harness.py`의 `context_transport`가 이미 `httpx.MockTransport`라 옮기기만 한다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec의 한국어 데이터 사실이 틀려서 store를 열어 고쳤다(`5668b8f` → `9f932de`, ③ 댓글). 이 기계의 dev 체크아웃 `datasets/store/`에서 `meetings-sessions-161`은 161세션 모두 본문이 있고, `server-items-1032` raw 1,032건은 전부 `origin=AI`·`state=PROPOSED`다. AMI 색인(`datasets/index/ami-meetings-171/meeting.jsonl`)은 요약이 있는 회의 142개, 할 일 306·결정 694·요약 문장 1,199다. 섹션 동시 호출은 `sections.yml`의 빈 `depends_on`, 출력 상한은 `live.yml`에만 있는 것을 확인했다. 해석 구간의 수치는 spec이 초기값이라 밝힌 것이고 이 이슈에서 재지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 마이그레이션 없음. `_gateway_problems`를 기대하는 테스트는 `tests/unit/benchmarks/experiment/test_preflight.py`의 둘(실시간·녹음 막음). transport 시그니처를 쓰는 곳은 `execute.py`·`test_transport.py`·`test_analysis_roundtrip.py`. `build_judge_model` 호출은 `chatbot/test_generation_quality.py`·`live_context/judge.py`이고 새 인자는 선택이라 그대로 둔다. 채팅 조립을 가져가는 곳은 `tests/evaluation/conftest.py`·`chatbot/rules.py`·`chatbot/test_generation_quality.py`·`chatbot/test_quality.py`·`tests/unit/evaluation/test_chatbot_search_hit_rule.py`·`scripts/run_chatbot_eval.py`·`scripts/register_datasets.py`(케이스 폴더). `chatbot/doubles.py`는 가져가는 곳이 0이고 `harness.py`의 사본이다. `benchmarks`는 import 계약상 `tests.factories.policies`의 `RENDERING`·`transport`를 못 쓰므로 `load_policies()`에서 직접 읽는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드·파일·케이스 위치만 바뀐다. 못 되돌리는 것은 유료 호출 비용이고, 돈이 처음 나가는 자리는 5단계다. 원장은 레포 밖 파일이라 커밋을 되돌려도 남는다 — 쓴 돈의 기록이라 의도한 것이다. 채팅 케이스 이동은 `git mv`라 되돌리면 경로가 돌아간다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷은 plan이 정한다. 원장 경로는 `$XDG_DATA_HOME/heymoa/benchmarks/ledger.jsonl`(없으면 `~/.local/share/…`)이고 `--ledger`로 바꾼다. 유료 플래그는 `--paid`. 보고서는 `python -m benchmarks report <기준선 폴더> <후보 폴더>`가 후보 폴더에 `report-<기준선 폴더명>.md`를 쓴다(`.gitignore`가 보고서를 추적한다고 적었다). 다중 턴 맥락은 `TurnRun.contexts` 누적을 그대로 주고, 판정자 입력이 판정자 모델 문맥을 넘으면 그 턴을 "맥락 초과" 결측으로 센다 — 새 상한 상수를 두지 않는다. 남은 둘은 실행으로 답한다. 실비 필드는 5단계 첫 녹음 실행에서 응답 사용량의 `cost`로 호출마다 오는 것을 확인했고, 사용자 결정으로 보고서 비용 지표의 정본이 됐다(spec `ccb8840`). judge 모델은 기존 `JUDGE_MODEL`(`google/gemini-2.5-flash`, 분류기와 다른 family)로 14단계 앵커 재현을 먼저 돌리고, 통과 못 하면 **멈추고 사용자에게 묻는다**. 실시간 참조 단위와 pro-34 재확인은 이 이슈에서 실행하지 않는 자리라 형식 단계에서 별개 지표로 둔다 |

## 구현하며 바뀐 것

아래 표와 단계는 처음 계획이다. 구현에서 달라진 것은 이 표가 정본이고 spec `b2e2da2` 에 반영했다.

| 계획 | 구현 | 왜 |
|---|---|---|
| 실시간 adapter 는 안 한다 | `LiveAdapter` 스모크(세션을 6줄씩 잘라 분류기 호출, 명제 누적 없음)와 `live-batch` 채점·CORRECT·RETRACT 삭제 주입 | 사용자가 모든 자리를 구현하라고 했다. 제품 cycle 루프 이동은 여전히 안 한다 |
| 판정자는 ragas `InstanceRubrics` | `with_structured_output(Judgment, method="function_calling")`, 지시는 한국어로 이 레포가 소유 | 영어 기본 지시가 한국어 산출을 못 갈랐다. 기존 실시간 판정자와 같은 배선이다 |
| 판정자 등급은 `Literal[1..5]` | `int` + 1~5 범위 | gemini-2.5-flash 가 정수 enum 도구 스키마에 빈 인자를 냈다(스모크 채점에서 18단위 전부 결측) |
| 대응 검증은 렌더 hash·파싱·검증 대조 | 적용한 정책·프롬프트를 배포 것과 비교해 "동작 같음·선언된 차이·선언 안 된 차이" | 조립 둘을 따로 돌리지 않고도 차이의 원인이 정책·프롬프트뿐이라 같은 판정을 낸다 |
| `build_judge_model` 은 `tests/evaluation/judges.py` 에 인자 추가 | `benchmarks/grading/client.py` 로 옮김 | import 계약상 `benchmarks → tests` 가 막힌다 |
| `build_models`·`build_prompts` 는 `conftest.py` 로 | `tests/evaluation/chatbot/deployed.py` | conftest 를 import 하지 않으려고 |
| 정의에 상한만 | `max_cases` 추가 | 1·2·4 케이스 스모크 |
| 주입 다섯 | 넷(근거 바꿔치기·담당 뒤바꿈·도구 인자 삭제·근거 밖 서술) + 실시간 하나. 결정 삭제·번복 전 문장은 사유와 함께 뺐다 | 반응을 잴 놓침률이 없고, 번복 전 문장 표시가 데이터셋에 없다 |
| 놓침률·도구 정확도·거절 오류율 계산 | 결측과 사유로 나온다 | 참조 대응 판정과 도구 기대값 비교가 이 이슈에 없다 |
| 14단계 기준선 전량 실행과 앵커 | 자리마다 케이스 1·2·4 스모크 녹음과 4케이스 채점·검증. 앵커 파일은 없다 | 사용자가 스모크 수까지로 마무리하라고 했다 |
| `validate.py` 가 qrels 를 이진으로 본다 → 등급 관련도 0~2 를 받게 | 바꾸지 않았다 | 전제가 틀렸다. `validate.py` 는 qrels 를 안 보고, 이관(`scripts/migration/store.py`)이 관련도를 이미 정수로 적어 0~2 를 받는다. 범위 검사는 검색 실행이 붙을 때 |
| 층 3 짝비교(승률·무승부·판정자 수) | 안 했다 | 프롬프트·모델을 바꾸는 비교 실험이 이 이슈에 없다. 보고서는 층 0~2 만 낸다 |
| 사용량을 못 읽은 호출은 결측으로만 센다 | 과금 실행이면 다음 요청을 막고 `stopped_by` 에 남긴다 | 못 읽은 호출은 잔액을 안 줄여, 이어지면 상한이 막지 못했다(tester) |
| `grade` 는 멈췄을 때만 exit 1 | 판정한 단위가 하나도 없어도 exit 1 | 스모크에서 18단위 전부 결측이 성공으로 끝났다(tester) |
| 정의 파일의 구간 참조, 통과 못 한 루브릭은 보고서에 "미검증" | 정의에 `bands`·`bands_reason`, 보고서 머리에 구간·바꾼 이유·판정자 검증 상태. `report --bands` 는 없앴다 | 구간을 명령 인자로 받으면 결과를 본 뒤 고를 수 있어 사전등록이 아니다 |
| 층 0 지연 p95 셋(실시간 cycle·분석 섹션·채팅 첫 토큰) | 셋 다 사유를 붙인 결측 | 채팅 첫 토큰은 녹음·실황 transport 가 응답 전체를 받은 뒤 SDK 에 넘겨 기록된 `first_token_ms` 가 생성 끝까지 밀린다(Codex 14회차). 분석 섹션·실시간 cycle 은 adapter 가 지연 표본을 남기지 않는다. 재려면 스트리밍 전달 시점을 보존하는 transport 와 adapter 계측이 필요하다 |

## 건드리는 것

### 예산

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/budget/pricing.py` | (신규) | 단가 스냅숏을 읽고 `GatewayUsage`를 USD로 환산한다. 파일 hash를 낸다. `cc263514`의 같은 파일이 출발점이다 |
| `benchmarks/budget/pricing-snapshot-<확인일>.yaml` | (신규) | 사람이 출처와 대조한 단가. 5단계에서 쓴다 |
| `benchmarks/budget/reading.py` | (신규) | 요청 본문의 모델과 응답의 사용량을 읽는다. `cc263514`의 SSE 판정(본문을 JSON으로 먼저 읽음)을 잇는다. 실비는 5단계에서 확인한 응답 사용량의 `cost`를 읽는다 |
| `benchmarks/budget/ledger.py` | (신규) | 기계 하나의 추가만 하는 jsonl 원장. 한 줄 쓰기(쓸 때마다 flush)와 실험 이름별 합. 거절하지 않는다. 걷어낸 `BudgetLedger`의 예약 구조는 가져오지 않는다 |
| `benchmarks/budget/meter.py` | (신규) | 요청 전 검사(단가표·잔액)와 응답 후 기록(원장 한 줄·집계·넘긴 액수). 제품과 판정자 자리를 가른다 |
| `benchmarks/cassette/transport.py` | `_RecordTransport`가 나가는 응답을 저장만 한다 | 요청 전에 meter 검사, 응답 뒤에 meter 기록. 재생은 사용량만 읽어 집계하고 과금으로 세지 않는다 |
| `benchmarks/experiment/definition.py` | 상한 필드가 없고 `Workflow`가 `analysis`·`live` | 정의에 실험 상한(USD)과 구간 파일 참조. `Workflow.CHAT` |
| `benchmarks/experiment/preflight.py` | `_gateway_problems`가 `record`·`live`를 통째로 막는다 | 상한·`--paid`·단가표(정책 call site와 판정자 모델) 검사로 바뀐다. `Workspace`에 `paid`와 원장 경로 |
| `benchmarks/experiment/manifest.py` | 토큰·비용·모델 설정 필드가 없다 | 호출 수·못 읽은 호출 수·토큰 다섯 종·call site별 모델·effort·provider·단가 파일 hash, 유료면 추정 USD·실비·상한·넘긴 액수(제품·판정자 분리). 재생의 비용 칸은 "과금 없음" |
| `benchmarks/experiment/execute.py` | 분석 전용 `_run_case`, 멈춤 사유는 취소뿐 | meter 조립, 잔액 소진 시 `stopped_by`, adapter 분기 |
| `benchmarks/cli.py` | `run` 하나 | `run`에 `--paid`·`--ledger`, 하위 명령 `grade`·`verify-judge`·`report` |

### 채팅 조립

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/chat/case.py` | (신규) ← `tests/evaluation/chatbot/loading.py` | `ChatCase`·`Turn`·`Stub`·`build_case`. 케이스 폴더는 인자로 받는다 |
| `benchmarks/chat/run.py` | (신규) ← `tests/evaluation/chatbot/harness.py` | `TurnRun`·`run_case`·서버와 provider 대역 transport·`FakeSearch`·`EvidenceCallback`. 모델 레지스트리·프롬프트 소스·콜백 팩토리를 **주입받는다** — pytest 게이트는 Langfuse 프롬프트를, 실험은 `StaticPrompts`와 `CassetteRegistry`를 넘긴다 |
| `benchmarks/chat/evidence.py` · `benchmarks/chat/metrics.py` | (신규) ← 같은 이름의 `tests/evaluation/chatbot/` 파일 | 그대로 옮긴다 |
| `tests/evaluation/chatbot/harness.py` · `loading.py` · `evidence.py` · `metrics.py` · `doubles.py` | 채팅 조립과 사본 | 지운다. `build_models`·`build_prompts`는 `tests/evaluation/conftest.py`로, `CHAT_CASES`·`CHAT_IDS`는 `benchmarks.chat.case`로 케이스 폴더를 넘겨 만든다 |
| `tests/evaluation/chatbot/cases/*.json` | 합성 채팅 케이스 11개 | `git mv` → `datasets/samples/chatbot-golden-11/`. 카드 `datasets/cards/chatbot-golden-11.yaml` 신규 |
| `tests/evaluation/conftest.py` · `chatbot/rules.py` · `chatbot/test_generation_quality.py` · `chatbot/test_quality.py` · `tests/unit/evaluation/test_chatbot_search_hit_rule.py` · `scripts/run_chatbot_eval.py` · `scripts/register_datasets.py` | `tests.evaluation.chatbot.harness`·`loading`을 가져간다 | `benchmarks.chat`에서 가져가고 케이스 경로를 `datasets/samples/chatbot-golden-11`로 |

### 실행 자리

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/experiment/adapters.py` | (신규) | `Workflow`마다 케이스 하나를 돌려 산출·근거·사용량 한 줄을 내는 adapter. 분석은 `execute.py`의 `_run_case`를 옮기고, 채팅은 `benchmarks.chat.run`을 부른다. `experiment/` 직속 파일이 여덟이 되므로 대응 검증은 이 폴더에 두지 않는다 |
| `benchmarks/correspondence.py` | (신규) | 같은 케이스를 제품 조립(`container()` 경로의 builder)과 adapter 조립으로 replay에서 돌려 렌더 hash·파싱·검증을 대조하고, 선언 안 된 차이를 manifest에 적는다 |
| `benchmarks/datasets/references.py` | (신규) | 색인의 `abstract`·`actions`·`decisions`를 세션별 참조 항목으로 읽는다. 섹션 대응은 `overview`↔`abstract`, `action_items`↔`actions`, `decisions`↔`decisions` |
| `benchmarks/experiment/examples/` | `analysis-baseline.yaml`·`analysis-prompt.yaml` | `analysis-ami-baseline.yaml`·`analysis-ko-baseline.yaml`·`chat-baseline.yaml` 추가 |

### 채점과 보고

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/grading/rubric.py` | (신규) | 등급 1~5·고칠 곳 태그·판정 단위·앵커 모델. 판정자 출력 스키마 |
| `benchmarks/grading/rubrics/*.yaml` | (신규) | 자리 여섯(회의 분석 항목·채팅 턴·실시간 배치·관계·평가 관찰·프로젝트 변경)의 한국어 등급표와 결측 사유. 실시간은 층 A 사유 다섯을 든다 |
| `benchmarks/grading/judge.py` | (신규) | 루브릭·케이스 맥락·앵커로 판정 프롬프트를 렌더하고 ragas `InstanceRubrics`로 부른다. 판정자 클라이언트는 meter transport를 지나고 카세트를 안 쓴다 |
| `benchmarks/grading/grades.py` | (신규) | `grades.jsonl` 쓰기·읽기 |
| `benchmarks/grading/verification.py` · `injections.py` | (신규) | 앵커 재현·회귀 주입·잡음 바닥. 주입은 이 이슈에서 실행하는 자리 것만 구현한다(근거 바꿔치기·담당 뒤바꿈·결정 삭제·번복 전 문장·도구 인자 삭제). CORRECT·RETRACT 삭제는 실시간 실행이 붙을 때 |
| `tests/evaluation/judges.py` | `build_judge_model`이 http 클라이언트를 안 받는다 | 선택 인자 `http_async_client`. 기존 호출은 그대로 |
| `benchmarks/report/metrics.py` | (신규) | 지표 정의(계산식·단위·유효·결측 사유·표본 언어). 결측을 0으로 세지 않는다. 비용 지표는 실비 합이고, 실비가 안 온 호출만 추정으로 채워 그 수를 붙인다 |
| `benchmarks/report/bands-initial.yaml` | (신규) | spec의 초기 구간. 정의 파일이 이것을 사전등록으로 참조한다 |
| `benchmarks/report/compare.py` · `render.py` | (신규) | 결과 폴더 둘(manifest·records·grades)만 읽어 층 0~3 표, 구간 판정·표본 부족·미해석·실행 안 한 자리 행을 만든다 |
| `benchmarks/datasets/validate.py` | qrels를 이진으로 본다 | 등급 관련도 0~2를 받는다 |

**앵커 본문의 자리.** 앵커는 산출 텍스트라 데이터셋 본문과 같은 규칙을 따른다. 재배포 가능한 데이터셋(AMI·합성 채팅)은 `datasets/index/<이름>/anchors.jsonl`(추적), 재배포 불가인 `meetings-sessions-161`은 `datasets/store/<이름>/anchors.jsonl`(추적 안 함)에 두고 색인에 지문만 남긴다.

### 문서

| 파일 | 무엇으로 바뀌나 |
|---|---|
| `docs/design/experiments.md` | 모드 표(유료 실행 풀림), 예산·원장, 채점·검증, 보고서 절. "아직 없는 것"을 고친다 |
| `datasets/README.md` | 채팅 카드, qrels 등급 관련도, 앵커 파일 자리 |
| `tests/evaluation/README.md` | 채팅 조립 위치 한 줄 |

## 순서

```mermaid
flowchart LR
    A["1 단가·사용량 읽기"] --> B["2 원장·계측"]
    B --> C["3 transport·manifest"]
    C --> D["4 띄우기 전 검사·--paid"]
    D --> E["5 단가 대조·첫 record<br/>(돈이 나감)"]
    F["6 채팅 조립 이동"] --> G["7 adapter 분기·채팅 실험"]
    D --> G
    G --> H["8 대응 검증"]
    G --> I["9 AMI 참조·분석 기준선 정의"]
    D --> J["10 등급 틀·루브릭·판정자"]
    J --> K["11 지표 정의·구간"]
    K --> L["12 비교 보고서"]
    J --> M["13 judge 검증 코드"]
    E --> N["14 유료 기준선·judge 검증 실행<br/>(돈이 나감)"]
    H --> N
    I --> N
    L --> N
    M --> N
    N --> O["15 문서"]
```

### 1. 단가 환산과 사용량 읽기

- 바꾸는 것: `benchmarks/budget/pricing.py`·`reading.py`와 단위 테스트. 환산은 캐시 읽기·쓰기를 입력과 따로 센다. 단가표에 없는 모델은 0이 아니라 오류다. SSE는 마지막 사용량, 본문에 `data:`가 실린 JSON 응답을 SSE로 오판하지 않는다. 단가 스냅숏 파일은 커밋하지 않고 테스트가 임시 폴더에 쓴 단가표를 읽는다 — 대조하지 않은 값이 레포에 들어가지 않게 5단계에서 쓴다
- 검증: `uv run pytest tests/unit/benchmarks/budget -q && uv run mypy benchmarks/budget`
- 되돌리기: 새 파일뿐이라 revert로 원상복구

### 2. 원장과 계측

- 바꾸는 것: `benchmarks/budget/ledger.py`·`meter.py`와 단위 테스트. 테스트가 걷어낸 결함 셋을 이름으로 막는다 — 같은 이름으로 다시 만든 meter가 원장 합에서 잔액을 받는다, 상한을 넘긴 기록을 원장이 거절하지 않고 넘긴 액수가 남는다, 단가표에 없는 모델은 요청 전 검사에서 걸린다. 줄을 쓸 때마다 flush해서 프로세스가 끊겨도 앞 줄이 남는 것도 본다
- 검증: `uv run pytest tests/unit/benchmarks/budget -q`
- 되돌리기: 새 파일뿐

### 3. transport에 계측을 잇고 manifest를 채움

- 바꾸는 것: `cassette/transport.py`(요청 전 검사·응답 뒤 기록), `experiment/manifest.py`(필드), `experiment/execute.py`(meter 조립·잔액 소진 시 `stopped_by`·재생의 "과금 없음"). `test_transport.py`·`test_analysis_roundtrip.py`의 목 게이트웨이 사용량(`input_tokens`·`cached_tokens`)으로 manifest 토큰이 채워지고, 잔액을 작게 준 녹음이 두 번째 요청을 안 내는지 본다
- 검증: `uv run pytest tests/unit/benchmarks -q`
- 되돌리기: revert. 아직 유료 모드는 4단계 전까지 막혀 있다

### 4. 띄우기 전 검사와 유료 플래그

- 바꾸는 것: `preflight.py`의 `_gateway_problems`를 상한·`paid`·단가표 검사로 바꾸고, `definition.py`에 상한, `cli.py`에 `--paid`·`--ledger`. `test_preflight.py`의 두 테스트를 "상한이나 `--paid`가 없으면 막는다", "단가표에 없는 모델은 막는다", "둘 다 있으면 띄운다"로 바꾼다
- 검증: `uv run pytest tests/unit/benchmarks/experiment -q`, 그리고 `uv run python -m benchmarks run benchmarks/experiment/examples/analysis-baseline.yaml --mode record`가 `--paid` 없이 exit 2
- 되돌리기: revert하면 다시 통째로 막힌다

### 5. 단가 대조와 첫 녹음 실행

**돈이 처음 나가는 단계다. 사람이 단가를 대조하고 상한을 정한 뒤에만 한다.**

- 바꾸는 것: 걷어낸 스냅숏(`cc263514`의 `pricing-snapshot-2026-08-26.yaml`)을 출발점으로, `openai/gpt-5.6-luna`·`google/gemini-2.5-flash`의 단가를 출처와 대조해 확인일 이름으로 새 파일을 쓴다. `synthetic-meetings-2`를 작은 상한으로 `record`한다
- 검증:
  - `command cp -f ../../.env .env` 뒤 `LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= uv run python -m benchmarks run benchmarks/experiment/examples/analysis-baseline.yaml --mode record --paid`
  - manifest에 토큰 다섯 종·추정 USD·단가 hash·call site 설정이 있고, 원장 줄의 합이 manifest의 추정 USD와 같다
  - 같은 정의를 `--mode replay`로 돌려 `records.jsonl`이 바이트까지 같다
  - 원시 응답에 실비 필드가 있는지 적는다(spec 열린 질문). 있으면 `reading.py`가 그 필드를 읽고 manifest·원장의 실비 칸을 채우게 하고 테스트를 더한다. 없으면 실비 칸은 결측으로 두고 그 사실을 `docs/design/experiments.md`에 적는다
- 되돌리기: 코드는 스냅숏 파일 하나. 쓴 비용은 되돌릴 수 없고 원장에 남는다. 결과 폴더는 커밋하지 않는다

### 6. 채팅 조립 이동

- 바꾸는 것: `benchmarks/chat/` 넷을 만들고 `tests/evaluation/chatbot/` 조립 다섯을 지운다. 케이스를 `git mv`하고 카드를 쓴다. 가져가는 곳 일곱의 import와 경로를 바꾼다. `run_case`는 모델·프롬프트·콜백 팩토리를 인자로 받는다
- 검증:
  - `uv run lint-imports --cache-dir .cache/import-linter && uv run pytest tests/unit -q`
  - **옮기기 전과 후의 채팅 게이트가 같아야 한다.** base 커밋 worktree와 이 단계 커밋에서 각각 `LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= uv run pytest tests/evaluation/chatbot/test_quality.py -m "eval and not integration"`을 돌려 통과·실패 목록을 대조한다. 과금되고 모델 답이 매번 달라 목록이 흔들릴 수 있다 — 다르면 실패한 케이스만 다시 돌려 흔들림인지 조립 차이인지 가른다
- 되돌리기: revert하면 파일과 케이스 경로가 돌아간다

### 7. adapter 분기와 채팅 실험

- 바꾸는 것: `experiment/adapters.py`, `Workflow.CHAT`, `preflight.py`의 `_workflow_problems`가 채팅을 허용, `examples/chat-baseline.yaml`. 채팅 목 게이트웨이 왕복 테스트를 분석 것과 같은 모양으로 더한다
- 검증: `uv run pytest tests/unit/benchmarks -q`
- 되돌리기: revert

### 8. 제품 경로 대응 검증

- 바꾸는 것: `benchmarks/correspondence.py`. 분석과 채팅에서 제품 조립과 adapter 조립의 렌더 hash·파싱·검증을 대조하고, 조건별 덮어쓰기로 선언한 차이만 허용한다
- 검증: `uv run pytest tests/unit/benchmarks -q` — 같은 조립이면 차이 0, 프롬프트 하나를 바꾼 조건을 선언 없이 주면 "동작 같음"을 잃는 테스트
- 되돌리기: 새 파일과 manifest 필드 하나

### 9. AMI 참조 항목과 회의 분석 기준선 정의

- 바꾸는 것: `benchmarks/datasets/references.py`, `examples/analysis-ami-baseline.yaml`·`analysis-ko-baseline.yaml`
- 검증: `uv run pytest tests/unit/benchmarks/datasets -q`(요약 없는 회의는 참조 0건으로 결측), 그리고 이 worktree에 `command cp -a ../../datasets/store datasets/`를 한 뒤 두 정의가 `--mode replay`에서 "재생할 카세트가 없습니다" 외의 문제 없이 띄우기 전 검사를 지나는지
- 되돌리기: revert

### 10. 등급 틀·루브릭·판정자

- 바꾸는 것: `benchmarks/grading/rubric.py`·`rubrics/*.yaml`(자리 여섯)·`judge.py`·`grades.py`, `tests/evaluation/judges.py`의 선택 인자, `cli.py`의 `grade`. 판정자는 meter transport를 지나고 `--paid`와 상한이 있어야 뜬다. ragas `InstanceRubrics`는 `ragas.metrics.collections` 경로를 쓴다(0.4.3에서 옛 경로는 경고)
- 검증: `uv run pytest tests/unit/benchmarks/grading -q` — 목 판정자 게이트웨이로 등급·태그가 `grades.jsonl`에 남고, 판정자 사용량이 원장의 판정자 열로 가는지. `uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: revert

### 11. 지표 정의와 구간

- 바꾸는 것: `benchmarks/report/metrics.py`·`bands-initial.yaml`, 정의 파일의 구간 참조
- 검증: `uv run pytest tests/unit/benchmarks/report -q` — 유효 범위 밖 케이스가 분모에서 빠지고 결측 사유로 세지는지, `MINIMUM_SAMPLES` 아래가 "표본 부족"인지, 참조 없는 한국어 실험의 놓침률이 "참조 없음"인지, 케이스당 비용이 실비 합이고 실비가 안 온 호출만 추정으로 채워 그 수가 붙는지
- 되돌리기: revert

### 12. 비교 보고서

- 바꾸는 것: `benchmarks/report/compare.py`·`render.py`, `cli.py`의 `report`, `validate.py`의 qrels 등급 관련도
- 검증: `uv run pytest tests/unit/benchmarks/report -q` — 같은 폴더 둘로 두 번 만든 보고서가 바이트까지 같다, 주의 구간에 해석이 없으면 "미해석", replay와 record 폴더를 같은 표에 넣으면 거절, 실시간·관계·평가·프로젝트 분석·검색 행이 "실행 안 함"과 사유로 나온다, 모델 호출이 0
- 되돌리기: revert

### 13. judge 검증 코드

- 바꾸는 것: `benchmarks/grading/verification.py`·`injections.py`, `cli.py`의 `verify-judge`. 앵커 재현을 통과 못 한 루브릭은 `grade`가 쓰지 않고 보고서에 "미검증"
- 검증: `uv run pytest tests/unit/benchmarks/grading -q` — 목 판정자로 앵커 재현 실패가 루브릭을 배제하는지, 주입이 기준선 산출의 해당 필드만 바꾸는지
- 되돌리기: revert

### 14. 유료 기준선과 judge 검증 실행

**돈이 나가는 단계다. 실험마다 상한을 사람이 정한다.** 결과는 CLAUDE.md의 실험 규칙대로 `exp/<실험-이름>` 브랜치에 정의와 manifest만 남기고, 이 APP 브랜치에는 앵커 파일(재배포 가능한 것)만 커밋한다.

- 바꾸는 것:
  - `analysis-ami-baseline`·`analysis-ko-baseline`·`chat-baseline`을 `record --paid`로 돌린다
  - 산출에서 등급별 앵커를 골라 앵커 파일에 넣는다
  - `verify-judge --paid`로 앵커 재현·회귀 주입·잡음 바닥을 돌린다
  - 앵커 재현을 통과한 루브릭으로 `grade --paid`
  - 기준선을 두 번 채점한 폴더로 `report`를 만든다
- 검증:
  - manifest에 판정자 비용이 제품 비용과 따로 있다
  - 보고서 지표마다 표본 언어가 붙는다
  - AMI 실험은 놓침률 값이 있고 한국어 실험은 "참조 없음"이다
  - 회귀 주입 표에 지표별 "반응 / 못 잡음"이 있다
  - **앵커 재현을 `google/gemini-2.5-flash`가 통과 못 하면 여기서 멈추고 judge 모델을 사용자에게 묻는다**
- 되돌리기: 비용은 못 되돌린다. 앵커 파일은 revert

### 15. 문서

- 바꾸는 것: `docs/design/experiments.md`·`datasets/README.md`·`tests/evaluation/README.md`
- 검증: 문서의 명령을 그대로 복사해 `--help`와 exit 코드가 적힌 대로인지 본다(`uv run python -m benchmarks run --help`, `report --help`)
- 되돌리기: revert

## 마지막 관문

`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

두 번 돈다. 13단계 뒤 한 번은 유료 실행 전에 코드가 서 있는지 보는 것이고, 15단계 뒤 한 번이 병합 전 판정이다. APP → PRO는 PR 없이 합치므로 CI가 이 브랜치를 보지 않는다 — **PRO에 들어가기 전의 관문은 이것 하나다.** CI는 PRO → dev PR에서 처음 돈다.

`pytest`에 `-m`을 붙이지 않는다. 붙이면 `addopts`의 `not eval`이 풀려 과금되는 eval이 같이 돈다. 6단계와 14단계의 과금 실행은 관문이 아니라 단계 검증이다.

`tests/unit/presentation/test_contract.py`의 실패 둘은 dev에도 있는 것이라(APP-559 ⑤ 댓글) 이 브랜치 판정에 세지 않는다. 그 외 실패가 하나라도 있으면 병합하지 않는다.

## 안 하는 것

- 실시간 adapter와 `tests/replay/` 이동, 실시간·관계·평가·프로젝트 분석의 실행과 케이스. 등급표와 형식까지만
- 벡터 저장·실물 인덱스·검색 실행
- 한국어 사람 참조 항목 만들기, 한국어 store를 다른 기계에 세우는 길
- 기계 전체 승인 총액
- 기존 `tests/evaluation`의 ragas 옛 import 경로 정리. 경고만 나고 이 이슈의 판정과 무관하다
- `_judge_contract`·`_quality`를 옮기거나 실시간 게이트를 바꾸는 것
- Langfuse 스코어 sink와 데이터셋 등록 방식 변경. `register_datasets.py`는 케이스 경로만 바꾼다
- 실험 결과 폴더를 이 APP 브랜치에 커밋하는 것
