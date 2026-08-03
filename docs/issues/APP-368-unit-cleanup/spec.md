# unit 테스트 정리 — 린터 대용과 목 되읽기 걷어내기

**종류**: 구현

CI가 없어졌는데 테스트는 CI가 있던 시절 그대로다. `tests/unit` 수집이 1,866건인데 테스트
함수는 776개다. 차이의 대부분(921건)이 `tests/unit/rules`의 세 파일에서 나온다. 모듈 하나를
파라미터 하나로 곱해서, 테스트가 아니라 린터가 됐다.

## 지금 어떻게 생겼나 <!-- surveyor -->

측정값이다. `uv run pytest tests/unit -m "not eval" --collect-only -q` 와 `wc -l` 로 뽑았다.

| | 함수 | 수집 | 배수 |
|---|---:|---:|---:|
| `tests/unit/rules` | 47 | 991 | 21.1 |
| 나머지 `tests/unit` | 729 | 875 | 1.2 |
| 합계 | 776 | 1,866 | 2.4 |

줄 수는 소스 8,620줄, 테스트 16,058줄(그중 `tests/unit` 10,517줄, `tests/unit/rules` 1,020줄)이다.

곱하는 자리는 셋뿐이다.

- `tests/unit/rules/test_code_size.py` — 함수 4개. `MODULES = sorted(SRC.rglob("*.py"))` 158개를
  `@pytest.mark.parametrize` 로 곱해 **632건**. 면제는 `ALLOWED_FUNCTIONS` · `ALLOWED_FILES` ·
  `ALLOWED_PROSE` dict에 사유 문자열로 모인다. 세 함수 다 `pytest.skip` 이 아니라 `return` 으로 빠진다
- `tests/unit/rules/test_shell_size.py` — 함수 2개 × 셸 85개 = **170건**. `_scripts()` 가
  `p.resolve()` 로 심볼릭 링크 중복을 이미 접는다. 72행이 파라미터마다 `pytest.skip` 을 부른다
- `tests/unit/rules/test_agents.py` — 함수 7개 × 직군 17개 = **119건**. 129행이 `CALLED_ELSEWHERE`
  에 걸린 직군에서 `pytest.skip` 을 부른다. 「부르는 자리가 있다」는 직군마다
  `WORKFLOWS.rglob("*")` 전체를 다시 읽어서 O(n²)이다

곱하지 않는 나머지 넷은 이미 이 이슈가 원하는 모양이다. `tests/unit/rules/test_workflows.py`
(함수 3 × 파이프라인 8 = 24)는 파라미터 안에서 위반을 목록으로 모아 한 번에 단언한다.
`tests/unit/rules/test_conventions.py`(10/10)는 `scripts/check-conventions.sh` 의 실제 동작을 본다.
`tests/unit/rules/test_docs_index.py`(4/14)와 `tests/unit/rules/test_markers.py`(5/8),
`tests/unit/rules/test_assembly_parity.py`(2/2), `tests/unit/rules/test_architecture_doc.py`(4/4),
`tests/unit/rules/test_squash_naming.py`(6/8)도 곱이 실제 대상 수만큼이다.

**이 검사를 자동으로 돌리는 자리는 있다.** 접는 것이 끄는 것과 같아지지 않는다.

| 자리 | 무엇을 |
|---|---|
| `harness/current/lib/assert.sh` 107행 (`verify_four`) | `uv run pytest -q` 전체. `harness/current/workflows/build/stages/20-checks.sh` 가 부른다 |
| `harness/current/agents/docs-engineer/checks.sh` 36행 | `uv run pytest -q tests/unit/rules` 디렉터리 통째 |
| `harness/current/workflows/checks/stages/40-pytest.sh` 7행 | `uv run pytest` 전체. 여기만 출력이 사람에게 보인다 |

**수집 건수나 노드 ID에 기대는 자리는 하네스 어디에도 없다.** `-k` · `::test_` ·
`--collect-only` 를 쓰는 자리가 없고, `scripts/harness_loop/` 에는 `pytest` 문자열 자체가 없다.
`.github/workflows/` 에는 `cd.yml` 하나만 남아 있다.

이 자리를 건드리면 같이 깨질 수 있는 것은 `pytest.skip` 이다. 파라미터에서는 그 노드 하나만
skip이지만 루프 안에서 부르면 함수 전체가 끝나고, skip은 종료 코드가 0이다.
`test_agents.py` 는 정렬 두 번째인 `approver` 에서 걸려서 나머지 15개 직군이 한 번도 안 돌게 되고,
`test_shell_size.py` 는 20줄 미만 스테이지 스크립트에서 바로 걸린다.

`tests/unit/rules` 밖은 이미 깨끗하다. 60개 파일 729함수를 전수로 봤고 삭제 후보가
46건(약 330줄, 3.5%)이다. 목이 `httpx.MockTransport` 같은 HTTP 경계와 recorder에 걸려 있어서
"스텁이 돌려준 값을 그대로 읽는" 전형은 드물고, 대부분 더 강한 형제 테스트에 포함되는 중복이다.

```mermaid
flowchart LR
    subgraph 지금["`tests/unit` 수집 1,866"]
        A["`test_code_size.py`<br/>함수 4"] -->|"모듈 158을 곱한다"| A2[632]
        B["`test_shell_size.py`<br/>함수 2"] -->|"셸 85를 곱한다"| B2[170]
        C["`test_agents.py`<br/>함수 7"] -->|"직군 17을 곱한다"| C2[119]
        D[나머지 함수 763] --> D2[945]
    end
    style A2 fill:#fdd
    style B2 fill:#fdd
    style C2 fill:#fdd
```

## 확인 못 한 것 <!-- surveyor -->

- **접은 검사가 실패했을 때 사람이 실제로 어느 모듈인지 찾을 수 있는지**를 안 재봤다.
  무인 경로에서는 `harness/current/agents/docs-engineer/checks.sh` 36행도 `verify_four` 도 출력을 `/dev/null` 로 버려서
  지금도 노드 ID가 안 보인다. 사람이 보는 자리는 `wf checks` 하나다
