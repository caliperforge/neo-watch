import json
from dataclasses import dataclass, field
from datetime import datetime
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from neowatch import mpc, poll
from neowatch.record import from_mpc

FIXTURES = Path(__file__).parent / "fixtures"
BODY = (FIXTURES / "neocp.json").read_bytes()
ROWS = json.loads(BODY)
PREVIOUS = json.loads((FIXTURES / "previous.json").read_text())
CODES = ["F51", "G96"]


@dataclass
class Response:
    body: bytes
    status: int = 200
    headers: dict = field(default_factory=dict)

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def status(code):
    return HTTPError(poll.URL, code, "", Message(), None)


OBSERVED = Response(("<pre>\n" + "".join(f"{code:>80}\n" for code in ("G96", "F51", "G96")) + "</pre>").encode())


@pytest.fixture
def slept(monkeypatch):
    delays = []
    monkeypatch.setattr(poll, "sleep", delays.append)
    return delays


def stub(outcome, requests):
    def urlopen(request, timeout):
        requests.append((request, timeout))
        result = outcome.pop(0) if isinstance(outcome, list) else outcome
        if isinstance(result, Exception):
            raise result
        return result

    return urlopen


@pytest.fixture
def serve(tmp_path, monkeypatch, slept):
    monkeypatch.chdir(tmp_path)
    requests = []

    def serve(outcome, previous=(), saved=None, observed=OBSERVED):
        if previous:
            poll.LATEST.parent.mkdir()
            poll.LATEST.write_text(json.dumps(previous))
        if saved is not None:
            poll.HEADERS.parent.mkdir(exist_ok=True)
            poll.HEADERS.write_text(json.dumps(saved))
        monkeypatch.setattr(poll, "urlopen", stub(outcome, requests))
        monkeypatch.setattr(mpc, "urlopen", stub(observed, []))
        return requests

    return serve


def test_replay_writes_each_kind_once(serve):
    serve(Response(BODY, headers={"ETag": '"e2"'}), PREVIOUS)
    poll.STATIONS.write_text(json.dumps({PREVIOUS[-1]["Temp_Desig"]: ["I41"]}))
    poll.main()
    (history,) = poll.HISTORY.iterdir()
    events = [json.loads(line) for line in history.read_text().splitlines()]
    at = datetime.fromisoformat(events[0]["at"])
    assert history.name == f"{at:%Y-%m}.jsonl"
    assert [(e["event"], e["record"]) for e in events] == [
        ("updated", from_mpc(ROWS[1], at)),
        ("appeared", from_mpc(ROWS[-1], at)),
        ("vanished", from_mpc(PREVIOUS[-1], at)),
    ]
    assert [e["stations"] for e in events] == [CODES, CODES, ["I41"]]
    assert json.loads(poll.STATIONS.read_text()) == {ROWS[1]["Temp_Desig"]: CODES, ROWS[-1]["Temp_Desig"]: CODES}
    assert json.loads(poll.LATEST.read_text()) == ROWS
    assert json.loads(poll.HEADERS.read_text()) == {"ETag": '"e2"'}


def test_failed_observations_read_keeps_earlier_codes(serve):
    good, bad = ROWS[1]["Temp_Desig"], ROWS[-1]["Temp_Desig"]
    changed = [row | {"Score": row["Score"] + 1} if row["Temp_Desig"] in (good, bad) else row for row in ROWS]
    serve(
        [Response(BODY), Response(json.dumps(changed).encode())],
        PREVIOUS,
        observed=[OBSERVED, status(500), URLError("down"), Response(b"<html>")],
    )
    poll.main()
    poll.main()
    (history,) = poll.HISTORY.iterdir()
    events = [json.loads(line) for line in history.read_text().splitlines()]
    assert [(e["event"], e["record"]["id"], e["stations"]) for e in events[3:]] == [
        ("updated", good, CODES),
        ("updated", bad, None),
    ]
    assert json.loads(poll.STATIONS.read_text()) == {good: CODES, bad: None}
    assert json.loads(poll.LATEST.read_text()) == changed


