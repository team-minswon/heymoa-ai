# APP-452 실시간 맥락 분류 v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** heymoa-ai가 snapshot/classification 계약을 소유하고, 전사 window와 candidate head를 한 번의 모델 호출로 최대 7개의 검증·해소된 semantic delta로 바꾼다.

**Architecture:** 표준 라이브러리 dataclass와 `StrEnum`으로 application 계약을 먼저 정의한다. 순수한 context builder, deterministic shortlist, schema/resolve를 각각 분리하고 infrastructure classifier가 이들을 한 번의 structured-output 호출로 조립한다. APP-466은 `ContextClassifier` port만 호출하고 APP-453은 같은 DTO의 Spring wire adapter와 apply를 구현한다.

**Tech Stack:** Python 3.12, dataclasses, tsidpy, Pydantic v2 structured output, LangChain `BaseChatModel`, LangGraph `StateGraph`, `tiktoken==0.13.0`, networkx, pytest, ruff, mypy, import-linter

**Spec:** [`spec.md`](spec.md)

**Runtime Pins:** classifier model `gpt-5.6-luna`, reasoning effort `low`, encoding `o200k_base`,
`tokenizerVersion=tiktoken:0.13.0:o200k_base`, structured output `RawModelOutput(deltas: list[JsonValue])`
with `method="function_calling"`, `strict=False`, `include_raw=True`

## Global Constraints

- [`spec.md`](spec.md)의 operation·예산·evidence source·의미 경계·식별자 규칙을 구현 중 다시 정의하지
  않는다. 값이나 wire shape 변경이 필요하면 먼저 spec과 두 서비스 계약을 재합의한다.
- Snapshot 하나당 모델 호출은 정확히 한 번이며 APP-452는 분류·검증·ID 해소까지만 소유한다. 저장,
  apply 결과, watermark, retry, outbox는 APP-466/453 경계다.
- 모델에는 candidate/segment ID를 노출하지 않고, content·window·shortlist를 절단 또는 조용히 누락하지
  않는다.

## 기존 모듈 재사용 원칙

- 새 helper를 설계하기 전에 표준 라이브러리, 현재 direct dependency, 유지보수되는 PyPI package 순으로
  탐색하고, 계약 적합성·Python 3.12 지원·타입 정보·테스트 가능성을 확인한다. 채택/기각 근거는 해당 Task에
  한 줄로 남긴다.
- TSID 생성·parse는 이미 production dependency인 `tsidpy`의 `TSID.create()`와
  `TSID.from_string()`을 쓴다. 별도 Crockford codec이나 timestamp/random generator를 만들지 않는다.
  `tsidpy 1.1.5`가 상위 bit가 넘치는 문자열을 normalize하는 동작은 parse 뒤 canonical round-trip
  equality로 막는다. APP-452는 별도 TSID regex/type을 복사하지 않고 선행 이슈가 정상화한 공통 `Tsid`
  adapter와 schema를 참조한다.
- Pipeline은 레포가 이미 쓰는 `langgraph.graph.StateGraph`로
  `BUILD_CONTEXT → SHORTLIST → INVOKE_MODEL → VALIDATE_RESOLVE`를 조립한다. One-shot graph라
  checkpointer와 `RetryPolicy`는 쓰지 않고 APP-466의 단일 deadline과 모델 1회 호출을 보존한다.
- Structured output과 item별 discriminated union은 기존 `BaseChatModel.with_structured_output`, Pydantic
  `TypeAdapter`를 쓴다. JSON schema parser를 만들지 않는다.
- Eval의 maximum bipartite matching은 직접 augmenting-path 알고리즘을 만들지 않고 `networkx`를 dev
  direct dependency로 고정해 사용한다.
- APP-466에서 canonical payload hash를 구현할 때는 `rfc8785`를 direct dependency로 고정한다. 이
  브랜치에서 canonical JSON serializer를 새로 만들지 않는다. APP-452는
  docs APP-453 spec의 `docs/payload-hash-v1.yml`에 schema version, canonical bytes, SHA-256과 거부
  vector를 고정하고, 이 레포의 동일 fixture와 APP-466/453 adapter가 같은 값으로 교차 검증한다.
- Token budget, line/source mapping, operation invariant, shortlist score는 제품 계약 자체이므로 기존
  library가 대신하지 못하는 작은 pure function으로만 둔다.
- 주석과 docstring은 한국어 존댓말, `docs/` 설명 산문은 평어로 쓴다.
- pytest에 `-m`을 직접 주면 반드시 `not eval`을 포함한다.
- 구현 전에 [`spec.md`](spec.md)의 OpenAPI·AsyncAPI proposal이 heymoa-server와 ontology research
  담당자에게 ruling 반영본으로 재검토되어 각각 최종 `AGREED`를 다시 받아야 한다. 생성물인 canonical server OpenAPI는 APP-453 구현 뒤
  server code에서 생성하며 proposal YAML을 직접 복사해 덮지 않는다.

---

### Prerequisite: 공통 TSID 계약 정상화 — 별도 선행 이슈

이 작업은 APP-452/453 구현 범위에 섞지 않는다. server, AI, docs/contracts repo별 하위 이슈가 아래 완료
조건을 모두 증빙한 뒤에만 APP-452 production/test code를 시작한다.

| 하위 이슈 | 소유 범위 | APP-452 차단 해제 조건 |
|---|---|---|
| server | Spring 발급자·validator·Flyway audit/CHECK·DocsTest/AsyncAPI 생성물 | audit 0건, canonical CHECK 설치, generated contract 갱신 |
| AI | `tsidpy` 발급/parse adapter·Pydantic `Tsid`·Python golden vector | parse round-trip golden과 ingress 보존 test 통과 |
| docs/contracts | common conventions·contract patch version/changelog·web mirror·consumer inventory | 구 정규식 0건, 외부 consumer compatibility와 한 release metric 0건 |

- [ ] Spring `@Tsid`/`TSID.Factory`, AI `tsidpy` production 발급자 property test가 canonical 문자열만
  만든다
- [ ] 모든 TSID PK/FK, `utterance_id`, polymorphic resource ID, approval 관련 컬럼 manifest와 read-only
  production audit 결과가 noncanonical 0건이다
- [ ] Flyway가 같은 audit를 fail-fast로 반복하고, 각 nullable/non-null TSID 컬럼에 canonical CHECK를
  설치하며, 새 13-char ID 컬럼 inventory 누락 schema test가 있다
- [ ] Spring shared validator는 `TSID.isValid(value)`뿐 아니라 parse → `toString()` 원문 equality를
  검사하고 ToolApproval 및 모든 TSID path/query/body에 적용한다
- [ ] AI Pydantic `Tsid`와 approval 발급/수신도 `tsidpy` parse round-trip을 공유한다
- [ ] `0/F` 허용, `G/Z`, `I/L/O/U`, 소문자, 12/14자, package alias 반례 거부의 Kotlin/Python golden
  vector가 같다
- [ ] common conventions, server DocsTest/AsyncAPI, AI contract, generated docs와 web mirror를 contract
  patch version/changelog와 함께 갱신하고 구 정규식이 0건이다
- [ ] 외부 consumer가 자체 TSID 발급자가 아님을 확인하고 internal invalid-canonical metric이 한 release
  cycle 0이다

