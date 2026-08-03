# eval 커버리지 — 설계 반박

## 무엇을 봤나 <!-- challenger -->

프롬프트에 실려 온 조사 절은 다시 안 열었다. 그 절이 **전제로 깔았는데 확인은 안 한 것**만
열었다.

- **게이트가 실제로 무엇을 돌리나** — `docs/design/gates.md` ③~⑦, `pyproject.toml:121`,
  `.github/workflows/`(실물은 `cd.yml` 하나)
- **이 이슈가 잡겠다는 회귀가 이미 잡히나** — `tests/integration/test_chat_stream.py`,
  `tests/unit/infrastructure/agent/chatbot/test_stream_modes.py`
- **프리앰블·TTFT의 실제 경로** — `src/heymoa/infrastructure/agent/builder.py:34`,
  `stream/events.py:69~130`, `session.py`의 `_counted`·`_conclude`, `runner.py:63`,
  `observability/metrics.py`
- **provider 턴이 끝까지 도나** — `session.py:_conclude`, `profiles.yml:19~42`,
  `tools/linear/issues.py:72`, `external/linear/client.py`
- **케이스 스키마를 누가 같이 읽나** — `tests/evaluation/chatbot/loading.py:57`,
  `scripts/run_chatbot_eval.py:92~106`
- **마커·병렬 실행** — `tests/conftest.py:19~41`, `tests/unit/rules/test_markers.py`,
  `pyproject.toml`의 dev 의존
- `docs/decisions/` 11장 제목과 `strip-premature-harness` 본문. eval을 게이트로 세운
  ADR은 없다.

안 본 곳은 맨 아래에 적었다.

## 반박 <!-- challenger -->

### 1. eval은 지금 어떤 게이트도 안 돌린다. 넓혀도 돌 자리가 없다

- **갈래**: 코끼리
- **심각도**: 치명
- **무엇이 깨지나**: 이슈의 첫 문장("CI가 없어져서 회귀를 막는 자리가 eval 하나")이
  거꾸로다. `docs/design/gates.md:56~64`가 세는 유일한 자동 검사 자리는 워크플로 `build`의
  `uv run pytest`이고, `pyproject.toml:121`의 `addopts = "--strict-markers -m 'not eval'"`
  때문에 그 명령은 eval을 **정의상 한 건도 안 돌린다**. 즉 지금 회귀를 막는 자리는
  unit·integration이고, eval은 사람이 손으로 부를 때만 도는 유일한 계층이다. 이 설계는
  "안 도는 계층"에 케이스와 규칙을 더한다. 다 끝내도 자동으로 빨개지는 순간은 0회다.
  더 나쁜 것은 `tests/evaluation/conftest.py:41`·`:77`이 `LLM_API_KEY`가 없으면
  `pytest.skip`이라, 누가 손으로 불러도 키가 없는 환경에서는 **초록으로 통과**한다는 것이다.
  게이트를 넓히는 이슈가 만드는 것은 게이트가 아니라 조용히 건너뛰는 스위트다.
- **근거**: `docs/design/gates.md:56~69`("GitHub CI는 2026-08-03에 지웠다"),
  `pyproject.toml:121`, `.github/workflows/`에 `cd.yml`만 존재,
  `tests/evaluation/conftest.py:41`.
- **어떻게 피하나**: 이 이슈를 시작하기 전에 "무엇이 이 스위트를 부르나"를 먼저 정한다.
  부르는 자리(워크플로 단계·병합 전 수동 절차·주기 실행)가 안 생기면 케이스를 늘리는 것은
  값을 안 만든다. 키가 없을 때 `skip`이 아니라 `fail`이 되어야 하는지도 같이 정한다.
  이 결정 없이 4·5번(타이밍·영역 선택)을 먼저 짜면 순서가 뒤집힌 것이다.

