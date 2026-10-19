"""묶음을 도구로 펴는 규칙. **바인딩과 실행이 같은 카탈로그를 봐야 합니다.**

갈라지면 모델이 이름을 지어내 승인 게이트를 우회하는 길이 생깁니다.
"""

from collections.abc import Mapping
from typing import Any

from langchain_core.tools import tool

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.tools.catalog import TRUNCATED, ToolCatalog
from heymoa.infrastructure.tools.spec import ToolSpec
from tests.factories.policies import RENDERING, tool_deps


@tool
def _noop(query: str) -> str:
    """아무것도 안 합니다."""
    return ""


def _spec(name: str, bundle: str, kind: str = "read", **overrides: Any) -> ToolSpec:
    return ToolSpec(
        name=name,
        bundle=bundle,
        kind=kind,  # type: ignore[arg-type]
        credential=name.split(".")[0] if not name.startswith("notes") else None,
        build=lambda deps: _noop,
        **{"max_chars": RENDERING.tool_result_chars, **overrides},
    )


READ = _spec("linear.search_issues", "linear.issues")
WRITE = _spec("linear.create_issue", "linear.issues", "write", summarize=lambda args: str(args))
INTERNAL = _spec("notes.read", "notes")

CATALOG = ToolCatalog((READ, WRITE, INTERNAL))
DEPS = tool_deps()


def test_묶음에_속한_것만_편다() -> None:
    assert len(CATALOG.build_all_tools(["notes"], DEPS)) == 1


def test_모르는_묶음을_알려준다() -> None:
    """기동 검증이 씁니다. 오타 하나로 그 역할의 도구가 통째로 사라집니다."""
    assert CATALOG.unknown_bundles(["linear.issues", "없음"]) == frozenset({"없음"})


def test_연동_안_된_도구는_모델에게_안_보인다() -> None:
    """보이면 모델이 부르고 401로 끝납니다. 사용자에게는 실패로만 보입니다."""
    built = CATALOG.build_tools(["linear.issues", "notes"], DEPS, integrations=())

    assert len(built) == 1, "내부 도구만 남아야 합니다"


def test_연동되면_그_provider의_도구가_보인다() -> None:
    built = CATALOG.build_tools(["linear.issues"], DEPS, integrations=("linear",))

    assert len(built) == 2


def test_실행_쪽은_연동을_안_보고_전부_든다() -> None:
    """실행 노드는 무엇이 올지 몰라서 다 들고 있어야 합니다."""
    assert len(CATALOG.build_all_tools(["linear.issues"], DEPS)) == 2


def test_부를_수_있는_이름은_연동으로_좁힌다() -> None:
    """실행 직전에 다시 봅니다. 전부 들고 있는 것과 부를 수 있는 것이 다릅니다."""
    assert CATALOG.model_names(["linear.issues"], ()) == frozenset()


def test_쓰기_도구를_승인_집합에_자동으로_넣는다() -> None:
    """provider가 쓰기 도구를 더할 때 게이트 등록을 따로 안 해도 됩니다."""
    assert CATALOG.write_model_names() == frozenset({"linear_create_issue"})


def test_직결에_쓰기가_섞이면_알려준다() -> None:
    """**승인 게이트가 provider 루프에만 있습니다.** 직결에 쓰기가 오면 승인 없이 실행됩니다."""
    assert CATALOG.has_write(["linear.issues"])


def test_직결_묶음이_요구하는_연동을_알려준다() -> None:
    """직결은 연동 필터 없이 통째로 바인딩되므로 안 연결한 사용자에게도 보입니다."""
    assert CATALOG.needs_credentials(["linear.issues"]) == frozenset({"linear"})


def test_모르는_이름은_그대로_돌려준다() -> None:
    """모델이 지어낸 이름입니다. 여기서 터지면 오류 문구를 만들 자리가 없어집니다."""
    assert CATALOG.contract_name("지어낸_도구") == "지어낸_도구"


def test_모르는_이름은_쓰기가_아니다() -> None:
    assert not CATALOG.is_write("지어낸_도구")