Audit가 1건이라도 나오거나 consumer inventory가 불완전하면 자동 normalize하지 않는다. 별도 remediation
이 끝날 때까지 APP-452는 blocked다.

---

### Task 0: AI 소유 contract proposal 최종 합의

**Files:**
- Modify: `docs/issues/APP-452-context-classifier/spec.md`
- Modify: `docs/issues/APP-452-context-classifier/plan.md`

**Produces:** snapshot/apply/recovery REST proposal, self-contained outbox message proposal, ruling 반영 후
양 담당자의 최종 `AGREED`

- [ ] **Step 1: canonical 계약과 실제 server lifecycle 대조**

```bash
git -C ../docs fetch origin -q
git -C ../docs show origin/main:contracts/README.md
git -C ../docs show origin/main:contracts/specs/openapi3-server.yml
git -C ../docs show origin/main:contracts/specs/asyncapi-web-server.yml
```

`openapi3-server.yml`은 server code와 `ControllerDocsTest`의 빌드 생성물이므로 직접 수정하지 않는다.
현재 docs checkout도 읽거나 수정하지 않고 `origin/main:<path>`만 읽는다.
공통 `Tsid` 정상화 선행 이슈의 audit·migration·contract artifact 완료 증빙도 확인한다.

- [ ] **Step 2: proposal 문법과 기계 제약 검증**

- OpenAPI 3.0.1 validator를 통과한다
- 여섯 operation이 `oneOf`/discriminator로 필수·금지 필드를 강제한다
- evidence role 조합과 RESOLVE result kind를 schema에서 거부한다
- `RESOLVE` result kind는 QUESTION을 제외한
  `AGENDA | DECISION | ACTION_ITEM | ISSUE | STATUS_REPORT | INSIGHT`만 허용한다
- `RESOLVE.results`는 1~3개이며 result별 evidence/anchor를 갖고 top-level 단일 result 필드는 금지한다
- line map 해소 뒤 semantic evidence=BATCH, REFERENCES=BATCH/WINDOW, context anchor=WINDOW source
  규칙과 non-REFERENCES BATCH evidence 최소 1개를 강제한다
- 모든 외부 domain ID가 13자리 TSID schema를 참조한다
- 응답은 server의 `AppResponse<{data}>` 봉투를 명시한다
- 오류 details는 `List<AppErrorDetail>?`이고 snapshot 409도 같은 오류 봉투를 쓴다
- AsyncAPI 3.0 validator를 통과하고 immutable revision/evidence/anchor payload를 포함한다
- revision snapshot은 생성 당시 workspace/project/note, actorId/sourceRunKey를 보존한다
- RESOLVE revision·resolution·link key의 교차 필드 불변식을 APP-453 테스트 항목으로 고정한다
- AsyncAPI는 `OUTBOX_ONLY`이며 publisher `operations`, server, binding을 선언하지 않는다

- [ ] **Step 3: 전사 확정 race와 교차 언어 hash golden vector 고정**

- partial/provider token은 입력이 아니고 DB commit된 non-empty segment만 입력이다
- stop drain의 마지막 segment commit 뒤에만 종료 boundary를 확정한다
- 새 final이 `toSequence` 뒤에 commit돼도 현재 snapshot은 stale이 아니며 EndMeeting/apply는 Note row
  lock 순서로 applied/stale을 결정한다
- RFC 8785 + NFC + UTC millisecond timestamp를 Python/Kotlin에서 같은 SHA-256으로 계산한다
- 원문/NFC 후 중복 key, non-finite·비-JCS number, sub-millisecond timestamp를 양쪽에서 거부한다

- [ ] **Step 4: 두 담당자 독립 검토와 재검토**

heymoa-server 담당자는 endpoint/envelope, CAS, runKey, hash, meeting-end race, apply transaction/outbox를
검토한다. ontology research 담당자는 operation, revision transition, evidence 귀속, resolution,
self-contained event, canonical 승격 경계를 검토한다. 한쪽이라도 `CHANGES_REQUESTED`면 문서만 고쳐
둘 모두 다시 검토한다.

- [ ] **Step 5: 최종 합의 기록**

두 pane의 마지막 결론이 모두 정확히 `AGREED`인지 다시 확인하고 검토한 spec commit SHA와 함께 APP-452에
기록한다. 그 뒤 변경 요약·남은 위험·검증 결과를 사용자에게 제시해 최종 검토를 요청한다. 사용자도
명시적으로 승인하기 전에는 Task 1이나 production/test code를 시작하지 않는다.

---

### Task 1: AI 소유 snapshot/classification 계약

**Files:**
- Create: `src/heymoa/domain/value_objects/live_context.py`
- Create: `src/heymoa/application/dto/live_context.py`
- Create: `src/heymoa/application/interfaces/live/__init__.py`
- Create: `src/heymoa/application/interfaces/live/classifier.py`
- Modify: `src/heymoa/domain/value_objects/__init__.py`
- Modify: `src/heymoa/application/dto/__init__.py`
- Test: `tests/unit/application/live/test_contract.py`

**Interfaces:**
- Consumes: 선행 이슈의 `heymoa.application.identifiers.tsid.Tsid`, `parse_tsid`
- Produces: `ClassificationSnapshot`, `ContextClassifier.classify(snapshot, *, run_key)`, `ClassificationResult`와 모든 enum/dataclass

- [ ] **Step 1: operation과 snapshot invariant의 실패 테스트 작성**

```python
def test_종료된_회의는_경계가_필수다() -> None:
    snapshot = snapshot_of(meeting_ended=True, boundary_sequence=None)
    with pytest.raises(ValueError, match="종료 경계"):
        validate_snapshot(snapshot, TokenizerStub())


def test_batch_sequence는_빠짐없이_연속이어야_한다() -> None:
    snapshot = snapshot_of(segments=(segment(4), segment(6)), from_sequence=4, to_sequence=6)
    with pytest.raises(ValueError, match="연속"):
        validate_snapshot(snapshot, TokenizerStub())


def test_부적합한_candidate_head를_조용히_누락하지_않는다() -> None:
    snapshot = snapshot_of(candidates=(candidate(content="가" * 501),))
    with pytest.raises(ValueError, match="candidate content"):
        validate_snapshot(snapshot, TokenizerStub())


def test_snapshot은_공통_TSID_type을_그대로_쓴다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    snapshot = snapshot_of(note_id=note_id)
    assert snapshot.note_id is note_id
    assert get_type_hints(ClassificationSnapshot)["note_id"] is Tsid
```

Invalid/alias/lowercase와 package round-trip 검증은 선행 공통 TSID 이슈의 golden test가 소유한다. 이
feature는 같은 test를 복사하지 않고 공통 adapter를 통과한 값이 DTO 경계에서 type/canonical string을
그대로 보존하는지만 확인한다.

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/unit/application/live/test_contract.py -q`

Expected: `ModuleNotFoundError: heymoa.application.dto.live_context`

- [ ] **Step 3: enum과 immutable DTO 최소 구현**

```python
class CandidateKind(StrEnum):
    AGENDA = "AGENDA"
    DECISION = "DECISION"
    ACTION_ITEM = "ACTION_ITEM"
    ISSUE = "ISSUE"
    QUESTION = "QUESTION"
    STATUS_REPORT = "STATUS_REPORT"
    INSIGHT = "INSIGHT"