### 2. provider 케이스는 승인 게이트에서 끊기고, 그때 초록으로 끝난다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: provider의 값이 나가는 도구는 쓰기(`linear_create_issue`,
  `linear_update_issue`)이고 이것들은 실행 직전에 interrupt로 멈춘다.
  `session.py`의 `_conclude`는 `snapshot.interrupts`가 있으면 `ApprovalRequested`를 내고
  **`return`한다** — `TurnFinished`가 없다. 그런데 `harness.py:218~231`의 이벤트 루프는
  `TextDelta`·`ToolStarted`·`ToolFinished`·`TurnFailed`만 본다. `ApprovalRequested`는
  무시되고 `failed`는 `None`으로 남는다. 결과는 이렇다.
  - 이슈를 만들지 않았는데 `test_턴이_실패하지_않는다`가 통과한다 (프리앰블 한 줄이
    `answer`에 담기면 `answer.strip()`도 참이다)
  - 설계 3의 판정("`run.tools`에 provider 내부 도구 이름이 실렸는가")은 승인 앞에서 멈춘
    호출에 대해서도 `ToolStarted`가 이미 나갔으므로 **참이 된다**. 도구를 부르겠다고 말한
    것과 실제로 부른 것이 구분되지 않는다
  설계 3에 승인 resume(`session.stream(ApprovalDecision.APPROVED)`)이나 자동 승인 대역이
  한 줄도 없다. 이 상태로 provider 케이스를 넣으면 "0케이스"가 "0을 검증하는 케이스"로
  바뀔 뿐이다.
- **근거**: `src/heymoa/infrastructure/agent/session.py`의 `_conclude`,
  `tests/evaluation/chatbot/harness.py:209~231`,
  `src/heymoa/infrastructure/tools/linear/issues.py:72~86`("실행 전에 사용자 승인을 받습니다"),
  `builder.py:119`(쓰기는 provider 안에만 있을 수 있다).
- **어떻게 피하나**: 판정을 `ToolStarted`가 아니라 `ToolFinished`의 status로 옮기고,
  harness가 승인 요청을 받았을 때 무엇을 할지(자동 승인 / 승인 요청 자체를 기대값으로)를
  케이스 스키마에 명시한다. 읽기 전용 provider 케이스만 넣기로 정하는 것도 답이지만,
  그러면 "provider가 실제로 돈다"가 승인 게이트 앞까지만이라는 것을 성공 기준에 적어야 한다.

### 3. 이 이슈가 잡겠다는 배선 결함은 이미 무료로 잡혀 있다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 설계 2가 유료 eval에 넣겠다는 단언("해석된 프로필 이름을 `TurnRun`에
  실어 meeting이 실제로 걸렸다")과 설계 3이 넣겠다는 단언(연동된 provider의 핸드오프가
  보인다)은 **이미 통합 테스트에 있다**. `tests/integration/test_chat_stream.py:223`
  `test_공유_챗봇은_meeting_profile로_돈다`가 `chatKind=shared`로 보내 `meeting`이 걸리는지를
  보고, `:242` `test_노트_개인_챗봇은_외부_연동만_바인딩한다`가 `toolCredentials`에 linear를
  넣고 `handoff_*`가 바인딩되는지를 본다. 둘 다 가짜 모델이고 무료이고 결정적이고,
  `uv run pytest`가 실제로 돌린다(1번 참조). 조사가 찾아낸 진짜 결함
  (`harness.py:205`가 `chat_kind`를 안 넘긴다)은 **eval 하네스 자체의 버그**이지 프로덕션
  회귀가 아니다. 유료·비결정 계층에 결정적 배선 단언을 심으면, 값은 안 늘고 실행 비용만 는다.
- **근거**: `tests/integration/test_chat_stream.py:223~239`, `:242~258`,
  `docs/design/gates.md:64`.
- **어떻게 피하나**: eval의 meeting·provider 케이스는 **배선이 아니라 프롬프트 행동**만
  판정한다. meeting이면 "현재 노트를 검색에서 뺀다"가 답에 드러나는가, provider면 인자를
  몇 번 만에 정확히 채우는가처럼 가짜 모델로 못 재는 것만 남긴다. 프로필 해석 결과를
  `TurnRun`에 싣는 것은 하네스 자기 검사이므로 unit으로 내린다.