@pytest.mark.parametrize("outcome", [Response(BODY), status(304)], ids=["unchanged", "304"])
def test_no_events_append_nothing(serve, outcome):
    requests = serve(outcome, ROWS)
    poll.main()
    assert not poll.HISTORY.exists()
    assert not poll.MISSES.exists()
    assert len(requests) == 1


def test_timeout_then_success_writes_snapshot(serve, slept):
    serve([TimeoutError(), Response(BODY)], PREVIOUS)
    poll.main()
    assert json.loads(poll.LATEST.read_text()) == ROWS
    assert slept == [10]
    assert not poll.MISSES.exists()


@pytest.mark.parametrize("error", [TimeoutError(), URLError("timed out")], ids=["read", "connect"])
def test_three_network_failures_log_one_miss(serve, slept, error):
    requests = serve([error] * 3, PREVIOUS, {"ETag": '"e1"'})
    poll.HISTORY.mkdir()
    (poll.HISTORY / "2026-11.jsonl").write_text('{"event": "appeared"}\n')
    before = {path: path.read_bytes() for path in Path().rglob("*") if path.is_file()}
    poll.main()
    after = {path: path.read_bytes() for path in Path().rglob("*") if path.is_file() and path != poll.MISSES}
    assert after == before
    (miss,) = poll.MISSES.read_text().splitlines()
    assert json.loads(miss).keys() == {"at", "error"}
    assert slept == [10, 30]
    assert len(requests) == 3


@pytest.mark.parametrize(
    "outcome, error",
    [
        (status(500), HTTPError),
        (Response(BODY, status=203), RuntimeError),
        (Response(b"<html>"), json.JSONDecodeError),
    ],
    ids=["500", "203", "not-json"],
)
def test_refused_fetch_writes_nothing(serve, outcome, error):
    requests = serve(outcome, PREVIOUS, {"ETag": '"e1"'})
    poll.HISTORY.mkdir()
    (poll.HISTORY / "2026-11.jsonl").write_text('{"event": "appeared"}\n')
    before = {path: path.read_bytes() for path in Path().rglob("*") if path.is_file()}
    with pytest.raises(error):
        poll.main()
    assert {path: path.read_bytes() for path in Path().rglob("*") if path.is_file()} == before
    assert len(requests) == 1


@pytest.mark.parametrize(
    "saved, sent",
    [
        ({}, {}),
        ({"ETag": '"e1"'}, {"If-none-match": '"e1"'}),
        ({"Last-Modified": "Fri, 06 Nov 2026 16:00:00 GMT"}, {"If-modified-since": "Fri, 06 Nov 2026 16:00:00 GMT"}),
        (
            {"ETag": '"e1"', "Last-Modified": "Fri, 06 Nov 2026 16:00:00 GMT"},
            {"If-none-match": '"e1"', "If-modified-since": "Fri, 06 Nov 2026 16:00:00 GMT"},
        ),
    ],
    ids=["none", "etag", "last-modified", "both"],
)
def test_sends_saved_validators(serve, saved, sent):
    requests = serve(status(304), saved=saved)
    poll.main()
    ((request, timeout),) = requests
    assert timeout == 30
    assert dict(request.header_items()) == {"User-agent": poll.USER_AGENT, **sent}


@pytest.mark.parametrize("name", ["poll.yml", "outcomes.yml"])
def test_workflows_check_out_main_and_abort_a_conflicted_rebase(name):
    text = (Path(__file__).parent.parent / ".github/workflows" / name).read_text()
    assert "- uses: actions/checkout@v4\n        with:\n          ref: main\n" in text
    (push,) = [line for line in text.splitlines() if "git push" in line]
    assert "git rebase --abort" in push
    assert "exit 1" in push.split("git rebase --abort", 1)[1]


@pytest.mark.live
def test_live_fetch():
    fetched = poll.fetch({})
    assert fetched is not None
    rows, _ = fetched
    assert rows and all(ROWS[0].keys() <= row.keys() for row in rows)
