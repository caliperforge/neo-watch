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
OWN = {"/index.html", "/app.js", "/style.css"}


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    root = tmp_path_factory.mktemp("serve")
    pages = root / "neo-watch"
    (pages / "data").mkdir(parents=True)
    for entry in (ROOT / "site").iterdir():
        (pages / entry.name).symlink_to(entry)
    shutil.copy(FIXTURE, pages / "data" / "views.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/neo-watch"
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
    page.goto(f"{origin}/index.html", wait_until="networkidle")
    return page, errors, paths


def dot(page, id):
    return page.locator(f'#sky .dot[data-id="{id}"]')


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [390, 1280])
def test_loads_clean_and_same_origin(browser, origin, width, scheme):
    page, errors, paths = load(browser, origin, width, scheme)
    assert errors == []
    assert paths - OWN == {"/data/views.json"} | {path for path in paths if path.startswith("/sky-ui/")}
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
        "Retracted: 1",
        "Not a minor planet: 2",
        "Artificial: 3",
        "Unresolved: 1",
    ]
    assert sorted(page.locator("#per-day svg title").all_text_contents()) == [
        "2026-11-09 appeared: 1",
        "2026-11-09 vanished: 1",
        "2026-11-10 appeared: 2",
        "2026-11-10 vanished: 1",
    ]


def test_outcomes_are_defined_in_one_line(browser, origin):
    page, _, _ = load(browser, origin)
    assert page.locator("section:has(#outcomes) #outcomes-defined").inner_text() == (
        "Confirmed NEO: an MPEC names it. Not NEO: the MPC designated it, but no MPEC names it. "
        "Lost: the MPC says it was not confirmed. Retracted: the MPC says it does not exist. "
        "Not a minor planet: the MPC says it was not a minor planet. "
        "Artificial: the MPC suspects it was artificial. "
        "Unresolved: it left under 48 h ago, or the MPC has not said."
    )


def test_map_has_a_dot_per_candidate_with_unseen_rings(browser, origin):
    page, _, _ = load(browser, origin)
    assert page.locator("#sky .dot").count() == len(TONIGHT) == 12
    assert page.locator("#sky .ring").count() == int(page.locator("#unseen").inner_text()) == 7


def test_hovering_a_dot_shows_its_card_and_click_pins_the_mpc_link(browser, origin):
    page, _, _ = load(browser, origin)
    card = page.locator("#card")
    assert card.is_hidden()
    dot(page, "ATL6c2n").hover()
    text = card.inner_text()
    assert "ATL6c2n" in text and "71 m" in text and "Up" in text
    assert card.locator("a").count() == 0
    page.mouse.move(0, 0)
    assert card.is_hidden()
    dot(page, "ATL6c2n").focus()
    assert "ATL6c2n" in card.inner_text()
    dot(page, "ATL6c2n").blur()
    assert card.is_hidden()
    dot(page, "ATL6c2n").click()
    assert card.locator("a").get_attribute("href") == mpc.OBSERVATIONS.format("ATL6c2n")
    page.mouse.move(0, 0)
    assert card.is_visible()


def test_hour_slider_fades_objects_below_the_horizon(browser, origin):
    page, _, _ = load(browser, origin)

    def below(id):
        return "below" in dot(page, id).get_attribute("class").split()

    assert page.locator("#hour-label").inner_text() == "18:00 GT"
    assert below("6AC2271") and not below("ATL6c2n")
    page.locator("#hour").evaluate("el => { el.value = 11; el.dispatchEvent(new Event('input')) }")
    assert page.locator("#hour-label").inner_text() == "05:00 GT"
    assert below("ATL6c2n") and not below("6AC2271")


def test_hovering_a_table_row_highlights_its_dot(browser, origin):
    page, _, _ = load(browser, origin)
    page.locator('#tonight tr[data-id="6AC2271"]').hover()
    assert "hl" in dot(page, "6AC2271").get_attribute("class").split()
    page.mouse.move(0, 0)
    assert "hl" not in dot(page, "6AC2271").get_attribute("class").split()