- `PLR0915` 를 켰을 때 지금 걸리는 함수 중 몇 개가 빠지고 몇 개가 새로 걸리는지 안 세봤다.
  단위가 줄이 아니라 statement라 다르다는 것까지만 확인했다. 세보지 않았으므로 「검토한 다른 안」의
  근거는 단위·임계값·측정 범위 셋이고, 구체적 함수 목록은 없다
- `test_shell_size.py` 의 `FROZEN = "v003-2026-07-25"` 가 문자열 하나라
  `harness/v002-2026-07-23/hooks/block-harness-edits.sh` 는 지금도 측정 대상이다.
  docstring("지난 버전은 안 봅니다")과 실제 동작이 다르다. 이번에 안 고친다
- `build-lead` 가 `docs-engineer` 를 매 이슈마다 부르는지 확인 못 했다. 안 부르면
  `tests/unit/rules` 전용 실행 자리는 사실상 `verify_four` 의 전체 스위트 하나뿐이다
- 삭제 후보 46건은 읽어서 판정한 것이지, 지운 뒤에 커버리지를 재서 확인한 것이 아니다.
  「테스트 케이스」 8번이 그것을 재는 자리다

## 하려는 것과 하지 않는 것 <!-- designer -->

하려는 것.

1. `test_code_size.py` · `test_shell_size.py` · `test_agents.py` 의 `parametrize` 를 걷고
   함수 안에서 대상 전체를 순회해 위반을 모아 한 번에 단언한다. 함수 수는 그대로(4·2·7),
   수집이 921 → 13이 된다
2. 루프 안에서는 `pytest.skip` 을 안 쓰고 `continue` 로 넘어간다
3. 면제 목록(`ALLOWED_*` · `CALLED_ELSEWHERE`)이 낡으면 걸리는 단언을 파일마다 하나씩 더한다.
   접으면서 "몇 개를 봐주고 있나"가 출력에서 사라지는 것을 이것으로 갚는다
4. 전수 조사에서 나온 목 되읽기 31건과 프레임워크 동작 확인 15건을 지운다 (아래 목록)
5. 전수 조사 결과를 이 문서에 남긴다. 지운 것과 남긴 것을 같이 적는다

하지 않는 것.

- **`PLR0915` 로 옮기지 않는다.** ruff에 대응하는 규칙이 없다 (「검토한 다른 안」 참고)
- **`# noqa` 로 사유를 흩지 않는다.** 면제는 `ALLOWED_*` dict 한 곳에 모인 채로 둔다
- **`assert_called_*_with` · `assert_not_called` · `toolCredentials` 경로가 들어간 테스트는
  건드리지 않는다.** 앞의 둘은 인자 계약과 조기 반환·차단을 지키고, 셋째는 CLAUDE.md 규칙 3이
  지키라고 한 것이며 관측 지점이 목뿐이라 겉모습이 되읽기일 수밖에 없다. 되돌리기가 비싸다
- `scripts/harness_loop/` 를 안 건드린다 (APP-327의 대상)
- `tests/evaluation/` 를 안 건드린다 (APP-352의 대상). 회귀 감시를 eval로 옮기지 않는다
- `tests/unit/rules` 의 나머지 일곱 파일을 안 건드린다. 곱이 실제 대상 수만큼이다
- `FROZEN` 을 set으로 고치지 않는다. 이 이슈와 다른 이유로 바뀌는 자리다
- **「테스트 줄 수가 소스 줄 수를 넘지 않는다」를 이번 기준으로 삼지 않는다.**
  이유는 「되돌리는 조건」 바로 위에 숫자로 적었다

## 설계 <!-- designer -->

접는 모양은 이미 이 레포에 있다. `tests/unit/rules/test_workflows.py` 72–81행이
위반을 리스트로 모아 `assert not missing` 하나로 터뜨리고, 메시지에 위반 전부를 담는다.
세 파일을 그 모양으로 맞춘다. 실패 메시지 첫 머리에 **개수**를 박아서
`1 failed` 가 위반 규모를 감추지 않게 한다.

```mermaid
flowchart LR
    subgraph 뒤["`tests/unit` 수집 약 912"]
        A["`test_code_size.py`<br/>함수 4"] -->|"함수 안에서 158을 순회"| A2[4]
        B["`test_shell_size.py`<br/>함수 2 + 면제 낡음 1"] -->|"함수 안에서 85를 순회"| B2[3]
        C["`test_agents.py`<br/>함수 7 + 면제 낡음 1"] -->|"함수 안에서 17을 순회"| C2[8]
        D["나머지 함수 717<br/>(46건 삭제)"] --> D2[897]
    end
    style A2 fill:#dfd
    style B2 fill:#dfd
    style C2 fill:#dfd
```

한 함수의 모양이다. 위반을 모으고, 개수를 앞에 세우고, 목록을 뒤에 붙인다.

```python
def test_함수가_쪼개는_선을_넘지_않는다() -> None:
    over: list[str] = []
    for path in MODULES:
        module = str(path.relative_to(SRC))
        _, functions = _measure(path)
        over += [
            f"{module}::{name} ({size}줄)"
            for name, size in functions
            if size > FUNCTION_LIMIT and f"{module}::{name}" not in ALLOWED_FUNCTIONS
        ]
    assert not over, f"{len(over)}개 함수가 {FUNCTION_LIMIT}줄을 넘었습니다: " + ", ".join(over)
```

세 자리를 지킨다.

- `test_shell_size.py` 의 `ALLOWED_FILES` 키는 `str(path.relative_to(HARNESS.resolve()))` 그대로다.
  `HARNESS` 로 쓰면 `current/bin` 유래 항목에서 `ValueError` 가 난다
- `test_shell_size.py` 72행의 `pytest.skip("코드가 짧아…")` 과 `test_agents.py` 129행의
  `pytest.skip(CALLED_ELSEWHERE[...])` 은 `continue` 가 된다
- `test_agents.py` 의 「부르는 자리」는 `WORKFLOWS.rglob` 결과와 frontmatter를 루프 밖에서
  한 번만 읽는다. 지금 17번 다시 읽는다