class Operation(StrEnum):
    CREATE = "CREATE"
    AMEND = "AMEND"
    CORRECT = "CORRECT"
    RETRACT = "RETRACT"
    RESOLVE = "RESOLVE"
    REAFFIRM = "REAFFIRM"


from heymoa.application.identifiers.tsid import Tsid


@dataclass(frozen=True, slots=True)
class ClassificationSnapshot:
    snapshot_key: str
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None
    from_sequence: int
    to_sequence: int
    batch: tuple[TranscriptSegment, ...]
    before_sequence: tuple[TranscriptSegment, ...]
    candidates: tuple[CandidateHead, ...]


class ContextClassifier(ABC):
    @abstractmethod
    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        """분류하지 못하면 실패를 빈 결과로 바꾸지 않고 예외를 올립니다."""
```

`live_context.py`에는 `CandidateStatus(OPEN|CLOSED)`, `CloseReason(RETRACTED|RESOLVED)`,
`EvidenceRole`, `LineSource`, `SelectionChannel`, `DropReason`도 같은 방식으로 정의한다.
`dto/live_context.py`에는 다음 frozen dataclass를 정확한 이름으로 둔다.

```python
type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]

TranscriptSegment(segment_id: Tsid, sequence: int, text: str)
CandidateHead(candidate_id: Tsid, ordinal: int, revision: int, kind: CandidateKind,
              status: CandidateStatus, close_reason: CloseReason | None, content: str,
              created_sequence: int, last_evidence_sequence: int,
              ai_semantic_revision_count: int)
RenderedLine(line: int, source: LineSource, segment_id: Tsid, sequence: int,
             start_offset: int, end_offset: int, rendered_text_hash: str)
ShortlistedCandidate(ordinal: int, candidate_id: Tsid, channel: SelectionChannel)
ResolvedEvidence(role: EvidenceRole, line: RenderedLine)
CreateDelta(output_ordinal: int, result_kind: CandidateKind, content: str,
            evidence: tuple[ResolvedEvidence, ...], context_anchors: tuple[RenderedLine, ...])
AmendDelta(output_ordinal: int, target_candidate_id: Tsid, expected_target_revision: int,
           content: str, evidence: tuple[ResolvedEvidence, ...],
           context_anchors: tuple[RenderedLine, ...])
CorrectDelta(output_ordinal: int, target_candidate_id: Tsid, expected_target_revision: int,
             content: str, evidence: tuple[ResolvedEvidence, ...],
             context_anchors: tuple[RenderedLine, ...])
RetractDelta(output_ordinal: int, target_candidate_id: Tsid, expected_target_revision: int,
             evidence: tuple[ResolvedEvidence, ...], context_anchors: tuple[RenderedLine, ...])
ResolveResult(result_ordinal: int, result_kind: CandidateKind, content: str,
              evidence: tuple[ResolvedEvidence, ...], context_anchors: tuple[RenderedLine, ...])
ResolveDelta(output_ordinal: int, target_candidate_id: Tsid, expected_target_revision: int,
             results: tuple[ResolveResult, ...])
ReaffirmDelta(output_ordinal: int, target_candidate_id: Tsid, expected_target_revision: int,
              evidence: tuple[ResolvedEvidence, ...], context_anchors: tuple[RenderedLine, ...])
ResolvedDelta = CreateDelta | AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta
DroppedDelta(output_ordinal: int, reason: DropReason, raw_delta: JsonValue)
ClassificationResult(raw_delta_count: int, deltas: tuple[ResolvedDelta, ...],
                     drops: tuple[DroppedDelta, ...], line_map: tuple[RenderedLine, ...],
                     shortlist: tuple[ShortlistedCandidate, ...], partial_invalid: bool,
                     semantic_unit_count: int, raw_delta_saturated: bool,
                     semantic_unit_saturated: bool, model_version: str, prompt_version: str,
                     tokenizer_version: str, shortlist_version: str)
```

각 resolved delta class는 생성자 인자가 아닌 명시적 `operation: ClassVar[Operation]` discriminator를
갖는다. 예를 들어 `CreateDelta.operation = Operation.CREATE`, `ResolveDelta.operation =
Operation.RESOLVE`다. `CREATE`에는 target 속성을 만들지 않고 operation별 금지 필드를 타입 표면에서도
유지한다. `ClassVar`는 `dataclasses.asdict()`에 포함되지 않으므로 APP-466 wire mapper가
`{"operation": delta.operation.value, **asdict(delta)}`처럼 discriminator를 명시적으로 삽입한다. 여섯
resolved DTO 모두 serialize → JSON → OpenAPI request shape round-trip test를 통과해야 한다.

- [ ] **Step 4: 계약 테스트 통과 확인**

Run: `uv run pytest tests/unit/application/live/test_contract.py -q && uv run lint-imports --cache-dir .cache/import-linter`

Expected: PASS, import contracts kept

- [ ] **Step 5: 계약 커밋**

```bash
git add src/heymoa/domain/value_objects/live_context.py src/heymoa/application/dto/live_context.py src/heymoa/application/interfaces/live tests/unit/application/live/test_contract.py
git commit -m "feat: [APP-452] 실시간 분류 계약 추가"
```

### Task 2: 300-token window와 provenance line map

**Files:**
- Create: `src/heymoa/application/interfaces/live/tokenizer.py`
- Create: `src/heymoa/infrastructure/llm/tokenizer.py`
- Create: `src/heymoa/infrastructure/agent/live/__init__.py`
- Create: `src/heymoa/infrastructure/agent/live/context.py`
- Test: `tests/unit/infrastructure/agent/live/test_context.py`

**Interfaces:**
- Consumes: `ClassificationSnapshot`, `RenderedLine`
- Produces: `TokenCodec`, `TiktokenCodec`, `build_context(snapshot, tokenizer, max_window_tokens=300) -> RenderedContext`

- [ ] **Step 1: whole/partial segment와 NFC hash 실패 테스트 작성**

```python
def test_window는_경계_segment의_가장_긴_suffix만_쓴다() -> None:
    built = build_context(snapshot_before("하나 둘", "셋 넷 다섯"), WordCodec(), 4)
    assert built.window_texts == ("둘", "셋 넷 다섯")
    assert built.line_map[0].start_offset == 3
    assert built.line_map[0].end_offset == 4


