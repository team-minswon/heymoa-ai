# 31 내가 배운 내용에서는 이런건 기존 골자에서 subagent를 추가하라고 했어

> 하네스 v0.7.0 · 8aeb2d7

## 요청

내가 배운 내용에서는 이런건 기존 골자에서 subagent를 추가하라고 했어

## 이 턴의 커밋

```
df1fc43 feat(agents): planner·implementer·verifier 서브에이전트 추가
```

## 응답

맞다, 그게 표준 패턴이고 네가 처음 요청한 것도 그거였다(계획·구현·검증 + 오케스트레이터). 내가 "자작 0개"로 좁힌 걸 되돌린다 — 기존 골자(superpowers 흐름)는 그대로 두고 그 위에 이 리포 전용 역할을 얹는다.

결정을 뒤집었으니 문서도 맞춘다 — 설계 문서 §7의 "자작 0개"를 정정:

서브에이전트 3개 추가. 커밋 `df1fc43`.

| 에이전트 | 도구 | 핵심 |
|---|---|---|
| `planner` | Read/Grep/Glob/**Write**/WebFetch | 이슈 → 계획서. **편집 도구 없음** — 코드를 못 쓴다. Global Constraints 블록을 매번 박는다 |
| `implementer` | Read/Edit/Write/Bash/Grep/Glob | 태스크 하나 TDD. 자주 틀리는 5가지 명시 |
| `verifier` | Read/Grep/Glob/Bash/**Write** | 계약·레이어·토큰·테스트 검증. **코드 수정 권한 없음**. 판정을 `task-N-review.md`에 |

각 파일 1.7~1.8KB. 역할별 최소 권한이 실제로 강제된다 — planner는 `Edit`이 없어서 코드를 못 건드리고, verifier도 마찬가지다.

## 뒤집은 결정을 기록에 남겼다

설계 문서 §7의 "자작 0개"를 정정하고 **왜 뒤집었는지**를 같이 적었다:

> superpowers의 프롬프트는 범용이라 이 프로젝트가 뭘 틀리는지 모른다 — 계약 6개 이벤트, 레이어 경계, `toolCredentials` 취급, SSE 함정 4개. 매번 계획서 `Global Constraints`로 실어 나르는 것보다 역할에 박아두는 편이 싸다.

골자는 안 건드렸다. superpowers 흐름(brainstorming → writing-plans → SDD)은 그대로고 그 위에 얹었다. **오케스트레이터는 여전히 안 만든다** — SDD가 그 역할이라 중복이다.

## 부수 효과 하나

v0.1.0에서 "리뷰어 dispatch 시 `task-N-review.md`에 쓰게 지시한다"를 **사람이 매번 기억해야 하는 규약**으로 뒀는데, 이제 `verifier` 역할 정의에 들어갔다. 기억에 의존하던 게 강제로 바뀌었다.

```
ruff ok / mypy 22 files 0 issues / pytest 16 passed
```

⚠️ 서브에이전트는 **다음 세션부터 인식된다.** 이 세션의 에이전트 목록엔 아직 안 뜬다.

다음은 셋 중 하나:
1. PR #1 ready로 전환 + 머지 (APP-69 완료)
2. `verifier`를 PR #1에 실제로 돌려서 역할 정의가 쓸모 있는지 검증
3. Linear에서 다음 이슈 Todo로 올려 SDD 전체 흐름 검증 (미해결 ② 같이 해소)