면제가 낡으면 걸리는 단언을 둘 더한다. 이것이 접기로 사라지는 skip 리포트를 대신한다.

| 어디 | 무엇을 단언하나 |
|---|---|
| `test_code_size.py` · `test_shell_size.py` | `ALLOWED_*` 의 키 중 지금은 선을 안 넘는 것이 없다 |
| `test_agents.py` | `CALLED_ELSEWHERE` 의 직군 중 워크플로가 실제로 부르는 것이 없다 |

### 지우는 것 — 목 되읽기 31건

경로마다 그 파일에서 지울 줄과 함수, 왜 되읽기인지, 지우면 무엇이 대신 잡는지다.

`tests/unit/application/analysis/test_transcript_indexing.py`
- 16행 `test_색인한_조각_수를_돌려준다` — 값 `1`은 `Transcript.chunks` 가 정한다. 서비스는 `len()` 통과 코드 → `tests/unit/domain/test_transcript.py` 80행
- 38행 `test_받은_note_id로_색인한다` — 같은 파일 35행의 `search.calls == [(NOTE_ID, ())]` 에 완전히 포함 → 35행, 그리고 id 혼동은 `test_transcript_analysis.py` 242행

`tests/unit/infrastructure/agent/analysis/test_analyzer.py`
- 102행 `test_trace에_실행_이름이_실린다` — 단언이 모듈 상수 `RUN_NAME` 하나다. `_config()` 가 run_name을 안 실어도 통과한다 → 잡히던 것이 없다

`tests/unit/infrastructure/agent/chatbot/test_approval_gate.py`
- 142행 `test_승인이_없으면_쓰기가_실행되지_않는다` — 147행과 같은 실행의 더 약한 단언 → 147행

`tests/unit/infrastructure/agent/chatbot/test_retrievers.py`
- 26행 `test_노트_근거는_그_노트를_통째로_읽는다` — `Sources(note=snapshot(...))` 가 돌려주도록 짜준 값 → 렌더링은 `tests/unit/infrastructure/rendering/test_notes.py` 110행, 어느 id를 묻나는 34·42행
- 66행 `test_목록_근거에_노트_id가_들어간다` — `tests/unit/infrastructure/rendering/test_notes.py` 347행과 문자 그대로 같다 → 58행

`tests/unit/infrastructure/agent/chatbot/test_stream_modes.py`
- 170행 `test_모드는_둘이다` — `MODES` 선언을 그대로 베낀다. SUT가 없다 → 114행

`tests/unit/infrastructure/config/test_policies.py`
- 15행 `test_섹션_정책이_패키지에서_읽힌다` — truthy만 본다 → 28·36행이 같은 파일을 읽고 순회한다
- 46행 `test_역할_정책이_패키지에서_읽힌다` — 같은 형태 → 72·81행
- 50행 `test_프롬프트_fallback이_패키지에서_읽힌다` — 같은 형태 → 72·81·100·104·110행

`tests/unit/infrastructure/llm/test_models.py`
- 57행 `test_서버에_추론을_안_남긴다` — 방금 넘긴 `store=False` 를 되읽는다 → 91행이 실제 요청 본문에서 본다
- 67행 `test_openai에_추론_강도를_필드로_내린다` — 같은 형태 → 103행 `payload["reasoning"]`
- 82행 `test_openai에는_stream_options를_안_싣는다` — 같은 형태 → 98행

`tests/unit/infrastructure/llm/test_prompts.py`
- 64행 `test_langfuse에서_당긴_값을_쓴다` — `_Client` fake가 돌려주도록 짜준 문자열 → 같은 경로를 91행이, 객체 동일성을 70행이 잡는다

`tests/unit/infrastructure/observability/test_metrics.py`
- 439행 `test_추론_토큰을_안_주는_provider도_터지지_않는다` — 첫 호출이 dataclass 기본값 `0` 을 읽어서 `record_usage` 가 no-op이어도 통과한다 → 비-Mapping 가드는 448행 파라미터화

`tests/unit/infrastructure/rendering/test_notes.py`
- 109행 `test_전사가_들어간다` — 117행이 같은 스냅샷에 `text.index(SPOKEN)` 을 건다 → 117행이 ValueError로 깨진다
- 113행 `test_요약이_들어간다` — 같은 이유 → 117행
- 214행 `test_요약이_잘려도_전사_블록이_남는다` — 같은 입력 → 290·297행

`tests/unit/infrastructure/server/test_notifier.py`
- 111행 `test_실패_callback에도_토큰을_싣는다` — 성공·실패가 `_post` 하나를 지난다. 헤더 코드 경로가 하나뿐이다 → 84·89행

`tests/unit/infrastructure/tools/linear/test_issues.py`
- 59행 `test_라벨을_이름과_id로_나눠_적는다` → 34행이 더 강하다
- 147행 `test_팀_컨테이너가_깨져도_실패로_돌아온다` → `test_boundary.py` 48행 sweep
- 458행 `test_수정이_마감일_지우기를_null로_보낸다` → 447행(같은 분기) · 401행(이름 매핑)
- 467행 `test_수정이_프로젝트_지우기를_null로_보낸다` → 같음
- 476행 `test_수정이_안_넘긴_담당자_마감일_프로젝트는_변수에서_뺀다` → 382·427행이 dict 완전 일치를 본다
- 533행 `test_수정_응답의_issueUpdate가_깨져도_실패로_돌아온다` → `test_boundary.py` 48행 sweep과 본문이 같다
- 550행 `test_생성_응답의_issueCreate가_깨져도_실패로_돌아온다` → 같음
- 587행 `test_extensions가_없어도_문구는_그대로다` → 214행의 부분집합

`tests/unit/infrastructure/tools/linear/test_boundary.py`
- 87행 `test_수정_url이_문자열이_아니면_링크_없이_성공한다` — 생성·수정이 `_write_success` 하나를 지난다 → 75행
- 113행 `test_수정_url_키가_없어도_링크_없이_성공한다` → 100행

`tests/unit/llmops/test_register_datasets.py`
- 46행 `test_챗봇_케이스도_전부_올라간다` — 프로덕션 `main()` 이 아니라 테스트 자기 루프를 되읽는다 → 20·42·55행

