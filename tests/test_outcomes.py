import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from neowatch import mpc, outcomes, poll
from tests.test_poll import CODES, OBSERVED, ROWS, Response, status

FIXTURES = Path(__file__).parent / "fixtures" / "mpc"
PAGES = {
    mpc.PREVIOUS: (FIXTURES / "previous.html").read_bytes(),
    mpc.MPECS: (FIXTURES / "mpecs.html").read_bytes(),
}
NOW = datetime(2026, 11, 11, 12, tzinfo=UTC)
EVENTS = [
    ("2026-11-08T00:00:00Z", "vanished", "SarSza7"),
    ("2026-11-08T00:00:00Z", "vanished", "P22s0Hl"),
    ("2026-11-08T06:00:00Z", "vanished", "CEZPZH2"),
    ("2026-11-08T06:00:00Z", "vanished", "MHN07E3"),
    ("2026-11-08T06:00:00Z", "vanished", "ZTF10HM"),
    ("2026-11-08T06:00:00Z", "vanished", "C46RA81"),
    ("2026-11-08T12:00:00Z", "vanished", "ZZZ0001"),
    ("2026-11-11T00:00:00Z", "vanished", "CF021R2"),
]


def line(id, outcome, source, url, vanished_at):
    resolved_at = None if source is None else "2026-11-11T12:00:00Z"
    return (
        json.dumps(
            {
                "id": id,
                "outcome": outcome,
                "stations": None,
                "source": source,
                "url": url,
                "vanished_at": vanished_at,
                "resolved_at": resolved_at,
            }
        )
        + "\n"
    )


@pytest.fixture
def slept(monkeypatch):
    delays = []
    monkeypatch.setattr(mpc, "sleep", delays.append)
    return delays


@pytest.fixture
def serve(tmp_path, monkeypatch, slept):
    monkeypatch.chdir(tmp_path)
    requests = []

    def serve(events, failures=None):
        outcomes.HISTORY.mkdir()
        with (outcomes.HISTORY / "2026-11.jsonl").open("w") as history:
            for at, event, id in events:
                history.write(json.dumps({"at": at, "event": event, "record": {"id": id}}) + "\n")

        def urlopen(request, timeout):
            requests.append((request, timeout))
            result = (failures or {}).get(request.full_url, Response(PAGES.get(request.full_url, b"")))
            if isinstance(result, list):
                result = result.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(mpc, "urlopen", urlopen)
        return requests

    return serve


def test_each_outcome_from_saved_pages(serve):
    serve(EVENTS)
    assert outcomes.decide(NOW, mpc.previous(), mpc.circulars()) == [
        line("P22s0Hl", "not_neo", "mpc-previous", mpc.PREVIOUS, "2026-11-08T00:00:00Z"),
        line(
            "SarSza7",
            "confirmed_neo",
            "mpc-mpec",
            "https://www.minorplanetcenter.net/mpec/K26/K26VN8.html",
            "2026-11-08T00:00:00Z",
        ),
        line("C46RA81", "artificial", "mpc-previous", mpc.PREVIOUS, "2026-11-08T06:00:00Z"),
        line("CEZPZH2", "lost", "mpc-previous", mpc.PREVIOUS, "2026-11-08T06:00:00Z"),
        line("MHN07E3", "retracted", "mpc-previous", mpc.PREVIOUS, "2026-11-08T06:00:00Z"),
        line("ZTF10HM", "not_minor_planet", "mpc-previous", mpc.PREVIOUS, "2026-11-08T06:00:00Z"),
        line("ZZZ0001", "unresolved", None, None, "2026-11-08T12:00:00Z"),
        line("CF021R2", "unresolved", None, None, "2026-11-11T00:00:00Z"),
    ]


def test_vanished_and_back_counts_once_with_final_fate(serve):
    serve(
        [
            ("2026-11-07T00:00:00Z", "appeared", "CEZPZH2"),
            ("2026-11-08T00:00:00Z", "vanished", "CEZPZH2"),
            ("2026-11-08T06:00:00Z", "appeared", "CEZPZH2"),
            ("2026-11-08T12:00:00Z", "vanished", "P22s0Hl"),
            ("2026-11-09T00:00:00Z", "vanished", "CEZPZH2"),
            ("2026-11-09T06:00:00Z", "appeared", "P22s0Hl"),
            ("2026-11-09T12:00:00Z", "updated", "P22s0Hl"),
            ("2026-11-09T12:00:00Z", "appeared", "SarSza7"),
        ]
    )
    assert outcomes.decide(NOW, mpc.previous(), mpc.circulars()) == [
        line("CEZPZH2", "lost", "mpc-previous", mpc.PREVIOUS, "2026-11-09T00:00:00Z")
    ]