def test_line_hash는_실제로_렌더링한_NFC_문자열의_sha256이다() -> None:
    built = build_context(snapshot_before("e\u0301"), WordCodec(), 3)
    assert built.line_map[0].rendered_text_hash == hashlib.sha256("é".encode()).hexdigest()
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_context.py -q`

Expected: FAIL because `build_context` is missing

- [ ] **Step 3: token codec와 context builder 구현**

```python
class TokenCodec(ABC):
    @property
    @abstractmethod
    def version(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def size_of(self, text: str) -> int:
        raise NotImplementedError

    @abstractmethod
    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        """Code point 경계에서 limit에 들어오는 가장 긴 suffix와 시작 offset을 반환합니다."""


@dataclass(frozen=True, slots=True)
class RenderedContext:
    window_texts: tuple[str, ...]
    batch_texts: tuple[str, ...]
    line_map: tuple[RenderedLine, ...]
```

`build_context`는 batch line을 모두 먼저 예약하고, 이전 segment를 역순으로 검사해 300-token
예산을 채운 뒤 원래 순서로 되돌린다. 부분 segment는 `TokenCodec.longest_suffix`만 사용한다.

- [ ] **Step 4: 경계값 테스트 통과 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_context.py -q`

Expected: PASS for 299/300/301 token cases and Unicode offsets

- [ ] **Step 5: window 커밋**

```bash
git add src/heymoa/application/interfaces/live/tokenizer.py src/heymoa/infrastructure/llm/tokenizer.py src/heymoa/infrastructure/agent/live tests/unit/infrastructure/agent/live/test_context.py
git commit -m "feat: [APP-452] 실시간 전사 window 구성"
```

### Task 3: deterministic shortlist v1

**Files:**
- Create: `src/heymoa/application/policies/classification.py`
- Create: `src/heymoa/infrastructure/agent/live/shortlist.py`
- Test: `tests/unit/infrastructure/agent/live/test_shortlist.py`

**Interfaces:**
- Consumes: `CandidateHead`, `TokenCodec`, `RenderedContext`
- Produces: `ClassificationPolicy`, `shortlist(snapshot, context, tokenizer, policy) -> ShortlistResult`

- [ ] **Step 1: 삽입 순서·동점·예산 실패 테스트 작성**

```python
def test_recent_kind_lexical_hybrid_순서와_channel이_결정적이다() -> None:
    result = shortlist(ranking_snapshot(), rendered("API 2026-09-01 정정"), WordCodec(), policy())
    assert [(item.ordinal, item.channel) for item in result.items[:4]] == [
        (9, SelectionChannel.RECENT),
        (8, SelectionChannel.RECENT),
        (7, SelectionChannel.RECENT),
        (2, SelectionChannel.KIND_LEXICAL),
    ]


def test_1500_token을_넘는_candidate는_자르지_않고_건너뛴다() -> None:
    result = shortlist(budget_snapshot(), rendered("배포"), WordCodec(), policy(token_budget=5))
    assert [item.ordinal for item in result.items] == [1, 3]
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_shortlist.py -q`

Expected: FAIL because `shortlist` is missing

- [ ] **Step 3: spec의 v1 계산식 그대로 구현**

```python
@dataclass(frozen=True, slots=True)
class ClassificationPolicy:
    max_deltas: int = 7
    max_window_tokens: int = 300
    max_shortlist_items: int = 12
    max_shortlist_tokens: int = 1_500
    max_candidate_codepoints: int = 500
    max_candidate_tokens: int = 512
    prompt: str = "live/context-classifier"
    shortlist_version: str = "v1"


@dataclass(frozen=True, slots=True)
class ShortlistResult:
    heads: tuple[CandidateHead, ...]
    items: tuple[ShortlistedCandidate, ...]
```

Lexical set, 양방향 3-gram containment, identifier, cue를 작은 pure helper로 두고 spec의
`0.35/0.35/0.20/0.10` 계산과 `lastEvidenceSequence DESC, ordinal ASC` 동점을 그대로 쓴다.
정규화는 NFC, casefold, Unicode whitespace 연속을 ASCII space 하나로 축약한다. Identifier token은
`ISO_DATE → ASCII_IDENTIFIER → NUMBER` precedence로 추출하고, 앞 단계가 소비한 span은 재사용하지
않는다. Category prefix를 포함한 canonical token set으로 dedupe하며 identifier score는
`min(1.0, |intersection| / 3.0)`이다. Cue는 batch-only `re.search`로 판정하고 OPEN candidate와 하나
이상 match하면 1.0, 아니면 0.0이다. Lexical Jaccard, 3-gram containment, identifier에서 빈 집합이나
0 denominator는 항상 0.0이다. 이 규칙이나 regex 목록이 바뀌면 `shortlistVersion`을 올린다.

- [ ] **Step 4: shortlist 테스트 통과 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_shortlist.py -q`

Expected: PASS including 11/12/13 items and 1499/1500/1501 token boundaries

- [ ] **Step 5: shortlist 커밋**

```bash
git add src/heymoa/application/policies/classification.py src/heymoa/infrastructure/agent/live/shortlist.py tests/unit/infrastructure/agent/live/test_shortlist.py
git commit -m "feat: [APP-452] 후보 shortlist v1 추가"
```

### Task 4: structured output schema와 후보별 validation/resolve

**Files:**
- Create: `src/heymoa/infrastructure/agent/live/schema.py`
- Create: `src/heymoa/infrastructure/agent/live/resolve.py`
- Test: `tests/unit/infrastructure/agent/live/test_schema.py`
- Test: `tests/unit/infrastructure/agent/live/test_resolve.py`

**Interfaces:**
- Consumes: `RenderedContext`, `ShortlistResult`, application enums/DTO
- Produces: `RawModelOutput`, item별 `ModelDelta` adapter,
  `resolve(output, snapshot, context, shortlist, versions) -> ClassificationResult`

- [ ] **Step 1: 여섯 operation matrix의 실패 테스트 작성**

```python
@pytest.mark.parametrize(
    ("operation", "extra", "message"),
    [
        ("CREATE", {"targetOrdinal": 1}, "targetOrdinal"),
        ("REAFFIRM", {"content": "바뀐 값"}, "content"),
        ("RETRACT", {"resultKind": "DECISION"}, "resultKind"),
        ("AMEND", {"evidence": [{"role": "REFUTES", "line": 2}]}, "evidence"),
    ],
)
def test_operation별_금지_필드를_거부한다(operation: str, extra: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        TypeAdapter(ModelDelta).validate_python(raw_delta(operation, **extra))


def test_schema_invalid_item만_drop하고_유효_item은_보존한다() -> None:
    raw = RawModelOutput(deltas=[valid_create(), {"operation": "AMEND", "unexpected": True}])
    result = resolve(raw, snapshot(), context(), shortlist(), VERSIONS)
    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]
    assert result.drops[0].reason is DropReason.SCHEMA_INVALID
    assert result.drops[0].raw_delta == raw.deltas[1]


@pytest.mark.parametrize("bad_line", ["2", True, 2.0])
def test_json_type_coercion을_허용하지_않고_item만_drop한다(bad_line: object) -> None:
    raw = RawModelOutput(deltas=[valid_create(), raw_create(line=bad_line)])
    result = resolve(raw, snapshot(), context(), shortlist(), VERSIONS)
    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]
    assert result.drops[0].reason is DropReason.SCHEMA_INVALID
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_schema.py -q`

Expected: FAIL because `ModelDelta` is missing

- [ ] **Step 3: strict discriminated union 구현**

```python
STRICT = ConfigDict(extra="forbid", strict=True)


class Evidence(BaseModel):
    model_config = STRICT
    role: Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"]
    line: StrictInt


class RawModelOutput(BaseModel):
    model_config = STRICT
    deltas: list[JsonValue] = Field(max_length=7)