`tests/unit/llmops/test_run_naming.py`
- 16행 `test_평가자가_규칙_수만큼_만들어진다` — `_evaluators()` 가 `RULES` 를 1:1로 감싸서 구조상 항상 참 → `test_scoring_rules.py` 29행

### 지우는 것 — 프레임워크·라이브러리 동작 15건

`tests/unit/application/analysis/test_sections_policy.py`
- 29행 · 77행 · 83행 — pydantic `Field(min_length=1)` · `Field(gt=0)` 검증이다 → 선언이 계속 지킨다
- 89행 `test_기본_의존은_비어_있다` — 선언된 기본값 `depends_on: tuple = ()` 되읽기. fan-out/chain은 실제로 안 돈다

`tests/unit/domain/test_chat_turn.py`
- 24행 `test_성립하는_턴은_그대로_만들어진다` — stdlib `@dataclass` 가 인자를 저장했는지 본다 → 나머지 테스트가 전부 유효한 턴을 만든다

`tests/unit/infrastructure/config/test_settings.py`
- 115행 `test_영역이_각자_환경변수를_읽는다` — pydantic-settings의 env 로딩 → 85행이 배포가 아는 이름 집합과 대조한다
- 180행 `test_내부_토큰은_꺼내면_원문이다` — `SecretStr(x).get_secret_value() == x` 왕복. 사이에 우리 코드가 없다 → 유출 가드 173행은 남는다

`tests/unit/infrastructure/llm/test_models.py`
- 110행 `test_openai의_빈_base_url은_기본_엔드포인트로_돌아간다` — `""→None` 은 `ChatOpenAI` 생성자가 한다 → `test_registry.py` 47행
- 138행 `test_litellm은_모르는_인자를_조용히_버린다` — `model_config["extra"] == "ignore"`. heymoa 코드가 한 줄도 안 돈다
- 147행 `test_litellm은_빈_base_url을_안_떨군다` — 라이브러리가 정규화하지 **않음**을 고정한다 → `test_registry.py` 47행

`tests/unit/infrastructure/tools/test_result.py`
- 46행 `test_checkpoint_왕복이_artifact를_dict로_바꾼다` — langgraph `JsonPlusSerializer` 의 전제를 단언한다. docstring도 "전제"라 부른다.
  **잃는 것이 있다** — 라이브러리 업그레이드 감지선이 사라지고 51행이 그 경우 조용히 통과한다. 그래도 남의 코드 동작이라 지운다

`tests/unit/infrastructure/server/test_notifier.py`
- 63행 `test_여러_줄_markdown이_그대로_간다` — 필드 매핑은 52행이 구체값으로 본다. 차이는 `\n` 이 `model_dump()`+`json.dumps` 를 넘는다는 stdlib 사실뿐

`tests/unit/presentation/analysis/test_routes.py`
- 39행 `test_접수하면_202다` — 데코레이터의 `status_code=` 를 FastAPI가 지키는지 본다 → `tests/unit/presentation/test_contract.py` 99행이 `../docs` 와 대조하고 45행이 본문까지 본다

`tests/unit/presentation/chatbot/test_routes.py`
- 51행 `test_승인을_중계하면_204다` — 같은 형태. docstring은 "안 기다린다"고 하지만 본문이 그것을 안 잰다 → 중계는 58행, 응답 집합은 `test_contract.py` 99행

`tests/unit/presentation/test_health.py`
- 16행 `test_health가_200을_돌려준다` — 등록된 라우팅이다 → 21행이 같은 요청으로 본문을 보고, 200이 아니면 거기서 깨진다

### 2차 — 상한까지 남은 38건

1차가 1,977 → 1,038으로 줄였고 사용자 상한(1,000)까지 38건이 남았다. 이슈가 "먼저 접기를
시도하고, 접어서 안 되면 그때 지운다"고 정해서 그 순서로 갔다.

| 무엇 | 전 | 후 | 접었나 지웠나 |
|---|---:|---:|---|
| `tests/unit/rules/test_workflows.py` | 24 | 6 | **접었다.** 세 함수의 파이프라인 파라미터를 걷고, 순회 대상을 인자로 받는 `_dangling_targets` · `_missing_gates` · `_unknown_vars` 를 빼서 `tmp_path` 가짜 파이프라인으로 검증하는 테스트 셋을 새로 더했다 |
| `tests/unit/rules/test_docs_index.py` | 14 | 5 | **접었다.** `test_표의_scope와_status가_문서와_같다` 의 ADR 파라미터를 걷고 어긋난 것을 모아 개수와 함께 터뜨린다. 아래 결함 하나가 여기서 나왔다 |
| `tests/unit/scripts/test_measure_chat_latency.py` | 19 | 0 | **지웠다.** 아래 근거 |

`test_measure_chat_latency.py` 는 접기를 먼저 재봤다. `parametrize` 가 하나도 없어서 접는다는 것이
"한 테스트에 단언 여럿"으로 뭉치는 것뿐이고, 뭉칠 수 있는 자리(`_cold` 4 · `_stat` 3 · `_table` 3 ·
`_rounds` 2 · 로그 파싱 2)를 다 뭉쳐도 9건이 준다. 위 둘을 접은 뒤 값이 1,008이라 상한을 못 넘긴다.
그래서 지웠다. 대상이 `scripts/measure_chat_latency.py` 이고, 이슈가 적은 대로 이 스크립트는
사람이 직접 돌리는 일회성 측정 도구라 깨지면 돌리는 그 자리에서 바로 보인다. 서비스 경로가 아니다.

**여기서 잃은 것을 적어 둔다.** `_collect` 의 예외 격리(칸 하나가 터져도 남은 칸·회차가 계속 돈다,
139·174행)와 캐시 상태 판정(`_cold`, 43~59행)을 보는 자동 검사가 없어졌다. 이 레포에서 가장 자주
반복된 결함이 예외 격리 누락이라, 이건 "안전해서 지운 것"이 아니라 "값이 상한보다 싸서 지운 것"이다.

