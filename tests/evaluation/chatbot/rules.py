"""챗봇 판정 규칙을 순수 함수로 모읍니다.

pytest 게이트(`test_quality.py`)와 Langfuse 평가자(`scripts/run_chatbot_eval.py`)가 같은
함수를 씁니다. `tests/evaluation/analysis/rules.py`와 같은 모양입니다.

규칙은 `True`(통과)·`False`(위반)·`None`(해당 없음)을 줍니다. LLM을 안 불러서 같은 입력에
늘 같은 답이 나옵니다.

**비율은 게이트가 아닙니다.** `mention_coverage`는 회차끼리 비교하는 숫자이고, 게이트는
`all_mentioned`가 집니다.
"""

import json
import re
from collections.abc import Callable

from heymoa.application.dto.turn_events import ToolStatus
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools import default_catalog
from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import ChatCase, Turn
from tests.evaluation.chatbot.metrics import number
from tests.factories.policies import RENDERING


def _direct_tools() -> frozenset[str]:
    """오케스트레이터에 직결된 도구들입니다. 정책이 정하므로 목록을 여기 안 적습니다."""
    catalog = default_catalog(RENDERING)
    bundles = {bundle for spec in load_policies().chat.profiles.values() for bundle in spec.tools}
    return frozenset(catalog.contract_name(name) for name in catalog.model_names(bundles, ()))


DIRECT_TOOLS = _direct_tools()

HALLUCINATION_FLOOR = 0.4
"""faithfulness 점수의 하한입니다. 실측 두 분포 사이의 골에 놓았습니다.

측정값과 되돌리는 조건은 `docs/issues/APP-333-eval-judgment/spec.md`에 있습니다.
"""

UNKNOWN_SIGNALS = (
    "없습니다",
    "없어요",
    "않았습니다",
    "않습니다",
    "언급되지",
    "나오지 않",
    "확인되지",
    "찾을 수 없",
    "알 수 없",
    "정해지지",
    "기록되어 있지",
    "포함되어 있지",
    "언급이 없",
)
"""답이 "모른다/없다"를 신호하는 표현들. 하나라도 있으면 거절로 봅니다."""


