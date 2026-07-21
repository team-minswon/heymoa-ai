# 04 병렬 처리가능한 건 worktree로 분리할거고 issue는 linear, pr 은 github에 올릴거야 우리 issue는 heymoa-ai (tag)로 필터링 받아서 순차적으로 block 되지 않은 이슈를 처리할 생각이야

## 요청

병렬 처리가능한 건 worktree로 분리할거고 issue는 linear, pr 은 github에 올릴거야 우리 issue는 heymoa-ai (tag)로 필터링 받아서 순차적으로 block 되지 않은 이슈를 처리할 생각이야

## 응답

먼저 **막힌 것 세 개** — 전부 네가 직접 해야 하고, 나는 못 한다:

| 블로커 | 확인 결과 | 필요한 조치 |
|---|---|---|
| GitHub remote | `git remote -v` 비어 있음 — origin 없음 | 리포 생성 후 `git remote add origin` |
| gh 인증 | `You are not logged into any GitHub hosts` | `gh auth login` |
| Linear 접근 | MCP 미인증 + `LINEAR_API_KEY` 없음 + linear CLI 없음. **이 세션은 비대화형이라 OAuth를 내가 못 돌린다** | 대화형 `claude` 세션에서 `/mcp`로 Linear 인증, 또는 claude.ai 커넥터 설정 |

---

## 9. 이슈 구동 루프 (새 층)

```
Linear 이슈 루프          ← 병렬 단위는 "이슈"
  └ 이슈 1 = worktree 1 = 브랜치 1 = PR 1
      └ (필요시 brainstorming) → writing-plans → SDD 순차 + 태스크별 리뷰 게이트
```

**SDD의 "구현 서브에이전트 병렬 금지"는 그대로 유지되고, 이것과 모순되지 않는다** — 충돌 지점이 다르다. 한 계획 안의 태스크는 인터페이스와 파일을 공유하지만, 서로 다른 이슈는 worktree로 파일이 갈라진다.

### 이슈 선택 규칙

1. 필터: label `heymoa-ai` + 미완료 상태
2. 블록 판정: Linear의 `blocked by` 관계 중 하나라도 미완료면 skip. **스펙 §12의 의존 그래프와 Linear 관계가 어긋나면 Linear가 진실** (사람이 갱신하는 쪽)
3. 정렬: 블록 해제된 것 중 priority → 생성순
4. 실질적으로 첫 라운드는 무조건 1개다 — A1이 A2~A5 전부를 블록한다. A1 머지 후에야 A2/A4 두 개가 동시에 풀린다

### 브랜치·PR 규약

- 브랜치명은 **Linear가 주는 것 그대로** (`leeswallow/app-72-...`) — 그래야 Linear↔GitHub 자동 연결이 산다
- worktree: `.worktrees/app-72/`, `git check-ignore` 선확인
- PR: **draft로 먼저 열고** CI 통과 후 ready. 제목/본문에 이슈 키(`APP-72`)를 넣어 머지 시 상태 자동 전이
- 태스크당 1커밋 — 리뷰 diff가 태스크 경계와 일치해야 리뷰어가 판정 가능

### 이슈당 brainstorming 여부 — 판정 규칙 하나

> 이슈가 **"무엇"만 말하고 "어떻게"가 스펙에 없으면** brainstorming, 스펙에 이미 있으면 writing-plans 직행.

- A1(스캐폴드), A3(임베딩 적재) → plan 직행
- A2(분석 파이프라인 — 프롬프트·그래프 설계 필요), A4(채팅 루프), A5(도구 실행) → brainstorm 먼저

### 자동화 수준 — b를 추천

| | 범위 | 판단 |
|---|---|---|
| a | 수동. 매번 내가 조회·선택 | 도구 준비만 하면 되지만 반복 비용 |
| **b** | **`/next-issue` 스킬 1개** — 조회·블록필터·worktree·브랜치·플랜까지. 구현은 SDD, PR은 사람 승인 후 | **추천.** 게이트가 사람 손에 남음 |
| c | ralph-loop로 머지되면 다음 이슈 자동 착수 | 리뷰 게이트를 사람이 못 잡음. A1~A5 다 끝나고 반복 작업이 생기면 그때 |

이걸로 **"첫 구현 범위" 질문은 자동 해소된다** — Linear의 A1 이슈가 곧 첫 범위다.

---

## 확인 필요 (3개로 줄었다)

1. **동시 worktree 상한** — 블록 해제된 이슈가 2개 이상일 때 몇 개까지 동시에? 기본값 **2** 제안 (A2/A4가 정확히 그 케이스). 1이면 완전 순차.
2. **Linear 접근 수단** — MCP 인증(리치, 하지만 headless/cron에선 사라짐) vs `LINEAR_API_KEY` + GraphQL 쿼리 15줄(스크립트·훅에서도 재사용 가능). 나중에 c안(자동 루프)까지 갈 생각이면 후자가 맞다.
3. **전체 설계 승인** — 이 9개 섹션으로 spec을 쓸까? (앞서 뒤집힌 3가지 + 훅 차단층 포함 여부도 아직 미답)