**접기가 실제로 낸 결함 하나.** `test_docs_index.py` 를 접으면서 `rows[path.resolve()]` 로 조회해서,
표에 줄이 없는 ADR 하나가 `KeyError` 로 함수를 끝내고 뒤의 어긋난 결정을 통째로 가렸다.
「모아서 개수와 함께」가 성립하지 않는 상태였다. `pytest.skip` 을 `continue` 로 바꾸라던 것과
같은 결함이 예외로 나타난 것이다. `_mismatched(paths, rows)` 를 빼고 `.get` 으로 고쳐서 표에 줄이
없으면 위반 한 줄이 되게 했고, `test_표에_없는_결정에서_안_멈춘다` 가 그것을 잰다.
**접을 때는 루프를 끝내는 것이 `skip` 만이 아니다. 조회 예외도 같은 자리다.**

`test_workflows.py` 의 `_missing_gates` · `_unknown_vars` 도 검증 테스트가 파이프라인을 하나만
넘겨서, 첫 파이프라인에서 조기 반환해도 초록이었다. 수집 여유가 없어 테스트를 늘리지 않고
기존 둘을 파이프라인 둘로 강화했다.

**남긴 것.** `tests/unit/rules` 의 나머지 다섯(`test_conventions.py` 10 · `test_markers.py` 8 ·
`test_squash_naming.py` 8 · `test_architecture_doc.py` 4 · `test_assembly_parity.py` 2)은
곱이 실제 대상 수만큼이고 접어도 한 자릿수만 준다. 상한을 이미 넘겼으므로 안 건드렸다.

### 이상해 보여도 남기는 것

세 가지 함정이 반복해서 나왔다. 이것을 모르고 지우면 회귀가 샌다.

1. **"다른 테스트가 덮는다"가 한쪽 방향만인 경우.** `test_catalog.py` 49행은 필터링 **아웃**만
   보므로, 없으면 아무것도 안 돌려주는 `build()` 도 통과한다. 그래서 56행을 남긴다.
   `test_issues.py` 175행과 205행도 같은 짝이다
2. **기본값 되읽기지만 그 기본값이 정책인 경우.** `test_chat_turn.py` 56행(기본 종류가 개인 챗봇),
   `test_settings.py` 173행(SecretStr 유출), `test_result.py` 31행(링크를 본문에서 추론하지 않는다).
   뒤집히면 조용히 사고가 난다
3. **상수 인구조사가 옆 sweep의 공허함을 막는 경우.** `test_settings.py` 80행,
   `test_scoring_rules.py` 29·80행, `test_spec.py` 19·66행. 지우면 파라미터화 sweep이
   0건을 돌면서 초록이 된다

개별로 판단한 것이다. 왼쪽이 지울 뻔한 이유, 오른쪽이 남긴 이유다.