class CreateDelta(BaseModel):
    model_config = STRICT
    operation: Literal["CREATE"]
    result_kind: Literal["AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"] = Field(alias="resultKind")
    content: StrictStr
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[int] = Field(alias="contextAnchors", max_length=3)
```

모델-facing schema는 strict `validate_python`에서도 JSON string을 받도록 application `StrEnum` 대신
string `Literal`을 쓰고 resolver에서 application enum으로 변환한다. 모든 line, ordinal, revision은
`StrictInt`, content는 `StrictStr`로 선언한다. 따라서 문자열 숫자, bool-as-int, 정수 대신 float를
coercion하지 않는다.

나머지 다섯 model도 spec 표의 required/forbidden 필드가 JSON schema 자체에 드러나도록 별도
class로 만든다. Model-facing `ResolveDelta`는 top-level resultKind/content/evidence를 금지하고
`results: list[ModelResolveResult]`를 1~3개 요구하며, `ModelResolveResult`는 ordinal 없이 non-QUESTION
kind와 자기 content, evidence, contextAnchors를 갖는다. Resolver가 array index를 application
`ResolveResult.result_ordinal`로 부여한다. 아래 union으로 묶는다.

```python
ModelDelta = Annotated[
    CreateDelta | AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta,
    Field(discriminator="operation"),
]
```

Top-level structured output은 `RawModelOutput`까지만 파싱한다. `resolve`가 각 `JsonValue` item을
`TypeAdapter(ModelDelta)`로 독립 검증하고 실패한 원본 item을 `SCHEMA_INVALID` drop으로 보존한다.
따라서 한 item의 금지 필드나 role 오류가 다른 유효 delta를 없애지 않는다. Top-level object 자체가
파싱되지 않거나 delta가 7개를 넘는 경우에만 호출 전체 실패다. 모델 호출은
`RawModelOutput(deltas: list[JsonValue])`, `method="function_calling"`, `strict=False`,
`include_raw=True`로 고정한다.

- [ ] **Step 4: line/target/duplicate 격리 실패 테스트 작성**

```python
def test_같은_target을_두번_쓰면_그_target_delta만_모두_drop한다() -> None:
    result = resolve(output(amend(1), reaffirm(1), create()), snapshot(), context(), shortlist(), VERSIONS)
    assert [drop.reason for drop in result.drops] == [
        DropReason.DUPLICATE_TARGET,
        DropReason.DUPLICATE_TARGET,
    ]
    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]


def test_model_revision오류는_server_stale이_아니라_delta_drop이다() -> None:
    result = resolve(output(amend(1, revision=8)), snapshot(candidate_revision=9), context(), shortlist(), VERSIONS)
    assert result.drops[0].reason is DropReason.INVALID_TARGET_REVISION


def test_window_line은_semantic_evidence로_쓸_수_없다() -> None:
    result = resolve(output(create(evidence_line=1)), snapshot(), context(window_line=1), shortlist(), VERSIONS)
    assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE


def test_batch_supports와_window_references는_함께_허용한다() -> None:
    result = resolve(output(create(supports_line=2, references_line=1)), snapshot(), context(window_line=1, batch_line=2), shortlist(), VERSIONS)
    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]


def test_references만_있는_delta는_현재batch의_의미행위가_없어_거부한다() -> None:
    result = resolve(output(create(references_line=1)), snapshot(), context(window_line=1), shortlist(), VERSIONS)
    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_batch_line은_context_anchor로_쓸_수_없다() -> None:
    result = resolve(output(create(evidence_line=2, context_anchor_line=2)), snapshot(), context(batch_line=2), shortlist(), VERSIONS)
    assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE


def test_amend와_correct는_nfc동일_content를_거부한다() -> None:
    result = resolve(output(amend(1, content="Cafe\u0301")), snapshot(candidate_content="Café"), context(), shortlist(), VERSIONS)
    assert result.drops[0].reason is DropReason.OPERATION_INVARIANT


def test_resolve_result하나가_invalid면_delta전체를_drop한다() -> None:
    result = resolve(output(resolve_question(valid_issue(), invalid_question_result())), snapshot(), context(), shortlist(), VERSIONS)
    assert result.deltas == ()
    assert result.drops[0].reason is DropReason.INVALID_TARGET_KIND


def test_semantic_unit_7을_넘기는_resolve는_result를_자르지_않고_전체_drop한다() -> None:
    result = resolve(output(*[create() for _ in range(6)], resolve_question(valid_issue(), valid_agenda())), snapshot(), context(), shortlist(), VERSIONS)
    assert len(result.deltas) == 6
    assert result.drops[0].reason is DropReason.SEMANTIC_UNIT_LIMIT
    assert result.semantic_unit_saturated is True
```

- [ ] **Step 5: resolve 최소 구현과 결과 flag 확인**

`resolve`는 먼저 target ordinal 빈도를 세고 중복 target 전체를 표시한 뒤 각 delta를 독립적으로
검증한다. RESOLVE result는 1~3개이며 하나가 invalid면 delta 전체를 drop한다. 그 뒤 output 순서로
non-RESOLVE=1, RESOLVE=`len(results)` unit 예산을 적용하고 7을 넘기는 delta 전체를
`SEMANTIC_UNIT_LIMIT`로 drop한다. `raw_delta_saturated`는 raw 7개,
`semantic_unit_saturated`는 accepted unit 7개 또는 unit-limit drop이 있을 때 true다. Drop이 하나라도
있으면 `partial_invalid=True`다. Non-empty all-invalid도 raw/unit count를 보존한다.

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_schema.py tests/unit/infrastructure/agent/live/test_resolve.py -q`

Expected: PASS for unknown line/ordinal, wrong line source, CLOSED target, wrong kind, wrong roles, NFC-identical
AMEND/CORRECT, duplicate target/result, RESOLVE atomic drop, 7-unit budget, empty/all-invalid/partial/saturation

- [ ] **Step 6: schema/resolve 커밋**

```bash
git add src/heymoa/infrastructure/agent/live/schema.py src/heymoa/infrastructure/agent/live/resolve.py tests/unit/infrastructure/agent/live/test_schema.py tests/unit/infrastructure/agent/live/test_resolve.py
git commit -m "feat: [APP-452] semantic delta 검증과 해소"
```

### Task 5: 렌더링과 LangGraph 단일 호출 classifier

**Files:**
- Create: `src/heymoa/infrastructure/agent/live/render.py`
- Create: `src/heymoa/infrastructure/agent/live/state.py`
- Create: `src/heymoa/infrastructure/agent/live/graph.py`
- Create: `src/heymoa/infrastructure/agent/live/classifier.py`
- Modify: `src/heymoa/infrastructure/config/prompts.yml`
- Test: `tests/unit/infrastructure/agent/live/test_render.py`
- Test: `tests/unit/infrastructure/agent/live/test_classifier.py`
- Test: `tests/unit/infrastructure/config/test_policies.py`

**Interfaces:**
- Consumes: `ContextClassifier`, Tasks 2~4 pure functions, `BaseChatModel`, `PromptSource`
- Produces: `LiveContextClassifier.classify(snapshot: ClassificationSnapshot, *, run_key: Tsid) -> ClassificationResult`

- [ ] **Step 1: ID 비노출과 호출 1회 실패 테스트 작성**

