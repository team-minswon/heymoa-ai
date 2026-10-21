# 실시간 안건·관계 호출 프롬프트 캐시 복구 — 구현 순서

- 이슈: [APP-1322](https://linear.app/minswon/issue/APP-1322)
- spec: docs `docs/app-1322/live-prompt-cache:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1322/spec.md` @ `4ba828c`
- 프로젝트 브랜치: 없음 (사용자 결정: fix 단독 이슈라 프로젝트 브랜치를 거치지 않는다)
- APP 브랜치: `fix/app-1322/live-prompt-cache` ← `dev`
- 병합: APP → `dev` PR, squash. 마지막 관문과 피어 리뷰를 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 바뀌는 것은 모델에 보내는 출력 스키마와 `prompt_cache_key`뿐이고, server로 가는 안건 PUT·관계 적용 형식은 `SettleAnswerDto`·`RelateAnswerDto`를 거쳐 그대로다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 적중률·입력 비용은 Grafana `heymoa_model_tokens_total` 7일 값을 이 세션에서 직접 조회했다. 캐시 쓰기 1.25배와 키 전달은 2026-10-22 OpenRouter → openai `gpt-6-luna` 호출로 확인했다(첫 호출 쓰기 2,793, 두 번째 읽기 2,778) |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 스키마 생성: `settle_output`은 `settler.py`만, `relate_output`은 `relate_call.py`만 부른다. settler 생성: `container/live_lanes.py:141-142`(회의 중·마무리), `container/analysis_lanes.py:156`(회의 뒤 최종), `benchmarks/meeting/run.py:113`, 테스트 `agendas/test_settler.py`·`meeting_analysis/test_call_limit.py`·`test_settlement_sdk.py`·`test_summary_capacity_sdk.py`. linker 생성: `live_lanes.py:151`, `live/test_relate_call.py`. `cache_key`·`bind_structured_output` 사용처: `live/graph.py:176`, `live/precision.py:66`, `live/model_io/invoke.py:103`, `live/test_invoke.py`. 스키마 단위 테스트 `agent/test_output_schemas.py`. 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 저장 데이터·계약이 바뀌지 않아 커밋 revert로 끝난다. 키 형식은 live 호출이 지금과 같은 문자열을 내도록 유지하므로 live 캐시 회계도 끊기지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 품질 판정은 운영 관측(없는 번호 지표)으로 정했다(사용자, spec `787b12a`에 반영). 새 카운터는 기동 때 0으로 등록해 `increase()`가 첫 건부터 세게 한다(사용자) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/llm/prompt_cache.py` | (신규) | `cache_key`·`MAX_CACHE_KEY`를 `live/model_io/invoke.py`에서 옮겨 온다. 안건 settler(`agent/agendas`)가 live lane 내부를 import 하지 않도록 공용 `llm/`에 둔다. `cache_key`의 마지막 인자는 `Tsid` 대신 문자열 범위(노트 id 또는 실행 id)를 받고, `live-` 접두사는 `call` 인자로 옮긴다 |
| `src/heymoa/infrastructure/agent/live/model_io/invoke.py` | `cache_key`·`MAX_CACHE_KEY`·`bind_structured_output`·`invoke_json` | `bind_structured_output`·`invoke_json`만 남는다. `bind_structured_output`은 `strict=True`를 고정으로 걸어 옮기지 않는다 — 안건·관계는 strict 없이 돌고 있어 옮겨 쓰면 동작이 바뀐다. 두 호출은 지금처럼 `with_structured_output`에 `prompt_cache_key=`만 더한다 |
| `src/heymoa/infrastructure/agent/live/graph.py`, `live/precision.py` | `cache_key("context"…, note_id)` | `cache_key("live-context"…, note_id.to_string())`처럼 호출. 만들어지는 키 문자열은 지금과 같다 |
| `src/heymoa/infrastructure/agent/agendas/model_io.py` | `settle_output(count)`가 `P1..Pn` enum을 만든다 | `p`가 문자열인 고정 `SettleOutput`. `settle_output`을 지우고 `SettleOutput`을 바로 쓴다. enum이 하던 검사는 `SettleOutput.has_unknown_proposals`로 옮겨, 없는 번호가 섞인 답은 지금처럼 통째로 버리고 다시 부른다 |
| `src/heymoa/infrastructure/agent/agendas/settler.py` | `with_structured_output` 직접 호출, 키 없음 | 생성자에 호출 지점 이름과 없는 번호 카운터를 받는다. `with_structured_output(..., prompt_cache_key=cache_key(호출 지점, configured_model_version(spec), prompt.version, run_key))`. 없는 번호로 버린 답을 카운터에 알린다 |
| `src/heymoa/infrastructure/agent/live/link/relate_checks.py` | `relate_output(numbers)`가 `"1".."n"` enum을 만든다 | `number`가 문자열인 고정 `RelateChecks`. `relate_output`을 지운다. 후보 목록 개수에는 고정 상한이 없다(spec `05bf62f`에서 정정). enum이 하던 검사는 `RelateChecks.has_unknown_numbers`로 옮겨 답 전체 재호출을 유지한다 |
| `src/heymoa/infrastructure/agent/live/link/relate_call.py` | 위와 같음 | 고정 `RelateChecks`를 쓰고, 키는 `cache_key("live-relate", …, run_key)`. 호출 지점이 하나라 이름은 모듈 상수. 카운터는 4단계에서 생성자로 받는다 |
| `src/heymoa/infrastructure/observability/model_references.py` | (신규) | 카운터 `heymoa.model.unknown_reference`(없는 번호로 버린 답 수), 라벨 `call`. 생성할 때 받은 호출 지점마다 `add(0)`으로 계열을 먼저 만든다(`chat_turns.py`·`queue_consumer.py`와 같은 방식) |
| `src/heymoa/infrastructure/container/live_lanes.py`, `analysis_lanes.py` | settler 둘·linker 하나, settler 하나 생성 | settler 호출 지점 이름(`live-agenda`·`live-agenda-close`·`agenda-final`)과 카운터 하나를 넘긴다 |
| `benchmarks/meeting/run.py` | settler 생성 | 새 생성자 인자에 맞춘다. 실험 결과에 영향은 없다 |
| 테스트 | 위 경계 칸의 파일들 | 새 생성자로 바꾸고, 아래 단계별 검증을 추가한다 |

호출 지점 이름은 컨테이너에서 한 번만 정한다. settler·linker 안에 상수로 박지 않는다. 같은 settler 클래스가 세 자리에서 쓰이기 때문이다.

## 순서

### 1. 프롬프트 캐시 도구를 공용 `llm`으로 이동

- 바꾸는 것: `llm/prompt_cache.py` 신설, `invoke.py`·`graph.py`·`precision.py`·`test_invoke.py`의 import와 호출 인자. 동작은 바꾸지 않는다
- 검증: 기존 live 호출의 키 문자열이 바뀌지 않았다는 단언을 `test_invoke.py`에 둔다. `uv run pytest tests/unit/infrastructure/agent/live && uv run lint-imports --cache-dir .cache/import-linter && uv run mypy`
- 되돌리기: 이 커밋만 revert 하면 된다

### 2. 안건 확정 스키마 고정과 캐시 키

- 바꾸는 것: `agendas/model_io.py`의 고정 `SettleOutput`, `settler.py`의 `with_structured_output(..., prompt_cache_key=)`, 생성자의 호출 지점 이름. 컨테이너·`benchmarks/meeting/run.py`·settler 테스트 넷의 생성자 호출. 카운터 인자는 4단계에서 더한다
- 검증:
  - 명제 수가 다른 두 요청에서 만든 스키마 JSON이 같다
  - 실제 요청 본문(payload)에 `prompt_cache_key`가 실리고, 호출 지점마다 키가 다르다
  - 입력에 없는 `P` 번호가 섞인 답은 통째로 버리고 다시 부른다(지금 동작 유지)
  - `uv run pytest tests/unit/infrastructure/agent/agendas tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/agent/test_output_schemas.py`
- 되돌리기: 이 커밋만 revert 하면 된다. 회의 중·마무리·회의 뒤 최종이 함께 돌아간다

### 3. 관계 판정 스키마 고정과 캐시 키

- 바꾸는 것: `relate_checks.py`의 고정 `RelateChecks`, `relate_call.py`의 키, `test_relate_call.py`·`test_output_schemas.py`
- 검증:
  - 후보 수가 다른 두 요청의 스키마가 같다
  - 키가 실린다
  - 실제 후보보다 큰 번호의 판정은 `project_checks`에서 무시된다
  - `uv run pytest tests/unit/infrastructure/agent/live tests/unit/infrastructure/agent/test_output_schemas.py`
- 되돌리기: 이 커밋만 revert 하면 된다

### 4. 없는 번호 카운터와 0 등록

- 바꾸는 것: `observability/model_references.py`, settler·linker가 없는 번호로 답을 버릴 때 보고, 컨테이너 배선
- 검증:
  - 카운터를 만들자마자 호출 지점마다 값 0인 계열이 있다(in-memory metric reader)
  - 없는 번호가 섞인 답을 버릴 때마다 1씩 오른다
  - `uv run pytest tests/unit/infrastructure/observability tests/unit/infrastructure/agent`
- 되돌리기: 이 커밋만 revert 하면 된다. 지표만 사라진다

### 5. 채운 입력을 사람 메시지로 (다시 연 이슈)

#280(1~4단계, `1005cbcd`)을 배포하기 전에 실제 호출로 재 보니 두 호출 모두 캐시 읽기가 0이었다. 원인은 `assemble`이 슬롯을 채운 입력을 `SystemMessage`로 만드는 것이다(spec `4ba828c` 문제 3).

- 바꾸는 것: `llm/template.py`의 `assemble`에 `filled_as` 인자(기본 `SystemMessage`), `settler.py`·`relate_call.py`가 `filled_as=HumanMessage`. 다른 호출은 기본값이라 그대로다
- 검증:
  - 요청 본문의 메시지 역할이 `["system", "user"]`(`test_prompt_cache_payload.py`), `assemble`의 `filled_as`(`test_template.py`). 수정을 되돌리면 실패하는 것을 확인했다
  - 실제 호출: 운영 경로(`ModelRegistry` → `GatewayChatOpenAI`, 스트리밍, 운영 라우팅)로 같은 노트에 입력을 늘려 세 번 부르면 2회째부터 캐시 읽기가 0보다 크다(안건·관계)
- 되돌리기: 이 커밋만 revert 하면 된다

### 6. 같은 배포에 싣는 지시문 둘 (사용자 결정 10-22)

- `meeting/agenda-chain`: 입력 칸을 `[A]`·`[B]`로, 예시 사슬을 `[A1]→[A2]→[A3]`로 바꾼다. 영어 회의를 대비해 언어에 묶이지 않는 표기로 바꾸는 것이다. tune 11회의 2회차씩 쌍별 일치율이 94.5~95.0%로, 같은 지시문 재실행(95.1~95.3%)과 같았다 (`~/heymoa-experiments/agenda-bracket-20261022`)
- `live/relate_inline`: 「명시적 연결」 v7로 바꾼다. `[s]`·`[t]` 표기를 쓰고, 해석을 거쳐야 보이는 연결은 만들지 않는다. v7 정답지 기준 정밀도는 50~53%에서 77~83%로 오르고 재현율은 62%에서 34%로 내려간다. 사용자가 정밀도 쪽을 골랐다 (`~/heymoa-experiments/relation-precise-20261022`)
- 검증: 운영 경로로 실제 호출한 결과, 새 지시문에서도 2회째부터 캐시를 읽었다(안건 1,215토큰, 관계 2,966토큰)
- 되돌리기: `prompts.yml`의 두 항목만 되돌려 다시 배포한다

## 마지막 관문

4단계를 마친 뒤, PR을 열기 전에 검증 전문(`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`)을 한 번 통째로 돌린다. 이 레포는 PR을 쓰므로 CI가 한 번 더 돈다. 통과하면 tester와 피어 리뷰로 넘긴다.

배포 뒤에는 대시보드에서 spec 성공 기준을 판정한다.
- Grafana `heymoa · ai`에 없는 번호 패널을 더한다. 레포 밖이라 커밋하지 않는다
- 24시간 뒤 「실시간 lane — 호출별」에서 `live/relate_inline`·`agenda/settle`의 적중률과 실제 입력 비용, 없는 번호로 버린 답 수를 본다

## 안 하는 것

- 기존 `heymoa_*` 카운터 전부를 기동 때 0으로 등록하는 근본 수정. 사용자 결정으로 대시보드 쿼리 보정(2026-10-22 적용)으로 대신하고, 이번에는 새 카운터만 0으로 등록한다
- 모델 호출 경로 통합(어댑터), 회의 뒤 분석 호출, `explicit` 캐시 모드, 지표에 호출 지점 라벨 추가. spec 범위 밖 그대로다