| 어디 | 지울 뻔한 이유 | 남긴 이유 |
|---|---|---|
| `tests/unit/application/analysis/test_callback_policy.py` 88행 | 43·79행이 같은 `:abc` 를 본다 | `parse_origin` 을 직접 부르는 유일한 자리. `urlsplit().port` 의 ValueError를 500이 아니라 None으로 만든다 |
| `tests/unit/application/analysis/test_transcript_analysis.py` 123행 | 이름은 순서인데 단언이 하나다 | 보관 키가 note_id가 아니라 analysis_id임을 못박는 유일한 자리 |
| 같은 파일 215행 | 206행과 겹친다 | 206행은 분석기를 건너뛴 것만 본다. 캐시 경로에서도 callback이 나가는지는 여기서만 본다 |
| 같은 파일 263·272·281행 | 로그 문자열 단언이라 잘 깨진다 | `elapsed=` 와 `exc_info` 는 실패 경로의 운영 계약이다 |
| `tests/unit/application/chatbot/test_chat_policy.py` 32행 | specificity는 `tests/unit/domain/test_chat_turn.py` 88행이 본다 | `_winner` 가 dict 순서가 아니라 specificity로 고르는지 보는 유일한 단언 |
| `tests/unit/application/test_failures.py` 39행 | 35행 파라미터화에 포함된다 | `_CODES` 의 서브클래스 순서 불변식. 순서 뒤집기가 바로 그 실수다 |
| `tests/unit/domain/test_chat_turn.py` 52행 | `None` 기본값 단언이다 | 46행 규칙의 음의 경계. 없으면 과도한 `if not self.note_id` 가드가 전부 통과한다 |
| `tests/unit/domain/test_transcript.py` 98행 | `> 1` 이라 약하다 | 청킹이 거대 조각 하나로 퇴화하면 102행은 공허히 통과하고 이것만 깨진다 |
| 같은 파일 18행 | `return None` 분기라 자명하다 | 과도한 폐기 규칙이 전사를 통째로 버리는 것을 막는 음의 경계 |
| `tests/unit/infrastructure/agent/analysis/test_analyzer.py` 77행 | `test_sections.py` 134행과 겹친다 | `_complete()` 와 `AnalysisResult` 매핑의 유일한 happy path |
| 같은 파일 131행 | 111행과 겹친다 | `_count_attempt` 의 off-by-one 경계 |
| `tests/unit/infrastructure/agent/analysis/test_sections.py` 150행 | 단언 문자열이 스텁의 준비된 답이다 | 재시도 **후** 결과가 실제로 `SECTIONS` 에 들어가는지 보는 유일한 자리 |
| `tests/unit/infrastructure/agent/chatbot/test_provider_guards.py` 57행 | `GUARDS` 표를 그대로 비춘다 | 이름→가드 배선을 보는 유일한 자리 |
| `tests/unit/infrastructure/agent/chatbot/test_history.py` 34·40행 | 서로 함의한다 | 강등 경계의 양쪽 절반. 라운드 수가 바뀌면 함의가 끊긴다 |
| `tests/unit/infrastructure/agent/chatbot/test_orchestrator_routing.py` 60행 | 36행에 갈래 하나 더한 실행이다 | 개방-폐쇄 가드. `route()` 에 분기 이름이 박히면 잡힌다 |
| `tests/unit/infrastructure/agent/chatbot/test_stream_events.py` 211행 | 입력을 그대로 되읽는다 | 도구 인자 누락·정규화는 평가에 실제 회귀다 |
| 같은 파일 268행, `test_provider_model_node.py` 102행 | `text_of` 는 `test_text_of.py` 가 덮는다 | 각각 **호출 자리**를 못박는다. 실패 형태는 거기서 안 부르는 것이다 |
| `tests/unit/infrastructure/agent/chatbot/test_stream_modes.py` 123행 | 114행과 겹친다 | `GraphSession` 안에서 태그가 맞는 번역기로 가는지 보는 유일한 end-to-end |
| `tests/unit/infrastructure/agent/chatbot/test_text_of.py` 10행 | 항등이라 자명하다 | 첫 분기이고, `str` 이 블록 이터러블로 취급되는 것을 막는 유일한 가드 |
| `tests/unit/infrastructure/config/test_aws_secrets.py` 65행 | 값이 스텁에서 온다 | `settings_customise_sources` 가 prod에서 실제로 소스를 끼워야만 값이 온다. 깨지면 기본값 `""` 가 조용히 남는다 |
| `tests/unit/infrastructure/llm/test_embeddings.py` 19·23행 | 통과 값 되읽기다 | 38행은 "새는 게 없다"만 증명한다. 이름이 겹치면 타입이 맞은 채 조용히 틀린다 |
| `tests/unit/infrastructure/llm/test_models.py` 115행 | 헬퍼가 이미 타입을 단언한다 | `bedrock/` 접두사가 클라이언트까지 가는지 보는 유일한 자리 |
| `tests/unit/infrastructure/llm/test_prompts.py` 25행 | 자기가 만든 dict를 되읽는다 | `FALLBACKS` 는 스텁이 아니라 데이터고, `langfuse_prompt is None` 도 같이 못박는다 |
| `tests/unit/infrastructure/persistence/test_checkpoints.py` 66행 | psycopg 동작이다 | 생성자가 연결을 열어 부팅을 막는 사고를 한 줄로 막는다 |
| `tests/unit/infrastructure/observability/test_metrics.py` 357행 | 필드 초기값이라 no-op에도 통과한다 | `usage["output_tokens"]` 로 인덱싱하면 깨진다. 실제 Bedrock 페이로드의 크래시 경로 |
| 같은 파일 249행 | 323행과 겹친다 | "단계 이름 == 대시보드 필드 이름" 계약의 명시 |
| `tests/unit/infrastructure/rendering/test_notes.py` 250·352행 | 부분 문자열 유무 하나다 | 250행은 `NO_SUMMARY` 분기의 음의 절반이고, 352행은 다른 입력이 안 덮는다 |
| `tests/unit/infrastructure/server/test_context_source.py` 132행 | 준비된 JSON 필드를 되읽는다 | `hasAnalysis → has_summary` 개명은 우리 스키마 층의 판단이다 |
| `tests/unit/infrastructure/server/test_notifier.py` 118행 | `raise_for_status` 는 httpx 것이다 | "삼키지 않고 재시도하지 않는다"는 우리 정책이다 |
| `tests/unit/infrastructure/tools/test_result.py` 12·18행 | dataclass 기본값 되읽기로 보인다 | 둘이 짝이 되어 "실패는 접두사가 아니라 타입"을 못박는다 |
| 같은 파일 24행 | 넘긴 문자열을 되읽는다 | `failure()` 가 모델이 보는 본문에 마커를 섞는 것을 막는다 |
| `tests/unit/infrastructure/tools/test_github.py` 18·46행 | 스텁 값 되읽기 절반이 있다 | 요청 경로·Bearer 헤더와 응답 필드→`ToolResult.url` SSE 링크 계약을 같이 본다 |
| `tests/unit/infrastructure/tools/test_catalog.py` 92행 | dict 조회 한 줄이다 | 환각한 도구 이름이 승인 게이트를 터뜨리면 안 된다는 실패 경로 |
| `tests/unit/infrastructure/tools/test_spec.py` 53행 | 38·45행이 함의한다 | 카탈로그 역맵을 spec 목록에 묶는 유일한 자리 |
| `tests/unit/infrastructure/tools/linear/test_summaries.py` 98·110행 | `test_issues.py` 458·467행과 구조가 같다 | `ISSUE_FIELDS` 의 한국어 라벨을 보는 유일한 **양의** 단언이다 |
| `tests/unit/infrastructure/tools/linear/test_issues.py` 361행 | 254행과 payload가 겹친다 | 254행은 전부 준 경우, 361행은 전부 뺀 경우가 `""` 가 아니라 `null` 이 되는지를 본다 |
| `tests/unit/infrastructure/tools/linear/test_boundary.py` 65행 | 스텁 URL을 되읽는다 | 주변 degradation 셋의 happy path 기준점 |
| `tests/unit/infrastructure/tools/linear/test_options.py` 77행 | 경계 sweep과 거의 같다 | sweep은 `data.team` 만 망가뜨린다. 이건 `team.projects.nodes[i]` 깊이라 sweep이 못 간다 |
| `tests/unit/llmops/test_register_datasets.py` 55행 | 20행이 같은 경로로 이름을 본다 | 복붙으로 둘 다 같은 데이터셋 이름이면 20행은 통과한다 |
| `tests/unit/llmops/test_scoring_rules.py` 29·80행, `test_register_datasets.py` 42행 | 상수 인구조사다 | 65·72행이 `>= 2` 같은 임계를 쓴다. 케이스가 줄면 조용히 약해지는 것을 분모 가드가 막는다 |
| `tests/unit/llmops/test_run_naming.py` 6행 | 이름은 순서인데 단언이 순서를 안 본다 | 접두사와 점 결합 형식은 여전히 못박는다. 지우기보다 조이는 게 맞다 |
| `tests/unit/llmops/test_eval_reporting.py` 91·95·100행 | 스텁 값을 되읽는다 | 단언 대상이 실패 메시지의 **서식**이고 그건 우리 판단이다 |
| `tests/unit/llmops/test_chat_rules.py` 104행 | 98행의 커버리지 계산과 중복이다 | 레지스트리 항목을 지나므로 미배선·개명은 여기서만 잡힌다 |
| `tests/unit/presentation/chatbot/test_routes.py` 80행 | 72행과 근접 중복이다 | 72행은 키 집합만 본다. 없는 승인에 `code="INTERNAL"` 이 나가면 여기서만 깨진다 |
| 같은 파일 86행, `test_schemas.py` 97행 | 스키마 쪽은 pydantic enum 검증이다 | 라우트 쪽이 FastAPI 기본 422가 아니라 **400**을 단언한다. 우리 예외 핸들러의 판단이다 |
| `tests/unit/presentation/analysis/test_schemas.py` 113행 | pydantic int 강제 실패다 | 의도한 관대함의 경계. 폐기 필터가 타입 위반까지 삼키지 않음을 증명한다 |
| `tests/unit/presentation/chatbot/test_sse_events.py` 227행 | pydantic discriminated union 디스패치다 | `event` 리터럴이 실제로 discriminator로 배선됐는지 본다 |
| `tests/unit/presentation/chatbot/test_sse.py` 50행 | 프로덕션 호출이 없다 | `KEEPALIVE_FRAME` 을 한 글자 고치면 가짜 이벤트가 서버에 닿는다 |
| `tests/unit/presentation/test_health.py` 21행 | B에 가깝다 | 배포 프로브의 실제 계약이고, 지우는 16행을 포함한다 |