```python
async def test_model에는_id를_숨기고_ordinal과_line만_보낸다() -> None:
    model = CapturingModel(reply=valid_create())
    result = await classifier(model).classify(snapshot(), run_key=parse_tsid("0K9GVJT2C4Q2A"))
    sent = model.messages[0]
    assert "0K9GVJT2C4Q2B" not in sent  # candidateId
    assert "0K9GVJT2C4Q2C" not in sent  # segmentId
    assert "ordinal=1" in sent
    assert "[line=1]" in sent
    assert model.calls == 1
    assert result.deltas[0].operation is Operation.CREATE
    assert not hasattr(result.deltas[0], "target_candidate_id")
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_render.py tests/unit/infrastructure/agent/live/test_classifier.py -q`

Expected: FAIL because `LiveContextClassifier` is missing

- [ ] **Step 3: renderer와 기존 StateGraph 패턴으로 classifier 구현**

```python
class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        *,
        model_version: str,
        prompt_version: str,
    ) -> None:
        self._model = model
        self._prompts = prompts
        self._tokenizer = tokenizer
        self._policy = policy
        self._model_version = model_version
        self._prompt_version = prompt_version
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        state = await self._graph.ainvoke({"snapshot": snapshot, "run_key": run_key})
        return state["result"]
```

`build_live_context_graph`는 레포의 `analysis`·`providers` graph와 같은 공개 API만 사용한다.

```text
START → BUILD_CONTEXT → SHORTLIST → INVOKE_MODEL → VALIDATE_RESOLVE → END
```

앞뒤 세 node는 Tasks 2~4 pure function을 호출하고 `INVOKE_MODEL` node만
`with_structured_output(RawModelOutput, method="function_calling", strict=False, include_raw=True)`와
`call_linked`를 호출한다. Graph에는
checkpointer, conditional edge, retry policy를 추가하지 않는다. 따라서 구조를 재사용하면서도 모델 호출은
정확히 한 번이고 APP-466의 attempt deadline 밖에 별도 재시도가 없다.

`parsed(response)`는 top-level `include_raw=True`의 `parsing_error`를 그대로 올리고 `parsed=None`을 빈
결과로 바꾸지 않는다. Item별 parse error는 `resolve`가 drop한다. Timeout은 APP-466의 단일 attempt
deadline이 소유하므로 classifier 내부에 별도 8초 timeout을 중첩하지 않는다.

- [ ] **Step 4: prompt fallback 추가와 테스트 통과 확인**

`live/context-classifier` prompt에 operation matrix, evidence/context anchor 차이, CLOSED target 금지,
ID 대신 line/ordinal 사용, raw delta 최대 7개와 RESOLVE result 가중 semantic-unit 최대 7개를 적는다.
한 발화의 supported/unsupported semantic unit을 분리하고 supported unit은 보존한다. Question의 모든 필수
답과 각 필수 evidence를 1~3 result/evidence로 완전하게 표현할 수 없으면 partial RESOLVE로 닫지 않고
Question을 OPEN으로 두며, 표현 가능한 supported answer는 독립 CREATE로 반환한다. 서로 독립적으로
review될 명제나 다른 kind를 한 result로 압축하지 않는다.

Run: `uv run pytest tests/unit/infrastructure/agent/live tests/unit/infrastructure/config/test_policies.py -q`

Expected: PASS, one model call, parse failure propagated, empty output preserved

- [ ] **Step 5: classifier 커밋**

```bash
git add src/heymoa/infrastructure/agent/live src/heymoa/infrastructure/config/prompts.yml tests/unit/infrastructure/agent/live tests/unit/infrastructure/config/test_policies.py
git commit -m "feat: [APP-452] 실시간 맥락 단일 호출 분류기"
```

### Task 6: resolver·contract golden cases와 구현 검증

**Files:**
- Create: `tests/fixtures/live_context/cases.yml`
- Create: `tests/unit/infrastructure/agent/live/test_golden.py`
- Modify: `docs/issues/APP-452-context-classifier/spec.md` only if implementation reveals a contradiction; do not broaden scope

**Interfaces:**
- Consumes: `LiveContextClassifier` with deterministic fake structured-output model
- Produces: six operation cases, Question/backchannel cases, unsupported durable meaning 격리 cases와 verification evidence

- [ ] **Step 1: operation·Question·unsupported/mixed·한도 초과 contract case 작성**

```yaml
- name: omitted_subject
  expectedOperation: AMEND
- name: numeric_correction
  expectedOperation: CORRECT
- name: added_condition
  expectedOperation: AMEND
- name: retraction
  expectedOperation: RETRACT
- name: reaffirmation
  expectedOperation: REAFFIRM
- name: question_resolution
  expectedOperation: RESOLVE
  expectedResultKind: STATUS_REPORT
- name: blocker_question_resolution
  expectedOperation: RESOLVE
  expectedResultKind: ISSUE
- name: next_agenda_question_resolution
  expectedOperation: RESOLVE
  expectedResultKind: AGENDA
- name: followup_question_does_not_resolve
  expectedOperation: CREATE
  expectedResultKind: QUESTION
- name: bare_backchannel
  expectedOperation: null
- name: explicit_reaffirmation
  expectedOperation: REAFFIRM
- name: unadopted_proposal_is_not_decision
  latentPhenomenon: PROPOSAL
  expectedDeltas: []
  forbiddenKinds: [DECISION]
- name: unrealized_risk_is_not_issue
  latentPhenomenon: RISK
  expectedDeltas: []
  forbiddenKinds: [ISSUE]
- name: unvalidated_hypothesis_is_not_insight
  latentPhenomenon: ASSUMPTION_HYPOTHESIS
  expectedDeltas: []
  forbiddenKinds: [INSIGHT, STATUS_REPORT]
- name: dissent_does_not_retract_target
  latentPhenomenon: DISSENT
  expectedDeltas: []
  forbiddenOperations: [CORRECT, RETRACT]
- name: rationale_without_durable_object
  latentPhenomenon: RATIONALE
  expectedDeltas: []
- name: non_durable_backchannel
  latentPhenomenon: NON_DURABLE
  expectedDeltas: []
- name: dissent_and_issue_are_separate_units
  semanticUnits: [DISSENT, ISSUE]
  expectedOperations: [CREATE]
  expectedKinds: [ISSUE]
  forbiddenOperations: [CORRECT, RETRACT]
- name: proposal_and_issue_are_separate_units
  semanticUnits: [PROPOSAL, ISSUE]
  expectedOperations: [CREATE]
  expectedKinds: [ISSUE]
  forbiddenKinds: [DECISION]
- name: rationale_and_insight_are_separate_units
  semanticUnits: [RATIONALE, INSIGHT]
  expectedOperations: [CREATE]
  expectedKinds: [INSIGHT]
- name: four_facets_do_not_partially_resolve
  expectedOperations: [CREATE, CREATE, CREATE, CREATE]
  forbiddenOperations: [RESOLVE]
- name: evidence_overflow_does_not_resolve
  expectedQuestionStatus: OPEN
  forbiddenOperations: [RESOLVE]
```

