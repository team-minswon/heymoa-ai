# APP-370 — unit 테스트의 목 되읽기·프레임워크 검증 전수 조사

계획과 그 전제(부모 APP-368이 이미 46건을 지웠다는 것)는 [`plan.md`](plan.md)에 있다.
여기는 **실제로 무엇을 열어보고 어떻게 판정했는지**와 그 결과다.

## 기준값과 착지값

착수 시점(`3afd69f`)과 착지 시점을 같은 명령으로 쟀다.

```bash
find tests/unit -name '*.py' -not -path '*/rules/*' -exec cat {} + | wc -l
grep -rhcE '^ *(async )?def test_' $(find tests/unit -name '*.py' -not -path '*/rules/*') | awk '{s+=$1} END{print s}'
uv run pytest tests/unit -m "not eval" --collect-only -q | tail -1
```

| | 착수 | 착지 | 차이 |
|---|---:|---:|---:|
| 줄 (`tests/unit`, `rules` 제외) | 9,970 | 9,896 | −74 |
| 테스트 함수 | 741 | 731 | −10 |
| 수집 건수 (`tests/unit`) | 951 | 953 | +2 |

함수가 열 줄었는데 수집이 늘어난 것이 이 작업의 요점이다. **지운 5건 중 4건은 자리를
옮겼고 1건만 정말 사라졌으며**, 나머지 −9 함수는 자르기 경계 11개를 `parametrize` 둘로
접은 것이다. 접기는 케이스를 안 줄이고, 아래 「남은 것이 정말 잡는지 다시 쟀다」에서
빈 경계 두 자리를 파라미터로 메워서 +2가 됐다.

## 무엇을 조사했나

```mermaid
flowchart TD
    A["`tests/unit` 비-rules 9,970줄"] --> B["APP-368 이 전수 조사한 영역<br/>8,142줄 — 이번에 다시 안 엽니다"]
    A --> C["`llmops` 1,828줄 145함수<br/>**이번 조사 대상**"]
    B --> D["`test_notes.py` 의 자르기 경계 11함수<br/>**이번 접기 대상**"]
    C --> E["지움 1 · 옮김 4 · 남김 140"]
    D --> F["`parametrize` 2 · 파라미터 14"]
    style C fill:#ffe0e0
    style D fill:#ffe0e0
```

`llmops` 145함수는 한 건도 건너뛰지 않고 아래 판정을 걸었다.

```mermaid
flowchart TD
    A["테스트 함수 하나"] --> B{"단언 대상이<br/>우리 코드를 지나오나"}
    B -->|"아니오, 대역이 짜준 값"| X["지움 — 목 되읽기"]
    B -->|예| D{"우리 코드가<br/>한 줄이라도 도나"}
    D -->|"아니오, 라이브러리만"| Y["지움 — 프레임워크"]
    D -->|예| E{"같은 회귀에<br/>다른 테스트도 빨개지나"}
    E -->|아니오| K["남김"]
    E -->|예| F{"그 다른 테스트가<br/>**양방향**으로 잡나"}
    F -->|한쪽만| K
    F -->|양방향| X
    style X fill:#ffe0e0
    style Y fill:#ffe0e0
```

「양방향」이 가장 많이 살린 조건이다. 겹쳐 보이는 짝의 대부분이 **한쪽 방향만** 잡는다.
예를 들어 `test_맞히지_못한_항목이_이름으로_보고된다`(미스가 `["일정"]`인지)와 게이트 쪽
`test_미스가_이름으로_보고된다`(메시지에 "일정"이 들어가는지)는, `missing_mentions`가
**전부** 돌려주는 회귀에서 게이트 쪽만 초록으로 남는다. 그래서 둘 다 남겼다.

## 조사표 — `tests/unit/llmops` 145함수

판정 시점의 트리는 `3afd69f`다. 「옮김」의 새 자리는 그 다음 절에 있다.