`tests/doubles/` 와 `tests/factories/` 는 어느 파일도 사용처를 잃지 않는다. 삭제되는 파일은 없다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| `PLR0915` 로 함수 길이를 ruff에 넘긴다 | 검사 파일이 한 함수 줄어든다 | 재는 것이 다르다. 지금은 주석·docstring을 뺀 **줄**이고 `PLR0915` 는 **statement** 다. 여러 줄 f-string assert가 statement 1이라 다른 함수 집합이 걸린다. 기본 `max-statements` 가 50이고 30에 대응하는 값이 없다. `ruff check .` 은 `src` 가 아니라 레포 전체를 봐서 `tests/` 와 `scripts/harness_loop/`(이 이슈가 안 건드리기로 한 곳)가 새로 걸린다 |
| 면제 사유를 `# noqa` 로 옮긴다 | dict 하나가 사라진다 | CLAUDE.md가 린터 사정을 코드 옆에 적지 말라고 못박았다. 더 큰 손실은 "지금 몇 개를 봐주고 있나"가 흩어지는 것이다. 그 한 곳이 `ALLOWED_*` 의 존재 이유다 |
| `parametrize` 는 두고 대상 목록만 줄인다 (변경된 파일만) | 수집이 줄고 실패 위치도 남는다 | 무엇이 변경됐는지를 테스트가 알아야 해서 `WF_BASE` 에 기댄다. 브랜치 밖에서 돌리면 0건이 되어 조용히 통과한다. 검사가 꺼지는 경로를 새로 만든다 |
| `tests/unit/rules` 를 pytest 밖의 스크립트로 옮긴다 | 수집 건수 문제가 통째로 사라진다 | 부르는 자리를 새로 만들어야 하고 그것이 `harness/` 수정이다. 지금은 `verify_four` 와 `harness/current/agents/docs-engineer/checks.sh` 가 이미 돌린다. 부르는 자리를 잃는 쪽이 비싸다 |
| 세 파일을 지운다 | 가장 짧은 diff | 이슈가 못박은 것을 어긴다. `test_agents.py` 가 v003 실패(정의만 있고 부르는 자리가 없던 직군 셋)를 막는 유일한 자동 검사다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| 규칙 검사 (`tests/unit/rules`) | 단위. 임시 파일·임시 폴더로 위반을 만들어 빨개지는지 본다 | **실물**. 이 검사의 대상은 레포 자신이라 대역을 끼울 자리가 없다. 위반은 `tmp_path` 에 만들어 넣는다 |
| 삭제한 46건이 덮던 자리 | 단위. 남긴 형제 테스트가 같은 회귀에 빨개지는지 본다 | 지금과 같다. 삭제만 하므로 새 대역이 없다 |
| 전체 | `uv run pytest -m "not eval"` 과 검사 넷 | 실물. eval은 안 돈다 |

접은 검사가 **정말 잡는지**는 지금 통과하는 상태로는 알 수 없다. 그래서 위반을 일부러 넣는
테스트를 케이스 1~6으로 둔다. 순회 대상을 인자로 받는 내부 함수를 하나 빼고, 그 함수에
`tmp_path` 로 만든 가짜 대상을 넘겨서 검사한다. 레포 실물을 건드리지 않는다.

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 31줄짜리 함수가 든 모듈 하나 | 위반 목록에 그 모듈과 함수 이름이 담긴다 | 정상 |
| 2 | 31줄짜리 함수가 든 모듈 **둘** | 목록에 둘 다 담기고, 메시지 첫 머리에 `2개` 가 박힌다. 첫 위반에서 안 멈춘다 | 경계 |
| 3 | 20줄 미만 셸과 300줄 셸을 섞어 넣는다 | 짧은 것은 비율 검사에서 건너뛰고 **긴 것은 계속 측정된다**. 함수가 skip으로 끝나지 않는다 | 경계 |
| 4 | `ALLOWED_FUNCTIONS` 에 있는데 지금은 30줄 아래인 항목 | 낡은 면제 검사가 실패하고 그 키를 알려 준다 | 실패 |
| 5 | `CALLED_ELSEWHERE` 에 있는데 워크플로가 실제로 부르는 직군 | 낡은 면제 검사가 실패하고 그 이름을 알려 준다 | 실패 |
| 6 | `run.sh` 가 없는 직군 폴더 하나 + 계약을 지키는 폴더 여럿 | 위반 목록에 그 직군만 담긴다. 뒤쪽 폴더가 안 가려진다 | 경계 |
| 7 | 46건을 지운 상태로 전체 스위트 | `uv run pytest -m "not eval"` 이 통과한다 | 정상 |
| 8 | 삭제한 A건이 덮던 회귀를 소스에 재현한다 (`_write_success` 가 url을 안 싣게 한다) | 남긴 형제(`test_boundary.py` 75행)가 빨개진다 | 실패 |

