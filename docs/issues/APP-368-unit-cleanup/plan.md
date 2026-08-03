# unit 테스트 정리 — 린터 대용과 목 되읽기 걷어내기 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1["1 `test_code_size.py` 접기"] --> T2["2 `test_shell_size.py` 접기"]
    T2 --> T3["3 `test_agents.py` 접기"]
    T3 --> T4["4 목 되읽기 31건 삭제"]
    T4 --> T5["5 프레임워크 15건 삭제"]
    T5 --> T6["6 삭제가 회귀를 안 뚫는지 확인"]
```

1이 접는 모양을 정하고 2·3이 그것을 따라간다. 그래서 1→2→3은 순서가 있다.
4와 5는 서로 안 기대고 1~3과도 안 기댄다. 파일이 겹치지 않아서 순서를 바꿔도 된다.
6은 4·5가 끝나야 잰다.

## 태스크 <!-- designer -->

### 1. `test_code_size.py` 파라미터 접기

- **고칠 것**: `tests/unit/rules/test_code_size.py`
- **무엇을**: 네 함수의 `@pytest.mark.parametrize` 를 걷고 `MODULES` 순회를 함수 안으로 넣는다.
  위반을 리스트로 모아 `assert not over, f"{len(over)}개 …"` 하나로 터뜨린다.
  순회 대상을 인자로 받는 내부 함수(`_violations(modules)` 꼴)를 빼서 케이스 1·2가 `tmp_path` 로
  만든 가짜 모듈을 넘길 수 있게 한다. `ALLOWED_*` dict는 그대로 둔다.
  키 중 지금은 선을 안 넘는 것이 없는지 보는 단언을 하나 더한다
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 4
- **검증**: `uv run pytest tests/unit/rules/test_code_size.py --collect-only -q | tail -1` 이
  `5 tests collected`(네 함수 + 낡은 면제 1)를 내면 통과입니다

### 2. `test_shell_size.py` 파라미터 접기

- **고칠 것**: `tests/unit/rules/test_shell_size.py`
- **무엇을**: 1과 같은 모양으로 접는다. **72행의 `pytest.skip` 을 `continue` 로 바꾼다** —
  루프 안에서 부르면 함수 전체가 끝나고 종료 코드가 0이라 검사가 조용히 꺼진다.
  `ALLOWED_FILES` 키는 `str(path.relative_to(HARNESS.resolve()))` 형태를 유지한다.
  `HARNESS` 로 쓰면 `current/bin` 유래 항목에서 `ValueError` 가 난다.
  낡은 면제 단언을 하나 더한다. `_scripts()` 와 `FROZEN` 은 안 건드린다
- **덮는 케이스**: spec 「테스트 케이스」의 3, 4
- **검증**: `uv run pytest tests/unit/rules/test_shell_size.py -q` 가 `skipped` 0으로 통과하면 통과입니다

### 3. `test_agents.py` 파라미터 접기

- **고칠 것**: `tests/unit/rules/test_agents.py`
- **무엇을**: 일곱 함수를 같은 모양으로 접는다. **129행의 `pytest.skip` 을 `continue` 로 바꾼다** —
  정렬 두 번째인 `approver` 가 `CALLED_ELSEWHERE` 에 있어서, 그대로 두면 나머지 15개 직군의
  「부르는 자리」 검사가 한 번도 안 돈다.
  「부르는 자리」는 `WORKFLOWS.rglob("*")` 결과와 frontmatter를 루프 밖에서 한 번만 읽는다
  (지금 17번 다시 읽어 O(n²)이다). `CALLED_ELSEWHERE` 중 워크플로가 실제로 부르는 것이 없는지
  보는 단언을 더한다
- **덮는 케이스**: spec 「테스트 케이스」의 5, 6
- **검증**: `uv run pytest tests/unit/rules --collect-only -q | tail -1` 이 100건 아래를 내면 통과입니다

### 4. 목 되읽기 31건 삭제

- **고칠 것**: `tests/unit/application/analysis/test_transcript_indexing.py`,
  `tests/unit/infrastructure/agent/analysis/test_analyzer.py`,
  `tests/unit/infrastructure/agent/chatbot/test_approval_gate.py`,
  `tests/unit/infrastructure/agent/chatbot/test_retrievers.py`,
  `tests/unit/infrastructure/agent/chatbot/test_stream_modes.py`,
  `tests/unit/infrastructure/config/test_policies.py`,
  `tests/unit/infrastructure/llm/test_models.py`,
  `tests/unit/infrastructure/llm/test_prompts.py`,
  `tests/unit/infrastructure/observability/test_metrics.py`,
  `tests/unit/infrastructure/rendering/test_notes.py`,
  `tests/unit/infrastructure/server/test_notifier.py`,
  `tests/unit/infrastructure/tools/linear/test_issues.py`,
  `tests/unit/infrastructure/tools/linear/test_boundary.py`,
  `tests/unit/llmops/test_register_datasets.py`,
  `tests/unit/llmops/test_run_naming.py`
- **무엇을**: spec 「지우는 것 — 목 되읽기 31건」의 목록 그대로 지운다. 목록에 없는 것은 안 지운다.
  `assert_called_*_with` · `assert_not_called` · `toolCredentials` 가 들어간 테스트는 목록에 없다
- **덮는 케이스**: spec 「테스트 케이스」의 7
- **검증**: `uv run pytest tests/unit -m "not eval" -q` 가 통과하고,
  `git diff --stat` 의 삭제 줄이 238줄 근처면 통과입니다

### 5. 프레임워크 동작 확인 15건 삭제

- **고칠 것**: `tests/unit/application/analysis/test_sections_policy.py`,
  `tests/unit/domain/test_chat_turn.py`,
  `tests/unit/infrastructure/config/test_settings.py`,
  `tests/unit/infrastructure/llm/test_models.py`,
  `tests/unit/infrastructure/tools/test_result.py`,
  `tests/unit/infrastructure/server/test_notifier.py`,
  `tests/unit/presentation/analysis/test_routes.py`,
  `tests/unit/presentation/chatbot/test_routes.py`,
  `tests/unit/presentation/test_health.py`
- **무엇을**: spec 「지우는 것 — 프레임워크·라이브러리 동작 15건」의 목록 그대로 지운다.
  `test_models.py` 는 110·147행이 사라지면서 `_openai` · `_bedrock` 헬퍼의 `base` 인자가
  안 쓰이게 되니 같이 정리한다
- **덮는 케이스**: spec 「테스트 케이스」의 7
- **검증**: `uv run pytest tests/unit -m "not eval" -q` 가 통과하고
  `uv run ruff check .` 이 안 쓰는 인자를 안 남기면 통과입니다

### 6. 삭제가 회귀를 안 뚫는지 확인

- **고칠 것**: `src/heymoa/infrastructure/tools/linear/issues.py` (임시로 고쳤다 되돌린다)
- **무엇을**: `_write_success` 가 url을 안 싣게 임시로 고쳐서
  `tests/unit/infrastructure/tools/linear/test_boundary.py` 75행이 빨개지는지 본다.
  확인한 뒤 되돌린다. 커밋에 안 남기고 결과를 PR 본문에 한 줄로 적는다.
  이어서 검사 넷을 돌린다
- **덮는 케이스**: spec 「테스트 케이스」의 8
- **검증**: `uv run pytest -m "not eval"` 과
  `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter` 가
  전부 통과하면 통과입니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 성공 기준 「테스트 줄 < 소스 줄」이 설계를 뒤에서 조종한다 (코끼리·치명) | 고쳤습니다. 전수 조사로 삭제 가능량이 330줄이라는 것이 확인돼서 7,438줄은 도달 불가입니다. 기준을 **수집 건수**로 바꿨고, 왜 줄 수 기준을 버리는지를 spec 「되돌리는 조건」 위에 숫자로 적었습니다 |
| 2. `harness/current/agents/qa-engineer/checks.sh` 가 삭제 이슈를 구조적으로 거절한다 | 반박의 절반이 맞습니다. 게이트는 통과합니다 — 케이스 표 8행에 대해 접기가 `assert not …` 13줄, 낡은 면제 검사 2줄, 케이스 1~6의 새 테스트 6줄 이상을 **늘립니다**. 다만 그 사실을 spec 「걸쳐 있는 것」에 적어 두었고, 8행은 숫자를 맞추려고 정한 것이 아니라 실제로 짤 테스트입니다 |
| 3. `PLR0915` 는 다른 것을 재고 재는 범위도 다르다 | 받아들여서 ruff 이관을 통째로 뺐습니다. 단위(줄 vs statement)·임계값(30에 대응 없음)·범위(`ruff check .` 이 `scripts/harness_loop/` 까지 본다) 셋을 spec 「검토한 다른 안」에 근거로 적었습니다. 구체적으로 몇 개가 갈리는지는 안 세봤고 그 사실을 「확인 못 한 것」에 적었습니다 |
| 4. 사유를 `# noqa` 로 옮기면 주석 규칙과 부딪히고 모이는 자리가 없어진다 | 받아들였습니다. 3번과 같이 사라집니다. `ALLOWED_*` 는 dict 한 곳에 그대로 둡니다 |
| 5. 진짜 손실은 `158 failed` 가 `1 failed` 가 되는 것과 skip 사유가 사라지는 것이다 | 받아들였습니다. 실패 메시지 첫 머리에 `{len(over)}개` 를 박고, skip으로 보이던 예외 규모는 **낡은 면제 검사** 둘로 갚습니다. xdist 걱정이 없다는 지적도 맞아서 설계에 안 적었습니다 |
| 6. 접은 뒤 이 검사를 누가 돌리는지가 없다 | 반박이 부분적으로 틀렸습니다. `verify_four` 를 부르는 자리가 `harness/current/workflows/build/stages/20-checks.sh` 에 있고, `harness/current/agents/docs-engineer/checks.sh` 36행이 `tests/unit/rules` 를 통째로 돕니다. 열어본 세 직군에 없었을 뿐입니다. 표로 spec 「지금 어떻게 생겼나」에 적었습니다. 다만 `docs-engineer` 가 매 이슈 뜨는지는 확인 못 해서 「확인 못 한 것」과 「되돌리는 조건」에 남겼습니다 |
| 7. 목 되읽기 판정이 인자 계약·조기 반환·시크릿 경로를 오폭한다 | 받아들였습니다. `assert_called_*_with` · `assert_not_called` · `toolCredentials` 가 들어간 테스트를 spec 「하지 않는 것」에서 범위 밖으로 못박았고, 전수 조사 결과 삭제 목록 46건에 그 셋은 하나도 없습니다. 판정 기준도 "대신 잡는 자리를 파일과 줄로 못 대면 안 지운다"로 뒤집어서 목록의 모든 줄이 대체 자리를 가리킵니다 |
| 8. 공격 대상인 설계가 `spec.md` 에 없다 (템플릿 원문) | 맞았고 지금 채웠습니다. 케이스 표도 예시 3행이 아니라 실제 8행이고, 경계 3건과 실패 3건이 들어 있습니다 |

반박에 없지만 `harness-workflow-engineer` 가 잡은 것이 하나 더 있어서 태스크 2·3에 넣었습니다.
루프 안의 `pytest.skip` 은 함수 전체를 끝내고 종료 코드가 0이라, 그대로 접으면 검사 둘이
초록인 채로 꺼집니다. `test_agents.py` 는 정렬 두 번째 직군에서 걸립니다.