| # | 파일 | 함수 | 판정 | 근거 |
|---:|---|---|---|---|
| 1 | `tests/unit/llmops/test_capture.py` | `test_주입된_컨텍스트를_근거로_잡는다` | 남김 | 시스템 프롬프트를 근거에서 빼는 회귀를 이것만 잡습니다 |
| 2 | `tests/unit/llmops/test_capture.py` | `test_도구_결과를_근거로_잡는다` | 남김 | 도구 메시지를 근거에서 빼는 회귀를 이것만 잡습니다 |
| 3 | `tests/unit/llmops/test_capture.py` | `test_유저_질문과_모델_답은_근거가_아니다` | 남김 | 답을 근거로 세면 환각이 자기 답으로 통과합니다. 이것만 잡습니다 |
| 4 | `tests/unit/llmops/test_capture.py` | `test_잘린_결과는_잘린_채로_잡힌다` | 남김 | 자르기 전 전문을 근거로 잡는 회귀(APP-179)를 이것만 잡습니다 |
| 5 | `tests/unit/llmops/test_cases.py` | `test_세그먼트와_화자를_복원한다` | 남김 | `build_transcript`의 유일한 검사입니다. `start_ms` 계산이 어긋나면 여기만 빨개집니다 |
| 6 | `tests/unit/llmops/test_chat_case_coverage.py` | `test_공유_노트_대화는_meeting으로_해석된다` | 남김 | `kind` 해석 회귀를 무료로 잡는 유일한 자리입니다 |
| 7 | `tests/unit/llmops/test_chat_case_coverage.py` | `test_kind를_안_적은_케이스는_지금과_똑같이_돈다` | 남김 | 기본값이 바뀌면 이미 올라간 Langfuse 아이템이 조용히 다른 프로필로 돕니다 |
| 8 | `tests/unit/llmops/test_chat_case_coverage.py` | `test_여섯_자리에_케이스가_하나씩은_있다` | 남김 | 자리 하나가 0건이 되는 것을 이것만 잡습니다 |
| 9 | `tests/unit/llmops/test_chat_case_coverage.py` | `test_자리를_늘리고_케이스를_안_만들면_그_이름을_댄다` | 남김 | 8이 늘 초록인 공허한 검사가 되는 것을 막습니다. 8과 양방향으로 짝입니다 |
| 10 | `tests/unit/llmops/test_chat_case_coverage.py` | `test_케이스가_적은_연동은_실재하는_provider다` | 남김 | 연동 이름에 오타가 나면 8은 초록인데 그 자리는 영영 0건입니다 |
| 11 | `tests/unit/llmops/test_chat_case_reachability.py` | `test_검색_hit의_노트가_검색_경계_안에_있다` | 남김 | 케이스가 통과 불가인 것을 유료 회차 전에 잡는 자리입니다 |
| 12 | `tests/unit/llmops/test_chat_case_reachability.py` | `test_케이스가_적은_검색어로_대역이_hit을_준다` | 남김 | 케이스가 통과 불가인 것을 유료 회차 전에 잡는 자리입니다 |
| 13 | `tests/unit/llmops/test_chat_case_reachability.py` | `test_빈_match를_적은_stub은_모든_요청을_삼키지_않는다` | 남김 | `all([])`이 참이라 `match`가 비면 그 stub이 모든 요청을 삼킵니다 |
| 14 | `tests/unit/llmops/test_chat_harness.py` | `test_케이스가_적은_요청에는_적은_응답을_준다` | 남김 | 대역 매칭의 정상 경로입니다. 매칭이 죽으면 여기부터 빨개집니다 |
| 15 | `tests/unit/llmops/test_chat_harness.py` | `test_대역이_모르는_요청은_조용한_기본_응답을_안_준다` | 남김 | 빈 결과 성공과 진짜 실패를 가릅니다. 32는 `Transport` 바깥 층이라 겹치지 않습니다 |
| 16 | `tests/unit/llmops/test_chat_harness.py` | `test_연동을_안_적은_케이스는_외부_요청_자체를_거절한다` | 남김 | 케이스가 선언 안 한 외부 호출이 조용히 도는 것을 이것만 막습니다 |
| 17 | `tests/unit/llmops/test_chat_harness.py` | `test_승인을_허용한_케이스는_이어_받는다` | 남김 | `approval_resume`의 승인 분기입니다 |
| 18 | `tests/unit/llmops/test_chat_harness.py` | `test_승인을_안_허용한_케이스는_대기로_남는다` | 남김 | 자동 승인으로 새면 사용자가 막은 쓰기가 평가에서 실행됩니다 |
| 19 | `tests/unit/llmops/test_chat_harness.py` | `test_승인_요청이_없으면_이어_받지_않는다` | 남김 | 요청이 없는데 이어 받는 분기입니다 |
| 20 | `tests/unit/llmops/test_chat_harness.py` | `test_지표_줄에서_첫_토큰_시각을_읽는다` | 남김 | 지표 파서의 정상 경로입니다 |
| 21 | `tests/unit/llmops/test_chat_harness.py` | `test_측정되지_않은_값은_0이_아니라_해당없음이다` | 남김 | 측정 안 됨을 0으로 읽으면 분포가 거짓말을 합니다 |
| 22 | `tests/unit/llmops/test_chat_harness.py` | `test_지표_줄이_아예_안_온_턴은_해당없음이다` | 남김 | 줄이 없는 것을 통과로 위조하면 규칙이 무음이 됩니다 |
| 23 | `tests/unit/llmops/test_chat_harness.py` | `test_지표가_아닌_로그_줄은_안_담는다` | 남김 | 지표가 아닌 로그 줄을 담으면 마지막 줄이 엉뚱한 것이 됩니다 |
| 24 | `tests/unit/llmops/test_chat_harness.py` | `test_추론_토큰을_읽는다` | 남김 | 추론 토큰 키의 정상 경로입니다 |
| 25 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_linear_케이스의_대역이_실제_팀_조회_문서와_맞는다` | 남김 | 대역과 실물 파서의 계약을 무료로 잡는 유일한 자리입니다. 사이에서 프로덕션 파서가 돕니다 |
| 26 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_linear_케이스의_대역이_실제_이슈_검색_문서와_맞는다` | 남김 | 대역과 실물 파서의 계약을 무료로 잡는 유일한 자리입니다. 사이에서 프로덕션 파서가 돕니다 |
| 27 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_github_케이스의_대역이_실제_저장소_목록_경로와_맞는다` | 남김 | 대역과 실물 파서의 계약을 무료로 잡는 유일한 자리입니다. 사이에서 프로덕션 파서가 돕니다 |
| 28 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_github_케이스의_대역이_실제_이슈_검색_경로와_맞는다` | 남김 | 대역과 실물 파서의 계약을 무료로 잡는 유일한 자리입니다. 사이에서 프로덕션 파서가 돕니다 |
| 29 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_400을_준_stub은_실제_호출에서_실패가_된다` | 남김 | 상태 코드를 적어 두고도 성공으로 읽히면 실패 케이스를 못 씁니다 |
| 30 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_401을_준_stub은_연동_만료_문구가_된다` | 남김 | 401이 만료 문구로 바뀌는 분기입니다 |
| 31 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_겹치는_stub은_먼저_적은_것이_이긴다` | 남김 | 뒤에 적은 stub이 이기면 케이스에 좁은 응답을 덧붙일 수가 없습니다 |
| 32 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_모르는_요청은_도구_실패로_모델에게_전해진다` | 남김 | `AssertionError`가 호출 경계에서 `FailureError`가 되는 자리입니다 |
| 33 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_승인_요청이_끝없이_오면_정해진_횟수에서_끊는다` | 남김 | 안 끊으면 승인 루프가 도는 동안 유료 회차가 안 끝납니다 |
| 34 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_끊긴_승인은_대기로_남아_규칙이_빨개진다` | 남김 | 끊고 나서 조용하면 도구를 안 돈 턴이 초록으로 보고됩니다 |
| 35 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_승인을_안_허용하면_한_번만_스트리밍한다` | 남김 | 승인을 안 허용한 케이스의 스트리밍 횟수입니다 |
| 36 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_승인을_안_허용해도_그_조각의_이벤트는_안_버린다` | 남김 | 이벤트를 버리면 승인 앞까지 무엇을 했는지가 결과에서 사라집니다 |
| 37 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_승인을_받은_도구는_대기에서_빠진다` | 남김 | 해제가 안 되면 성공한 턴이 영원히 빨간불입니다 |
| 38 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_승인을_이어_받을_때_결정을_넘긴다` | 남김 | `None`으로 다시 부르면 같은 턴이 처음부터 다시 돕니다 |
| 39 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_공백만_있는_델타는_첫_텍스트로_안_친다` | 남김 | 공백 델타를 첫 텍스트로 세면 프리앰블 판정이 지표와 갈립니다 |
| 40 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_같은_도구를_두_번_부르면_첫_시작을_지킨다` | 남김 | 뒤 호출로 덮으면 프리앰블 뒤의 두 번째 호출로 통과합니다 |
| 41 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_같은_도구의_인자는_부른_만큼_다_담는다` | 남김 | 인자를 덮어쓰면 여러 번 부른 케이스의 기대가 안 재집니다 |
| 42 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_시작을_못_본_도구의_결과는_이름을_지어내지_않는다` | 남김 | 이름을 지어내면 안 부른 도구가 성공으로 집계됩니다 |
| 43 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_status가_enum이든_문자열이든_같게_판정한다` | 남김 | 직렬화 왕복 뒤 enum이 문자열이 되는 회귀를 이 둘만 잡습니다 |
| 44 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_왕복_뒤에도_추론_토큰_판정이_같다` | 남김 | 같음. 판정이 다른 규칙이라 43과 겹치지 않습니다 |
| 45 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_취소는_캐시에_안_담겨_다음_소비자에게_안_되살아난다` | 남김 | 취소를 캐시에 담으면 뒤의 소비자가 남의 취소를 받습니다 |
| 46 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_키가_같으면_다른_maker를_줘도_처음_것을_돌려준다` | 남김 | 캐시 열쇠가 키뿐이라는 계약입니다 |
| 47 | `tests/unit/llmops/test_chat_harness_edges.py` | `test_케이스_이름은_겹치지_않는다` | 남김 | 이름이 겹치면 뒤 케이스가 앞 케이스의 결과로 채점됩니다 |
| 48 | `tests/unit/llmops/test_chat_rules.py` | `test_넷_중_셋을_맞추면_커버리지가_0_75다` | 남김 | 109가 같은 값을 게이트 메시지에서 보지만, 메시지 서식이 바뀌어도 같이 빨개져서 원인이 안 갈립니다 |
| 49 | `tests/unit/llmops/test_chat_rules.py` | `test_맞히지_못한_항목이_이름으로_보고된다` | 남김 | 107은 과보고(전부 돌려주기)를 못 잡습니다. 한쪽만 잡는 자리입니다 |
| 50 | `tests/unit/llmops/test_chat_rules.py` | `test_기대가_없으면_커버리지는_해당없음이다` | 남김 | 0으로 나누지 않는 분기입니다 |
| 51 | `tests/unit/llmops/test_chat_rules.py` | `test_배열_항목은_하나만_있어도_맞은_것이다` | 남김 | 동의어 배열 처리입니다 |
| 52 | `tests/unit/llmops/test_chat_rules.py` | `test_하나도_없으면_커버리지가_0이고_미스를_전부_센다` | 남김 | 108은 과보고를 못 잡습니다 |
| 53 | `tests/unit/llmops/test_chat_rules.py` | `test_하나도_없으면_게이트가_위반이다` | 남김 | 함수만 고치고 `RULES`에 안 물리면 이것만 빨개집니다 |
| 54 | `tests/unit/llmops/test_chat_rules.py` | `test_분해_흔들림으로_내려간_점수는_통과한다` | 남김 | 실측 흔들림 폭이 문턱 안이라는 판단입니다 |
| 55 | `tests/unit/llmops/test_chat_rules.py` | `test_문턱값_자체는_통과한다` | 남김 | 문턱값 자체가 통과 쪽인지를 보는 경계입니다 |
| 56 | `tests/unit/llmops/test_chat_rules.py` | `test_환각_점수는_위반이다` | 남김 | 0점이 위반 쪽인지를 보는 경계입니다 |
| 57 | `tests/unit/llmops/test_chat_rules.py` | `test_핵심어_없는_인자로_부르면_위반이다` | 남김 | 핵심어가 없는 호출을 잡는 정상 경로입니다 |
| 58 | `tests/unit/llmops/test_chat_rules.py` | `test_기대한_도구를_아예_안_부르면_위반이다` | 남김 | 해당 없음으로 넘기면 도구를 안 부른 것이 통과합니다 |
| 59 | `tests/unit/llmops/test_chat_rules.py` | `test_인자_이름과_같은_핵심어는_값에서_찾는다` | 남김 | 인자 이름까지 보면 `query`를 적은 케이스가 무엇을 넣어도 통과합니다 |
| 60 | `tests/unit/llmops/test_chat_rules.py` | `test_여러_번_불렀으면_하나만_담아도_통과한다` | 남김 | 여러 호출 중 하나가 담으면 통과하는 분기입니다 |
| 61 | `tests/unit/llmops/test_chat_rules.py` | `test_핵심어를_하나만_담은_호출은_위반이다` | 남김 | 한 호출이 기대를 전부 담아야 합니다. 절반짜리 질의를 막습니다 |
| 62 | `tests/unit/llmops/test_chat_rules.py` | `test_핵심어가_여러_호출에_흩어져_있으면_위반이다` | 남김 | 호출을 합쳐 세면 두 번 부르는 것만으로 기대가 채워집니다 |
| 63 | `tests/unit/llmops/test_chat_rules.py` | `test_기대한_도구_중_하나만_불러도_위반이다` | 남김 | 첫 도구에서 멈추면 나머지 기대가 안 재집니다 |
| 64 | `tests/unit/llmops/test_chat_rules.py` | `test_인자_기대가_없으면_해당없음이다` | 남김 | 기대가 없을 때의 해당 없음입니다 |
| 65 | `tests/unit/llmops/test_chat_rules.py` | `test_note는_아무_기대가_없으면_도구를_안_부르는_것이_맞다` | 남김 | note 프로필의 기본값입니다 |
| 66 | `tests/unit/llmops/test_chat_rules.py` | `test_note_케이스가_적은_금지_기대가_무시되지_않는다` | 남김 | 정책을 앞에 두면 케이스가 적은 금지가 조용히 안 재집니다 |
| 67 | `tests/unit/llmops/test_chat_rules.py` | `test_note_케이스가_도구를_요구하면_통과할_수_있다` | 남김 | 정책과 기대가 부딪힐 때의 분기입니다 |
| 68 | `tests/unit/llmops/test_chat_rules.py` | `test_검색을_안_부른_턴은_search_hit이_해당없음이다` | 남김 | `search_hit`이 책임을 넘기는 자리입니다 |
| 69 | `tests/unit/llmops/test_chat_rules.py` | `test_검색을_안_부른_것은_도구_선택_규칙이_잡는다` | 남김 | 68이 넘긴 것을 받습니다. 둘 다 비면 안 부른 것이 통과합니다 |
| 70 | `tests/unit/llmops/test_chat_rules.py` | `test_검색이_빈_결과였으면_위반이다` | 남김 | 주입된 목록 제목만으로 답한 것을 가릅니다 |
| 71 | `tests/unit/llmops/test_chat_rules.py` | `test_도구를_부르기_전에_알렸으면_통과다` | 남김 | 프리앰블 정상 경로입니다 |
| 72 | `tests/unit/llmops/test_chat_rules.py` | `test_도구_뒤에야_말했으면_위반이다` | 남김 | 지시를 지우면 첫 텍스트가 도구 뒤로 밀립니다 |
| 73 | `tests/unit/llmops/test_chat_rules.py` | `test_텍스트를_한_줄도_안_내고_도구를_불렀으면_위반이다` | 남김 | 텍스트를 한 줄도 안 낸 분기입니다 |
| 74 | `tests/unit/llmops/test_chat_rules.py` | `test_도구를_안_부른_턴은_해당없음이다` | 남김 | 도구를 안 부른 턴의 해당 없음입니다 |
| 75 | `tests/unit/llmops/test_chat_rules.py` | `test_provider_안에서만_부른_도구는_해당없음이다` | 남김 | provider 텍스트는 순서 비교가 공허해서 빼는 분기입니다 |
| 76 | `tests/unit/llmops/test_chat_rules.py` | `test_승인_대기로_남은_턴은_도구를_돈_것이_아니다` | 남김 | 시작만 보면 승인 앞에서 멈춘 호출도 통과합니다 |
| 77 | `tests/unit/llmops/test_chat_rules.py` | `test_도구가_성공으로_끝났으면_통과다` | 남김 | 성공으로 끝난 분기입니다 |
| 78 | `tests/unit/llmops/test_chat_rules.py` | `test_도구가_실패로_끝났으면_위반이다` | 남김 | 대역이 모르는 요청이 여기로 떨어집니다 |
| 79 | `tests/unit/llmops/test_chat_rules.py` | `test_기대한_도구가_없으면_해당없음이다` | 남김 | 기대가 없을 때의 해당 없음입니다 |
| 80 | `tests/unit/llmops/test_chat_rules.py` | `test_상한을_넘은_추론_토큰은_위반이다` | 남김 | 상한을 넘긴 분기입니다 |
| 81 | `tests/unit/llmops/test_chat_rules.py` | `test_상한_안이면_통과다` | 남김 | 상한 안의 분기입니다 |
| 82 | `tests/unit/llmops/test_chat_rules.py` | `test_지표_줄이_안_온_턴은_통과로_위조하지_않는다` | 남김 | 지표 줄이 없는 것을 통과로 위조하지 않습니다 |
| 83 | `tests/unit/llmops/test_chat_rules.py` | `test_상한을_안_적은_케이스는_해당없음이다` | 남김 | 상한을 안 적은 케이스의 해당 없음입니다 |
| 84 | `tests/unit/llmops/test_chat_rules.py` | `test_한_턴이_0이면_케이스_대표값도_0이다` | 남김 | 평균을 쓰면 한 턴의 환각이 가려집니다 |
| 85 | `tests/unit/llmops/test_chat_rules.py` | `test_잰_턴이_없으면_남길_스코어가_없다` | 남김 | 잰 턴이 없을 때의 분기입니다 |
| 86 | `tests/unit/llmops/test_chat_rules.py` | `test_한_턴만_어겨도_케이스_스코어가_0으로_내려간다` | 남김 | 84는 순수 함수이고 여기는 평가자가 실제로 내보내는 값입니다 |
| 87 | `tests/unit/llmops/test_chat_rules.py` | `test_케이스_스코어_코멘트에_턴별_값이_남는다` | 남김 | 대표값만 남기면 어느 턴이 떨어뜨렸는지가 회차 비교에서 안 보입니다 |
| 88 | `tests/unit/llmops/test_chat_rules.py` | `test_턴을_덜_채점했으면_아무_스코어도_안_남긴다` | 남김 | 부분 채점을 남기면 어긴 턴이 빠진 채 만점으로 보고됩니다 |
| 89 | `tests/unit/llmops/test_chat_rules.py` | `test_케이스가_실패해_빈_결과가_오면_스코어를_안_만든다` | 남김 | 빈 결과를 0점으로 세면 회차 평균이 왜곡됩니다 |
| 90 | `tests/unit/llmops/test_chat_rules.py` | `test_출력_모양이_어긋난_아이템이_회차를_멈추지_않는다` | 남김 | 예외 격리입니다. 새면 회차가 통째로 멈춥니다 |
| 91 | `tests/unit/llmops/test_chat_rules.py` | `test_실제_케이스마다_잴_수_있는_스코어가_하나는_있다` | 남김 | 전 규칙이 해당 없음인 케이스를 잡습니다. 빨간불이 아니라 무음이라 이것만 봅니다 |
| 92 | `tests/unit/llmops/test_chat_rules.py` | `test_같은_입력을_두_번_판정하면_결과가_같다` | 남김 | 규칙에 시각·난수가 섞이면 이것만 빨개집니다 |
| 93 | `tests/unit/llmops/test_eval_execution.py` | `test_성공한_케이스는_아홉_번_불러도_한_번만_돈다` | 남김 | 과금 회귀의 정상 경로입니다 |
| 94 | `tests/unit/llmops/test_eval_execution.py` | `test_실패한_케이스도_한_번만_돈다` | 남김 | 성공만 캐시하면 규칙 수만큼 다시 과금됩니다 (APP-367) |
| 95 | `tests/unit/llmops/test_eval_execution.py` | `test_실패한_케이스는_다시_불러도_같은_예외를_올린다` | 남김 | 담아 둔 예외를 그대로 다시 올리는 분기입니다 |
| 96 | `tests/unit/llmops/test_eval_execution.py` | `test_2턴에서_터진_케이스를_두_소비자가_불러도_1턴을_다시_안_돈다` | 남김 | 실패를 안 담으면 성공한 턴까지 통째로 다시 태웁니다 |
| 97 | `tests/unit/llmops/test_eval_execution.py` | `test_키가_없으면_건너뛰지_않고_실패한다` | 남김 | 조용한 초록이면 아무도 안 도는 것을 도는 줄 압니다 |
| 98 | `tests/unit/llmops/test_eval_execution.py` | `test_키가_있으면_멈추지_않는다` | 남김 | 키가 있는데 멈추면 아무 회차도 못 돕니다 |
| 99 | `tests/unit/llmops/test_eval_reporting.py` | `test_근거_캡처가_빈_채점_대상_턴은_건너뛰지_않고_실패한다` | 남김 | 빈 캡처를 건너뛰면 채점 0건으로 초록이 됩니다 (3회차 P1) |
| 100 | `tests/unit/llmops/test_eval_reporting.py` | `test_거절_턴은_캡처가_비어도_채점_대상이_아니다` | 남김 | 거절 턴을 채점하면 올바른 거절이 낮게 매겨집니다 |
| 101 | `tests/unit/llmops/test_eval_reporting.py` | `test_검증할_사실이_없는_턴은_채점_대상이_아니다` | 남김 | 검증할 사실이 없는 턴을 빼는 분기입니다 |
| 102 | `tests/unit/llmops/test_eval_reporting.py` | `test_근거가_있는_채점_대상_턴은_그대로_나온다` | 남김 | 정상 턴이 그대로 나오는 분기입니다 |
| 103 | `tests/unit/llmops/test_eval_reporting.py` | `test_환각_실패_메시지에_점수가_보인다` | 남김 | 점수가 메시지에서 빠지는 회귀입니다 |
| 104 | `tests/unit/llmops/test_eval_reporting.py` | `test_환각_실패_메시지에_답이_보인다` | 남김 | 답이 빠지는 회귀입니다. 아래 되짚기 A 로 확인했습니다 |
| 105 | `tests/unit/llmops/test_eval_reporting.py` | `test_환각_실패_메시지에_문턱이_보인다` | 남김 | 문턱이 빠지는 회귀입니다 |
| 106 | `tests/unit/llmops/test_eval_reporting.py` | `test_문턱값_점수는_게이트를_통과한다` | 남김 | 게이트가 `HALLUCINATION_FLOOR`를 실제로 쓰는지 봅니다 |
| 107 | `tests/unit/llmops/test_eval_reporting.py` | `test_미스가_이름으로_보고된다` | 남김 | 미스 이름이 메시지에서 빠지는 회귀입니다 |
| 108 | `tests/unit/llmops/test_eval_reporting.py` | `test_미스가_여럿이면_전부_보고된다` | 남김 | 첫 미스에서 멈추면 얼마나 얕아졌는지가 안 보입니다 |
| 109 | `tests/unit/llmops/test_eval_reporting.py` | `test_실패_메시지에_커버리지_비율이_보인다` | 남김 | 비율이 메시지에서 빠지는 회귀입니다 |
| 110 | `tests/unit/llmops/test_eval_reporting.py` | `test_실패_메시지에_실제_답이_보인다` | 남김 | 답이 메시지에서 빠지는 회귀입니다 |
| 111 | `tests/unit/llmops/test_eval_reporting.py` | `test_전부_언급하면_보고할_것이_없다` | 남김 | 전부 언급했을 때 안 터지는 분기입니다 |
| 112 | `tests/unit/llmops/test_faithfulness_message.py` | `test_문턱_아래면_실패_메시지에_근거_코퍼스가_실린다` | 옮김 | `test_eval_reporting.py::test_환각_실패_메시지에_근거_코퍼스가_보인다`. 같은 게이트를 이미 세운 파일로 합쳤습니다 |
| 113 | `tests/unit/llmops/test_faithfulness_message.py` | `test_문턱_아래면_실패_메시지에_답도_같이_남는다` | 지움 | 104가 같은 게이트의 같은 메시지에서 답을 양방향으로 잡습니다 (되짚기 A) |
| 114 | `tests/unit/llmops/test_faithfulness_message.py` | `test_문턱에서_내린_케이스는_0점이어도_안_터진다` | 옮김 | `test_eval_reporting.py::test_문턱에서_내린_케이스는_0점이어도_안_터진다` |
| 115 | `tests/unit/llmops/test_faithfulness_message.py` | `test_문턱에서_내린_이름이_실재하는_케이스다` | 옮김 | `test_eval_reporting.py::test_문턱에서_내린_이름이_실재하는_케이스다` (되짚기 D) |
| 116 | `tests/unit/llmops/test_faithfulness_message.py` | `test_채점_대상인데_근거가_비면_실패한다` | 옮김 | `test_eval_reporting.py::test_게이트도_빈_근거_캡처에서_실패한다`. 99는 헬퍼 층이라 게이트 층은 이것만 봅니다 |
| 117 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_번복된_결정을_결과_서술형으로_적으면_금지어_규칙이_잡는다` | 남김 | 번복된 결정을 결론처럼 적는 표면을 금지어 규칙이 잡는지 |
| 118 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_번복된_결정은_할_일_규칙이_안_잡는다` | 남김 | 같은 줄을 할 일 규칙은 통과시킵니다. 두 규칙이 서로를 대신 못 합니다 |
| 119 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_요구하는_결정을_당위로_적으면_할_일_규칙이_잡는다` | 남김 | 요구된 결정을 당위로 쓰면 걸리는 자리입니다 |
| 120 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_같은_줄이_결정_규칙은_만족한다` | 남김 | 충돌이 어휘 부족이 아니라 문형임을 못 박습니다 |
| 121 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_지시의_예시_줄을_그대로_옮기면_목록_규칙이_잡는다` | 남김 | 지시의 예시 줄을 그대로 베끼면 목록 규칙이 잡습니다 |
| 122 | `tests/unit/llmops/test_insight_instruction_fallout.py` | `test_지시가_가르친_문형은_잡담_금지어를_안_밟는다` | 남김 | 결과 서술형이 잡담 규칙을 새로 밟지 않는지 |
| 123 | `tests/unit/llmops/test_register_datasets.py` | `test_케이스_이름을_id로_올린다` | 남김 | 업로드 매핑입니다. id가 흔들리면 회차 비교가 끊깁니다 |
| 124 | `tests/unit/llmops/test_register_datasets.py` | `test_실제_분석_골든셋이_여섯건이다` | 남김 | 케이스가 조용히 빠지는 것을 이것만 잡습니다 |
| 125 | `tests/unit/llmops/test_register_datasets.py` | `test_챗봇_아이템은_챗봇_데이터셋으로_간다` | 남김 | 두 데이터셋이 섞이는 것을 이것만 잡습니다 |
| 126 | `tests/unit/llmops/test_register_datasets.py` | `test_챗봇_입력만으로_케이스를_다시_만든다` | 남김 | payload 왕복입니다. 필드가 빠지면 회차가 다른 케이스를 돕니다 |
| 127 | `tests/unit/llmops/test_register_prompts.py` | `test_production이_같으면_건너뛴다` | 남김 | 같으면 건너뛰는 분기입니다 |
| 128 | `tests/unit/llmops/test_register_prompts.py` | `test_없으면_만든다` | 남김 | 없으면 만드는 분기입니다 |
| 129 | `tests/unit/llmops/test_register_prompts.py` | `test_내용이_다르면_새_버전을_만든다` | 남김 | 다르면 새 버전을 만드는 분기입니다 |
| 130 | `tests/unit/llmops/test_run_naming.py` | `test_run_이름에_섹션_버전이_순서대로_들어간다` | 남김 | 이름에 버전이 안 실리면 회차 비교가 끊깁니다. 다만 「순서」는 실제로 안 재고 있습니다 (아래 표) |
| 131 | `tests/unit/llmops/test_scoring_rules.py` | `test_규칙이_열한개다` | 남김 | 규칙이 조용히 빠지면 eval 이 무음이 됩니다. 다른 어떤 검사도 안 잡습니다 (아래 표) |
| 132 | `tests/unit/llmops/test_scoring_rules.py` | `test_할_일이_없어야_하는데_있으면_위반` | 남김 | 할 일이 없어야 하는데 있는 분기입니다 |
| 133 | `tests/unit/llmops/test_scoring_rules.py` | `test_할_일이_있어야_하면_해당없음` | 남김 | 할 일이 있어야 하는 케이스의 해당 없음입니다 |
| 134 | `tests/unit/llmops/test_scoring_rules.py` | `test_인사이트에_할_일_종결형이_있으면_위반` | 남김 | 종결형 정상 경로입니다 |
| 135 | `tests/unit/llmops/test_scoring_rules.py` | `test_종결형_규칙은_케이스_데이터가_없어도_판정한다` | 남김 | 형식 규칙이 케이스 데이터 없이도 판정하는지 |
| 136 | `tests/unit/llmops/test_scoring_rules.py` | `test_결과_서술형_인사이트는_통과한다` | 남김 | 지시가 가르치는 문형이 통과하는지 |
| 137 | `tests/unit/llmops/test_scoring_rules.py` | `test_결과_서술형이_결정_규칙도_같이_만족한다` | 남김 | 할 일 규칙을 통과시키려다 결정 규칙을 깨는 것을 막습니다 |
| 138 | `tests/unit/llmops/test_scoring_rules.py` | `test_당위가_문장_중간에_있어도_위반` | 남김 | 종결형만 바꾸는 회피를 막습니다 |
| 139 | `tests/unit/llmops/test_scoring_rules.py` | `test_인사이트가_비면_통과한다` | 남김 | 빈 인사이트가 정상 결과인 분기입니다 |
| 140 | `tests/unit/llmops/test_scoring_rules.py` | `test_의지형_문장은_위반` | 남김 | 의지형 문형입니다 |
| 141 | `tests/unit/llmops/test_scoring_rules.py` | `test_인사이트에_금지어가_있으면_위반` | 남김 | 금지어 정상 경로입니다 |
| 142 | `tests/unit/llmops/test_scoring_rules.py` | `test_금지어를_안_적은_케이스는_해당없음` | 남김 | 금지어를 안 적은 케이스의 해당 없음입니다 |
| 143 | `tests/unit/llmops/test_scoring_rules.py` | `test_금지어_규칙이_실제_케이스에_걸린다` | 남김 | 케이스에 안 채우면 전 케이스가 해당 없음이라 재는 것이 안 늡니다 |
| 144 | `tests/unit/llmops/test_scoring_rules.py` | `test_종결형_규칙이_실제_케이스_전부를_판정한다` | 남김 | 하나라도 비면 그 케이스는 안 재집니다 |
| 145 | `tests/unit/llmops/test_scoring_rules.py` | `test_실제_케이스가_여섯건이다` | 남김 | 143·144가 세는 모수입니다 |

## 지운 것·옮긴 것과 지금 그것을 덮는 자리

| 지운 것 (`3afd69f` 기준) | 지금 덮는 자리 |
|---|---|
| `test_faithfulness_message.py::test_문턱_아래면_실패_메시지에_답도_같이_남는다` | `tests/unit/llmops/test_eval_reporting.py::test_환각_실패_메시지에_답이_보인다`. 같은 게이트의 같은 메시지를 같은 방향으로 본다 (되짚기 A) |
| `test_faithfulness_message.py::test_문턱_아래면_실패_메시지에_근거_코퍼스가_실린다` | 같은 파일의 `test_환각_실패_메시지에_근거_코퍼스가_보인다`로 옮김 |
| `test_faithfulness_message.py::test_문턱에서_내린_케이스는_0점이어도_안_터진다` | 같은 파일의 같은 이름으로 옮김 |
| `test_faithfulness_message.py::test_문턱에서_내린_이름이_실재하는_케이스다` | 같은 파일의 같은 이름으로 옮김 (되짚기 D) |
| `test_faithfulness_message.py::test_채점_대상인데_근거가_비면_실패한다` | 같은 파일의 `test_게이트도_빈_근거_캡처에서_실패한다`로 옮김 |
| `test_scoring_rules.py`의 `_RULE_NAMES` 상수 | 아무 데서도 안 쓰던 죽은 코드다. 덮을 것이 없다 |
| `test_notes.py`의 자르기 경계 11함수 | 같은 파일의 `test_자르기가_경계마다_정해진_것만_남긴다`(파라미터 10)와 `test_어떤_모양이든_상한을_안_넘고_통째로_사라지지도_않는다`(파라미터 4) |

파일 하나(`test_faithfulness_message.py`, 102줄)가 통째로 없어진 것은, 그 파일이 세우던
대역(`_AlwaysUnfaithful`·`_case`·`_run_chat` 60줄)을 `test_eval_reporting.py`가 이미 같은
모양으로 세우고 있었기 때문이다. 판정 넷은 그대로 살아 있고 대역만 한 벌로 줄었다.

### 삭제가 회귀를 뚫는지 되짚었다

소스를 일부러 고쳐 덮는다던 테스트가 빨개지는지 봤다. 넷 다 확인 뒤 되돌렸고 커밋에 없다.

| # | 심은 회귀 | 결과 |
|---|---|---|
| A | 게이트 실패 메시지에서 `답: {run.answer}`를 뺀다 | `test_환각_실패_메시지에_답이_보인다` 빨간불 |
| B1 | `_clip`의 `len(text) <= limit`를 `<= limit + 1`로 | `[상한보다 한 글자 길면 잘린다]` 빨간불 |
| B2 | `_clip`의 `used + len(line) + 1 <= limit`를 `<`로 | `[마지막 행 자리만 모자라면 그 행만 빠진다]` 빨간불 |
| C | `_clip`이 늘 표시 문구만 돌려주게 | 빨간불 (접은 파라미터 중 「빈 요약」만 통과). 파라미터를 둘 더한 최종 트리의 건수는 아래 tester 표에 있다 |
| D | `SCORED_NOT_GATED`를 실재 안 하는 이름으로 | `test_문턱에서_내린_이름이_실재하는_케이스다` 빨간불 |

**B1은 처음에 초록이었다.** 접기 전에도 `len(text) == limit + 1`인 입력을 아무 테스트도
안 쓰고 있었다 — 접으면서 잃은 것이 아니라 원래 비어 있던 자리다. 그 자리에 파라미터
하나(`상한보다 한 글자 길면 잘린다`)를 더해서 B1이 빨개지게 했다. 되짚기가 없었으면 못 봤다.

## 이상해 보여도 남긴 것

| 무엇 | 왜 이상해 보이나 | 왜 남겼나 |
|---|---|---|
| `test_scoring_rules.py::test_규칙이_열한개다` | 상수 하나를 되읽는다. 규칙을 더할 때마다 손으로 고쳐야 한다 | 규칙이 `RULES`에서 조용히 빠지면 그 규칙은 **빨간불이 아니라 무음**으로 사라진다. `run_analysis_eval`이 목록을 그대로 도는 구조라 다른 어떤 검사도 이것을 안 잡는다 |
| `test_scoring_rules.py::test_실제_케이스가_여섯건이다`, `test_register_datasets.py::test_실제_분석_골든셋이_여섯건이다` | 위와 같은 모양의 개수 단언이 둘 | 앞의 것은 바로 위 두 검사가 세는 모수이고, 뒤의 것은 업로드가 세는 모수다. 케이스가 빠지면 두 검사가 「전부 판정한다」를 더 작은 모수로 통과한다 |
| `test_chat_harness_edges.py` 74~104행 네 함수 | 스텁이 돌려준 JSON을 그대로 되읽는 것처럼 보인다 | 사이에서 도는 것이 프로덕션 파서(`options.list_teams`·`issues.search_by_title`·`github.list_repos`·`github.search_issues`)다. 대역과 실물 파서의 계약을 무료로 잡는 유일한 자리다 |
| `test_chat_rules.py`의 커버리지 3건(48·49·52) | `test_eval_reporting.py`의 게이트 검사와 같은 값을 본다 | 게이트 쪽은 메시지 문자열을 보므로 서식만 바뀌어도 같이 빨개져서 원인이 안 갈리고, 과보고 방향은 아예 안 잡는다 |
| `test_run_naming.py::test_run_이름에_섹션_버전이_순서대로_들어간다` | 이름은 「순서대로」인데 단언은 `"2" in name`이라 순서를 안 잰다 | 이름과 단언이 어긋난 것은 맞지만, 고치는 것은 `_run_name`의 계약을 새로 정하는 일이라 이 이슈(지우기)의 범위 밖이다. 지우면 `_run_name`을 보는 검사가 0이 된다 |
| `test_chat_harness.py::test_대역이_모르는_요청은_조용한_기본_응답을_안_준다` | `test_chat_harness_edges.py::test_모르는_요청은_도구_실패로_모델에게_전해진다`와 겹쳐 보인다 | 앞은 `httpx` 경계에서 `UnexpectedRequestError`가 나는지, 뒤는 그것이 `Transport`를 지나 `FailureError`가 되는지다. 층이 다르다 |

## 접기 — `tests/unit/infrastructure/rendering/test_notes.py`

「상한 대비 길이」라는 **같은 축**을 도는 것만 접었다. 축이 다른 것은 그대로 뒀다.

| 접은 것 | 어디로 |
|---|---|
| 정확한 결과를 보는 7함수 (상한과 같을 때·첫 행이 상한과 같을 때·상한 0·상한 1·빈 요약·조각을 못 남길 때·마지막 행 자리) | `test_자르기가_경계마다_정해진_것만_남긴다` 파라미터 10 (되짚기 B1에서 하나, 아래 tester 절에서 둘 추가) |
| 상한 안에 드는지만 보는 4함수 (행이 여럿·개행 없는 한 행·개행뿐·CRLF) | `test_어떤_모양이든_상한을_안_넘고_통째로_사라지지도_않는다` 파라미터 4 |

| 안 접은 것 | 왜 |
|---|---|
| `test_요약_상한이_도구_예산의_절반이다`, `test_잘린_요약_덩어리가_도구_예산을_다_먹지_못한다` | 축이 「상수끼리의 관계」다 |
| `test_잘린_뒤에도_마지막_행이_온전하다` | 축이 「행 온전성」이다. 길이가 아니다 |
| `test_앞_절이_찬_뒤의_긴_행도_상한을_안_넘는다` | 상한을 **정확히** 채우는지를 본다. 부등호로 접으면 남은 자리를 안 쓰는 회귀가 통과한다 |

파라미터 id는 한글 경계 이름이라 실패했을 때 어느 경계인지가 그대로 보인다 (되짚기 B2 출력).

접기로 준 줄은 11줄뿐이다(352 → 341, 되짚기 B1의 파라미터 하나 추가 포함). `parametrize`
표가 원래 함수 본문만큼 자리를 먹기 때문이고, 이건 부모 APP-368이 이미 겪은 것과 같다.
그 뒤 tester가 빈 경계 두 자리를 파라미터로 메워서 최종은 354줄이다 — **이 파일은 결국
dev보다 2줄 길다.** 접기의 값은 줄 수가 아니라, 같은 축의 경계가 표 하나에 모여서 상한
계산을 고칠 때 어디를 다시 봐야 하는지가 보이는 것이다.

## 7,000줄에 못 갔다

성공 기준 ①은 9,970 → 7,000 (−29.8%)이다. 착지는 9,896 (−0.7%)다.

- **줄 수 대부분이 조사 밖이다.** `llmops` 1,828줄을 **통째로 지워도 8,142줄**이라 7,000
  아래로 못 간다. 나머지 8,142줄은 이틀 전 APP-368이 같은 판정으로 전수 조사해 46건을
  지우고, 남긴 것마다 근거를 표로 붙여 놓은 영역이다. 같은 눈으로 다시 읽어서 근거 없이
  뒤집으면 회귀만 샌다
- **`llmops`에서 실제로 나온 것이 5건이다.** 145함수 중 140이 우리 코드를 지나고, 겹치는
  짝은 대부분 한쪽 방향만 잡는다. 이 폴더는 APP-352·APP-372가 이틀 전에 채운 eval
  하네스의 자기 검사라, 이슈 「조심할 것」이 금지한 「판단이 있는 것」에 정면으로 걸린다
- **부모가 실제로 쓴 지표(수집 건수)로는 이미 상한 아래다.** 비-rules 수집이 904건
  (`uv run pytest tests/unit -m "not eval" --collect-only -q --ignore=tests/unit/rules`)으로
  APP-368이 정한 상한 1,000 아래다. 줄 수 목표만 남아 있는 상태였다

줄 수를 더 줄이려면 남긴 140건의 판정을 뒤집어야 하고, 그것은 「목 되읽기를 지운다」가
아니라 「eval 하네스의 자기 검사를 얇게 한다」는 다른 결정이다. 이 이슈에서 안 했다.

## 남은 것이 정말 잡는지 다시 쟀다 <!-- tester -->

위 「되짚기」는 **지운 쪽이 고른 회귀 넷**이다. 고르는 사람이 잡히는 것만 고를 수 있어서
(계획 「자기 설계에서 찾은 구멍」 4번), 같은 자리에 **고르지 않은 변종을 기계적으로** 넣고
남은 검사가 잡는지 다시 쟀다. `_clip` 11개, eval 게이트 6개다. 변종은 전부 되돌렸다.

### eval 게이트 — 지운 파일이 보던 자리 여섯

`test_faithfulness_message.py`가 통째로 없어져도 그 판정이 사는지를 본다. 여섯 다 죽었고,
**변종 하나에 빨개진 검사가 정확히 하나**라 무엇이 깨졌는지가 이름으로 갈린다.

| 심은 변종 (`tests/evaluation/chatbot/test_generation_quality.py`) | 빨개진 검사 |
|---|---|
| 실패 메시지에서 `답: {run.answer}`를 뺀다 | `test_환각_실패_메시지에_답이_보인다` |
| 실패 메시지에서 `근거: {run.contexts}`를 뺀다 | `test_환각_실패_메시지에_근거_코퍼스가_보인다` |
| 빈 근거 캡처를 `assert` 대신 `continue`로 건너뛴다 | `test_근거_캡처가_빈_채점_대상_턴은_건너뛰지_않고_실패한다` · `test_게이트도_빈_근거_캡처에서_실패한다` |
| `SCORED_NOT_GATED`를 실재 안 하는 이름으로 | `test_문턱에서_내린_이름이_실재하는_케이스다` |
| 면제 분기(`if case.name in SCORED_NOT_GATED`)를 없앤다 | `test_문턱에서_내린_케이스는_0점이어도_안_터진다` |
| 문턱을 `faithful(score)` 대신 `score >= 0.7`로 되돌린다 | `test_문턱값_점수는_게이트를_통과한다` |

### 접은 자르기 — 변종 열하나 중 여덟이 죽었다

| 심은 변종 (`_clip`) | 결과 |
|---|---|
| `len(text) <= limit` → `< limit` | 죽음 (`[상한과 같으면 안 자른다]`) |
| `len(text) <= limit` → `<= limit + 1` | 죽음 (`[상한보다 한 글자 길면 잘린다]`) |
| `room >= MIN_CLIPPED_TAIL` → `> MIN_CLIPPED_TAIL` | **처음에 생존.** 아래에서 파라미터 둘을 더해 죽였다 |
| `or not kept` 삭제 | 죽음 |
| `used += len(line) + 1` → `+ len(line)` | 죽음 (5건) |
| `head = line[:room]` → `line[:room + 1]` | 죽음 (5건) |
| 자르고도 표시 문구를 안 붙인다 | 죽음 (6건) |
| 늘 표시 문구만 돌려준다 | 죽음 (15건) |
| `used + len(line) + 1 <= limit` → `+ len(line) <= limit` | 생존. 아래 참조 |
| `if head:` 삭제 | 생존. 아래 참조 |
| `text.splitlines()` → `text.split("\n")` | 생존. 아래 참조 |

**`MIN_CLIPPED_TAIL` 경계가 비어 있었다.** 남은 자리가 정확히 100일 때를 아무 입력도 안
밟아서, `>=`를 `>`로 바꿔도 42건이 전부 초록이었다. `MIN_CLIPPED_TAIL` docstring이
「이보다 짧으면 그 행을 통째로 뺍니다」라고 정한 것이 100 자리에서 안 재지고 있던 것이다.
접기가 잃은 자리가 아니라 접기 전부터 비어 있던 자리다(`B1`과 같은 모양). 파라미터 둘을
같은 표에 더해서 양쪽을 못 박았다.

| 더한 파라미터 | 이것이 깨지면 |
|---|---|
| `남은 자리가 조각 최소길이와 같으면 그 행을 잘라 남긴다` | 경계를 `>`로 좁혀 정확히 100자 자리를 버릴 때 |
| `남은 자리가 조각 최소길이보다 한 글자 모자라면 그 행이 통째로 빠진다` | 경계를 `>=`에서 더 넓혀 99자 조각을 남길 때 |

기존 「조각을 못 남기면 통째로 빠진다」는 남은 자리가 2라 경계에서 멀다. 그래서 양쪽을
**경계에 붙여** 다시 깔았다. 파라미터는 `notes.MIN_CLIPPED_TAIL`을 읽어서 상수를 옮기면
같이 움직인다.

### 생존한 셋을 안 잡는 이유

| 변종 | 왜 검사를 안 더했나 |
|---|---|
| `if head:` 삭제 | **행동이 같다.** 무작위 입력 2만 건으로 원본과 돌려 본 결과가 다른 입력이 0건이다. 이 분기로 오는 `head`가 빈 문자열이면 `kept`도 비어서 `"\n".join([""])`이 `""`와 같다 |
| 행 담기 조건의 개행 몫 | 결과가 달라지는 입력이 2만 건 중 4,025건인데 **상한을 넘긴 것이 0건**이다. 한 행을 더 담아 예산을 끝까지 쓰는 쪽이라 계약(「상한을 안 넘게 뒤를 자른다」)을 안 어긴다. 여기에 검사를 걸면 남는 한 칸의 여유를 구현 세부로 못 박는 것이라 안 걸었다 |
| `text.splitlines()` → `text.split("\n")` | 42건이 전부 초록이다. 둘의 차이는 CRLF 본문에서 행 끝 `\r`가 남느냐뿐이고 **상한도 행 온전성도 안 깨진다.** 접으면서 잃은 것이 아니다 — dev의 `test_행_구분자가_CRLF여도_상한을_안_넘는다`도 부등호 단언이라 같은 변종을 못 잡았다. 「CRLF를 LF로 고른다」는 어디에도 계약으로 안 적혀 있어서, 지금 못 박으면 구현 세부가 계약이 된다 |

### 빈 파라미터 표가 조용한 skip이었다 <!-- tester -->

**앞 회차가 여기에 사실이 아닌 것을 적었다.** 「표를 `[]`로 비우면 수집 자체가 오류로
끊긴다 — 빈 파라미터 집합을 이 레포 설정이 거부한다」고 적혀 있었는데, 실제로 심어 보니
`32 passed, 1 skipped`였다. pytest의 기본값(`empty_parameter_set_mark = "skip"`)이라
**파라미터 표가 통째로 떨어져 나가도 초록**이다. 접은 경계 열이 한 번에 사라지는데
빨간불이 안 뜬다 — 원장의 「실패 은폐」 그대로다.

설정 한 줄로 사실이 되게 했다.

```toml
# pyproject.toml [tool.pytest.ini_options]
empty_parameter_set_mark = "fail_at_collect"
```

| | 표를 `[]`로 비우고 `pytest tests/unit/infrastructure/rendering/test_notes.py` |
|---|---|
| 설정 전 | `32 passed, 1 skipped` — 접은 경계 열이 조용히 사라진다 |
| 설정 후 | `1 error during collection` |

레포 전체에 걸리는 설정이라 전 검사를 다시 돌렸다. `1054 passed, 10 skipped`로 설정 전과
같다 — 지금 트리에 의도적으로 비운 파라미터 집합은 없다.

재현은 이렇다. 변종을 심고 돌린 뒤 되돌린다.

```bash
uv run pytest tests/unit/infrastructure/rendering/test_notes.py -m "not eval" -q   # 42 passed
uv run pytest tests/unit/llmops -m "not eval" -q
```

## 되살리는 조건

| 무엇 | 언제 |
|---|---|
| `test_faithfulness_message.py` | 옮긴 넷 중 하나라도 `test_eval_reporting.py`에서 사라질 때. 그 파일이 대역을 따로 세우던 이유가 없어졌을 뿐, 판정은 살아 있어야 한다 |
| `test_notes.py` 접기 | 파라미터 표가 「상한 대비 길이」 아닌 축을 담기 시작할 때. 그때는 함수로 되돌린다 |
| 생존한 변종 셋에 검사를 건다 | `_clip`이 예산의 마지막 한 칸을 쓰는지, 또는 행 구분자를 LF로 고르는지가 계약이 될 때. 지금은 상한을 안 넘고 행이 온전한 것만 계약이다 |
| `empty_parameter_set_mark` | 일부러 비운 파라미터 집합을 쓰고 싶어질 때. 그때는 그 자리에만 `pytest.param(marks=...)`을 쓰고 설정은 그대로 둔다 |
| 남긴 140건 중 어느 하나 | eval 회차에서 그 규칙이 무음(스코어 0건)으로 돌 때. 그 자리는 이 표가 아니라 규칙 쪽을 고친다 |
| 이 이슈 전체 | 여기서 지운 영역의 회귀가 eval 회차에 나올 때. `git revert`로 통째 |
