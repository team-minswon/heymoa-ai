"""패키지에 담긴 yml이 실제로 읽히고, 프롬프트 이름이 서로 맞는가.

정책 자체의 규칙(순환 거절·역할 겹침 거절)은 `application/policies`가 갖고 그쪽에서 봅니다.
여기서 보는 것은 **파일이 패키지에 실려 있고 지금 코드로 파싱된다**는 것뿐입니다.
휠에서 yml이 빠지면 기동이 `FileNotFoundError`로 죽습니다.
"""

import re

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.ledgers import HEADING as LEDGER_HEADING
from heymoa.infrastructure.rendering.transcripts import markdown


def _budgets() -> dict[str, float]:
    policy = load_policies().analysis
    return {section.key: policy.limits_for(section).timeout_seconds for section in policy.sections}


BUDGET_CEILING_SECONDS = 120
"""사용자가 기다릴 수 있는 한계입니다.

워치독(600초)에서 역산한 값이 아닙니다. 그쪽은 넘지만 않으면 되는 별개 천장입니다.
"""

RETRY_BACKOFF_SECONDS = 5.0
"""재시도 사이에 쉬는 시간의 몫입니다.

**시도 시간만 더하면 이 선을 지킨 것처럼 보입니다.** 실제로는 `retry_policy`가 실패와
재시도 사이에 쉬고, 사용자는 그 시간도 같이 기다립니다. 실측 대기는 1초 남짓이고
여기 잡은 값은 그보다 넉넉합니다.
"""


def test_섹션이_모두_같은_예산을_쓴다() -> None:
    """예외를 두면 그 섹션의 회귀만 늦게 드러납니다.

    APP-328이 insights에 뒀던 예외는 되돌리는 조건을 채워서 걷었습니다.
    """
    assert len(set(_budgets().values())) == 1


def test_재시도까지_해도_예산_안에_끝난다() -> None:
    """섹션은 같이 도니 가장 느린 하나의 사슬이 전체 시간입니다.

    사슬은 시도 시간의 합이 아니라 **사용자가 실제로 기다리는 시간**이라 재시도 사이의
    대기까지 셉니다.
    """
    policy = load_policies().analysis
    worst = max(
        limits.timeout_seconds * (limits.retry + 1) + limits.retry * RETRY_BACKOFF_SECONDS
        for limits in (policy.limits_for(section) for section in policy.sections)
    )
    assert worst <= BUDGET_CEILING_SECONDS


COUNT_IN_INSTRUCTION = re.compile(r"\d+\s*(~\s*\d+\s*)?개")
"""`3~5개`나 `5개`처럼 지시가 개수를 말하는 자리입니다."""


def test_섹션_지시가_항목_개수를_말하지_않는다() -> None:
    """개수는 스키마가 막습니다. 지시에도 적으면 두 자리가 갈리고, 그때 이기는 것은
    스키마라서 지시가 거짓말이 됩니다."""
    sections = load_policies().analysis.sections

    assert not [s.key for s in sections if COUNT_IN_INSTRUCTION.search(s.instruction)]


def test_분석_system_prompt_셋이_바이트로_같다() -> None:
    """**갈리면 오류가 아니라 비용이 납니다.**

    `[system][전사]`가 세 호출의 공유 프리픽스라서 캐시가 먹습니다. 한 글자라도 다르면
    프리픽스가 끊겨 전사가 3번 풀가격으로 나가고, 아무것도 빨개지지 않습니다.
    섹션마다 다른 말은 `sections.yml`의 `instruction`(맨 뒤)에 둡니다.
    """
    prompts = load_policies().prompt_fallbacks
    assert len({prompts[section.prompt] for section in load_policies().analysis.sections}) == 1


def test_프롬프트가_말하는_전사_형식이_실제_렌더와_같다() -> None:
    """프롬프트가 화자를 빼고 설명하면 모델이 화자 이름을 발화의 일부로 읽습니다.

    그러면 근거로 지목하는 줄이 흔들리는데, 번호는 여전히 존재하는 값이라 아무도
    빨개지지 않습니다.
    """
    rendered = markdown(
        Transcript(
            segments=(
                TranscriptSegment(
                    segment_id=parse_tsid("01JSEG0000001"),
                    text="발화",
                    start_ms=0,
                    end_ms=1000,
                    speaker="화자",
                ),
            )
        )
    )
    shape = rendered.text.replace("[1]", "[n]")
    prompts = load_policies().prompt_fallbacks

    assert all(shape in prompts[section.prompt] for section in load_policies().analysis.sections)