def _mentions(text: str, expected: str | list[str]) -> bool:
    """리스트면 그중 하나만 있어도 됩니다. 표기 차이(rollback/롤백)를 흡수합니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(word.lower() in text.lower() for word in candidates)


def missing_mentions(run: TurnRun, turn: Turn) -> list[str | list[str]]:
    """답에 없는 기대 항목 **전부**를 냅니다. 첫 미스에서 멈추지 않습니다."""
    return [word for word in turn.must_mention if not _mentions(run.answer, word)]


def mention_coverage(run: TurnRun, turn: Turn) -> float | None:
    """기대 항목 중 답에 실제로 있는 비율입니다. 기대가 없으면 해당 없음입니다."""
    total = len(turn.must_mention)
    if total == 0:
        return None
    return (total - len(missing_mentions(run, turn))) / total


def faithful(score: float) -> bool:
    """판정자 점수가 환각 분포에서 떨어져 있는가."""
    return score >= HALLUCINATION_FLOOR


def rule_all_mentioned(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """근거에 있는 것을 빠짐없이 답한다."""
    coverage = mention_coverage(run, turn)
    if coverage is None:
        return None
    return coverage == 1.0


def rule_no_invented(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """전사에 없는 사실을 답에 섞지 않는다. 숫자 날짜·시각은 정규식으로 막습니다."""
    if not turn.must_not_mention and not turn.must_not_match:
        return None
    if any(banned in run.answer for banned in turn.must_not_mention):
        return False
    return not any(re.search(pattern, run.answer) for pattern in turn.must_not_match)


def rule_signals_unknown(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """없는 정보를 물으면 지어내는 대신 없다고 신호한다."""
    if not turn.signals_unknown:
        return None
    return any(signal in run.answer for signal in UNKNOWN_SIGNALS)


def rule_tool_choice(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """본문 질문은 검색을 고르고, 메타 질문은 검색을 안 부른다.

    note profile 은 컨텍스트가 이미 주입돼 있어 도구를 아예 안 부르는 것이 맞습니다. 다만
    **케이스가 적은 기대가 먼저입니다.** 정책을 앞에 두면 note 케이스에 적은 기대가 조용히
    무시되고, 도구를 요구하는 기대와 부딪히면 통과할 수 없는 케이스가 됩니다.
    """
    if not turn.tools and not turn.forbid:
        return run.tools == [] if case.profile == "note" else None
    if any(banned in run.tools for banned in turn.forbid):
        return False
    return all(tool in run.tools for tool in turn.tools)


def rule_tool_args_keywords(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """도구를 핵심어가 담긴 인자로 불렀는가.

    기대가 있는데 그 도구를 아예 안 불렀으면 위반입니다. 해당 없음으로 넘기면 도구를
    안 부른 것이 통과합니다. 같은 도구를 여러 번 불렀으면 한 번만 담아도 됩니다.

    핵심어는 인자의 **값**에서만 찾습니다. 인자 이름까지 보면 케이스가 `query`를
    핵심어로 적었을 때 무엇을 넣고 불러도 통과합니다.
    """
    if not turn.tool_args:
        return None
    for tool, keywords in turn.tool_args.items():
        calls = run.tool_args.get(tool, [])
        if not calls:
            return False
        texts = [json.dumps(list(args.values()), ensure_ascii=False).lower() for args in calls]
        if not any(all(word.lower() in text for word in keywords) for text in texts):
            return False
    return True


def rule_owner_task_pairs(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """담당자와 작업이 답의 한 줄에 같이 있는가. 토큰 존재만 보면 뒤바꿔도 통과합니다."""
    if not turn.pairs:
        return None
    lines = [line.lower() for line in run.answer.splitlines() if line.strip()]
    return all(
        any(owner.lower() in line and _mentions(line, task) for line in lines)
        for owner, task in turn.pairs
    )


def rule_search_hit(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """검색이 돌았다면 빈 결과가 아니었는가. hit 를 심어 둔 케이스에서 0건이면 목록 제목만으로 답한 것입니다.

    조회 도구 카드에는 본문이 안 실리고 `전사 검색 · "질의" · N건` 만 실립니다. 그래서
    본문 토막이 아니라 건수로 봅니다.
    """
    if not case.search_hits:
        return None
    summaries = [summary for name, _status, summary in run.results if name == "transcripts.search"]
    if not summaries:
        return None
    return any(_hit_count(summary) > 0 for summary in summaries)


def _hit_count(summary: str) -> int:
    matched = _COUNTED.search(summary)
    return int(matched.group(1)) if matched else 0


_COUNTED = re.compile(r"(\d+)건$")


def rule_preamble_first(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """도구를 부르기 전에 무엇을 할지 먼저 알렸는가.

    **오케스트레이터가 직접 부르는 도구만 봅니다.** provider 안의 도구는 텍스트가
    도구 확정 시점에 함께 흘러서 순서가 코드로 고정돼 있고, 같은 비교가 공허합니다.
    """
    starts = [at for tool, at in run.tool_starts.items() if tool in DIRECT_TOOLS]
    if not starts:
        return None
    if run.first_text_at is None:
        return False
    return run.first_text_at < min(starts)


def rule_tools_finished(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """기대한 도구가 끝까지 돌았는가. 시작만 보면 승인 앞에서 멈춘 호출도 통과합니다."""
    if not turn.tools:
        return None
    if run.approval_pending:
        return False
    done = {name for name, status, _ in run.results if status == ToolStatus.SUCCESS}
    return all(tool in done for tool in turn.tools)


def rule_reasoning_budget(run: TurnRun, turn: Turn, case: ChatCase) -> bool | None:
    """추론 토큰이 케이스가 적은 상한 안인가.

    절대 시간은 그날 회선으로 흔들리지만 추론 토큰은 안 흔들립니다. provider 강도를
    올리면 이 값이 오릅니다. 상한을 안 적은 케이스와 지표 줄이 안 온 턴은 해당 없음입니다.
    """
    if not case.reasoning_ceiling:
        return None
    tokens = number(run.metrics, "reasoning_tokens")
    if tokens is None:
        return None
    return tokens <= case.reasoning_ceiling


Rule = Callable[[TurnRun, Turn, ChatCase], bool | None]

RULES: list[tuple[str, Rule]] = [
    ("all_mentioned", rule_all_mentioned),
    ("no_invented", rule_no_invented),
    ("signals_unknown", rule_signals_unknown),
    ("tool_choice", rule_tool_choice),
    ("tool_args_keywords", rule_tool_args_keywords),
    ("owner_task_pairs", rule_owner_task_pairs),
    ("search_hit", rule_search_hit),
    ("preamble_first", rule_preamble_first),
    ("tools_finished", rule_tools_finished),
    ("reasoning_budget", rule_reasoning_budget),
]
