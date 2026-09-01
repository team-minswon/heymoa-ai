# 후보 피드의 lane 차단 신호 구현 계획

- 이슈: [APP-523](https://linear.app/minswon/issue/APP-523)
- spec: docs `docs/app-523/lane-block-signal:projects/PRO-42-OpenRouter-게이트웨이-이관/spec/APP-523/spec.md` @ `9ca711e`
- 프로젝트 브랜치: `proj-42 ← dev` (이미 원격에 있다)
- APP 브랜치: `fix/app-523/lane-block-signal` ← `proj-42`
- 병합: APP → `proj-42` 는 squash, `proj-42` → `dev` 는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**프로젝트 브랜치 이름이 레지스트리 패턴과 다르다.** `MOA_PROJECT_BRANCH_PATTERN` 은
`pro-{n}/{project}` 지만 이 레포의 PRO-42 브랜치는 `proj-42` 이고, 이번에 건드리는
`candidate_feed.py` 는 **`dev` 에 없고 `proj-42` 에만 있다.** 패턴대로 새 브랜치를 만들면
대상 파일이 없는 base 가 되므로 기존 브랜치를 그대로 쓴다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 바뀌는 것이 로그 문자열과 주석뿐이라 요청·응답이 그대로다. 피드 경로는 `contracts/specs/openapi3-server.yml` 의 `/internal/v1/notes/{noteId}/context-candidate-operations` 이고 `HttpCandidateFeed.operations` 가 만드는 경로와 같은 것을 확인했다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 잰 것이다. 컨트롤러 최초 커밋은 heymoa-server `origin/proj-33` 의 `b294cf4c`(`git log --diff-filter=A`), `heymoa-app:local` 은 `docker image inspect` 로 그보다 앞선 것을 확인했다. 5xx 가 lane 을 안 세우는 것은 `live_context_responses.py` 의 `read` 와 그 호출자 넷(`candidate_feed.py`, `live_context.py`)에서 확인했다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `_log_isolated` 호출자는 셋이다 — `_isolated`, `_drain_note` 의 일시 실패 갈래, `_blocked`. 이번에 떼는 것은 `_blocked` 하나뿐이라 앞 둘의 접기 동작은 그대로다. 마이그레이션·테스트 더블은 없다. **spec 이 안 짚은 것 둘을 찾았다** — 아래 "spec 이 안 짚은 것" |
| 되돌리기 | 복구 비용은 얼마인가 | 없다. 이 커밋만 revert 하면 원상복구다. 데이터도 계약도 원장도 안 건드린다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | **둘 다 안 났다.** 이미지 재빌드 뒤 짝이 초록이 되는지는 마지막 관문에서 판정하고, 안 되면 spec 을 다시 연다. 짝이 낡은 이미지를 조용히 쓰는 것은 아직 이슈 번호가 없다 |

### spec 이 안 짚은 것

경계를 세면서 둘이 나왔다. **둘 다 새 설계 결정이 아니라 같은 결정의 적용 범위**라서
spec 을 고치지 않고 여기서 처리한다.

- **같은 거짓말이 테스트에도 있다.** `tests/unit/application/live/test_candidate_feed.py:361`
  의 `test_계약_위반은_lane을_세웁니다` docstring 이 "resume 경로도 공유합니다" 를 그대로
  적었다. 소스만 고치면 거짓말이 테스트에 남는다
- **기존 검사 하나가 무의미해진다.** `test_종결된_회의가_돌아와_다시_실패하면_로그가_다시_납니다`
  는 종결 전이가 억제 항목을 버리는 것을 `_log_isolated` 경유로 쟀다. `_blocked` 가
  접기를 안 타게 되면 그 검사는 통과하되 아무것도 증명하지 않는다. 지금 증명하는 것
  ("차단 전이 로그는 매번 난다")으로 docstring 을 고친다

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/services/candidate_feed.py` | `_blocked`(:141)가 일시 실패와 같은 `_log_isolated`(:144)를 불러 "격리했습니다" 로 남긴다 | 자기 자리에서 ERROR 로그를 내고 `lane_status` 와 `error_type` 을 싣는다. `_repeated.pop` 은 그대로 둔다 — 앞선 일시 실패가 남긴 항목을 버리는 자리다 |
| 같은 파일 | `_drain_note`(:133) 주석이 "resume 경로도 공유합니다" 라고 적었다 | 그 경로는 없다. `BLOCKED_CONTRACT` 는 사람이 배포로만 푼다는 사실로 바꾼다 |
| `tests/unit/application/live/test_candidate_feed.py` | :361 docstring 이 같은 거짓말을 반복하고, `test_종결된_회의가…` 는 곧 무의미해진다 | docstring 둘을 사실로 고치고, 차단 전이 로그가 `lane_status` 를 싣는지 보는 검사를 하나 더한다 |

새 파일도 새 폴더도 만들지 않는다. 배치가 애매한 것이 없다.

## 순서

한 단계다. **쪼갤 수 있는 경계가 없다** — 로그를 옮기면 그 자리를 재던 검사가 같이
바뀌므로, 나누면 중간 커밋이 스스로 검증되지 않는다.

### 1. 차단 전이 로그와 그 근거 정정

- 바꾸는 것: `candidate_feed.py` 의 `_blocked` 로그와 `_drain_note` 주석,
  `test_candidate_feed.py` 의 docstring 둘과 새 검사 하나
- 검증: `uv run pytest tests/unit/application/live/test_candidate_feed.py -m "not eval"`
  · `uv run ruff check . && uv run ruff format --check . && uv run mypy`
- 되돌리기: 이 커밋만 revert 하면 원상복구된다

## 마지막 관문

검증 전문을 여기서 한 번 통째로 돌린다. `MOA_USES_PR=true` 라 CI 도 같은 것을 보지만,
**짝은 CI 가 안 돈다** — 이 이슈의 성공 기준 하나가 짝이라 손으로 돌려야 한다.

```
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

그다음 **짝을 돌리기 전에 `heymoa-app:local` 을 heymoa-server `proj-33` 에서 다시 굽는다.**
이 순서를 지켜야 한다 — 지금 이미지로 돌리면 세 건이 그대로 빨갛고, 그 빨강은 이 커밋과
무관하다.

```
uv run pytest -m "pair and not eval"
```

세 건이 초록이 아니면 **거기서 멈춘다.** spec 이 못 본 원인이 하나 더 있는 것이고,
그때는 구현이 아니라 spec 을 다시 여는 것이 먼저다.

`pytest` 에 `-m` 을 줄 때 `not eval` 을 빼면 과금되는 eval 이 같이 돈다.

## 안 하는 것

- **복구 경로 일체.** 근거는 spec 의 "검토한 다른 안" 에 있다
- **막힌 lane 수 지표.** `live_context_progress` 에 시각 컬럼이 생기면 그때다
- **`_repeated.pop` 제거.** `_blocked` 가 접기를 안 타게 되면 이 pop 의 값이 줄지만,
  없애는 것은 spec 에 없는 결정이다. 남은 값(앞선 일시 실패 항목을 버린다)이 있어 둔다
- **짝이 낡은 이미지를 조용히 쓰는 것.** 이번 빨강 셋의 원인이지만 층이 다르다
  (`infra/compose.pair.yml` · `tests/e2e/pair/conftest.py`). 이슈 번호는 아직 없다