def test_second_run_writes_same_file_and_skips_decided(serve):
    requests = serve(EVENTS)
    outcomes.OUTCOMES.parent.mkdir()
    outcomes.OUTCOMES.write_text("".join(outcomes.decide(NOW, mpc.previous(), mpc.circulars())))
    requests.clear()
    assert "".join(outcomes.decide(NOW, mpc.previous(), mpc.circulars())) == outcomes.OUTCOMES.read_text()
    assert [request.full_url for request, _ in requests] == [mpc.PREVIOUS, mpc.MPECS]


def test_requests_carry_user_agent_one_per_source(serve):
    requests = serve(EVENTS)
    outcomes.decide(NOW, mpc.previous(), mpc.circulars())
    assert [request.full_url for request, _ in requests] == [mpc.PREVIOUS, mpc.MPECS]
    assert {(request.get_header("User-agent"), timeout) for request, timeout in requests} == {(poll.USER_AGENT, 30)}


def test_unknown_fate_is_unresolved_and_printed(serve, capsys):
    serve(EVENTS, {mpc.PREVIOUS: Response(PAGES[mpc.PREVIOUS] + b"<li> ZZZ0001 was a comet (Nov. 8.00 UT)\n")})
    outcomes.main()
    assert line("ZZZ0001", "unresolved", None, None, "2026-11-08T12:00:00Z") in outcomes.OUTCOMES.read_text()
    assert "ZZZ0001: was a comet\n" in capsys.readouterr().out


@pytest.mark.parametrize("observed, stations", [(OBSERVED, CODES), (status(500), None)], ids=["read", "failed"])
def test_outcome_carries_stations_seen_on_the_page(serve, monkeypatch, observed, stations):
    id = ROWS[0]["Temp_Desig"]
    serve([], {mpc.OBSERVATIONS.format(id): observed})
    pages = iter([Response(json.dumps(ROWS[:1]).encode()), Response(b"[]")])
    monkeypatch.setattr(poll, "urlopen", lambda request, timeout: next(pages))
    poll.main()
    poll.main()
    (row,) = outcomes.decide(NOW, mpc.previous(), mpc.circulars())
    assert json.loads(row)["id"] == id
    assert json.loads(row)["stations"] == stations


@pytest.mark.parametrize("url", [mpc.PREVIOUS, mpc.MPECS])
@pytest.mark.parametrize(
    "failure, error",
    [(status(500), HTTPError), (Response(b"", status=203), RuntimeError), (URLError("down"), URLError)],
    ids=["500", "203", "URLError"],
)
def test_failed_source_leaves_outcomes_unchanged(serve, url, failure, error):
    serve(EVENTS, {url: failure})
    outcomes.OUTCOMES.parent.mkdir()
    outcomes.OUTCOMES.write_text('{"id": "CF021R2", "outcome": "unresolved"}\n')
    before = outcomes.OUTCOMES.read_bytes()
    with pytest.raises(error):
        outcomes.main()
    assert outcomes.OUTCOMES.read_bytes() == before


def test_previous_answers_on_third_try_after_two_timeouts(serve, slept):
    page = Response(PAGES[mpc.PREVIOUS])
    requests = serve(EVENTS, {mpc.PREVIOUS: [TimeoutError(), TimeoutError(), page, page]})
    fates = mpc.previous()
    assert slept == [10, 30]
    assert len(requests) == 3
    assert fates == mpc.previous()


def test_previous_raises_after_three_timeouts(serve, slept):
    requests = serve(EVENTS, {mpc.PREVIOUS: [TimeoutError()] * 3})
    with pytest.raises(TimeoutError):
        mpc.previous()
    assert slept == [10, 30]
    assert len(requests) == 3


@pytest.mark.parametrize(
    "url, source", [(mpc.PREVIOUS, mpc.previous), (mpc.MPECS, mpc.circulars)], ids=["previous", "circulars"]
)
def test_http_error_is_not_retried(serve, slept, url, source):
    requests = serve(EVENTS, {url: status(500)})
    with pytest.raises(HTTPError):
        source()
    assert slept == []
    assert len(requests) == 1


def test_stations_asks_once_and_returns_none_on_timeout(serve, slept):
    requests = serve([], {mpc.OBSERVATIONS.format("CF021R2"): TimeoutError()})
    assert mpc.stations("CF021R2") is None
    assert slept == []
    assert len(requests) == 1
