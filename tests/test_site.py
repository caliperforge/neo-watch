import json
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from neowatch import mpc

ROOT = Path(__file__).parent.parent
FIXTURE = Path(__file__).parent / "fixtures" / "views.json"
TONIGHT = json.loads(FIXTURE.read_text())["tonight"]
OWN = {"/site/index.html", "/site/app.js", "/site/style.css"}


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    root = tmp_path_factory.mktemp("serve")
    (root / "site").symlink_to(ROOT / "site")
    (root / "data").mkdir()
    shutil.copy(FIXTURE, root / "data" / "views.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


def load(browser, origin, width=1280, scheme="light"):
    page = browser.new_page(viewport={"width": width, "height": 800}, color_scheme=scheme)
    errors, paths = [], set()
    page.on("console", lambda msg: msg.type == "error" and errors.append(msg.text))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: paths.add(request.url.removeprefix(origin)))
    page.goto(f"{origin}/site/index.html", wait_until="networkidle")
    return page, errors, paths


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [390, 1280])
def test_loads_clean_and_same_origin(browser, origin, width, scheme):
    page, errors, paths = load(browser, origin, width, scheme)
    assert errors == []
    assert paths - OWN == {"/data/views.json"} | {path for path in paths if path.startswith("/site/sky-ui/")}
    assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_hero_counts(browser, origin):
    page, _, _ = load(browser, origin)
    assert page.locator("header dd").all_inner_texts() == ["12", "7", "1", "2026-11-10 09:00 UTC"]


def test_rows_in_score_order_with_size_and_mpc_links(browser, origin):
    page, _, _ = load(browser, origin)
    links = page.locator("#tonight tbody tr td:first-child a")
    assert links.all_inner_texts() == [row["id"] for row in TONIGHT]
    assert [links.nth(i).get_attribute("href") for i in range(len(TONIGHT))] == [
        mpc.OBSERVATIONS.format(row["id"]) for row in TONIGHT
    ]
    scores = [int(score) for score in page.locator("#tonight tbody td:nth-child(2)").all_inner_texts()]
    assert scores == sorted(scores, reverse=True)
    assert page.locator("#tonight tbody td:nth-child(3)").first.inner_text() == "71 m"


def test_charts(browser, origin):
    page, _, _ = load(browser, origin)
    assert page.locator("#outcomes svg title").all_text_contents() == [
        "Confirmed NEO: 1",
        "Not NEO: 0",
        "Lost: 1",
        "Unresolved: 1",
    ]
    assert sorted(page.locator("#per-day svg title").all_text_contents()) == [
        "2026-11-09 appeared: 1",
        "2026-11-09 vanished: 1",
        "2026-11-10 appeared: 2",
        "2026-11-10 vanished: 1",
    ]