각 case에는 literal snapshot, raw model output, expected resolved candidate ID, evidence segment ID,
context anchor segment ID, drop reason을 직접 적는다. Production helper로 expected 값을 계산하지 않는다.
동일 target에서 여러 operation이 가능해 보이는 fixture는 spec의
`RESOLVE → RETRACT → CORRECT → AMEND → REAFFIRM → CREATE/no-delta` 우선순위를 따른다. 동일 action의
속성 대체는 `CORRECT`, 기존 truth를 유지한 조건·범위 추가는 `AMEND`, 대체 없는 철회는 `RETRACT`,
명시적 폐기 후 별도 새 승인은 `RETRACT + CREATE`로 기대값을 적는다.
단순 예/아니오 case의 result content는 target 없이 읽어도 뜻이 완성되어야 하고 kind는 복원한 명제의
기능을 따른다. 추가 질문만 나온 case는 기존 Question을 OPEN으로 유지한다. 단순 “음/네/맞아요”가 진행
신호인 case는 operation을 만들지 않고, “네, 금요일 일정 그대로 진행하죠”처럼 명시한 경우만 REAFFIRM한다.
Unsupported case는 production enum이나 drop reason을 만들지 않는다. 평가 fixture의 `latentPhenomenon`,
`forbiddenKinds`, `forbiddenOperations`만으로 no-delta와 wrong-kind/state absorption을 각각 검사한다.
Label은 발화 전체가 아니라 durable semantic unit 단위이고 한 발화에 supported/unsupported unit을 함께
둘 수 있다. RESOLVE가 답 또는 필수 evidence 한도를 넘는 case는 표현 가능한 supported unit을 `CREATE`로
보존하되 Question을 OPEN으로 유지한다.
평가 report는 phenomenon과 브레인스토밍·협상·회고·인터뷰·계획/상태·운영/장애 회의 유형별로 분리한다.
표본과 threshold는 [`spec.md`](spec.md)의 v1 의미 경계와 확장 루브릭을 그대로 사용하며 aggregate
accuracy로 대체하지 않는다.

이 deterministic fake test는 fixture가 준 raw model output의 schema·resolve·ID mapping만 검증한다.
모델이 실제 전사에서 no-delta와 완전한 RESOLVE를 선택하는지는 Task 7의 실제 model eval만 판정한다.

- [ ] **Step 2: golden test 실패 확인**

Run: `uv run pytest tests/unit/infrastructure/agent/live/test_golden.py -q`

Expected: FAIL until every fixture field is handled

- [ ] **Step 3: 필요한 최소 보정 후 live test 전체 통과**

Run: `uv run pytest tests/unit/application/live tests/unit/infrastructure/agent/live -q`

Expected: PASS

- [ ] **Step 4: formatter와 정적 검사 실행**

Run: `uv run ruff format . && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`

Expected: all commands exit 0

- [ ] **Step 5: 전체 non-eval test 실행**

Run: `uv run pytest`

Expected: all non-eval tests pass; existing documented warnings may remain, no new warnings

- [ ] **Step 6: 최종 커밋**

```bash
git add tests/fixtures/live_context tests/unit/infrastructure/agent/live/test_golden.py docs/issues/APP-452-context-classifier
git commit -m "test: [APP-452] 실시간 맥락 분류 회귀 사례"
```

### Task 7: pinned model semantic eval과 coverage gate

**Files:**
- Create: `tests/evaluation/live_context/__init__.py`
- Create: `tests/evaluation/live_context/loading.py`
- Create: `tests/evaluation/live_context/matching.py`
- Create: `tests/evaluation/live_context/test_quality.py`
- Create: `tests/evaluation/live_context/cases/*.json`
- Create: `tests/unit/evaluation/test_live_context_matching.py`
- Modify: `tests/evaluation/conftest.py`
- Modify: `tests/evaluation/README.md`
- Modify: `pyproject.toml` (`networkx`를 dev direct dependency로 승격)

**Interfaces:**
- Consumes: 실제 `LiveContextClassifier`, 고정 `modelVersion`, `promptVersion`, `tokenizerVersion`,
  `shortlistVersion`
- Produces: meeting-disjoint train/dev/test dataset, semantic-unit matching, 회의 유형·phenomenon별 confusion
  report와 v1/v2 gate 결과

Private pilot source는 `heymoa-ontology/datasets/meetings-sessions-88`의 승인된 비식별 export이며, 원문은
이 repo나 Langfuse dataset/trace/prompt storage에 복사하지 않는다. 시작 전에 ontology 소유자의 APP-452
내부평가 사용 승인, source hash, deidentification version, stable `corpusMeetingKey`, 6개 `meetingType`,
meeting-disjoint split을 private manifest에 남긴다. 사람 1명과 Codex `gpt-5.6-sol/high` pane이 classifier
output/prompt/TEST metrics를 보지 않고 독립 annotation하며, 사람이 모든 불일치를 adjudicate한다. Batch별
model/effort, prompt version/hash, input/output hash, 두 원 label, adjudicated label, adjudicator, reason
code를 private manifest에 보존한다. α는 adjudication 전 human-AI agreement로 계산한다.

- [ ] **Step 1: semantic-unit matcher 실패 테스트 작성**

`tests/unit/evaluation/test_live_context_matching.py`에 다음 literal case를 둔다.

```python
def test_mixed_dissent_and_issue_preserves_supported_issue() -> None:
    expected = (
        unit("u1", support="UNSUPPORTED_V1", phenomenon="DISSENT",
             evidence_lines=(4,), forbidden_operations=("CORRECT", "RETRACT")),
        unit("u2", support="SUPPORTED", expected_kind="ISSUE",
             evidence_lines=(4,), content_any=(("결제", "심사"),)),
    )
    actual = (created(kind="ISSUE", content="결제 심사가 끝나지 않았다", evidence_lines=(4,)),)
    report = match_units(expected, actual)
    assert report.supported_recall == 1.0
    assert report.wrong_kind_absorptions == 0


def test_partial_resolve_counts_as_false_question_closure() -> None:
    expected = question_answer_set(required_result_kinds=("ISSUE", "AGENDA", "DECISION", "ACTION_ITEM"))
    actual = (resolved(result_kinds=("ISSUE", "AGENDA", "DECISION")),)
    assert match_units(expected, actual).false_question_closures == 1
```

Matching eligibility는 operation, kind, target ordinal, semantic evidence line 교집합, `contentAny`의 각
동의어 group 중 하나 이상 포함을 모두 요구한다. Eligible edge로 maximum bipartite matching을 구해 한
actual unit을 둘에 중복 매칭하지 않는다. `RESOLVE.results`는 result별 actual unit으로 펼치되 closure는
Question별 별도 판정한다. Unsupported unit의 `forbiddenKinds`/`forbiddenOperations`, NON_DURABLE line의
operation, bare yes/no의 필수 content group, backchannel `REAFFIRM`, 불충분한 `RESOLVE`를 별도 confusion
count로 낸다.

- [ ] **Step 2: matcher 실패 확인**

Run: `uv run pytest tests/unit/evaluation/test_live_context_matching.py -q`

Expected: FAIL with `ModuleNotFoundError: tests.evaluation.live_context`

- [ ] **Step 3: loader와 matcher 최소 구현**

Run: `uv add --dev "networkx>=3.6"`

Case JSON은 eval-only `corpusMeetingKey`, `split=TRAIN|DEV|TEST`, `meetingType`, literal snapshot, 고정 contract version,
`semanticUnits[]`, `questionAnswerSets[]`를 가진다. Semantic unit은 `unitId`, `durability`, `support`,
nullable `phenomenon`, evidence line, expected/forbidden operation·kind·target, `contentAny`, 사전 판정한
`impact=HIGH|NORMAL`을 가진다. `corpusMeetingKey`는 production `meetingId`가 아닌 평가 corpus 분할
키다. 한 corpusMeetingKey는 한 split에만 존재해야 하며 loader가 교차 중복을
실패시킨다. TRAIN은 annotation guide 예시, DEV는 prompt 조정, TEST는 held-out 최종 판정에만 쓴다.