def _boom(args: Mapping[str, Any]) -> str:
    """카드를 만들다 터지는 provider입니다."""
    raise RuntimeError("요약이 죽었습니다")


def test_잘못된_인자로도_카드를_만들다_안_터진다() -> None:
    """**카드를 못 만드는 것이 승인을 못 받는 것보다 가볍습니다.**"""
    broken = _spec("linear.x", "b", "write", summarize=_boom)

    assert ToolCatalog((broken,)).summarize_call("linear_x", {"a": 1}) is None


def test_번호표를_주면_번호로_말하는_카드를_쓴다() -> None:
    """번호만 받는 도구가 무엇을 여는지 말하려면 번호표가 필요합니다."""
    spec = _spec("notes.x", "n", summarize=lambda _: "이름만", describe=lambda _a, _r: "내용까지")

    assert ToolCatalog((spec,)).summarize_call("notes_x", {}, ChatReferences()) == "내용까지"


def test_번호표가_없으면_이름만_말한다() -> None:
    """승인 카드는 번호표 없이 부릅니다."""
    spec = _spec("notes.x", "n", summarize=lambda _: "이름만", describe=lambda _a, _r: "내용까지")

    assert ToolCatalog((spec,)).summarize_call("notes_x", {}) == "이름만"


def test_인자가_dict가_아니면_카드를_안_만든다() -> None:
    assert CATALOG.summarize_call("linear_create_issue", "문자열") is None


def test_상한_안이면_결과를_안_자른다() -> None:
    assert CATALOG.clamp_result("notes_read", "짧은 결과") == "짧은 결과"


def test_상한을_넘으면_행_단위로_자른다() -> None:
    """**글자로 자르면 id가 담긴 행이 반토막 납니다.** 모델이 다음 호출에 쓸 값을 잃습니다."""
    small = ToolCatalog((_spec("notes.read", "notes", max_chars=20),))
    long = "\n".join(f"APP-{i} 제목입니다" for i in range(10))

    clamped = small.clamp_result("notes_read", long)

    assert all(line.startswith("APP-") for line in clamped.removesuffix(TRUNCATED).splitlines())


def test_잘랐으면_잘랐다고_알린다() -> None:
    """안 알리면 모델이 그것이 결과 전부인 줄 압니다."""
    small = ToolCatalog((_spec("notes.read", "notes", max_chars=20),))

    assert small.clamp_result("notes_read", "가" * 100).endswith(TRUNCATED)


def test_첫_행부터_상한을_넘으면_그_행을_자른다() -> None:
    """안 그러면 결과가 통째로 사라져 도구를 부른 의미가 없어집니다."""
    small = ToolCatalog((_spec("notes.read", "notes", max_chars=20),))

    assert small.clamp_result("notes_read", "가" * 100).removesuffix(TRUNCATED)


def test_모르는_이름은_안_자른다() -> None:
    """실행된 적이 없는 이름입니다. 상한을 정할 근거가 없습니다."""
    assert CATALOG.clamp_result("지어낸_도구", "가" * 10_000) == "가" * 10_000


def test_위임은_단계_줄로_서지_않는다() -> None:
    """에이전트를 부른 사실이 아니라 실제 도구 호출이 화면에 섭니다(APP-848)."""
    from heymoa.infrastructure.tools import default_catalog

    catalog = default_catalog(RENDERING)

    assert not any(catalog.shows_step(name) for name in ("meetings_explore", "knowledge_explore"))


def test_자료를_찾고_읽는_도구_호출은_모두_단계_줄로_선다() -> None:
    from heymoa.infrastructure.tools import default_catalog

    catalog = default_catalog(RENDERING)
    reads = ("transcripts_search", "transcript_hop", "proposals_search", "proposal_open")
    others = ("workspace_knowledge_relations", "meeting_summary", "plan_write", "linear_list_teams")

    assert all(catalog.shows_step(name) for name in (*reads, *others))


def test_모르는_도구_이름은_단계_줄로_선다() -> None:
    """모델이 지어낸 이름도 지금처럼 화면에 서서 무엇이 불렸는지 보입니다."""
    assert ToolCatalog(()).shows_step("made_up_tool")
