---
date: 2026-09-06
scope: harness
status: active
---
# Codex도 같은 하네스를 쓰고 상대 CLI가 리뷰한다

## 무엇을 정했나

레포 스킬은 `.agents/skills`에서 `harness/current/skills`로 연결한다.
공용 moa 플러그인은 복제하지 않는다. 실행 규칙은
[Codex 연결 안내](../../.agents/README.md)와
[교차 리뷰 실행](../../harness/current/skills/code-review/peer-review.md)에 둔다.

## 왜

사용자가 Codex에서도 Claude의 workflow를 사용하고 Claude가 역으로 피어 리뷰하도록
요청했다. 하네스 본문을 복사하면 두 런타임의 규칙이 갈라진다. 같은 원본을 연결하고,
작성한 세션과 다른 제공자의 CLI가 검토하도록 실행 경로만 나눈다.

## 무엇을 잃나

Claude 전용 훅과 역할 YAML은 Codex의 강제 설정이 아니다. 두 CLI의 설치·인증이
필요하고, 리뷰어 실패 시 작업이 멈춘다. 독립 리뷰가 정확성을 보장하지는 않으므로
주 세션의 근거 대조와 사람의 diff 확인을 유지한다.

## 되돌리는 조건

Codex 연결 검사가 CLI 갱신 뒤 두 번 연속 실패하면 해당 연결 사용을 중단하고
발견 경로를 재검토한다. 상대 CLI 리뷰가 재시도까지 실패한 작업이 세 건 쌓이면
사용자와 실행 방식을 다시 정한다. 어느 경우도 같은 제공자의 자체 검토로 자동 대체하지 않는다.