### 4. "effort를 high로 올리면 빨개진다"를 잡을 신호가 설계 어디에도 없다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 이 성공 기준의 대상은 `profiles.yml:23~42`의 provider effort
  (`medium`)다. 그런데 설계가 준비한 판정 신호는 4번의 타이밍뿐이고, 절대 시간 문턱은
  이슈가 금지했다. 남는 것이 없다. 게다가 provider 모델은 핸드오프 **뒤에만** 도는데,
  2번대로 승인에서 끊기면 provider 모델 호출이 한두 번으로 끝나 강도 차이가 관측 구간에
  거의 안 실린다. 실제로 강도에 비례하는 값은 `reasoning_tokens`인데
  (`observability/metrics.py`가 `prefill`·`cache`·`reasoning`·`output`을 따로 셈),
  그 `TurnMetrics`는 `runner.py:63`의 `with measure(...)` 안에서만 살고
  `AgentSession` 인터페이스로 밖에 안 나온다. eval이 그 값을 보려면 application의 port를
  넓혀야 하고, 설계는 그 비용을 안 셌다.
- **근거**: `src/heymoa/infrastructure/config/profiles.yml:20~42`,
  `src/heymoa/infrastructure/agent/runner.py:52~80`,
  `src/heymoa/infrastructure/observability/metrics.py`의 `TurnMetrics` 필드,
  `src/heymoa/application/interfaces/agent.py`(세션은 이벤트만 낸다).
- **어떻게 피하나**: 이 기준을 판정 가능한 값으로 바꾸든지(추론 토큰 상한, 도구 왕복 수),
  포트를 넓히는 비용을 이 이슈 범위에 넣고 명시하든지 둘 중 하나다. 셋째 선택지는 이 기준을
  이번에 못 지킨다고 적고 빼는 것이다. 지금 설계로는 "빨개진다"가 검증되지 않는다.

### 5. 하네스가 직접 재는 TTFT는 프로덕션 정의와 다른 값이다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 런타임 정의는 `session.py`의 `_counted`가 첫 **비공백** `TextDelta`에
  `metrics.mark_output()`을 부르는 것이다. 설계 4는 harness의 이벤트 루프에서
  `perf_counter()`로 따로 찍는다. 두 정의가 생기면 갈라진다. 이미 갈라져 있는 자리도 있다.
  `_counted`는 공백만 있는 델타를 안 세지만 harness의 "첫 TextDelta"는 셀 것이다.
  더 큰 차이는 provider 프리앰블이다. `stream/events.py:109~117`의 `_flush`는 narrates
  노드의 텍스트를 **도구 호출이 확정될 때** 흘리므로, harness가 찍는 시각은 모델이 그
  문장을 만든 시각이 아니라 도구 호출이 확정된 시각이다. 그 시각으로 TTFT 예산을 걸면
  버퍼링 지연이 모델 지연으로 읽힌다.
- **근거**: `src/heymoa/infrastructure/agent/session.py`의 `_counted`,
  `src/heymoa/infrastructure/agent/stream/events.py:109~117`,
  `src/heymoa/infrastructure/observability/metrics.py`의 `first_output` docstring.
- **어떻게 피하나**: 재는 자리를 하나로 만든다. 4번과 같은 문제이므로 같이 푼다 —
  `TurnMetrics`를 밖으로 낼 수 없으면 eval에서 TTFT를 재지 않는 편이 두 벌 정의보다 낫다.

### 6. "프리앰블 규칙이 `_flush` 때문에 항상 통과한다"는 걱정은 절반만 맞다

- **갈래**: 종이호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 오케스트레이터 경로에서는 안 물린다. `builder.py:34~37`이
  `answers=frozenset({orchestrator.MODEL})`, `narrates=frozenset({providers.MODEL})`로
  정하므로, 프리앰블을 쓰는 **오케스트레이터**의 텍스트는 `events.py:80~81`에서
  `messages` 스트림으로 즉시 `TextDelta`가 된다. `_flush`의 버퍼링을 안 지난다.
  `ToolStarted`는 `updates`에서 AIMessage가 완성된 뒤에 나오므로, 프리앰블을 지우는
  프롬프트로 바꾸면 그 턴의 첫 텍스트가 도구 뒤 최종 답이 되어 규칙이 실제로 빨개진다.
  **다만 provider 턴에서는 공허하다.** `_from_node`가 같은 반복에서 `_flush` 다음에
  `_started_events`를 내므로 순서가 코드로 고정되어 있고, 사용자 체감으로는 프리앰블과
  도구 시작이 같은 순간이다. provider 프리앰블이 사라져도 오케스트레이터 프리앰블이
  하나 있으면 규칙은 통과한다.
