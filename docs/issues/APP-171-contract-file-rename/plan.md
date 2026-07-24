# APP-171 계약 파일명 갱신과 정합 테스트 복구

## 왜

docs 리포가 계약을 경계별 4개 파일로 재편하면서 `contracts/heymoa-ai.openapi.yml`이
`contracts/openapi3-ai.yml`로 바뀌었다. 이 레포는 옛 이름을 참조하고,
`tests/unit/test_contract_parity.py`는 `git show` 실패 시 무조건 `pytest.skip`이라
정합 테스트 3개가 조용히 건너뛰어지고 있었다. 초록불이지만 아무것도 대조하지 않는 상태다.

## 무엇을 바꾸나

정합 테스트가 새 파일명을 실제로 대조하게 하고, skip은 `../docs`가 없을 때로만 좁힌다.
디렉터리는 있는데 `git show`가 실패하면(파일명이 또 바뀐 경우) skip이 아니라 실패한다.

```mermaid
flowchart TD
    subgraph 전
        A1[git show 실행] -->|실패| A2[무조건 skip]
        A1 -->|성공| A3[대조]
        A2 -.->|초록불이지만 대조 안 함| A4[문제를 못 잡음]
    end
    subgraph 후
        B0{../docs 있나} -->|없다| B1[skip]
        B0 -->|있다| B2[git show 실행]
        B2 -->|실패| B3[fail: stderr 노출]
        B2 -->|성공| B4[대조]
    end
```

## 파일

- `tests/unit/test_contract_parity.py` — `CONTRACT` 새 이름, skip 조건 축소(디렉터리 유무만), 실패 시 stderr 노출
- `CLAUDE.md`, `src/heymoa_ai/application/errors.py` — 계약 원본 경로 주석
- `docs/issues/APP-96-*`, `APP-98-*`, `APP-102-*`의 spec/plan — 옛 파일명 언급
- `src/heymoa_ai/presentation/schemas/chat_events.py` — 삭제된 `agent-chat.components.asyncapi.yml` → `contracts/asyncapi-web-server.yml`
- `src/heymoa_ai/infrastructure/heymoa_server/context_client.py` — `heymoa-server.v2-draft.openapi.yml` → `openapi3-server.yml`
- `tests/unit/test_tsid.py` — 이벤트 정의 출처 주석

## 검증

- `uv run pytest tests/unit/test_contract_parity.py -v`가 skip 아닌 passed 3개
- CONTRACT를 틀린 이름으로 바꾸면 skip이 아니라 fail (skip 축소 확인)
- ruff / mypy / lint-imports / pytest 전체 통과