8번은 임시로 소스를 고쳐 확인하고 되돌린다. 커밋에 남기지 않고, 결과를 PR 본문에 한 줄로 적는다.

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 건드린다. `tests/unit/presentation/test_contract.py` 는 남긴다. 지우는 `test_routes.py` 39·51행이 보던 상태코드는 그 파일 99행이 계약과 대조한다 |
| 관측 (Langfuse · 로그) | 안 건드린다. `test_metrics.py` 439행만 지우고 나머지 39건은 남는다. 로그 문자열 단언(`test_transcript_analysis.py` 263·272·281행)도 남긴다 |
| 비용 (토큰 · 과금되는 실행) | `tests/evaluation/` 를 안 건드리고 `-m eval` 을 안 돌린다. `test_markers.py` 가 `addopts` 의 `not eval` 을 계속 지킨다 |
| 시크릿 (`toolCredentials` 경로) | 안 건드린다. 「하지 않는 것」에 못박았다. `test_settings.py` 173행(SecretStr 유출 가드)도 남긴다 |
| 하네스 | `harness/` 파일을 하나도 안 고친다. 고치면 모든 직군 `checks.sh` 의 `no_harness_edits` 가 거절한다 |
| `qa-engineer` 게이트 | `checks.sh` 가 spec 케이스 표의 행 수(8) 이하로 늘어난 단언 수를 요구한다. 접기로 `assert not …` 이 13줄, 낡은 면제 검사가 2줄, 케이스 1~6의 새 테스트가 6줄 이상 늘어서 넘긴다. 숫자를 맞추려고 표를 줄인 것이 아니라 8개가 실제로 짤 테스트다 |

## 되돌리는 조건 <!-- designer -->

- **접은 검사가 빨개졌는데 어느 모듈인지 못 찾는 일이 두 번 생기면** 그 파일만 `parametrize` 로
  되돌린다. 지금 실패 메시지에 개수와 목록을 다 담기로 했으므로, 그래도 못 찾으면 설계가 틀린 것이다
- **`ALLOWED_*` 나 `CALLED_ELSEWHERE` 항목이 다섯을 넘으면** 접기가 방치를 감추고 있는 것이다.
  그때는 면제를 지우는 이슈를 따로 판다
- **지운 46건 중 하나가 덮던 회귀가 실제로 새면** 그 테스트를 되살린다. 위 목록이 파일과 줄과
  이유를 갖고 있어서 `git revert` 없이 되살릴 수 있다. 회귀가 두 건을 넘으면 삭제 판정 기준
  ("더 강한 형제가 있으면 지운다") 자체가 틀린 것이니 나머지 삭제도 되돌린다
- **`scripts/measure_chat_latency.py` 의 표가 다시 필요해지면**
  `tests/unit/scripts/test_measure_chat_latency.py` 를 되살린다.
  `git show f0114df:tests/unit/scripts/test_measure_chat_latency.py` 로 통째로 나온다.
  되살릴 조건은 셋 중 하나다. 그 스크립트를 다시 정기로 돌리게 됐다, `_collect` 를 고치게 됐다,
  또는 예외 격리가 깨진 표를 한 번이라도 실제로 받았다
- **`docs-engineer` 가 실제로는 거의 안 뜬다는 것이 확인되면** `tests/unit/rules` 를 도는 자리가
  `verify_four` 하나뿐이 된다. 그때는 접기와 별개로 "이 검사를 누가 돌리나"를 다시 정해야 한다

**「테스트 줄 수가 소스 줄 수를 넘지 않는다」는 이번에 못 지킨다.** 16,058 → 8,620 아래는
7,438줄(테스트의 46%)을 지우라는 뜻인데, 전수 조사로 나온 삭제 가능량은 330줄이고 파라미터 접기는
줄 수를 거의 안 줄인다(순회가 들어와서 순증할 수도 있다). 나머지 7,100줄은 `tests/evaluation/`
(4,652줄, APP-352 소관)과 판단이 있는 테스트에서만 나온다. 지우기 쉬운 것부터 지우는 기준이라
그대로 두면 회귀를 잡던 것을 지우게 된다. 그리고 소스가 줄면 기준선도 내려가는 움직이는 과녁이라
영구 부채가 된다. 줄 수 대신 **수집 건수**를 기준으로 삼는다. 아래 성공 기준이 그것이다.

## 성공 기준 <!-- designer -->

- [ ] `tests/unit/rules` 수집이 100건 아래다 (전 991, 후 71) — `uv run pytest tests/unit/rules --collect-only -q | tail -1`
- [ ] 레포 전체 수집이 1,000건 아래다. 사용자가 정한 상한이다 (전 1,977, 후 992) — `uv run pytest --co -q | tail -1`
- [ ] 한 파일이 60건 넘게 수집하지 않는다 — `uv run pytest tests/unit -m "not eval" --collect-only -q | sed 's/::.*//' | sort | uniq -c | sort -rn | head -3`
- [ ] skip이 늘지 않는다. 접으면서 함수 전체가 skip으로 끝나는 자리가 없다 — `uv run pytest tests/unit/rules -q`
- [ ] 위 삭제 목록 46건이 실제로 없다 — `uv run pytest tests/unit -m "not eval" --collect-only -q | grep -cE 'test_모드는_둘이다|test_health가_200을_돌려준다|test_litellm은_모르는_인자를_조용히_버린다'` 가 `0` 이다
- [ ] 케이스 1~6이 테스트로 존재하고 통과한다 — `uv run pytest tests/unit/rules -q`
- [ ] 전체가 통과한다 — `uv run pytest -m "not eval"`
- [ ] 검사 넷이 통과한다 — `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
- [ ] 남은 테스트가 회귀를 잡는다는 근거가 이 문서에 있다 — 「지우는 것」 목록의 각 줄이 대신 잡는 자리를 파일과 줄로 가리킨다. 케이스 8이 그중 하나를 실제로 재본다