CODE_PROMPTS = {"chat/rejection", "chat/duplicate"}
"""yml이 아니라 코드 상수로 있는 이름입니다 (`agent/builder.py`의 `REJECTION_PROMPT`·`DUPLICATE_PROMPT`).

거절 문구와 중복 조회 안내는 역할마다 다를 이유가 없어서 정책에 안 넣었습니다. 이름을 여기 베껴 적는
이유는 이 파일이 그래프 모듈을 import하지 않기 위해서고, 상수가 바뀌면 그쪽 테스트가 잡습니다.
"""


def _prompt() -> str:
    return load_policies().prompt_fallbacks[ClassificationPolicy().prompt]


def _used_prompts() -> set[str]:
    chat = load_policies().chat
    return (
        {section.prompt for section in load_policies().analysis.sections}
        | {spec.orchestrator.prompt for spec in chat.profiles.values()}
        | {spec.prompt for spec in chat.providers.values()}
        | {ClassificationPolicy().prompt}
        | {
            load_policies().meeting_analysis.relations.prompt,
            load_policies().meeting_analysis.evaluation.prompt,
            load_policies().meeting_analysis.summary.prompt,
            load_policies().project_analysis.comparison.prompt,
            load_policies().project_analysis.concept_summary.prompt,
            load_policies().project_analysis.cross_project_links.prompt,
        }
        | CODE_PROMPTS
    )


def test_모든_프롬프트_이름에_fallback이_있다() -> None:
    """**없으면 그 노드가 첫 호출에서 `KeyError`로 죽습니다.**

    Langfuse를 켜도 마찬가지입니다. fallback은 조회 실패 대비가 아니라 인자라서
    이름이 없으면 조회를 시작하지도 못합니다.
    """
    assert _used_prompts() <= set(load_policies().prompt_fallbacks)


def test_안_쓰는_fallback이_없다() -> None:
    """남아 있으면 프롬프트를 고치러 온 사람이 안 쓰는 것을 고칩니다."""
    assert set(load_policies().prompt_fallbacks) - _used_prompts() == set()


PROVIDER_PROMPTS = ("providers/linear", "providers/github")
"""도구를 여러 번 도는 자리입니다. 여기 서술 규칙만 본문까지 못박습니다.

호출마다 한 문장씩 알리게 하면 한 handoff에 최대 `max_steps`번 나갑니다. 그것을 첫 호출
앞 한 번과 국면 전환으로 줄인 것이 `docs/issues/APP-355-preamble-trim/spec.md`이고,
이 변경의 회귀를 잡는 자동 검사가 아래 셋뿐입니다. eval에는 provider handoff 케이스가 없습니다.
"""


def _narration(name: str) -> list[str]:
    """자리 설명인 첫 줄 뒤에 오는 서술 규칙입니다. 그 뒤는 자리마다 다릅니다."""
    return load_policies().prompt_fallbacks[name].strip().splitlines()[1:3]


def test_provider가_호출마다_알리라고_시키지_않는다() -> None:
    assert not [
        name
        for name in PROVIDER_PROMPTS
        if "도구를 부르기 전에" in load_policies().prompt_fallbacks[name]
    ]


def test_provider가_첫_도구_앞에서는_알린다() -> None:
    assert [
        name for name in PROVIDER_PROMPTS if "첫 도구" in load_policies().prompt_fallbacks[name]
    ] == list(PROVIDER_PROMPTS)


def test_provider_둘의_서술_규칙이_같다() -> None:
    """두 자리가 같은 규칙을 씁니다. 갈리면 한쪽만 고친 것입니다."""
    assert _narration("providers/linear") == _narration("providers/github")


def test_prompt는_온톨로지_정책과_연결_판단만_진다() -> None:
    """형식 지시는 스키마가 가져갔습니다. 남은 것은 무엇을 남기고 무엇에 잇는가뿐입니다."""
    prompt = _prompt()

    assert "채택되지 않은 제안" in prompt
    assert "아직 발생하지 않은 위험" in prompt
    assert "검증되지 않은 가정" in prompt
    assert "같은 명제" in prompt
    assert "Bare backchannel" in prompt
    assert "반대 의견만으로 CLOSE하지 않습니다" in prompt
    assert "그 결정을 하지 않기로 말한 것이 철회입니다" in prompt
    assert "CLOSE의 evidence에는 RETRACTS를 답니다" in prompt


