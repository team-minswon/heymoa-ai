from pathlib import Path

from benchmarks.cassette.store import FileCassette, Reply, key_of


def test_저장한_것을_되읽는다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    cassette.save("k", Reply(200, {"content-type": "application/json"}, b'{"a":1}'))
    assert cassette.find("k") == Reply(200, {"content-type": "application/json"}, b'{"a":1}')


def test_없는_키는_해당_없음이다(tmp_path: Path) -> None:
    assert FileCassette(tmp_path).find("없다") is None


def test_본문이_다르면_다른_키다() -> None:
    assert key_of("POST", "/v1/responses", b'{"a":1}') != key_of(
        "POST", "/v1/responses", b'{"a":2}'
    )


def test_같은_요청은_같은_키다() -> None:
    assert key_of("POST", "/v1/responses", b"x") == key_of("POST", "/v1/responses", b"x")


def test_담은_것이_바뀌면_지문이_바뀐다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    before = cassette.fingerprint()
    cassette.save("k", Reply(200, {}, b"x"))
    assert cassette.fingerprint() != before
