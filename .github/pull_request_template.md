## Related Issue

<!--
이슈는 Linear에서 관리한다. GitHub 이슈 번호(#123)가 아니라 Linear 식별자를 적는다.
`Closes APP-69` 형식이면 머지 시 Linear 이슈가 자동으로 닫힌다.
브랜치명에도 식별자가 들어가야 Linear가 PR을 잡는다 — `feat/app-69/<영문 slug>`.
-->

- Closes APP-

## Summary

<!--
변경을 1-5개 bullet로 요약해주세요.
복잡한 흐름, 의존 관계, 상태 전이가 있다면 Mermaid 다이어그램 사용을 권장합니다.

예시:
```mermaid
flowchart TD
    A["요청 수신"] --> B["인증/인가"]
    B --> C["도메인 처리"]
    C --> D["응답 반환"]
```
-->

## Verification

<!--
실행한 검증만 체크해주세요.
실패했다가 수정한 명령이 있다면 같이 적어주세요.
-->

- [ ] `uv run ruff check` · `uv run ruff format --check`
- [ ] `uv run mypy`
- [ ] `uv run lint-imports` (레이어 의존 방향)
- [ ] `uv run pytest`
- [ ] 계약 대조 (`uv run pytest tests/unit/test_contract_parity.py` — `../docs`가 있어야 돈다)
- [ ] 프롬프트를 고쳤다면 `uv run pytest -m eval` (과금된다)
- [ ] 수동 검증:

## Impact

<!-- 해당 없으면 `없음`으로 적어주세요. -->

- 계약 (`../docs/contracts/`, SSE 이벤트):
- API:
- DB / 마이그레이션 (Alembic / checkpointer):
- 설정 / 배포:
- 모니터링 / 로그 / 메트릭:

## Checklist

- [ ] PR 범위가 issue의 scope와 일치합니다.
- [ ] 필요한 테스트, 문서, 설정, 마이그레이션을 함께 반영했습니다.
- [ ] secret, token, 개인정보가 포함되지 않았습니다. (`toolCredentials`가 state·로그·checkpoint에 남지 않습니다.)
- [ ] `domain/`·`application/`에 프레임워크 import를 추가하지 않았습니다.
- [ ] AI가 생성하거나 크게 수정한 내용은 사람이 검토했습니다.

## Notes

<!--
리뷰어가 판단해야 할 설계 선택, 트레이드오프, 아직 애매한 부분을 적어주세요.
agent가 작성한 PR이라면 확인한 사실과 추정한 내용을 구분해주세요.
-->

-
