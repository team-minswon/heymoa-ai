# 전사 window와 후보 원장을 한 번에 분류한다

- 이슈: [APP-452](https://linear.app/minswon/issue/APP-452)
- 프로젝트: PRO-33 실시간 회의 맥락 분류
- 형제 이슈: [APP-466](https://linear.app/minswon/issue/APP-466), [APP-453](https://linear.app/minswon/issue/APP-453)
- 영향받는 서비스: heymoa-ai, heymoa-server
- 근거 계약·ADR: docs `contracts/specs/openapi3-ai.yml`(owner heymoa-ai, 수기 원본) ·
  docs `adr/0001-tsid-external-id.md`(외부 식별자는 canonical TSID 13자)
  — **나를 제약하는 남의 결정입니다.** 여기 적힌 형식을 이 문서에 옮겨 적지 않는다.
  이 줄이 없어서 `runKey`를 opaque로 적었고, 한 달 전부터 서 있던 ADR과 갈렸다
- 공개 API 변경: APP-452 자체는 없음. 별도 선행 이슈가 공통 TSID lexical validation을 canonical로
  강화하며 contract patch version/changelog와 consumer compatibility gate를 소유한다
- 상태: 재검토 필요 — 이전 `AGREED`와 사용자 승인 표시는 철회했고, 아래 ruling 반영본으로
  heymoa-server·heymoa-ontology 재검토를 다시 받아야 한다

## 결정

기존 `OPEN 후보 + target|null` 설계를 폐기한다. APP-452는 직전 전사 window, 현재 batch,
모든 candidate head를 한 번의 모델 호출에 넣고 최대 7개의 명시적 semantic delta를 반환한다.

구현 선행 순서는 `APP-451 → 공통 TSID 정상화 하위 이슈 전체 완료 → APP-452 계약 → APP-452 + APP-466 → APP-453 저장/outbox`다.
APP-452는 heymoa-ai의 application DTO로 서비스 사이 계약과 분류·검증·식별자 해소를 소유한다.
APP-466은 그 계약을 호출하며 attempt와 watermark를 소유한다. APP-453은 계약의 Spring 구현으로
immutable snapshot과 원자 apply를 소유한다.

Candidate ledger는 AI 가설 원장이다. 자동 분류 결과를 canonical knowledge graph로 직접
승격하지 않는다. 향후 사용자가 현재 review bundle etag를 승인한 revision만 canonical로 옮긴다.

## 경계와 흐름

```mermaid
sequenceDiagram
    participant W as APP-466 Worker
    participant S as Spring APP-453
    participant A as APP-452 Classifier
    participant M as LLM

    W->>S: snapshot(noteId, watermark, batchEnd)
    S-->>W: immutable snapshot
    W->>A: classify(snapshot)
    A->>A: 300-token window 구성
    A->>A: 최대 12개/1,500-token shortlist
    A->>M: batch + window + candidate heads
    M-->>A: 최대 7개 semantic delta
    A->>A: schema·role·line·중복 target 검증
    A-->>W: resolved delta + drops + provenance
    W->>S: apply(runKey, snapshotKey, payloadHash)
    S->>S: snapshot/CAS preflight
    alt stale 또는 server invalid
        S-->>W: REJECTED_* / 전체 no-op
        W->>W: watermark 유지
    else valid
        S->>S: revision·evidence·run·outbox 원자 저장
        S-->>W: APPLIED 또는 PARTIAL_RECORDED
        W->>W: watermark 전진
    end
```

APP-452 내부 pipeline은 `BUILD_CONTEXT → SHORTLIST → INVOKE_MODEL → VALIDATE_RESOLVE`다.
모델 호출은 한 번뿐이다. 구현은 레포의 기존 `StateGraph` 조립 패턴을 재사용해 네 단계를 선형 graph로
구성하되 checkpointer와 graph-level retry는 붙이지 않는다. 이는 관측·노드 경계를 기존 구조에 맞추기
위한 내부 선택이며 공개 계약이 아니다.

## Snapshot 계약

heymoa-ai가 다음 immutable snapshot 계약을 정의하고 APP-453이 이를 제공한다.

### 식별자

`noteId`, `segmentId`, `candidateId`는 외부에 노출되고 저장되는 도메인 식별자이므로 공통 `Tsid`는
13자리 canonical TSID 문자열이다. 64-bit TSID에서 첫 문자는 `0..F`만 가능하므로 패턴은
`^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$`이며 숫자로 직렬화하지 않는다. 생성과 parse는 AI의 기존 의존성
`tsidpy`를 재사용하고, parse 뒤 `to_string()`이 원문과 정확히 같은지도 검증해 alias나 정규화된 다른
식별자를 받지 않는다.

공통 계약 정상화는 APP-452/453과 분리한 server, AI, docs/contracts repo별 하위 이슈가 소유한다. 하위
이슈들은 전체 TSID 컬럼·ingress·생성자 manifest, production/Flyway audit 0건, nullable-aware CHECK,
Spring/Python parse-round-trip golden, generated contract와 외부 consumer compatibility를 함께 증명해야
한다. noncanonical row는 자동 정규화하지 않으며 audit·migration·contract patch·한 release 관측 중 하나라도
미완료면 APP-452 production/test 구현을 blocked로 유지한다. 상세 완료 checklist는
[`plan.md`](plan.md#prerequisite-공통-tsid-계약-정상화--별도-선행-이슈)에 둔다.

APP-452는 note, segment, candidate ID를 발급하지 않는다. `runKey`는 APP-466이 attempt마다 발급하는
**canonical TSID 13자**다. server는 path 식별자를 TSID로 통일했고(APP-453 `#164`), 우리 사용자가 그쪽에
맞추기로 정했다. **이것은 이 문서가 한때 "opaque 멱등키로 유지한다"고 정했던 것을 뒤집은 결정이다** —
근거와 배포 순서는 docs `projects/PRO-33-…/prd.md`가 갖는다.

따라오는 것 둘이다.

- **임의 문자열을 13자로 잘라서는 통과 못 한다.** Crockford base32에서 `I`·`L`·`O`·`U`를 뺀 32자이고,
  값 자체가 TSID여야 한다. 발급은 `tsidpy`가 한다
- **발급을 바꾸는 쪽이 먼저 나가거나 같이 나가야 한다.** server가 먼저 배포되면 기존 형식 키가 전부
  400이고 실시간 분류가 통째로 멈춘다. 발급자는 APP-466이므로 이 순서는 APP-466이 갖는다

같은 payload의 결과 불명 복구에만 같은 값을 쓰고, payload가 달라지는 새 시도에는 새 값을 발급한다.

`snapshotKey`, `payloadHash`, `renderedTextHash`는 동시성·무결성 hash라 TSID가 아니다.
`operationEventId=(runKey, outputOrdinal)`도 별도 식별자를 발급하지 않는 결정적 복합키다.

APP-453이 저장하고 서비스 경계에 노출하는 `workspaceId`, `projectId`, `actorId`, `resolutionId`,
`evidenceLinkId`, `contextAnchorLinkId`, `outboxEventId`도 같은 13자리 TSID 규칙을 쓴다. Candidate
revision은 새 ID를 발급하지 않고 `(candidateId, revision)` 복합키로 식별한다.

v1에는 별도 Meeting aggregate나 `meetingId`가 없다. 회의 scope의 식별자는 `noteId`다. 계약과
event에 `meetingId`를 중복해서 싣지 않는다.

### 회의와 전사

- 회의: `noteId`, `meetingEnded`, `maxSequence`, nullable `boundarySequence`
- 현재 batch: 연속된 `fromSequence..toSequence`와 각 segment의 `segmentId`, `sequence`, `text`
- 이전 전사: `beforeSequence` 이전의 원본 segment
- 진행 중 회의는 `boundarySequence=null`이다
- 종료된 회의는 `boundarySequence`가 필수다
- 진행 중 회의는 `batch.toSequence <= maxSequence`여야 한다
- 종료된 회의는 `batch.toSequence <= boundarySequence <= maxSequence`여야 한다
- Batch의 첫 segment sequence는 `fromSequence`, 마지막은 `toSequence`이고 모든 sequence가 1씩
  증가해야 한다

APP-453은 이 invariant를 만족하지 않는 snapshot을 발행하지 않는다. APP-452도 모델 호출 전에
같은 조건을 검사하고, 위반하면 snapshot 전체를 입력 오류로 실패시킨다.

### 전사 확정 경계

분류 대상은 provider token의 `is_final`, WebSocket `partial`, 브라우저가 받은 `final` 여부가 아니라
heymoa-server DB transaction에 commit된 non-empty `TranscriptSegment`다. Segment ID와 note-scoped
`sequence`는 이 commit에서 확정된다. 빈 utterance는 segment와 sequence를 만들지 않는다. `partial`은
같은 `utteranceId`의 교체 가능한 화면 snapshot일 뿐 snapshot·window·evidence에 들어가지 않는다.

```mermaid
sequenceDiagram
    participant P as STT Provider
    participant T as Transcription Stream
    participant D as heymoa DB
    participant E as EndMeeting
    participant W as APP-466 Worker
    participant C as Context Snapshot

    P-->>T: partial / token is_final
    Note over T: 아직 분류 대상 아님
    P-->>T: end 또는 finalize drain 완료
    T->>D: non-empty TranscriptSegment + sequence commit
    Note over D: 이 commit부터 분류 가능
    T->>D: session COMPLETED
    E->>D: note row lock + ACTIVE session 없음 확인
    E->>D: meeting ENDED + boundarySequence=COALESCE(max(sequence), 0) 원자 기록
    D-->>E: 고정 boundarySequence
    alt boundarySequence = 0
        E-->>W: 종료 상태, 분류 batch 없음
        Note over W: snapshot/model/apply 호출 0회<br/>종료 상태만 durable commit
    else boundarySequence > 0
        W->>C: 고정 종료 경계 snapshot 요청
        C->>D: committed segment와 boundary의 consistent snapshot 조회
    end
```

정상 stop은 provider의 남은 응답을 drain하고 마지막 utterance를 저장한 뒤 session을 `COMPLETED`로
바꾼다. ACTIVE session이 남아 있으면 EndMeeting은 성공하지 않는다. 따라서 EndMeeting transaction은
Note row lock 아래에서 ACTIVE session이 없음을 확인한 뒤 그 시점의 `max(sequence)`를
`COALESCE(max(sequence), 0)`으로 평가해 `liveContextBoundarySequence`에 함께 기록한다. READY session은
segment를 만들지 않고 종료할 수 있으며 이때 boundary는 0이다.

Snapshot 조회는 한 consistent DB snapshot에서 `meetingEnded`, `maxSequence`, `boundarySequence`, batch,
이전 전사와 candidate heads를 읽는다. 각각을 다른 transaction에서 읽어 phantom segment가 batch 범위와
maxSequence 사이에 끼지 않게 한다.

진행 중 snapshot을 모델이 처리하는 사이 새 final segment가 commit되면 새 segment의 sequence는 기존
`toSequence`보다 크다. 이 추가분은 현재 apply를 stale로 만들지 않고 다음 batch가 소비한다. Apply
preflight와 EndMeeting은 같은 Note row lock으로 직렬화한다. EndMeeting이 먼저 commit되면 진행 중
snapshot apply는 `REJECTED_STALE`이고 APP-466이 고정 종료 경계로 다시 snapshot한다. Apply가 먼저
commit되면 그 batch는 정상 적용되고 EndMeeting은 뒤이어 boundary를 확정한다.

현재 `TranscriptSegment.text`는 commit 뒤 immutable이다. 회의 후 붙는 speaker/diarization 값은 v1
classifier material과 `snapshotKey`에 포함하지 않는다. 향후 전사 본문 정정이나 삭제를 허용하면
`sourceRevision`과 해당 revision의 snapshot/CAS 규칙을 먼저 계약하며, 기존 segment text를 같은 revision
아래 조용히 덮어쓰지 않는다.

APP-466의 token/time gate는 오직 commit된 final segment를 센다. 긴 partial이나 provider의 confirmed
token만 쌓인 동안에는 batch를 만들지 않는다. 현재 batch는 segment 경계에서만 자르며, 300-token window
렌더링에서만 과거 경계 segment의 suffix를 사용한다.

### Candidate head

모든 candidate head는 다음 필드를 갖는다.

- `candidateId`
- snapshot 범위에서 유일한 `ordinal`
- aggregate `revision`
- `kind`
- `status`
- nullable `closeReason`
- `content`
- `createdSequence`
- `lastEvidenceSequence`
- `aiSemanticRevisionCount`

Candidate content는 Unicode NFC로 정규화한 뒤 500 Unicode code points 이하이면서 classifier
tokenizer 기준 512 tokens 이하여야 한다. APP-453은 candidate create/edit write invariant로 이
제한을 강제해 부적합한 head를 저장하지 않는다. APP-452가 방어적으로 부적합한 stored head를
발견하면 snapshot 전체를 입력 오류로 실패시킨다. Candidate를 절단하거나 조용히 누락하지 않는다.

Candidate의 상태 행렬은 `OPEN ⇔ closeReason=null`,
`CLOSED ⇔ closeReason∈{RETRACTED, RESOLVED}`로 고정한다. `RESOLVED`는 `QUESTION`에만 허용하고
`RETRACTED`는 모든 지원 kind에 허용한다. APP-453은 candidate revision write와 snapshot 직렬화 양쪽에서
이 행렬을 강제한다. APP-452도 snapshot을 받는 즉시 같은 행렬을 검증하고 위반이 있으면 일부 candidate를
누락하지 않고 snapshot 전체를 입력 오류로 실패시킨다.

`snapshotKey`는 현재 batch, `toSequence` 이하의 이전 전사, 모든 candidate revision/state와 ordinal
매핑, snapshot 시점의 종료 상태와 `boundarySequence`를 묶은 concurrency token이다. 이 material 중
하나라도 달라지면 apply 전체가 `REJECTED_STALE`이다. 관측용 `maxSequence`와 `toSequence` 뒤에 새로
확정된 segment는 token material이 아니며 stale을 만들지 않는다. 진행 중 회의에서 계속 전사가 들어와도
고정 batch apply가 기아 상태에 빠지지 않아야 한다.

종료 경계는 Note가 회의 종료로 전이할 때 `liveContextBoundarySequence`에 원자적으로 한 번 기록하고 이후
바꾸지 않는다. APP-453 snapshot은 이 값을 반환한다. APP-466은 처음 관측한 종료 경계를 자기 진행 상태에
불변 cache로 보존한다.

확정 `TranscriptSegment`가 한 건도 없는 회의는 EndMeeting에서
`liveContextBoundarySequence=COALESCE(max(sequence), 0)=0`으로 기록한다. 이 회의에는 분류할 batch가
없으므로 APP-466은 snapshot/model/apply를 호출하지 않고 종료 상태만 durable하게 확정한다.

## Context와 shortlist

이전 window는 고정 tokenizer 기준으로 현재 batch 직전의 최대 300 tokens다. Segment를 원본
순서대로 사용한다. 경계 segment는 code point 경계를 지키면서 300-token 예산에 들어오는 가장 긴
suffix만 렌더링한다. 따라서 모델이 본 부분과 원본 전체를 구분할 수 있도록 line map에 원본 기준
`startOffset`과 `endOffset`을 함께 남긴다.

Shortlist는 모든 candidate head에서 최대 12개, 합계 1,500 tokens로 고른다. `shortlistVersion=v3`
은 다음 순서를 계약으로 고정한다.

**v1의 삽입 쿼터와 가중합을 버렸다.** kind 쿼터·recent 쿼터는 축이 아니라 자리 배분이었고,
가중합 상수 넷은 검증된 적이 없으며 `lexical`과 `containment`가 상관돼 같은 것을 두 번 셌다.
v3는 축 셋의 **순위**만 RRF로 합친다 — 스케일이 다른 축을 섞을 수 있고 튜닝할 상수가 `k` 하나다.

1. 세 축이 각각 전체 후보를 순위화한다. 동점은 `ordinal ASC`로 푼다

   | channel | 점수 |
   |---|---|
   | `RECENCY` | `lastEvidenceSequence` |
   | `KEYWORD` | lexical Jaccard와 양방향 3-gram containment 중 **큰 값** |
   | `SEMANTIC` | 질의 임베딩과의 cosine |

2. `RRF(c) = Σ 1/(60 + rank_axis(c))` 내림차순으로 세운다. 동점은 `ordinal ASC`로 푼다
3. **의미 축은 벡터가 있는 후보끼리만 세운다.** 후보 임베딩은 cycle 밖에서 돌아 방금 생긴 후보는
   아직 벡터가 없는 것이 정상이다. 그것까지 세우면 0점이 순위를 받아 재지도 않은 축이 shortlist를
   바꾸고 `SEMANTIC`으로 잘못 표시된다
4. 임베딩이 없거나 실패하면 `RECENCY`·`KEYWORD` 두 축으로 돈다. cycle은 죽지 않는다
5. Candidate content 전체를 더했을 때 1,500 tokens를 넘으면 그 candidate를 건너뛴다. Content를
   절단하지 않는다
6. 12개가 되거나 후보를 모두 검사하면 끝낸다

candidate별 channel은 **그 후보를 가장 높이 올린 축**이다. 세우지 않은 축은 후보가 될 수 없다.

정규화는 NFC, casefold, Unicode whitespace 연속을 ASCII space 하나로 축약하는 순서다. Lexical
Jaccard는 정규화 뒤 Unicode letter/number 연속 문자열 집합의 Jaccard다. 양방향 character 3-gram
containment는 같은 정규화 문자열에서 교집합 크기를 각각 candidate와 batch+window의 3-gram 수로 나눈
두 값 중 큰 값이다. Lexical Jaccard, 3-gram containment, identifier에서 빈 집합이나 0 denominator가
나오면 score는 항상 0.0이다.

Identifier token extraction precedence는 `ISO_DATE → ASCII_IDENTIFIER → NUMBER`이고, 앞 단계가 소비한
span은 뒤 단계에서 재사용하지 않는다.

- ISO date regex는 `(?<![A-Za-z0-9_])[0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])(?![A-Za-z0-9_])`다.
  `date.fromisoformat` 성공만 `date:<YYYY-MM-DD>`로 채택한다.
- ASCII identifier regex는 `(?<![A-Za-z0-9_])(?=[A-Za-z0-9._:/-]*[A-Za-z])(?:[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)+|(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]+|[A-Z]{2,}[A-Z0-9]*)(?![A-Za-z0-9_])`다.
  canonical은 `id:<casefold>`다.
- Number regex는 `(?<![A-Za-z0-9_])[-+]?(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|\.[0-9]+)(?:%|퍼센트)?(?![A-Za-z0-9_])`다.
  comma, leading `+`, 불필요한 zero를 제거하고 `-0`은 `0`으로, percent suffix는 `%`로 통일해
  `num:<value>`로 둔다.

Identifier token은 위 precedence로 뽑아 `KEYWORD` 축의 term 집합에 함께 넣는다.

**`cue`(정정·철회 신호 가산)는 v3에서 뺐다.** 끌어올린 뒤 그것으로 할 연산이 단일 호출에 없다.
위 정규화·token extraction 규칙이 바뀌면 `shortlistVersion`도 올린다.

선택 결과에는 candidate별 최초 선택 channel(`RECENCY | KEYWORD | SEMANTIC`)을 남긴다. CLOSED
후보는 문맥과 중복 방지에는 쓰지만 자동 target으로 쓰지 않는다. 닫힌 결론을 다시 채택하면 새
`CREATE`다.

## 모델 입력과 출력

Runtime 고정값은 classifier model `gpt-5.6-luna`, reasoning effort `low`,
`tiktoken==0.13.0`, encoding `o200k_base`, `tokenizerVersion=tiktoken:0.13.0:o200k_base`다.
Structured output은 `RawModelOutput(deltas: list[JsonValue])`,
`method="function_calling"`, `strict=False`, `include_raw=True`로 호출한다. Top-level envelope 이후 각
item은 Python strict discriminated union으로 다시 검증한다.

모델은 candidate ID와 segment ID를 보지 않는다. 렌더링된 `line`과 candidate `ordinal`만 본다.
Window와 batch line은 하나의 line namespace를 쓰며 APP-452가 다음 표를 보존한다.

`renderedLineMap(line, WINDOW|BATCH, segmentId, sequence, startOffset, endOffset, renderedTextHash)`

Offset은 NFC 원본 text의 Unicode code point 기준 `[startOffset, endOffset)`이다. Batch의 온전한
segment는 `0..len(text)`를 쓴다. `renderedTextHash`는 그 범위에서 실제 렌더링한 문자열의 UTF-8
SHA-256이다. Ledger는 이 세 값을 보존해 모델이 본 부분과 원문 전체를 구분한다.

모델은 최대 7개의 delta를 순서대로 반환한다. 각 delta는 아래 operation 중 하나다.

`R`은 필수, `O`는 선택, `F`는 금지다.

| Operation | resultKind | content | targetOrdinal | expectedTargetRevision | evidence | contextAnchors | 허용 evidence role | 상태 변화 |
|---|---:|---:|---:|---:|---:|---:|---|---|
| `CREATE` | R | R | F | F | R | O | `SUPPORTS` 필수, `REFERENCES` 선택 | 새 `OPEN` 후보 |
| `AMEND` | F | R | R | R | R | O | `SUPPORTS` 또는 `CONDITIONS` 1개 이상, `REFERENCES` 선택 | 같은 kind의 새 revision |
| `CORRECT` | F | R | R | R | R | O | `SUPPORTS`와 `REFUTES` 모두 필수, `REFERENCES` 선택 | 같은 kind의 새 revision |
| `RETRACT` | F | F | R | R | R | O | `RETRACTS`만 허용 | `CLOSED/RETRACTED` |
| `RESOLVE` | results 안 R | results 안 R | R | R | result마다 R | result마다 O | result마다 `SUPPORTS` 필수, `REFERENCES` 선택 | Question 종료와 결과 후보 1~3개 원자 생성 |
| `REAFFIRM` | F | F | R | R | R | O | `SUPPORTS` 필수, `REFERENCES` 선택 | content 불변, evidence revision 추가 |

동일 target에 여러 해석이 동시에 가능하면 우선순위는
`RESOLVE → RETRACT → CORRECT → AMEND → REAFFIRM → CREATE/no-delta`다. 동일 action의 속성 대체는
`CORRECT`, 기존 truth를 유지한 조건·범위 추가는 `AMEND`, 대체 없는 철회는 `RETRACT`, 명시적 폐기 후
별도 새 승인은 `RETRACT + CREATE`로 표현한다. Bare backchannel은 `REAFFIRM`이 아니다.

Evidence role은 `SUPPORTS | REFUTES | CONDITIONS | RETRACTS | REFERENCES`다. Delta 하나의 evidence는
1~3개다. `SUPPORTS | REFUTES | CONDITIONS | RETRACTS`는 현재 `BATCH` line만 참조하며 모든 delta는 이
non-REFERENCES evidence를 하나 이상 가져야 한다. `REFERENCES`만 `BATCH | WINDOW` line을 참조할 수
있다. 따라서 과거 발화의 명시적 인용은 WINDOW `REFERENCES`, 대명사·생략 해소는 WINDOW
`contextAnchors` 0~3개로 구분한다. `contextAnchors`는 모두 `WINDOW` line이어야 하며 evidence와
분리한다. Evidence와 context anchor의 line은 반드시 렌더링 표에 있어야 한다. 이 source 규칙을 어기면
해당 delta를 `INVALID_LINE_SOURCE`로 drop한다.

Evidence 배열 전체는 1~3개이며 표에 없는 role이 하나라도 있으면 delta 전체를 drop한다.
`AMEND`, `CORRECT`, `RETRACT`, `RESOLVE`, `REAFFIRM`의 target은 shortlist에 포함된 OPEN head여야
한다. `expectedTargetRevision`은 모델에 제공한 snapshot head revision과 일치해야 한다. `RESOLVE`는
`results` 1~3개를 가지며 result마다 완성형 content, evidence, context anchor를 독립적으로 갖는다.
Target은 `QUESTION`, 각 결과 kind는 `QUESTION`을 제외한
`AGENDA | DECISION | ACTION_ITEM | ISSUE | STATUS_REPORT | INSIGHT`여야 한다. Result kind는 답변의
지식 유형이고 Resolution은 질문-답변 관계이므로 별도 축이다. 단순 예/아니오 답변은 target Question의
명제를 복원해 독립적으로 이해 가능하고 실제로 답하는 완성형 content로 만든다. Result kind는 표면 응답이
아니라 복원된 명제의 기능으로 정한다. 예를 들어 “배포됐나요?—네”는 `STATUS_REPORT`, “A안으로
갈까요?—네”는 `DECISION`이다.
답변만 기록하고 Question을 닫는 별도 operation은 v1에 두지 않는다. `CREATE`의 result kind는 지원하는
candidate kind 전체이고, `AMEND`와 `CORRECT`는 target kind를 바꾸지 않는다. `AMEND`와 `CORRECT`의
NFC 정규화 content는 target head content와 달라야 하며, 같으면 `OPERATION_INVARIANT`로 drop한다.

`RESOLVE`는 Question 필수 답 전체가 1~3개 result와 result당 1~3개 evidence 한도 안에서 충족될 때만
허용한다. 현재 batch에서 target Question에 직접 답하는 필수 semantic unit 전체를 서로 독립적으로
review 가능한 1~3개 result와 result당 1~3개 evidence로 충분히 표현할 수 있을 때만 쓴다. 서로 다른
kind이거나 따로 승인·거절할 수 있는 명제를 한 result로 합치지 않는다. 필수 답이 4개 이상이거나 어떤
답의 필수 evidence가 4개 이상이면 Question을 `OPEN`으로 유지한다. 이때 표현 가능한 지원 kind 답변은
각각 독립 `CREATE`로 최대 semantic unit 예산 안에서 보존하고, 한도 안에 표현할 수 없는 unit만 no-delta로
보류한다. 답 일부만 `RESOLVE`해 Question을 닫거나 result/evidence를 절단하지 않는다.

### v1 의미 경계와 확장 루브릭

v1의 지원 kind는 `AGENDA | DECISION | ACTION_ITEM | ISSUE | QUESTION | STATUS_REPORT | INSIGHT`로
고정한다. 다음 durable 의미를 기존 kind로 억지 변환하지 않는다.

- 채택되지 않은 제안은 `DECISION`이 아니다
- 아직 발생하지 않은 위험은 `ISSUE`가 아니다
- 검증되지 않은 가정·가설은 `INSIGHT`나 `STATUS_REPORT`가 아니다
- 반대 의견만으로 target을 `CORRECT`하거나 `RETRACT`하지 않는다
- 독립 durable proposition이 아닌 근거는 별도 Candidate로 만들지 않는다

Annotation과 평가는 발화가 아니라 최소 self-contained proposition 또는 stance/relation인 semantic unit
단위다. 한 발화에 supported unit과 unsupported unit이 함께 있으면 multi-label로 분리하며, supported
unit의 delta는 그대로 보존한다. `UNSUPPORTED_V1`은 독립 durable unit이지만 기존 kind로 의미 손실 없이
투영할 수 없는 unit이고, `NON_DURABLE`은 문맥에서 독립적으로 유지할 proposition이 없는 unit이다.

지원하지 않는 durable unit은 production kind나 drop reason을 새로 만들지 않고 그 unit의 delta를 반환하지
않는다. 평가 dataset에서만 latent label `UNSUPPORTED_V1`과
`PROPOSAL | RISK | ASSUMPTION_HYPOTHESIS | DISSENT | RATIONALE` phenomenon을 기록한다. Golden fixture는
`expectedDeltas: []`와 `forbiddenKinds`로 기존 kind 흡수를 검증한다. 단순 backchannel, 인사·감사·농담,
발언권 조정, 반복·말 고침과 durable proposition 없는 감정·찬반 신호는 `UNSUPPORTED_V1`이 아니라
`NON_DURABLE`이다.

Private pilot eval source는 `heymoa-ontology/datasets/meetings-sessions-88`의 승인된 비식별 export다.
원문은 이 repo나 Langfuse dataset/trace/prompt storage에 복사하지 않는다. Eval 시작 전 ontology 소유자의
APP-452 내부평가 사용 승인, source hash, deidentification version, stable `corpusMeetingKey`, 6개
`meetingType`, meeting-disjoint split을 private manifest에 남긴다.

Private live_context harness는 Langfuse 전송을 fail-closed로 끈다. 실행 환경은
`LANGFUSE_PUBLIC_KEY=''`, `LANGFUSE_SECRET_KEY=''`, `LANGFUSE_ENVIRONMENT=private-eval`이어야 하며,
harness는 시작 시 key가 비어 있고 tracing이 disabled임을 검증한다. Key가 비어 있지 않거나 environment가
다르거나 Langfuse callback/tracer가 붙으면 eval을 실패시킨다. Raw/private transcript, rendered prompt,
model input/output은 Langfuse dataset, trace, prompt storage 어디에도 전송하지 않는다.

사람 annotator 1명과 Codex `gpt-5.6-sol/high` pane이 classifier output, prompt, TEST metrics를 보지 않고
독립 annotation한다. 사람 annotator가 모든 불일치를 adjudicate한다. Batch별 model/effort,
prompt version/hash, input/output hash, 두 원 label, adjudicated label, adjudicator, reason code를 private
manifest에 보존한다. Krippendorff's α는 adjudication 전 human-AI agreement로 계산한다.

ontology v2 착수 여부는 전체 accuracy가 아니라 phenomenon·회의 유형별 표본으로 판정한다. 아래 여섯
회의 유형을 APP-452 핵심 유형으로 annotation 시작 전에 고정한다. `중요` unit은 모델 출력을 보기 전에
annotator가 다음 impact rubric 중 하나로 표시한 unit이다: active decision의 명시적 대안, 일정·보안·데이터
·재무·규제·고객 약속에 영향을 주는 위협, 또는 decision/action/issue 해석을 바꾸는 전제·근거.

`unsupported durable prevalence = unsupported durable unit 수 / adjudicated durable unit 전체 수`이고
`wrong-kind absorption = 기존 kind로 출력된 unsupported unit 수 / unsupported unit 전체 수`다. 분모가
0이거나 최소 표본에 못 미치면 gate 통과가 아니다.

| Gate | 기준 |
|---|---|
| 회의 coverage | 브레인스토밍·협상·회고·인터뷰·계획/상태·운영/장애 각 10 session 이상 |
| latent 표본 | phenomenon별 adjudicated positive 30개 이상, 최소 3개 회의 유형에서 관찰 |
| annotation 신뢰도 | durable 여부 Krippendorff's α ≥ 0.80, phenomenon별 α ≥ 0.70, target/relation과 outcome 각각 α ≥ 0.75 |
| v1 출하 안전성 | phenomenon별 wrong-kind absorption ≤ 2%, 기존 7 kind별 precision ≥ 0.90, 전체 supported semantic-unit recall@7 ≥ 0.75, answerable Question resolution recall ≥ 0.75, 최소 표본을 충족한 kind·핵심 회의 유형별 recall ≥ 0.60, false Question closure 0건 |
| V2_ENTRY | unsupported durable prevalence가 전체 ≥ 5% 또는 고정 핵심 회의 유형 ≥ 10%, 또는 중요한 unsupported unit 2개 이상 누락 회의가 ≥ 10%; annotation 준비·신뢰도도 충족 |
| V2_READINESS | 확정한 shadow taxonomy에서 phenomenon별 precision ≥ 0.90, recall ≥ 0.75, macro-F1 ≥ 0.80; target accuracy ≥ 0.90; relation macro-F1 ≥ 0.85; 전이별 positive 40개 이상, precision ≥ 0.90, macro-F1 ≥ 0.80 |
| V2_UTILITY | held-out data에서 unsupported durable rate를 상대 60% 이상이면서 절대 3%p 이상 감소 |

표본이 기준보다 적거나 denominator가 0이면 통과로 간주하지 않는다. `V2_ENTRY`가 ontology 설계 착수
gate다. 이 단계에서 kind와
epistemic status의 직교 여부, typed relation, `SETTLE`·`QUALIFY`, kind × operation × 상태 × closeReason
matrix, Proposal/Risk 생명주기, 원자 ledger event와 canonical 승격 경계를 하나의 shadow taxonomy로
확정한다. 그 뒤에만 그 taxonomy의 relation·transition을 재는 `V2_READINESS`로 구현을 승인하고,
`V2_UTILITY`로 출시를 승인한다. 아직 정의하지 않은 relation 성능을 설계 착수 조건으로 요구하지 않는다.

`supported semantic-unit recall@7`의 분모는 adjudicated supported durable unit 전체이고 분자는 최대 7
semantic-unit 출력에서 maximum bipartite matching된 unit 수다. `answerable Question`은 정답의 모든 필수
result와 result별 필수 evidence가 계약의 1~3 한도 안에 들어오는 Question이며, resolution recall의 분모는
그 Question 전체다. Raw-delta 또는 semantic-unit 한도로 회수하지 못한 정답은 `capacityMiss`로 별도
집계하되 두 recall의 분모에서 제외하지 않는다. 전체 recall만으로 특정 kind나 회의 유형의 침묵을 숨기지
않도록 kind·고정 여섯 회의 유형별 recall을 함께 gate한다. 각 slice의 최소 표본 수는 평가 dataset을
freeze하기 전에 annotation protocol에 고정하며, 표본 부족 slice는 통과가 아니다.

이 분리는 공개 연구의 수치를 gate로 그대로 복사한 것이 아니라 설계 근거로 삼은 것이다. [AMI TAS
manual](https://groups.inf.ed.ac.uk/ami/corpus/Guidelines/TAS-annotation-manual.pdf)은 option과
positive/negative/uncertain 관계를 분리한다. [IBM decision-element annotation
report](https://dominoweb.draco.res.ibm.com/reports/rc25673.pdf)는 전문가 정제 전 Fleiss' κ를 대안
0.55, 판단기준 0.31로 보고한다. [SIGDIAL polarity study](https://aclanthology.org/W14-4321/)는
불균형 회의 데이터에서 전체 정확도 98.1%여도 rejection recall이 0%였던 선행 결과를 지적한다. 따라서
위 threshold는 논문의 보편값이 아니라 APP-452가 희귀 의미 손실을 aggregate accuracy로 숨기지 않기 위한
제품 진입 기준이다.

한 `RESOLVE` 안에서 NFC 정규화 `(resultKind, content)`가 같은 result는 중복이다. 하나라도 schema,
source, kind, content, evidence invariant를 어기면 result 일부를 떼지 않고 `RESOLVE` delta 전체를
drop한다. Result ordinal은 array 순서의 0부터 연속된 값이며 APP-452가 부여한다.

같은 target ordinal을 한 응답에서 둘 이상 사용하면 순서와 무관하게 그 target의 모든 delta를
drop한다. 다른 target과 `CREATE`는 계속 검증해 후보별로 격리한다.

## Classifier 결과와 Apply payload

APP-452는 모델 결과를 ID로 해소하고 다음을 APP-466에 돌려준다.

- ID로 해소된 delta와 원본 `outputOrdinal`
- candidate별 drop 원인과 원본 delta
- `renderedLineMap`
- shortlist의 ordinal, candidateId, 선택 channel
- 독립 coverage flag `partialInvalid`, `rawDeltaSaturated`, `semanticUnitSaturated`
- model, prompt, tokenizer, shortlist version

Raw delta는 최대 7개이고 semantic unit 합계도 최대 7개다. Non-RESOLVE delta weight는 1,
`RESOLVE` weight는 `len(results)`다. 구조·target 중복 검증 뒤 output 순서로 unit 예산을 적용하며, 현재
delta 전체를 넣으면 7을 넘는 경우 result를 절단하지 않고 그 delta를 `SEMANTIC_UNIT_LIMIT`으로 drop한다.
뒤의 더 작은 delta는 남은 예산 안에서 계속 검증한다. `rawDeltaSaturated`는 raw delta가 정확히 7개,
`semanticUnitSaturated`는 적용 가능한 unit이 정확히 7개이거나 unit 한도로 delta를 drop했을 때 true다.
하나 이상을 drop하면 `partialInvalid=true`다. 정상 empty output은 세 flag가 모두 false다.

Apply 요청은 다음 provenance와 동시성 정보를 포함한다. HTTP 계약에서는 `noteId`와 `runKey`를 path에
두고 body에는 중복하지 않는다.

- Path의 `noteId`, `runKey`
- Body의 `snapshotKey`, `payloadHash`, batch 범위
- model·prompt·tokenizer·shortlist version
- `renderedLineMap`
- shortlist와 선택 channel
- 해소된 delta
- drop 원인과 원본 delta
- `partialInvalid`, `rawDeltaSaturated`, `semanticUnitSaturated`

APP-453은 hash·snapshot 검증과 같은 preflight에서 다음 파생값을 authoritative하게 다시 계산한다.

- `rawDeltaCount == deltas.size + drops.size`
- delta와 drop의 `outputOrdinal` 합집합은 중복 없이 정확히 `0..<rawDeltaCount`다
- `semanticUnitCount == Σ(valid non-RESOLVE=1, valid RESOLVE=len(results))`
- `partialInvalid == (drops가 하나 이상 존재)`
- `rawDeltaSaturated == (rawDeltaCount == 7)`
- `semanticUnitSaturated == (semanticUnitCount == 7 or SEMANTIC_UNIT_LIMIT drop이 존재)`

하나라도 다르면 자기 일관된 `payloadHash`를 가졌더라도 server invariant 위반으로 apply 전체를
`REJECTED_INVALID` 처리한다. Client가 보낸 count와 flag를 저장 판단의 근거로 신뢰하지 않는다.

Apply wire schema version은 정수 `1`이다. `schemaVersion`도 hash 대상이며 delta shape, canonicalization,
timestamp 또는 거부 규칙이 바뀌면 값을 올린다. `payloadHash`는 자기 필드를 제외한 요청으로 계산한다.
JSON parser는 원문 중복 key, non-finite number,
RFC 8785가 허용하지 않는 number를 먼저 거부한다. 그 뒤 object key와 모든 string value를 Unicode NFC로
정규화하며, 이 과정에서 같은 object 안의 key가 충돌하면 HTTP 400으로 요청 전체를 거부한다. Timestamp는
처음부터 UTC `YYYY-MM-DDTHH:mm:ss.SSSZ`와 실제 calendar value를 만족해야 하며 sub-millisecond 값을
절단하거나 반올림하지 않는다. 이 전처리 뒤 RFC 8785 JSON Canonicalization Scheme으로 UTF-8 bytes를
만들고 SHA-256 lower-case hex를 계산한다. Typed field에는 부동소수점이 없지만 `rawDelta`에는 RFC
8785로 표현 가능한 finite JSON number가 있을 수 있다. 배열 순서는 보존하고 Optional 필드는 계약이 정한
null을 명시하며 누락과 null을 혼용하지 않는다. APP-452와 APP-453은 Unicode key 충돌, number,
timestamp 거부 사례를 포함한 같은 golden vector를 공유한다.

교차 언어 golden의 정본은 docs APP-453 spec의 `docs/payload-hash-v1.yml`이고, 이 레포의 실행 가능한
동일본은 [`tests/fixtures/live_context/payload_hash_v1.yml`](../../../tests/fixtures/live_context/payload_hash_v1.yml)이다.
입력의 `e\u0301`, `Cafe\u0301`를 NFC로 바꾼 뒤 `payloadHash` 필드만 제외하고 JCS를 적용한다.
중복 key, NFC key 충돌, non-finite/non-JCS number와 sub-millisecond timestamp 거부 vector도 같은 파일에
둔다.

```text
canonical bytes (UTF-8): {"drops":[{"rawDelta":{"é":"Café"}}],"runCompletedAt":"2026-08-21T01:02:03.456Z","runStartedAt":"2026-08-21T01:02:03.123Z","schemaVersion":1}
SHA-256: f4e08e867e829eef2f1d3af96331f82ac3dc32bce0028ead3c6552a96c8f9a60
```

## Apply 결과와 watermark

APP-453은 다음 우선순위로 apply 결과를 결정한다.

0. JSON/path 형식 오류: HTTP 400, run row 없음
1. Server가 재계산한 hash와 요청 `payloadHash` 불일치: HTTP 422
   `CONTEXT_APPLY_INVALID`, run row 없음
2. `runKey` 기존 row의 `noteId`가 path `noteId`와 다름: 기존 결과를 노출하지 않고 HTTP 409
   `CONTEXT_RUN_KEY_NOTE_MISMATCH`
3. 같은 `runKey`와 같은 재계산 hash의 기존 terminal row: snapshot을 다시 검사하지 않고 저장된 결과를
   byte-equivalent하게 반환
4. 같은 `runKey`와 다른 재계산 hash: 기존 row를 바꾸지 않고 HTTP 409
   `CONTEXT_RUN_KEY_PAYLOAD_MISMATCH`
5. Note lock 아래에서 현재 authoritative snapshot material로 재계산한 key가 요청 `snapshotKey`와 다름:
   `REJECTED_STALE`
6. snapshot key는 같은데 target ID/revision·line·operation 등 resolved payload가 그 material과 불일치:
   `REJECTED_INVALID`
7. 그 밖의 server invariant 위반: `REJECTED_INVALID`
8. 정상 empty output: `APPLIED`
9. non-empty all-invalid: `REJECTED_OUTPUT`
10. 일부 valid: `PARTIAL_RECORDED`
11. 모두 valid: `APPLIED`

충돌 응답의 `payloadHash`는 기존 run에 묶인 hash이고 `conflictingPayloadHash`는 이번 요청의 재계산
hash다. 그 밖의 응답에서 `conflictingPayloadHash=null`이다. Recovery GET도 기존 run에 묶인 hash를
반환한다.

`appliedOperationCount`는 commit한 delta 수라 `RESOLVE` 하나는 result 수와 무관하게 1이다.
`appliedSemanticUnitCount`는 non-RESOLVE마다 1, RESOLVE마다 result 수를 센다. 실제 생성 revision 수는
RESOLVE의 Question closed revision까지 포함하므로 별도 저장 지표이며 두 count와 혼용하지 않는다.

최초 PUT은 짧은 tx1에서 `runKey`, `noteId`, `payloadHash`, `IN_PROGRESS` 행을 만들고 즉시 commit한다.
이어서 apply transaction이 **Note 행 → runKey 행** 순서로 잠근다. runKey 행을 잡은 뒤 Note 행을
요구하는 경로는 만들지 않는다. recovery GET은 runKey 행만 읽고 Note 락을 잡지 않으므로 전역 순서의
부분집합이다. tx1도 Note 락을 잡지 않는다.

이 분리로 recovery GET은 `RUN_NOT_FOUND`, `IN_PROGRESS`, terminal을 구분한다. 프로세스가 죽어
`IN_PROGRESS`가 남으면 APP-466이 모델을 다시 호출하지 않고 durable하게 보존한 동일 payload를 같은
runKey로 PUT하며, apply transaction이 행 락을 잡고 완주한다. 같은 key와 hash의 terminal 재전송은 최초
HTTP status·code·body를 그대로 replay한다. 다른 note에서 같은 runKey를 쓰면 payload 존재 여부나 기존
결과를 노출하지 않고 409 `CONTEXT_RUN_KEY_NOTE_MISMATCH`를 반환한다.

APP-466은 `APPLIED | PARTIAL_RECORDED`를 `PROCESSED`로 durable commit하고 watermark를 전진시킨다.
`REJECTED_STALE`과 통신 결과 미확정은 watermark를 유지한다. `REJECTED_OUTPUT`은 같은 입력에서 반복될
poison 구간이므로 `ABANDONED`와 원인을 durable commit하고 watermark를 `toSequence`까지 전진시킨다.
`REJECTED_INVALID`는 hash 구현 오류, runKey 재사용, server contract 불일치일 수 있어 입력 구간 자체의
poison으로 간주하지 않는다. `BLOCKED_CONTRACT`와 원인을 기록하고 watermark를 유지하며 경보한다.
모델·network·5xx 같은 일시 실패는 상한까지 재시도하고, 상한을 넘으면 `ABANDONED` 경로로 전진시킨다.
포기 구간은 APP-458이 종료 후 재분류한다.

HTTP와 transport 실패는 다음처럼 처리한다. 이 표가 기존 APP-466 문서와 다른 부분은 APP-466 계약을
먼저 같은 값으로 갱신해야 하며, 인증 오류를 batch poison으로 처리해 계속 버리는 기존 정책은 폐기한다.

| 결과 | APP-466 상태 | watermark | 동작 |
|---|---|---|---|
| snapshot/apply `400` | `BLOCKED_CONTRACT` | 유지 | 재시도하지 않고 경보 |
| `401` | `BLOCKED_AUTH` | 유지 | credential 수정 전 lane 정지·경보 |
| snapshot `404 NOTE_NOT_FOUND` | `STOPPED_NOT_FOUND` | 유지 | note lane 종료·경보 |
| snapshot `422 CONTEXT_SNAPSHOT_RANGE_INVALID` | `BLOCKED_CONTRACT` | 유지 | 범위 계산 오류를 고치고 새 요청 |
| apply `409 CONTEXT_SNAPSHOT_STALE` | `REQUERY_SNAPSHOT` | 유지 | 새 snapshot·payload·runKey로 재시도 |
| apply `409 CONTEXT_RUN_KEY_*_MISMATCH` | `BLOCKED_CONTRACT` | 유지 | 멱등키 계약 오류로 경보 |
| apply `422 CONTEXT_APPLY_INVALID` | `BLOCKED_CONTRACT` | 유지 | 원인을 고친 payload와 새 runKey로 재시도 |
| recovery GET `404` | `RETRY_SAME_APPLY` | 유지 | 저장한 동일 payload·runKey로 PUT, 모델 재호출 금지 |
| `5xx`, connect/timeout before apply certainty | `RETRYABLE_FAILURE` | 유지 | 상한까지 retry, 초과 시 `ABANDONED` |

`BLOCKED_CONTRACT | BLOCKED_AUTH | STOPPED_NOT_FOUND`는 자동 `ABANDONED`로 바꾸지 않는다.

APP-466 attempt는 snapshot 요청 직전에 시작하는 단일 8초 deadline을 쓰며, watermark와 attempt
결과의 durable commit에서 끝난다. p95 목표는 3초다.

- Apply 전송 전에 deadline을 넘으면 `RETRYABLE_FAILURE`를 기록하고 watermark를 유지한다
- 최초 PUT 전에 `runKey`, `noteId`, canonical body, `payloadHash`를 durable commit한다
- Apply를 전송한 뒤 deadline까지 결과를 확정하지 못하면 `UNKNOWN_APPLY_RESULT`를 기록하고
  watermark를 유지한다
- 다음 recovery cycle은 새 8초 deadline을 갖고 모델을 다시 호출하기 전에 기존 `runKey`의 apply 결과를
  먼저 조회한다
- 결과 불명이나 `IN_PROGRESS` 복구는 저장한 같은 body·payloadHash·runKey만 재전송한다. terminal을 이미
  받은 뒤 같은 요청을 보내도 server는 최초 응답을 replay한다
- `REJECTED_STALE` 또는 `REJECTED_INVALID` 뒤 payload가 바뀌는 재시도는 반드시 새 runKey를 쓴다

## Ledger와 canonical 승격

APP-453 source ledger는 다음 계보를 보존한다.

- 결정적 `operationEventId=(runKey, outputOrdinal)`
- operation과 from/to revision
- revision별 `origin`, actor/source run, 생성 당시 workspace/project/note scope
- 안정적인 `resolutionId`와 Question/result 양쪽 candidate ID·revision
- revision별 `evidenceLinkId`와 operation event
- 별도 `contextAnchorLinkId`
- `runStartedAt`, `runCompletedAt`, `appliedAt`

### 변경 데이터 ER diagram

아래는 APP-452 계약이 요구하는 논리 모델이다. 물리 table명과 index는 APP-453에서 기존 migration과
대조해 확정하지만, 식별자·cardinality·계보 관계는 이 계약을 따라야 한다. `TSID`는 13자리 문자열,
`HASH`는 SHA-256 계열 무결성 값이다.

```mermaid
erDiagram
    NOTE {
        TSID note_id PK
        TSID workspace_id
        TSID project_id
        bigint live_context_boundary_sequence
    }
    TRANSCRIPT_SEGMENT {
        TSID segment_id PK
        TSID note_id FK
        bigint sequence
        text text
    }
    CLASSIFICATION_RUN {
        text run_key PK
        TSID note_id FK
        HASH snapshot_key
        HASH payload_hash
        bigint from_sequence
        bigint to_sequence
        text apply_status
        boolean partial_invalid
        boolean raw_delta_saturated
        boolean semantic_unit_saturated
        timestamptz run_started_at
        timestamptz run_completed_at
        timestamptz applied_at
    }
    CANDIDATE {
        TSID candidate_id PK
        TSID note_id FK
        int head_revision
        text kind
        text status
        text close_reason
        bigint created_sequence
        bigint last_evidence_sequence
        int ai_semantic_revision_count
    }
    CANDIDATE_REVISION {
        TSID candidate_id PK,FK
        int revision PK
        text source_run_key FK
        TSID actor_id FK
        text content
        text origin
        text actor_type
        text status
        text close_reason
        TSID workspace_id
        TSID project_id
        TSID note_id
        timestamptz created_at
    }
    OPERATION_EVENT {
        text run_key PK,FK
        int output_ordinal PK
        text operation
        timestamptz applied_at
    }
    OPERATION_REVISION_LINK {
        text run_key PK,FK
        int output_ordinal PK,FK
        TSID candidate_id PK,FK
        int candidate_revision PK,FK
        text revision_role
    }
    EVIDENCE_LINK {
        TSID evidence_link_id PK
        text run_key FK
        int output_ordinal FK
        TSID candidate_id FK
        int candidate_revision FK
        TSID segment_id FK
        text role
        text line_source
        int line
        int start_offset
        int end_offset
        HASH rendered_text_hash
    }
    CONTEXT_ANCHOR_LINK {
        TSID context_anchor_link_id PK
        text run_key FK
        int output_ordinal FK
        TSID candidate_id FK
        int candidate_revision FK
        TSID segment_id FK
        text line_source
        int line
        int start_offset
        int end_offset
        HASH rendered_text_hash
    }
    RESOLUTION {
        TSID resolution_id PK
        text run_key FK
        int output_ordinal FK
        TSID question_candidate_id FK
        int question_revision
    }
    RESOLUTION_RESULT {
        TSID resolution_id PK,FK
        int result_ordinal PK
        TSID result_candidate_id FK
        int result_revision FK
    }
    OUTBOX_EVENT {
        TSID outbox_event_id PK
        text run_key FK
        int output_ordinal FK
        text event_type
        int event_version
        jsonb immutable_payload
        timestamptz occurred_at
    }

    NOTE ||--o{ TRANSCRIPT_SEGMENT : OWNS
    NOTE ||--o{ CLASSIFICATION_RUN : CLASSIFIED_BY
    NOTE ||--o{ CANDIDATE : OWNS
    CLASSIFICATION_RUN ||--o{ OPERATION_EVENT : RECORDS
    CANDIDATE ||--|{ CANDIDATE_REVISION : REVISES
    CLASSIFICATION_RUN ||--o{ CANDIDATE_REVISION : ORIGINATES
    OPERATION_EVENT ||--|{ OPERATION_REVISION_LINK : CHANGES
    CANDIDATE_REVISION ||--o{ OPERATION_REVISION_LINK : PARTICIPATES_AS
    OPERATION_EVENT ||--o{ EVIDENCE_LINK : ADDS
    OPERATION_EVENT ||--o{ CONTEXT_ANCHOR_LINK : USES
    TRANSCRIPT_SEGMENT ||--o{ EVIDENCE_LINK : GROUNDS
    TRANSCRIPT_SEGMENT ||--o{ CONTEXT_ANCHOR_LINK : RESOLVES_OMISSION
    CANDIDATE_REVISION ||--o{ EVIDENCE_LINK : HAS
    CANDIDATE_REVISION ||--o{ CONTEXT_ANCHOR_LINK : HAS
    OPERATION_EVENT ||--o| RESOLUTION : RESOLVES
    RESOLUTION }o--|| CANDIDATE_REVISION : CLOSES_QUESTION
    RESOLUTION ||--|{ RESOLUTION_RESULT : HAS_RESULTS
    RESOLUTION_RESULT }o--|| CANDIDATE_REVISION : CREATES_RESULT
    OPERATION_EVENT ||--o| OUTBOX_EVENT : EMITS
```

`OPERATION_REVISION_LINK.revision_role`은 `FROM | TO`다. `(run_key,
output_ordinal)`과 `(candidate_id, revision)`은 각각 하나의 composite FK로 강제한다. `RESOLVE`는 Question의
open revision을 `FROM`, closed revision을 `TO`로 연결한다. 결과 계보의 유일한 원장은
`RESOLUTION_RESULT`이며 operation link에 중복 기록하지 않는다. `(resolution_id, result_ordinal)`은 PK,
`(candidate_id, revision)`은 composite FK와 unique이고 ordinal은 0부터 연속된다. 입력 evidence와
context anchor는 각 결과 candidate revision에만 귀속한다.
Question closed revision은 `RESOLUTION`과 operation link로 근거화하며 link를 복제하지 않는다.

`EVIDENCE_LINK`, `CONTEXT_ANCHOR_LINK`, `RESOLUTION`, `OUTBOX_EVENT`의 `(run_key, output_ordinal)`은
각각 `OPERATION_EVENT(run_key, output_ordinal)`을 참조하는 composite FK다. 두 컬럼을 독립 FK로
해석하지 않는다. `RESOLUTION(run_key, output_ordinal)`,
`RESOLUTION(question_candidate_id, question_revision)`, `OUTBOX_EVENT(run_key, output_ordinal)`은
각각 unique다. `OPERATION_REVISION_LINK`는 `revision_role=TO`인
`(candidate_id, candidate_revision)`을 partial unique로 강제해 하나의 생성 revision이 두 operation의
결과가 되지 못하게 한다. 이 제약은 `RESOLVE`의 closed Question에도 적용하고, result revision의 생성
유일성은 `RESOLUTION_RESULT(candidate_id, revision)` unique가 맡는다.
`OPERATION_REVISION_LINK(run_key, output_ordinal, revision_role)`도 unique라 한 operation에 FROM이나
TO가 둘 이상 붙지 않는다. CREATE는 TO만, AMEND/CORRECT/RETRACT는 FROM·TO 각 하나,
RESOLVE는 Question FROM·TO 각 하나를 갖는다. REAFFIRM은 revision link와 outbox를 만들지 않고 현재
head revision에 evidence만 추가한다.

Revision 참조도 단일 컬럼 FK 두 개로 해석하지 않는다. `EVIDENCE_LINK(candidate_id,
candidate_revision)`와 `CONTEXT_ANCHOR_LINK(candidate_id, candidate_revision)`는 각각
`CANDIDATE_REVISION(candidate_id, revision)`을 참조하는 composite FK다.
`RESOLUTION(question_candidate_id, question_revision)`도 같은 composite FK이며 참조 revision은 반드시
`QUESTION/CLOSED/RESOLVED`다. `RESOLUTION_RESULT(result_candidate_id, result_revision)`은 결과
revision의 composite FK이고 참조 revision은 반드시 non-QUESTION `OPEN/null`이다.

그 revision들과 `RESOLUTION`, 결과 revision 1~3개와 link, `OUTBOX_EVENT` 하나를 한 transaction에서
만든다.
Apply가 거절되면 candidate·revision·link·resolution·outbox에는 아무 변화도 만들지 않는다.

각 revision은 생성 당시 `workspaceId`, `projectId`, `noteId`를 snapshot으로 보존한다. Note가 이후 다른
project로 이동해도 과거 revision scope를 덮어쓰지 않는다. `origin=AI_CLASSIFIER`는 `actorType=AI`,
`actorId=null`, `sourceRunKey` 필수다. `origin=HUMAN`은 `actorType=HUMAN`, `actorId` 필수,
`sourceRunKey=null`이다. `origin=SYSTEM`은 `actorType=SYSTEM`, `actorId=null`, `sourceRunKey=null`이다.
`actorId`가 있으면 13자리 TSID다.

Revision 전이는 다음처럼 고정한다.

| Operation | Revision 전이 | content·kind·상태 | `aiSemanticRevisionCount` |
|---|---|---|---|
| `CREATE` | 새 Candidate `revision=1` | 모델 content·kind, `OPEN/null` | `0` |
| `AMEND` | target `n → n+1` | 새 content, kind·상태 불변 | `+1` |
| `CORRECT` | target `n → n+1` | 새 content, kind·상태 불변 | `+1` |
| `RETRACT` | target `n → n+1` | content·kind 불변, `CLOSED/RETRACTED` | `+1` |
| `RESOLVE` | Question `n → n+1`, 결과 Candidate 1~3개 각각 `revision=1` | Question content 복사·`CLOSED/RESOLVED`, result별 모델 content·resultKind의 `OPEN` 결과 | Question `+1`, 결과마다 `0` |
| `REAFFIRM` | target `n` 유지 | 현재 head revision에 evidence만 추가 | 불변 |

`AMEND`와 `CORRECT`는 NFC 정규화 뒤 기존 content와 다른 content만 허용한다. APP-452가 같은 content를
`OPERATION_INVARIANT`로 drop하고, APP-453도 우회된 payload를 server invariant 위반으로 전체
`REJECTED_INVALID` 처리한다.

`REAFFIRM`은 현재 head revision에 `(candidateRevisionId, segmentId, evidenceRole)` unique로 evidence를
append한다. 같은 tuple의 재전송은 `APPLIED` no-op이고 `lastEvidenceSequence`도 바뀌지 않는다. 새 evidence가
있을 때만 `lastEvidenceSequence`가 전진한다. 새 revision, outbox, `aiSemanticRevisionCount` 증가는 없다.
Classifier는 snapshot에서 닫힌 target을 `CLOSED_TARGET`으로 drop한다. apply 때 snapshot에서도 닫혀
있었다면 `REJECTED_INVALID`, snapshot 뒤 닫혔다면 `REJECTED_STALE`이다.

새 Candidate의 `createdSequence`는 `SUPPORTS` evidence의 최소 sequence다. 새 revision의
`lastEvidenceSequence`는 target의 기존 값과 그 revision에 새로 귀속한 evidence sequence의 최댓값이다.
따라서 `RESOLVE` Question closed revision은 기존 값을 유지하고 각 결과 revision은 자기 SUPPORTS
evidence의 최대 sequence를 쓴다. Context anchor는 `lastEvidenceSequence` 계산에 포함하지 않는다.

## 서비스 계약 명세

아래 YAML은 APP-452가 소유하는 wire contract proposal이다. `../docs`의
`contracts/specs/openapi3-server.yml`은 server code와 `ControllerDocsTest`에서 나오는 빌드 생성물이므로
구현 전에 손으로 고치지 않는다. 두 담당자의 최종 합의 뒤 APP-453이 같은 의미를 코드·DocsTest로
구현하고 `./gradlew clean openapi3`으로 생성한 결과를 canonical docs에 반영한다. AsyncAPI message는
publisher 계약이 아니라 APP-453이 저장할 self-contained outbox payload proposal이다.

### OpenAPI 3.0.1 — snapshot, apply, recovery

```yaml
openapi: 3.0.1
info:
  title: Heymoa Live Context Classification Contract
  version: 1.0.0
paths:
  /internal/v1/notes/{noteId}/classification-snapshot:
    get:
      operationId: getContextClassificationSnapshot
      summary: AI 분류용 immutable snapshot 조회
      security: [{ internalToken: [] }]
      parameters:
        - $ref: '#/components/parameters/NoteId'
        - name: afterSequence
          in: query
          required: true
          description: AI watermark. 응답 batch는 이 값 다음 sequence부터 시작한다.
          schema: { type: integer, format: int64, minimum: 0 }
        - name: toSequence
          in: query
          required: true
          description: 이번 attempt가 포함할 마지막 확정 segment sequence
          schema: { type: integer, format: int64, minimum: 1 }
        - name: contextFromSequence
          in: query
          required: false
          description: 이전 문맥 구간의 시작 sequence. 생략하면 이전 문맥이 없다.
          schema: { type: integer, format: int64, minimum: 1 }
      responses:
        '200':
          description: snapshot 생성 성공
          content:
            application/json:
              schema: { $ref: '#/components/schemas/ClassificationSnapshotResponse' }
        '400': { $ref: '#/components/responses/BadRequest' }
        '401': { $ref: '#/components/responses/Unauthorized' }
        '404': { $ref: '#/components/responses/NotFound' }
        '422': { $ref: '#/components/responses/UnprocessableEntity' }
  /internal/v1/notes/{noteId}/classification-runs/{runKey}:
    put:
      operationId: applyContextClassificationRun
      summary: 분류 결과를 원자 적용
      description: 같은 runKey와 같은 payloadHash는 기존 결과를 replay하고 다른 payloadHash는 409로 거절한다.
      security: [{ internalToken: [] }]
      parameters:
        - $ref: '#/components/parameters/NoteId'
        - $ref: '#/components/parameters/RunKey'
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/ClassificationApplyRequest' }
      responses:
        '200':
          description: APPLIED, PARTIAL_RECORDED 또는 REJECTED_OUTPUT terminal 결과
          content:
            application/json:
              schema: { $ref: '#/components/schemas/ClassificationApplyResultResponse' }
        '400': { $ref: '#/components/responses/BadRequest' }
        '401': { $ref: '#/components/responses/Unauthorized' }
        '409': { $ref: '#/components/responses/Conflict' }
        '422': { $ref: '#/components/responses/UnprocessableEntity' }
    get:
      operationId: getContextClassificationRunResult
      summary: UNKNOWN_APPLY_RESULT 복구용 run 결과 조회
      security: [{ internalToken: [] }]
      parameters:
        - $ref: '#/components/parameters/NoteId'
        - $ref: '#/components/parameters/RunKey'
      responses:
        '200':
          description: IN_PROGRESS 또는 저장된 terminal apply 결과
          content:
            application/json:
              schema: { $ref: '#/components/schemas/ClassificationApplyResultResponse' }
        '401': { $ref: '#/components/responses/Unauthorized' }
        '404': { $ref: '#/components/responses/NotFound' }
components:
  securitySchemes:
    internalToken:
      type: apiKey
      in: header
      name: X-Internal-Token
  parameters:
    NoteId:
      name: noteId
      in: path
      required: true
      schema: { $ref: '#/components/schemas/Tsid' }
    RunKey:
      name: runKey
      in: path
      required: true
      schema: { $ref: '#/components/schemas/RunKey' }
  schemas:
    Tsid:
      description: 공통 canonical 64-bit TSID
      type: string
      pattern: '^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$'
      minLength: 13
      maxLength: 13
      example: 0K9GVJT2C4Q1Z
    RunKey:
      description: APP-466이 attempt마다 발급하는 canonical TSID
      allOf: [{ $ref: '#/components/schemas/Tsid' }]
    Sha256:
      type: string
      pattern: '^[0-9a-f]{64}$'
    NullableSha256:
      type: string
      pattern: '^[0-9a-f]{64}$'
      nullable: true
    UtcMillisTimestamp:
      type: string
      format: date-time
      pattern: '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$'
    TranscriptSegment:
      type: object
      additionalProperties: false
      required: [segmentId, sequence, text]
      properties:
        segmentId: { $ref: '#/components/schemas/Tsid' }
        sequence: { type: integer, format: int64, minimum: 1 }
        text: { type: string, minLength: 1 }
    CandidateHead:
      type: object
      additionalProperties: false
      required: [candidateId, ordinal, revision, kind, status, closeReason, content, createdSequence, lastEvidenceSequence, aiSemanticRevisionCount]
      properties:
        candidateId: { $ref: '#/components/schemas/Tsid' }
        ordinal: { type: integer, minimum: 1 }
        revision: { type: integer, minimum: 1 }
        kind: { $ref: '#/components/schemas/CandidateKind' }
        status: { type: string, enum: [OPEN, CLOSED] }
        closeReason: { type: string, nullable: true, enum: [RETRACTED, RESOLVED] }
        content: { type: string, minLength: 1, maxLength: 500, description: NFC 기준 500 code points 및 classifier tokenizer 512 tokens 이하 }
        createdSequence: { type: integer, format: int64, minimum: 1 }
        lastEvidenceSequence: { type: integer, format: int64, minimum: 1 }
        aiSemanticRevisionCount: { type: integer, minimum: 0 }
      oneOf:
        - properties:
            status: { type: string, enum: [OPEN] }
            closeReason: { type: string, nullable: true, enum: [null] }
        - properties:
            status: { type: string, enum: [CLOSED] }
            closeReason: { type: string, enum: [RETRACTED] }
        - properties:
            kind: { type: string, enum: [QUESTION] }
            status: { type: string, enum: [CLOSED] }
            closeReason: { type: string, enum: [RESOLVED] }
    ClassificationSnapshot:
      type: object
      additionalProperties: false
      required: [schemaVersion, snapshotKey, noteId, meetingEnded, maxSequence, boundarySequence, batch, beforeSequence, candidates]
      properties:
        schemaVersion: { type: integer, enum: [1] }
        snapshotKey: { $ref: '#/components/schemas/Sha256' }
        noteId: { $ref: '#/components/schemas/Tsid' }
        meetingEnded: { type: boolean }
        maxSequence: { type: integer, format: int64, minimum: 0 }
        boundarySequence: { type: integer, format: int64, minimum: 0, nullable: true }
        batch: { $ref: '#/components/schemas/TranscriptBatch' }
        beforeSequence:
          type: array
          items: { $ref: '#/components/schemas/TranscriptSegment' }
        candidates:
          type: array
          items: { $ref: '#/components/schemas/CandidateHead' }
    TranscriptBatch:
      type: object
      additionalProperties: false
      required: [fromSequence, toSequence, segments]
      properties:
        fromSequence: { type: integer, format: int64, minimum: 1 }
        toSequence: { type: integer, format: int64, minimum: 1 }
        segments:
          type: array
          minItems: 1
          items: { $ref: '#/components/schemas/TranscriptSegment' }
    RenderedLine:
      type: object
      additionalProperties: false
      required: [line, source, segmentId, sequence, startOffset, endOffset, renderedTextHash]
      properties:
        line: { type: integer, minimum: 1 }
        source: { type: string, enum: [WINDOW, BATCH] }
        segmentId: { $ref: '#/components/schemas/Tsid' }
        sequence: { type: integer, format: int64, minimum: 1 }
        startOffset: { type: integer, minimum: 0 }
        endOffset: { type: integer, minimum: 1 }
        renderedTextHash: { $ref: '#/components/schemas/Sha256' }
    ShortlistedCandidate:
      type: object
      additionalProperties: false
      required: [ordinal, candidateId, channel]
      properties:
        ordinal: { type: integer, minimum: 1 }
        candidateId: { $ref: '#/components/schemas/Tsid' }
        channel: { type: string, enum: [RECENCY, KEYWORD, SEMANTIC] }
    SupportsOrReferencesEvidence:
      type: object
      additionalProperties: false
      required: [role, line]
      properties:
        role: { type: string, enum: [SUPPORTS, REFERENCES] }
        line: { type: integer, minimum: 1 }
    AmendmentEvidence:
      type: object
      additionalProperties: false
      required: [role, line]
      properties:
        role: { type: string, enum: [SUPPORTS, CONDITIONS, REFERENCES] }
        line: { type: integer, minimum: 1 }
    CorrectionEvidence:
      type: object
      additionalProperties: false
      required: [role, line]
      properties:
        role: { type: string, enum: [SUPPORTS, REFUTES, REFERENCES] }
        line: { type: integer, minimum: 1 }
    RetractEvidence:
      type: object
      additionalProperties: false
      required: [role, line]
      properties:
        role: { type: string, enum: [RETRACTS] }
        line: { type: integer, minimum: 1 }
    ReferencesOnlyEvidence:
      type: object
      required: [role]
      properties:
        role: { type: string, enum: [REFERENCES] }
    RefutesOrReferencesEvidence:
      type: object
      required: [role]
      properties:
        role: { type: string, enum: [REFUTES, REFERENCES] }
    SupportsOrReferencesOnlyEvidence:
      type: object
      required: [role]
      properties:
        role: { type: string, enum: [SUPPORTS, REFERENCES] }
    ResolvedDelta:
      oneOf:
        - $ref: '#/components/schemas/CreateDelta'
        - $ref: '#/components/schemas/AmendDelta'
        - $ref: '#/components/schemas/CorrectDelta'
        - $ref: '#/components/schemas/RetractDelta'
        - $ref: '#/components/schemas/ResolveDelta'
        - $ref: '#/components/schemas/ReaffirmDelta'
      discriminator:
        propertyName: operation
        mapping:
          CREATE: '#/components/schemas/CreateDelta'
          AMEND: '#/components/schemas/AmendDelta'
          CORRECT: '#/components/schemas/CorrectDelta'
          RETRACT: '#/components/schemas/RetractDelta'
          RESOLVE: '#/components/schemas/ResolveDelta'
          REAFFIRM: '#/components/schemas/ReaffirmDelta'
    CreateDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, resultKind, content, evidence, contextAnchors]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [CREATE] }
        resultKind: { $ref: '#/components/schemas/CandidateKind' }
        content: { type: string, minLength: 1, maxLength: 500 }
        evidence:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/SupportsOrReferencesEvidence' }
          not: { items: { $ref: '#/components/schemas/ReferencesOnlyEvidence' } }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    AmendDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, targetCandidateId, expectedTargetRevision, content, evidence, contextAnchors]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [AMEND] }
        targetCandidateId: { $ref: '#/components/schemas/Tsid' }
        expectedTargetRevision: { type: integer, minimum: 1 }
        content: { type: string, minLength: 1, maxLength: 500 }
        evidence:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/AmendmentEvidence' }
          not: { items: { $ref: '#/components/schemas/ReferencesOnlyEvidence' } }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    CorrectDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, targetCandidateId, expectedTargetRevision, content, evidence, contextAnchors]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [CORRECT] }
        targetCandidateId: { $ref: '#/components/schemas/Tsid' }
        expectedTargetRevision: { type: integer, minimum: 1 }
        content: { type: string, minLength: 1, maxLength: 500 }
        evidence:
          type: array
          minItems: 2
          maxItems: 3
          items: { $ref: '#/components/schemas/CorrectionEvidence' }
          allOf:
            - not: { items: { $ref: '#/components/schemas/RefutesOrReferencesEvidence' } }
            - not: { items: { $ref: '#/components/schemas/SupportsOrReferencesOnlyEvidence' } }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    RetractDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, targetCandidateId, expectedTargetRevision, evidence, contextAnchors]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [RETRACT] }
        targetCandidateId: { $ref: '#/components/schemas/Tsid' }
        expectedTargetRevision: { type: integer, minimum: 1 }
        evidence:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/RetractEvidence' }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    ResolveDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, targetCandidateId, expectedTargetRevision, results]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [RESOLVE] }
        targetCandidateId: { $ref: '#/components/schemas/Tsid' }
        expectedTargetRevision: { type: integer, minimum: 1 }
        results:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/ResolveResult' }
    ResolveResult:
      type: object
      additionalProperties: false
      required: [resultOrdinal, resultKind, content, evidence, contextAnchors]
      properties:
        resultOrdinal: { type: integer, minimum: 0, maximum: 2 }
        resultKind: { type: string, enum: [AGENDA, DECISION, ACTION_ITEM, ISSUE, STATUS_REPORT, INSIGHT] }
        content: { type: string, minLength: 1, maxLength: 500 }
        evidence:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/SupportsOrReferencesEvidence' }
          not: { items: { $ref: '#/components/schemas/ReferencesOnlyEvidence' } }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    ReaffirmDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, operation, targetCandidateId, expectedTargetRevision, evidence, contextAnchors]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        operation: { type: string, enum: [REAFFIRM] }
        targetCandidateId: { $ref: '#/components/schemas/Tsid' }
        expectedTargetRevision: { type: integer, minimum: 1 }
        evidence:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/SupportsOrReferencesEvidence' }
          not: { items: { $ref: '#/components/schemas/ReferencesOnlyEvidence' } }
        contextAnchors: { $ref: '#/components/schemas/ContextAnchors' }
    ContextAnchors:
      type: array
      maxItems: 3
      items: { type: integer, minimum: 1 }
    DroppedDelta:
      type: object
      additionalProperties: false
      required: [outputOrdinal, reason, rawDelta]
      properties:
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
        reason: { $ref: '#/components/schemas/DropReason' }
        rawDelta: {}
    ClassificationApplyRequest:
      type: object
      additionalProperties: false
      required: [schemaVersion, snapshotKey, payloadHash, fromSequence, toSequence, modelVersion, promptVersion, tokenizerVersion, shortlistVersion, renderedLineMap, shortlist, rawDeltaCount, semanticUnitCount, deltas, drops, partialInvalid, rawDeltaSaturated, semanticUnitSaturated, runStartedAt, runCompletedAt]
      properties:
        schemaVersion: { type: integer, enum: [1] }
        snapshotKey: { $ref: '#/components/schemas/Sha256' }
        payloadHash: { $ref: '#/components/schemas/Sha256' }
        fromSequence: { type: integer, format: int64, minimum: 1 }
        toSequence: { type: integer, format: int64, minimum: 1 }
        modelVersion: { type: string, minLength: 1 }
        promptVersion: { type: string, minLength: 1 }
        tokenizerVersion: { type: string, minLength: 1 }
        shortlistVersion: { type: string, enum: [v3] }
        renderedLineMap:
          type: array
          items: { $ref: '#/components/schemas/RenderedLine' }
        shortlist:
          type: array
          maxItems: 12
          items: { $ref: '#/components/schemas/ShortlistedCandidate' }
        rawDeltaCount: { type: integer, minimum: 0, maximum: 7 }
        semanticUnitCount: { type: integer, minimum: 0, maximum: 7 }
        deltas:
          type: array
          maxItems: 7
          items: { $ref: '#/components/schemas/ResolvedDelta' }
        drops:
          type: array
          maxItems: 7
          items: { $ref: '#/components/schemas/DroppedDelta' }
        partialInvalid: { type: boolean }
        rawDeltaSaturated: { type: boolean }
        semanticUnitSaturated: { type: boolean }
        runStartedAt: { $ref: '#/components/schemas/UtcMillisTimestamp' }
        runCompletedAt: { $ref: '#/components/schemas/UtcMillisTimestamp' }
    ClassificationApplyResult:
      type: object
      additionalProperties: false
      required: [runKey, payloadHash, conflictingPayloadHash, status, appliedOperationCount, appliedSemanticUnitCount, appliedAt]
      properties:
        runKey: { $ref: '#/components/schemas/RunKey' }
        payloadHash: { $ref: '#/components/schemas/Sha256' }
        conflictingPayloadHash: { $ref: '#/components/schemas/NullableSha256' }
        status: { type: string, enum: [IN_PROGRESS, APPLIED, PARTIAL_RECORDED, REJECTED_OUTPUT, REJECTED_STALE, REJECTED_INVALID] }
        appliedOperationCount: { type: integer, minimum: 0, maximum: 7 }
        appliedSemanticUnitCount: { type: integer, minimum: 0, maximum: 7 }
        appliedAt: { type: string, format: date-time, nullable: true }
    AppError:
      type: object
      additionalProperties: false
      required: [code, message, details]
      properties:
        code: { type: string }
        message: { type: string }
        details:
          type: array
          nullable: true
          items: { $ref: '#/components/schemas/AppErrorDetail' }
    AppErrorDetail:
      type: object
      additionalProperties: false
      required: [field, message]
      properties:
        field: { type: string }
        message: { type: string }
    ClassificationSnapshotResponse:
      type: object
      additionalProperties: false
      required: [success, data, error]
      properties:
        success: { type: boolean, enum: [true] }
        data: { $ref: '#/components/schemas/ClassificationSnapshot' }
        error: { type: object, nullable: true, enum: [null] }
    ClassificationApplyResultResponse:
      type: object
      additionalProperties: false
      required: [success, data, error]
      properties:
        success: { type: boolean, enum: [true] }
        data: { $ref: '#/components/schemas/ClassificationApplyResult' }
        error: { type: object, nullable: true, enum: [null] }
    AppErrorResponse:
      type: object
      additionalProperties: false
      required: [success, data, error]
      properties:
        success: { type: boolean, enum: [false] }
        data: { type: object, nullable: true, enum: [null] }
        error: { $ref: '#/components/schemas/AppError' }
    CandidateKind:
      type: string
      enum: [AGENDA, DECISION, ACTION_ITEM, ISSUE, QUESTION, STATUS_REPORT, INSIGHT]
    DropReason:
      type: string
      enum: [SCHEMA_INVALID, UNKNOWN_LINE, INVALID_LINE_SOURCE, UNKNOWN_ORDINAL, CLOSED_TARGET, INVALID_TARGET_KIND, INVALID_TARGET_REVISION, DUPLICATE_TARGET, INVALID_EVIDENCE_ROLE, OPERATION_INVARIANT, SEMANTIC_UNIT_LIMIT]
  responses:
    BadRequest:
      description: 요청 형식 오류
      content:
        application/json:
          schema: { $ref: '#/components/schemas/AppErrorResponse' }
    Unauthorized:
      description: 내부 token 누락 또는 불일치
      content:
        application/json:
          schema: { $ref: '#/components/schemas/AppErrorResponse' }
    NotFound:
      description: note 또는 run을 찾을 수 없음
      content:
        application/json:
          schema: { $ref: '#/components/schemas/AppErrorResponse' }
    Conflict:
      description: snapshot stale 또는 runKey payload/note 불일치
      content:
        application/json:
          schema: { $ref: '#/components/schemas/AppErrorResponse' }
    UnprocessableEntity:
      description: snapshot 범위 또는 apply 요청 불변식 위반
      content:
        application/json:
          schema: { $ref: '#/components/schemas/AppErrorResponse' }
```

Path의 `noteId`와 `runKey`가 정본이다. Apply body에 같은 ID를 중복하지 않는다. `payloadHash`는
body의 `payloadHash`를 제외한 canonical JSON으로 계산한다. Recovery GET 404의 확정 의미와 동일 payload
재전송 절차는 위 두 단계 run 행 규칙을 따른다.

### AsyncAPI 3.0.0 — committed candidate operation

AsyncAPI message는 HTTP apply 응답을 중복 저장하지 않는다. `APPLIED` 또는 `PARTIAL_RECORDED`
transaction에서 실제로 revision을 만든 operation마다 message 하나를 outbox에 함께 쓴다. REAFFIRM은
현재 head revision에 evidence만 append하므로 message를 만들지 않는다. Broker와 전달 방식은
APP-453에서 확정되지 않았으므로 publisher operation, `servers`, protocol binding은 선언하지 않는다.

```yaml
asyncapi: 3.0.0
info:
  title: Heymoa Candidate Ledger Revision Feed
  version: 2.0.0
  description: heymoa-server candidate ledger transaction에 함께 기록하는 self-contained outbox message
defaultContentType: application/json
x-delivery-status: OUTBOX_ONLY
channels:
  candidateOperationCommitted:
    address: meeting.context.candidate-operation-committed.v2
    messages:
      CandidateOperationCommitted:
        $ref: '#/components/messages/CandidateOperationCommitted'
components:
  messages:
    CandidateOperationCommitted:
      name: CandidateOperationCommitted
      title: 원자 적용된 candidate operation
      headers:
        type: object
        additionalProperties: false
        required: [eventVersion, occurredAt]
        properties:
          eventVersion: { type: string, const: '2' }
          occurredAt: { type: string, format: date-time }
      payload:
        $ref: '#/components/schemas/CandidateOperationCommittedPayload'
  schemas:
    Tsid:
      description: 공통 canonical 64-bit TSID
      type: string
      pattern: '^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$'
      minLength: 13
      maxLength: 13
    RunKey:
      description: APP-466이 attempt마다 발급하는 canonical TSID
      allOf: [{ $ref: '#/components/schemas/Tsid' }]
    CandidateRevisionSnapshot:
      type: object
      additionalProperties: false
      required: [candidateId, revision, kind, status, closeReason, content, origin, actorType, actorId, sourceRunKey, workspaceId, projectId, noteId, createdSequence, lastEvidenceSequence, aiSemanticRevisionCount, createdAt]
      properties:
        candidateId: { $ref: '#/components/schemas/Tsid' }
        revision: { type: integer, minimum: 1 }
        kind: { type: string, enum: [AGENDA, DECISION, ACTION_ITEM, ISSUE, QUESTION, STATUS_REPORT, INSIGHT] }
        status: { type: string, enum: [OPEN, CLOSED] }
        closeReason:
          oneOf:
            - type: string
              enum: [RETRACTED, RESOLVED]
            - type: 'null'
        content: { type: string, minLength: 1, maxLength: 500 }
        origin: { type: string, enum: [AI_CLASSIFIER, HUMAN, SYSTEM] }
        actorType: { type: string, enum: [AI, HUMAN, SYSTEM] }
        actorId:
          oneOf:
            - $ref: '#/components/schemas/Tsid'
            - type: 'null'
        sourceRunKey:
          oneOf:
            - $ref: '#/components/schemas/RunKey'
            - type: 'null'
        workspaceId: { $ref: '#/components/schemas/Tsid' }
        projectId: { $ref: '#/components/schemas/Tsid' }
        noteId: { $ref: '#/components/schemas/Tsid' }
        createdSequence: { type: integer, minimum: 1 }
        lastEvidenceSequence: { type: integer, minimum: 1 }
        aiSemanticRevisionCount: { type: integer, minimum: 0 }
        createdAt: { type: string, format: date-time }
      oneOf:
        - properties:
            status: { const: OPEN }
            closeReason: { type: 'null' }
        - properties:
            status: { const: CLOSED }
            closeReason: { const: RETRACTED }
        - properties:
            kind: { const: QUESTION }
            status: { const: CLOSED }
            closeReason: { const: RESOLVED }
    OperationEventKey:
      type: object
      additionalProperties: false
      required: [runKey, outputOrdinal]
      properties:
        runKey: { $ref: '#/components/schemas/RunKey' }
        outputOrdinal: { type: integer, minimum: 0, maximum: 6 }
    ResolutionRef:
      type: object
      additionalProperties: false
      required: [resolutionId, question, results]
      properties:
        resolutionId: { $ref: '#/components/schemas/Tsid' }
        question: { $ref: '#/components/schemas/CandidateRevisionSnapshot' }
        results:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/ResolutionResultRef' }
    EvidenceLinkSnapshot:
      type: object
      additionalProperties: false
      required: [evidenceLinkId, candidateId, candidateRevision, segmentId, sequence, role, source, line, startOffset, endOffset, renderedTextHash]
      properties:
        evidenceLinkId: { $ref: '#/components/schemas/Tsid' }
        candidateId: { $ref: '#/components/schemas/Tsid' }
        candidateRevision: { type: integer, minimum: 1 }
        segmentId: { $ref: '#/components/schemas/Tsid' }
        sequence: { type: integer, minimum: 1 }
        role: { type: string, enum: [SUPPORTS, REFUTES, CONDITIONS, RETRACTS, REFERENCES] }
        source: { type: string, enum: [BATCH, WINDOW] }
        line: { type: integer, minimum: 1 }
        startOffset: { type: integer, minimum: 0 }
        endOffset: { type: integer, minimum: 1 }
        renderedTextHash: { type: string, pattern: '^[0-9a-f]{64}$' }
      allOf:
        - if:
            properties: { role: { enum: [SUPPORTS, REFUTES, CONDITIONS, RETRACTS] } }
          then:
            properties: { source: { const: BATCH } }
    ContextAnchorLinkSnapshot:
      type: object
      additionalProperties: false
      required: [contextAnchorLinkId, candidateId, candidateRevision, segmentId, sequence, source, line, startOffset, endOffset, renderedTextHash]
      properties:
        contextAnchorLinkId: { $ref: '#/components/schemas/Tsid' }
        candidateId: { $ref: '#/components/schemas/Tsid' }
        candidateRevision: { type: integer, minimum: 1 }
        segmentId: { $ref: '#/components/schemas/Tsid' }
        sequence: { type: integer, minimum: 1 }
        source: { type: string, const: WINDOW }
        line: { type: integer, minimum: 1 }
        startOffset: { type: integer, minimum: 0 }
        endOffset: { type: integer, minimum: 1 }
        renderedTextHash: { type: string, pattern: '^[0-9a-f]{64}$' }
    ResolutionResultRef:
      type: object
      additionalProperties: false
      required: [resultOrdinal, revision, evidenceLinks, contextAnchorLinks]
      properties:
        resultOrdinal: { type: integer, minimum: 0, maximum: 2 }
        revision: { $ref: '#/components/schemas/CandidateRevisionSnapshot' }
        evidenceLinks:
          type: array
          minItems: 1
          maxItems: 3
          items: { $ref: '#/components/schemas/EvidenceLinkSnapshot' }
        contextAnchorLinks:
          type: array
          maxItems: 3
          items: { $ref: '#/components/schemas/ContextAnchorLinkSnapshot' }
    CandidateOperationCommittedPayload:
      type: object
      additionalProperties: false
      required: [outboxEventId, operationEvent, workspaceId, projectId, noteId, operation, fromRevision, toRevision, resolution, evidenceLinks, contextAnchorLinks, appliedAt]
      properties:
        outboxEventId: { $ref: '#/components/schemas/Tsid' }
        operationEvent: { $ref: '#/components/schemas/OperationEventKey' }
        workspaceId: { $ref: '#/components/schemas/Tsid' }
        projectId: { $ref: '#/components/schemas/Tsid' }
        noteId: { $ref: '#/components/schemas/Tsid' }
        operation: { type: string, enum: [CREATE, AMEND, CORRECT, RETRACT, RESOLVE] }
        fromRevision:
          oneOf:
            - $ref: '#/components/schemas/CandidateRevisionSnapshot'
            - type: 'null'
        toRevision: { $ref: '#/components/schemas/CandidateRevisionSnapshot' }
        resolution:
          oneOf:
            - $ref: '#/components/schemas/ResolutionRef'
            - type: 'null'
        evidenceLinks:
          type: array
          minItems: 0
          maxItems: 3
          items: { $ref: '#/components/schemas/EvidenceLinkSnapshot' }
        contextAnchorLinks:
          type: array
          maxItems: 3
          items: { $ref: '#/components/schemas/ContextAnchorLinkSnapshot' }
        appliedAt: { type: string, format: date-time }
      allOf:
        - if:
            properties: { operation: { const: CREATE } }
          then:
            properties:
              fromRevision: { type: 'null' }
              resolution: { type: 'null' }
              evidenceLinks: { minItems: 1 }
        - if:
            properties: { operation: { const: RESOLVE } }
          then:
            properties:
              fromRevision: { $ref: '#/components/schemas/CandidateRevisionSnapshot' }
              resolution: { $ref: '#/components/schemas/ResolutionRef' }
              evidenceLinks: { maxItems: 0 }
              contextAnchorLinks: { maxItems: 0 }
        - if:
            properties: { operation: { enum: [AMEND, CORRECT, RETRACT] } }
          then:
            properties:
              fromRevision: { $ref: '#/components/schemas/CandidateRevisionSnapshot' }
              resolution: { type: 'null' }
              evidenceLinks: { minItems: 1 }
```

`operationEvent`는 별도 TSID가 아니라 `(runKey, outputOrdinal)` 복합키다. Consumer dedup key는
`outboxEventId`이고, 같은 operation의 계보 비교는 `operationEvent`를 쓴다. `CREATE`는
`fromRevision=null`이고 `toRevision`이 새 candidate다. `RESOLVE`는 `fromRevision`이 open Question,
`toRevision`이 closed Question이며 `resolution.results`가 새 결과 candidate 1~3개다. `RETRACT`의
`toRevision`은 closed revision이다. `RESOLVE`만 `resolution`이 필수이고 나머지는 null이다.
`evidenceLinks`와 `contextAnchorLinks`는 ID뿐 아니라 immutable link 내용을 함께 싣는다. 일반
operation에서는 top-level link가 `toRevision`에 귀속한다. `RESOLVE`의 top-level link 배열은 비어 있고
각 `resolution.results[resultOrdinal]`가 자기 revision과 link를 중첩한다. Event 하나가 Question closure와
모든 result를 담으며 consumer는 event 전체를 `outboxEventId`, 개별 result를
`(runKey, outputOrdinal, resultOrdinal)`로 식별한다. 이 message는 원장 row를 다시 조회하지 않고 revision과
provenance를 재구성할 수 있다.

JSON Schema가 값 사이의 동등성을 모두 표현하지 못하므로 APP-453은 outbox 저장 전에 다음 교차 필드
불변식을 강제한다.

- 일반 revision operation은 `fromRevision.candidateId == toRevision.candidateId`이고
  `toRevision.revision == fromRevision.revision + 1`이며 모든 link의 candidate key가 `toRevision`과 같다
- `CREATE`는 `revision=1`, `OPEN/null`, `aiSemanticRevisionCount=0`이고 `createdSequence`는
  `SUPPORTS` evidence sequence의 최솟값이다
- `AMEND/CORRECT`는 content가 바뀌고 kind·status·closeReason·createdSequence가 불변이며
  `aiSemanticRevisionCount`가 정확히 1 증가한다
- `RETRACT`는 content·kind·createdSequence가 불변이고 `CLOSED/RETRACTED`이며
  `aiSemanticRevisionCount`가 정확히 1 증가한다
- `RESOLVE`도 Question의 `fromRevision.candidateId == toRevision.candidateId`,
  `toRevision.revision == fromRevision.revision + 1`을 만족한다
- `RESOLVE`의 `fromRevision`은 `QUESTION/OPEN/null`, `toRevision`은 같은 content의
  `QUESTION/CLOSED/RESOLVED`이고 `resolution.question == toRevision`이며 createdSequence는 불변,
  `aiSemanticRevisionCount`는 정확히 1 증가한다
- `resolution.results`는 1~3개이고 resultOrdinal이 0부터 연속되며 각 revision은 `revision=1`,
  `OPEN/null`, non-QUESTION kind, `aiSemanticRevisionCount=0`이고 createdSequence는 자기 `SUPPORTS`
  evidence sequence의 최솟값이다
- 모든 operation의 `lastEvidenceSequence`는 본문의 revision 전이표 아래 계산 규칙과 정확히 일치한다
- 각 result의 evidence/context anchor candidate key는 같은 result revision과 같고 top-level link는 비어
  있다
- 한 Resolution 안의 NFC `(kind, content)`는 중복되지 않는다
- revision snapshot의 origin별 `actorId`/`sourceRunKey` 조건과 생성 당시 scope는 payload에도 그대로
  보존된다

APP-453은 semantic unit 합계를 다시 계산해 7을 넘는 apply payload를 `REJECTED_INVALID`로 전체
거절한다. 유효 `RESOLVE` 하나를 적용할 때 Question/Note lock, Question closed revision, result revision
전체, `RESOLUTION`, `RESOLUTION_RESULT`, result별 link, outbox 하나, run terminal을 단일 transaction에
저장한다. Result별 `REQUIRES_NEW`, 예외를 삼키고 다음 result를 저장하는 처리, 별도 outbox transaction은
금지한다. 어느 result 하나라도 실패하면 `RESOLVE` 전체가 rollback된다.

APP-453의 완료 범위는 candidate apply transaction에 `OUTBOX_EVENT.immutable_payload`를 함께 기록하는
것까지다. 아직 publisher, transport, retry, delivery guarantee가 정해지지 않았으므로 이 AsyncAPI에는
`operations`, `servers`, protocol binding을 선언하지 않고 ER에도 `publishedAt`을 두지 않는다. 후속
publisher 이슈가 소유자와 전달 보장을 정한 뒤 `send` operation을 추가한다.

```mermaid
flowchart LR
    L[Candidate/Revision Ledger<br/>AI 가설과 provenance] --> R[Review Projection]
    R -->|현재 bundle etag 승인| K[Canonical Knowledge Graph]
    R -->|REJECTED| L
    R -->|DEFERRED| O[Canonical Meeting Outcome]
```

Canonical 승격은 현재 review bundle etag에 대한 `ApprovalEvent`가 성공하고 최종 bundle에 포함된
정확한 candidate 또는 human revision만 허용한다. AI ledger의 1:N `RESOLVE`는 원자 기록하되 review는
result별 `INCLUDED | EDITED | REJECTED`를 허용한다. Reviewer가 최종 선택한 result 집합이 Question을
충분히 해결한다고 명시적으로 확인할 때만 canonical Resolution과 closed Question을 승격한다.
`ApprovalEvent`는 source `resolutionId`, closed Question revision, 정확한 최종 result revision 집합,
bundle etag를 함께 고정한다. 일부 result를 제외해 답이 불충분하면 canonical Question은 OPEN으로
유지한다. `EDITED` result는 human revision 또는 human Resolution projection으로 만들고 AI ledger를
덮어쓰지 않는다.
`reviewDisposition(INCLUDED|EDITED|REJECTED)`과
`domainOutcome(RESOLVED|DEFERRED|NO_CONCLUSION|null)`은 별도 축이다.

## 관측성

v1은 자동 quarantine을 하지 않는다. 다음 원시 값과 비율을 저장해 이후 정책을 정한다.

- candidate recall@7
- target recall@12와 target accuracy
- operation, evidence, context-anchor accuracy
- duplicate identity와 wrong-candidate absorption
- 회의 유형·latent phenomenon별 unsupported durable prevalence와 wrong-kind absorption
- 전체 supported semantic-unit recall@7, answerable Question resolution recall, kind·회의 유형별 recall
- raw/semantic 한도로 놓친 supported unit의 `capacityMiss` 수와 비율. Recall 분모에서는 제외하지 않는다
- 중요한 unsupported unit이 2개 이상 누락된 회의 비율
- 불충분한 답으로 닫힌 Question 수와 false Question closure rate
- `aiSemanticRevisionCount`와 revision tail
- partial/raw-delta-saturated/semantic-unit-saturated 비율
- attempt와 end-to-end latency

## 실패 격리

- 존재하지 않는 line/ordinal, evidence/context anchor source가 틀린 delta만 drop한다
- Top-level structured output은 raw JSON item을 보존하고 각 item을 operation union으로 따로 검증한다.
  한 item의 schema 오류는 그 item만 `SCHEMA_INVALID`로 drop한다
- CLOSED target이나 모델의 `expectedTargetRevision`이 입력 snapshot head와 다른 delta만 drop한다.
  이 경우 drop reason은 `INVALID_TARGET_REVISION`이다
- 같은 target이 중복되면 그 target의 모든 delta만 drop한다
- RESOLVE result 하나가 invalid거나 내부 `(kind, content)`가 중복이면 result 일부가 아니라 delta 전체를
  drop한다
- semantic unit 7개를 넘기는 delta는 result를 절단하지 않고 `SEMANTIC_UNIT_LIMIT`로 전체 drop한다
- NFC content가 기존 head와 같은 AMEND/CORRECT만 `OPERATION_INVARIANT`로 drop한다
- 모델 호출 실패나 구조화 출력 전체 파싱 실패는 빈 성공으로 바꾸지 않고 attempt 실패로 전달한다
- non-empty 응답이 모두 invalid면 empty 성공으로 바꾸지 않고 apply의 `REJECTED_OUTPUT`과 APP-466의
  `ABANDONED` 원인으로 보존한다
- 모델 호출 뒤 server의 snapshot material이 바뀌어 apply preflight의 snapshotKey/CAS가 일치하지
  않으면 `REJECTED_STALE`이며 apply 전체가 no-op다
- server invariant 위반은 apply 전체 no-op다

## 범위 밖

- Entity 추출과 subject key
- Predicate와 embedding
- 자동 conflict/supersedes
- Valid-time 추론
- 자동 quarantine
- Proposal, Risk, epistemic status, typed relation, `SETTLE`·`QUALIFY`를 포함한 ontology v2
- 사용자 승인 UI와 canonical knowledge graph 구현
- APP-453의 저장 schema/outbox 구현

## 완료 기준

- `partial`, provider `is_final`, 빈 finalized utterance는 snapshot에 들어가지 않고 DB commit된 non-empty
  segment만 sequence 순서로 들어간다
- Stop drain의 마지막 segment commit과 session completion 뒤 EndMeeting이 boundary를 원자 확정하며,
  ACTIVE session과 meeting-end race에서는 boundary가 먼저 확정되지 않는다
- `toSequence` 뒤에 새 final segment가 commit돼도 현재 apply는 stale이 되지 않고, EndMeeting/apply
  note lock 경합은 먼저 commit한 transaction에 따라 applied 또는 stale로 결정된다
- 여섯 operation의 필수·금지 필드, evidence role, 상태 전이를 각각 검증한다
- 이전 발화 생략 해소, 숫자 정정, 조건 추가, 철회, 명시적 재확인과 STATUS_REPORT·ISSUE·AGENDA Question
  해결, 추가 질문으로 기존 Question이 닫히지 않는 경우, 단순 backchannel no-op을 golden case로 고정한다
- 채택 전 제안, 미발생 위험, 검증 전 가정·가설, 반대 의견, 독립 object가 아닌 근거는 no-delta이며
  `forbiddenKinds`로 기존 kind 흡수를 막는다. 단순 non-durable 발화와 `UNSUPPORTED_V1`을 구분한다
- mixed utterance는 semantic unit별로 분리해 supported unit을 보존하고 unsupported unit만 보류한다
- 필수 답 4개 이상 또는 result당 필수 evidence 4개 이상인 Question은 일부 `RESOLVE`하지 않고 OPEN으로
  유지하며 표현 가능한 supported answer unit은 독립 `CREATE`로 보존한다
- deterministic fake golden과 별도로 pinned model·prompt가 직접 출력하는 meeting-disjoint
  train/dev/test semantic eval을 전용 private eval 명령으로 실행하고, blank Langfuse key와
  `private-eval` environment guard 및 tracing disabled 검증을 통과해야 한다. 표본 부족을 성공으로
  처리하지 않는다
- 존재하지 않는 line/ordinal, 잘못된 line source, CLOSED target, 같은 target 중복, item별 schema 오류가
  후보별로 격리된다
- 일부 invalid, all-invalid, empty, raw/semantic saturation이 서로 구분되고 all-invalid poison 구간은
  APP-466의 `ABANDONED`로 전진한다
- stale snapshot, wrong-note runKey, 동시 PUT/recovery GET, runKey 재전송·충돌의 결과와 watermark 규칙을
  경계 계약에서 검증한다
- RESOLVE 1:N의 Question closure·모든 result/link·resolution/outbox는 하나의 transaction에서 전부
  적용되거나 전부 rollback된다
- Apply 직전·직후 crash에서 revision/outbox 중복 없이 runKey로 복구된다
- Snapshot hash와 canonical payload hash가 결정적이다
- Python/Kotlin RFC 8785 golden vector가 NFC, escape, UTC millisecond timestamp에서 같은 hash를 낸다
- 300-token window와 1,500-token shortlist 예산의 경계값을 검증한다
- 최종 검사에서 `ruff`, `mypy`, `lint-imports`, 전체 non-eval `pytest`를 통과한다