- **근거**: `src/heymoa/infrastructure/agent/builder.py:34~37`,
  `src/heymoa/infrastructure/agent/stream/events.py:69~84`, `:93~107`.
- **어떻게 피하나**: 규칙을 "첫 텍스트가 첫 도구보다 먼저"가 아니라 "그 도구 호출을 낸
  AIMessage에 본문이 있었나"로 적으면 두 경로가 같은 뜻이 된다. 순서 비교로 남길
  것이라면, provider 턴은 이 규칙의 대상이 아니라고 성공 기준에 적는다.

### 7. provider 케이스는 대역이 있어도 비결정적이다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: `ToolDeps.external`을 `MockTransport`로 갈아끼워도 결정적이 되지
  않는다. 갈라지는 자리가 셋이다.
  - **모델이 어떤 GraphQL 문서를 부를지 모른다.** `external/linear/client.py:30`의
    `execute`는 응답에 `errors`가 있으면 `LinearError`를 올리고, mock이 예상 못 한
    문서에 기본 응답을 주면 그것이 "빈 결과 성공"이나 실패로 갈린다
  - **`max_failures: 2`**(`profiles.yml:28`)가 실패 두 번이면 남은 단계를 안 태우고 끊는다.
    같은 커밋에서 실행마다 실패 횟수가 갈리면 판정이 갈린다
  - **`max_steps: 6` 루프**라 케이스당 모델 호출 수가 실행마다 다르다. 이슈의
    "케이스 하나당 모델 호출이 일정"과 정면으로 부딪힌다
- **근거**: `src/heymoa/infrastructure/config/profiles.yml:23~42`,
  `src/heymoa/infrastructure/external/linear/client.py:30~55`,
  `src/heymoa/application/policies/chat.py:86~93`.
- **어떻게 피하나**: mock이 모르는 문서를 만나면 **테스트를 실패시킨다**(조용한 기본 응답
  금지). 그리고 provider 케이스의 판정을 "몇 번 만에"가 아니라 "끝내 목표 상태에
  도달했나"로 좁혀 루프 횟수에 안 걸리게 한다.

### 8. "같은 커밋 두 번에 같은 판정"에 대해 설계가 아무것도 안 한다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 설계 1의 캐시는 **한 pytest 세션 안**에서만 같은 결과를 준다
  (`tests/evaluation/conftest.py:81`의 `scope="session"`). 두 번째 실행은 새 프로세스이고
  모델을 다시 부르므로 답이 다르다. `pyproject.toml:132`가 eval 마커를 두고
  "느리고 비결정적이고 과금된다"라고 스스로 적어 두었다. 이 기준을 지키려면 응답 재생,
  N회 다수결, 혹은 판정 자체를 흔들림에 둔감하게 쓰는 것 중 하나가 필요한데 설계에 없다.
  판정 명령도 없다 — 두 번 돌려 비교하는 명령이 무엇인지 성공 기준에 안 적혀 있다.
- **근거**: `tests/evaluation/conftest.py:81~99`, `pyproject.toml:132`.
- **어떻게 피하나**: 기준을 "두 번 돌려 같은 판정"이 아니라 "규칙이 문장 표현에 안
  기대고 명제만 본다"로 바꾸거나, 재현 장치를 이 이슈 범위에 넣는다. 지금대로면 이 기준은
  달성 여부를 아무도 못 판정한다.

### 9. 케이스 스키마 변경은 Langfuse 데이터셋을 같이 깨고, 되돌릴 수 없다