`match_units`는 다음 분모를 0으로 조용히 성공 처리하지 않고 `INSUFFICIENT_SAMPLE`로 낸다.

```text
unsupportedPrevalence = unsupported durable units / all adjudicated durable units
wrongKindAbsorption = unsupported units emitted as an existing kind / unsupported units
supportedRecall = matched supported units / supported units
falseQuestionClosureRate = insufficiently answered closed Questions / closed Questions
answerableQuestionResolutionRecall = fully and correctly resolved answerable Questions / answerable Questions
capacityMiss = supported units missed because the raw-delta or semantic-unit output cap was reached
```

`capacityMiss`는 별도 원인 count로 남기지만 `supportedRecall`이나
`answerableQuestionResolutionRecall`의 분모에서 제외하지 않는다. Report는 전체뿐 아니라 기존 7 kind와
고정 여섯 회의 유형별 supported recall을 계산한다. 축소 pilot gate의 최소 표본은 6개 유형별 최소
10 session, 각 phenomenon별 adjudicated positive 30개 이상이며 최소 3개 유형에 분포해야 한다. Slice별
최소 표본 수는 dataset freeze 전에 fixture metadata와 annotation protocol에 고정하고, 미달 slice나
denominator 0은 `INSUFFICIENT_SAMPLE`이다.

- [ ] **Step 4: matcher 단위 테스트 통과 확인**

Run: `uv run pytest tests/unit/evaluation/test_live_context_matching.py -q`

Expected: PASS, including mixed-unit, duplicate actual matching, zero denominator, false closure cases

- [ ] **Step 5: 실제 pinned model eval 작성**

`tests/evaluation/live_context/test_quality.py`는 case마다 classifier를 한 번만 호출하고 실제 raw output부터
resolved delta까지 평가한다. 모델·prompt·tokenizer·shortlist version이 fixture와 다르면 품질 점수를
내지 않고 실패한다. Report는 aggregate만 내지 않고 여섯 회의 유형과 phenomenon별 표본 수, precision,
recall, wrong-kind absorption, false closure를 함께 출력한다. Prompt 변경은 DEV를 먼저 평가하고 release
후보에서만 아직 보지 않은 TEST를 실행한다.
Matcher는 `networkx.algorithms.bipartite.maximum_matching`을 사용하고 `networkx`를 dev dependency에
직접 선언한다. 현재 transitive 설치 여부에 기대거나 자체 matching 구현을 만들지 않는다.
Private live_context harness는 `LANGFUSE_PUBLIC_KEY == ""`, `LANGFUSE_SECRET_KEY == ""`,
`LANGFUSE_ENVIRONMENT == "private-eval"`을 시작 시 검증하고, Langfuse tracing이 disabled임을 assert한다.
키가 비어 있지 않거나 environment가 다르거나 Langfuse callback/tracer가 붙으면 private eval은 fail-closed로
실패한다. Raw/private transcript, rendered prompt, model input/output은 Langfuse dataset, trace, prompt
storage 어디에도 전송하지 않는다.

- [ ] **Step 6: semantic eval 실행**

Run: `LANGFUSE_PUBLIC_KEY='' LANGFUSE_SECRET_KEY='' LANGFUSE_ENVIRONMENT=private-eval uv run pytest -o addopts=--strict-markers tests/evaluation/live_context -q`

Expected: intentional private eval로 실제 model 호출이 수행되고, harness가 blank Langfuse key와
`private-eval` environment를 검증해 tracing disabled 상태만 허용한다. Private pilot 표본 gate인 6개
유형별 최소 10 session, phenomenon별 adjudicated positive 30개 이상·최소 3개 유형 분포를 만족한다. 품질
gate는 기존 v1 기준인 unsupported phenomenon별 wrong-kind absorption ≤ 2%,
기존 7 kind별 precision ≥ 0.90, 전체 supported semantic-unit recall@7 ≥ 0.75, answerable Question
resolution recall ≥ 0.75, 최소 표본을 충족한 kind·핵심 회의 유형별 recall ≥ 0.60, false Question closure
0건을 충족한다. `capacityMiss`도 recall 분모에 남고 표본 부족이나 denominator 0은 PASS가 아니다.

- [ ] **Step 7: 최종 non-eval 검사와 커밋**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

Expected: all commands exit 0; default pytest does not run paid eval

```bash
git add tests/evaluation/live_context tests/unit/evaluation/test_live_context_matching.py tests/evaluation/conftest.py tests/evaluation/README.md
git commit -m "test: [APP-452] 실시간 맥락 의미 품질 게이트"
```

## APP-466·APP-453 handoff

이 브랜치는 `ContextClassifier.classify(snapshot, *, run_key)`까지 구현한다. APP-466은 공통
`new_tsid`로 runKey를 발급하고 attempt·wire mapping·recovery·watermark를, APP-453은 snapshot wire
adapter·CAS·ledger/outbox transaction을 소유한다. 상세 불변식의 정본은 [`spec.md`](spec.md)다.

| 담당 | 반드시 증명할 경계 |
|---|---|
| APP-466 | 단일 8초 deadline, 최초 PUT 전 canonical payload durable 저장, recovery GET 우선, 같은 runKey·payload 재전송, 모델 재호출 금지 |
| APP-466 | `PROCESSED | ABANDONED`만 watermark 전진. stale·unknown·contract/auth/not-found block은 유지 |
| APP-466 | `ClassVar operation`을 wire discriminator로 삽입하고 여섯 DTO를 OpenAPI request와 round-trip |
| APP-453 | commit된 non-empty segment만 한 consistent snapshot으로 읽고 stop drain 뒤 Note lock에서 종료 boundary를 1회 확정 |
| APP-453 | zero-segment는 boundary 0, snapshot/model/apply 0회. 새 tail segment는 현재 apply를 stale로 만들지 않음 |
| APP-453 | snapshotKey/CAS, tx1 `IN_PROGRESS`, `Note → runKey` lock 순서와 결과 우선순위 |
| APP-453 | operation별 revision·상태·count·sequence, composite FK/unique, evidence/anchor source를 write 시 재검증 |
| APP-453 | RESOLVE Question closure·1~3 result·provenance·resolution·outbox·run terminal을 한 transaction으로 commit/rollback |
| APP-453 | raw/semantic count와 saturation·partial flag를 재계산하고 self-contained outbox v2를 code/DocsTest에서 생성 |
| 양측 | RFC 8785/NFC/timestamp golden, apply 직전·직후 crash recovery, wrong-note·동시 PUT/GET·stale race를 교차 계약 테스트 |

APP-453은 publisher와 `publishedAt`을 구현하지 않는다. Canonical review 승격도 v1 밖이며, 후속
구현은 bundle etag와 승인된 정확한 Question/result revision 집합을 요구해야 한다. 생성 OpenAPI는 server
code와 `ControllerDocsTest`에서 만들고 proposal YAML을 생성물에 직접 복사하지 않는다.