def test_live_context_classifier_prompt가_스키마가_강제하는_것을_다시_말하지_않는다() -> None:
    """이 문자열들이 되살아나면 그것은 스키마가 못 하는 일을 프롬프트가 떠맡는다는 뜻입니다.

    `strict=True` 로 스키마가 전달되지 않던 시절의 우회책이 6줄이었고, 그때 delta 를 100%
    잃었습니다. 다시 자라지 않게 막습니다.
    """
    prompt = _prompt()

    for banned in (
        "expectedTargetRevision",  # 필드가 없다 — snapshot 이 아는 값이다
        "contextAnchors",  # 필드가 없다
        "쓰지 않는 필드는 null",  # strict 모드가 강제한다
        "역할은 type이 아니라 role",  # 스키마가 role enum 으로 강제한다
        "raw delta 최대 7개",  # maxItems 가 강제한다
        "semantic unit 최대 7개",
    ):
        assert banned not in prompt, f"스키마가 강제하는 것을 프롬프트가 다시 말한다: {banned}"


def test_prompt는_wire_연산_이름을_쓰지_않는다() -> None:
    """모델이 고르는 것은 배열과 mode 이고, wire 연산은 `project` 가 파생합니다.
    프롬프트가 연산 이름을 쓰면 파생 규칙이 두 곳에 생겨 어긋날 때 알 수 없습니다.
    """
    prompt = _prompt()

    for operation in ("AMEND", "CORRECT", "REAFFIRM", "RETRACT", "RESOLVE"):
        # `RETRACTS` 는 근거 role 이라 남습니다. 낱말 경계로 가릅니다.
        assert not re.search(rf"\b{operation}\b", prompt), (
            f"wire 연산 이름이 프롬프트에 있다: {operation}"
        )


def test_prompt가_answers로_질문을_닫는다() -> None:
    """`answers` 가 질문 닫기를 함의합니다. "답은 냈는데 질문을 안 닫음"이 사라집니다."""
    prompt = _prompt()

    assert "answers를 비웁니다" in prompt
    assert "answers를 같게 해서 함께 냅니다" in prompt


def test_실시간_prompt가_미확인_완료와_회의_진행_안내를_후보에서_제외한다() -> None:
    prompt = _prompt()

    assert "완료·해결·수정됨" in prompt
    assert "명시적으로 확인" in prompt
    assert "휴식·재개·안건 전환" in prompt


def test_종료_분석_prompt가_후보를_가설로_검증하고_직접_채택한_출처만_단다() -> None:
    assert "확정된 사실이 아니라 검토 대상" in LEDGER_HEADING
    assert "같은 명제" in LEDGER_HEADING
    assert "고유명사" in LEDGER_HEADING


def test_실행_항목의_담당자는_명시적_약속이나_배정이_있을_때만_쓴다() -> None:
    section = next(item for item in load_policies().analysis.sections if item.key == "action_items")

    assert section.speaker_instructions is not None
    named = section.speaker_instructions[SpeakerState.NAMED]
    assert "명시적으로" in named
    assert "제가" in named
    assert "발언자라는 이유만" in named


NARRATION_PROMPTS = ("chat/scoped", "providers/linear", "providers/github")
"""화면의 「단계」 레일에 **그대로 서는** 문장을 시키는 자리들입니다."""


def test_예고_문장은_한_문장이고_길이는_정책이_자른다() -> None:
    """길이는 프롬프트가 아니라 `narration_chars` 로 코드가 자릅니다(`stream/events.py`).
    프롬프트에는 「한 문장」 만 남습니다 — 글자 수를 모델에게 맡기면 확률이고 코드가 자르면 결정입니다.
    """
    policies = load_policies()
    missing = [
        name for name in NARRATION_PROMPTS if "한 문장" not in policies.prompt_fallbacks[name]
    ]
    assert (missing, policies.chat.limits.rendering.narration_chars > 0) == ([], True)


def test_분석_셋의_system_prompt_는_바이트_단위로_같다() -> None:
    """갈라지면 `[system][전사]` 공유 프리픽스가 끊겨 전사가 세 번 풀가격으로 나갑니다.
    섹션마다 다른 말은 `sections.yml` 의 instruction 에 둡니다."""
    prompts = load_policies().prompt_fallbacks
    bodies = {prompts[name] for name in prompts if name.startswith("analysis/")}
    assert len(bodies) == 1