- **갈래**: 코끼리
- **심각도**: 보통
- **무엇이 깨지나**: 설계 2가 `ChatCase.profile`을 `scope`·`kind`로 가른다.
  그런데 `build_case`는 파일에서만 읽는 것이 아니다. `scripts/run_chatbot_eval.py:99`가
  `build_case(item.input)`으로 **Langfuse 데이터셋 아이템**을 같은 스키마로 읽는다
  (`loading.py:58`의 docstring이 "파일에서 읽는 쪽과 Langfuse 아이템에서 읽는 쪽이 같다"라고
  적어 두었다). 필드 이름을 갈면 이미 올라간 데이터셋 아이템이 전부 안 읽힌다.
  그것은 레포 롤백으로 안 돌아온다. 설계에 마이그레이션도, 되돌리는 조건도 없다.
- **근거**: `tests/evaluation/chatbot/loading.py:45~58`,
  `scripts/run_chatbot_eval.py:92~106`.
- **어떻게 피하나**: `profile`을 지우지 말고 `kind`만 optional로 더한다(없으면 지금 동작).
  이름이 뜻과 어긋난 것(실은 scope다)은 별개 정리로 떼고, 그때 Langfuse 아이템을 같이
  올리는 절차를 적는다.

### 10. 캐시·마커·xdist 걱정 중 실제로 무는 것은 하나뿐이다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 물지 않는 것부터.
  - **xdist는 없다.** `pyproject.toml`의 dev 의존에 `pytest-asyncio`만 있고 `pytest-xdist`가
    없다. 워커별 세션 캐시가 새는 자리는 지금 존재하지 않는다
  - **폴더 추가는 마커를 안 깬다.** `tests/conftest.py:39`가 경로 **부품 전체**를 보므로
    `tests/evaluation/providers/...`도 `eval` 마커가 붙고,
    `tests/unit/rules/test_markers.py:23`은 `tests/` 바로 아래만 센다
  무는 것은 하나다. **예외를 캐시에 담으면 일시적 실패가 세션 전체에 못 박힌다.** 네트워크
  한 번 튄 것과 진짜 회귀가 구분되지 않고, 같은 예외가 규칙 수(8건)만큼 빨간 줄로 복제되어
  어느 것이 원인인지 안 보인다. 그리고 캐시는 **규칙 수에 대한 비례**만 없앨 뿐 케이스당
  호출을 상수로 만들지 않는다. 도구 왕복과 provider 루프가 남고,
  `test_generation_quality.py:154`의 ragas 채점은 별도로 모델을 더 부른다.
- **근거**: `pyproject.toml`의 dev 의존 목록, `tests/conftest.py:36~42`,
  `tests/unit/rules/test_markers.py:21~37`, `tests/evaluation/chatbot/test_quality.py:28~104`,
  `tests/evaluation/chatbot/test_generation_quality.py:147~154`.
- **어떻게 피하나**: 예외를 캐시할 것이라면 "이 케이스는 실행이 실패했다"를 규칙 8개에
  퍼뜨리지 말고 케이스 단위로 한 번만 빨개지게 한다. 그리고 성공 기준의 문장을
  "규칙 수와 무관하게 일정"이 아니라 "케이스당 `run_case` 1회"로 좁힌다. 후자는
  판정 가능하고 전자는 아니다.

## 안 본 것 <!-- challenger -->

- `tests/evaluation/chatbot/rules.py`의 규칙 7개 본문. 새 규칙(프리앰블·TTFT)이 기존 규칙의
  반환 규약(`False`/`None`)과 어긋나는지는 안 봤다.
- `orchestrator/`의 그래프 조립과 승인 게이트 노드 구현. 승인 interrupt가 서브그래프에서
  어떻게 올라오는지는 `session.py`의 주석과 `test_stream_modes.py`의 대역으로만 확인했다.
- `github` provider 쪽 도구 스펙(`external/github.py`, `tools/github.py`). linear과 같은
  모양이라고 가정했다. 승인 대상 도구 구성이 다르면 2번의 결론이 provider마다 달라진다.
- Langfuse 데이터셋에 지금 무엇이 올라가 있는지. 9번의 비용이 실제로 얼마인지는 못 쟀다.
- `spec.md`는 아직 템플릿 그대로다. 「지금 어떻게 생겼나」·「확인 못 한 것」·「성공 기준」의
  판정 명령을 원문으로 대조하지 못했고, 프롬프트에 실려 온 조사 결과와 설계안만 봤다.
