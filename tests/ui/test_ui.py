"""The page in a real browser, against a real server and a fresh copy of the sample vault.

WebKit is the engine of the Mac app, Chrome stands for other browsers. What only the Mac app can do
(dictation, the model on the Mac, the choice of the mail program) is played by a stand-in, see BRIDGE.

    python -m unittest discover -s tests/ui      # BROWSER=chrome or chromium for the other engine; see docs/TESTING.md
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from vault_cockpit import config, init, server, store, writing  # noqa: E402

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    if os.environ.get("CI"):
        raise
    raise unittest.SkipTest("playwright is not installed")

BRIDGE = """
window.calls = [];
window.answers = {said: "uh this does not hold before January 20", local: "This does not hold before January 20."};
Object.defineProperty(window, "webkit", {configurable: true, value: {messageHandlers: {mac: {postMessage: async m => {
  calls.push(m);
  if (m.do === "info") return {dictate: true, local: true, mail: "Mail"};
  if (m.do === "start") { if (answers.denied) throw new Error(answers.denied); setTimeout(() => heard("uh this"), 20); return "Test microphone"; }
  if (m.do === "stop") return answers.said;
  if (m.do === "write") return answers.local;
  if (m.do === "mailapp") return "Outlook";
  return true;
}}}}});
"""


class Quiet(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # a page that is closed while it loads


def slow(where, name, seconds):
    real = getattr(where, name)
    return mock.patch.object(where, name, lambda *a, **k: (time.sleep(seconds), real(*a, **k))[1])


class Page(unittest.TestCase):
    bridge = False
    size = (1500, 950)

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        name = os.environ.get("BROWSER", "webkit")
        cls.browser = cls.pw.chromium.launch(channel="chrome") if name == "chrome" else getattr(cls.pw, name).launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.vault = self.tmp / "vault"
        shutil.copytree(ROOT / "src/vault_cockpit/demo_vault", self.vault)
        self.prepare()
        self.cfg = self.load()
        state = {"state": "none", "add": "claude mcp add", "can_open": False, "own": True, "command": "", "detail": ""}
        for stub in (mock.patch.object(writing, "available", return_value=True),
                     mock.patch.object(server.connect, "status", return_value=state)):  # the real one starts Claude Code for every page
            stub.start()
            self.addCleanup(stub.stop)
        httpd = Quiet(("127.0.0.1", 0), None)
        port = httpd.server_address[1]
        httpd.RequestHandlerClass = server.make_handler(self.cfg, "token", port)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{port}/"
        context = self.browser.new_context(viewport={"width": self.size[0], "height": self.size[1]}, locale="en-US")
        context.set_default_timeout(15000)
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        if self.bridge:
            self.page.add_init_script(BRIDGE)

    def prepare(self):
        pass

    def load(self):
        return config.load(self.vault)

    def go(self, where=""):
        self.page.goto(self.url + "#/" + where)
        self.until("S && document.querySelector('#app').childElementCount")

    def until(self, js):
        """Not wait_for_function: the page's own security policy forbids the eval that needs."""
        end = time.monotonic() + 5
        while not self.page.evaluate(f"!!({js})"):
            self.assertLess(time.monotonic(), end, f"never came true: {js}")
            time.sleep(0.02)

    def item(self, i):
        return store.parse_item(self.cfg, store.item_path(self.cfg, i))

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def saved(self):
        expect(self.page.locator(".toast")).to_contain_text("Saved")


class EveryPage(Page):
    ROUTES = ["", "open", "item/O-0001", "triage", "decisions", "knowledge", "changes", "reading", "structure", "tidy",
              "inbox", "check", "help", "new", "setup",
              "waiting", "privacy", "read/2026-12-01-shop-newsletter", "item/O-0001/ask", "text/RAW/docs/2026-12-01-shop-newsletter.md"]

    def test_opens_without_errors_and_fits(self):
        for width in (760, 1100, 1500, 2240):
            self.page.set_viewport_size({"width": width, "height": 900})
            for r in self.ROUTES:
                with self.subTest(route=r, width=width):
                    self.go(r)
                    self.assertFalse(self.page.evaluate("document.documentElement.scrollWidth > innerWidth"), "scrolls sideways")
                    self.assertNotIn("undefined", self.page.inner_text("#app"))

    def test_every_control_has_a_name(self):
        nameless = """[...document.querySelectorAll('button, a[href], input, select, textarea')].filter(e => e.offsetParent &&
            !(e.textContent || '').trim() && !e.getAttribute('aria-label') && !e.title && !e.labels?.length).map(e => e.outerHTML.slice(0, 120))"""
        for r in self.ROUTES:
            with self.subTest(route=r):
                self.go(r)
                self.assertEqual(self.page.evaluate(nameless), [])

    def test_a_click_while_it_loads(self):
        with slow(server.store, "items", 0.3):
            self.page.goto(self.url)
            self.page.evaluate("location.hash = '#/open'")
            expect(self.page.locator("h1")).to_have_text("Questions")

    def test_languages(self):
        self.go("open")
        self.page.click("#lang")
        expect(self.page.locator("h1")).to_have_text("Fragen")
        self.page.reload()
        expect(self.page.locator("h1")).to_have_text("Fragen")


class Fits(Page):
    """Every screen at the sizes people use: a phone, the smallest Mac window, the edge to the sidebar, the first start, full screen."""
    OUTSIDE = """[...document.querySelectorAll('header *, #app *')].filter(e => { const r = e.getBoundingClientRect();
        return r.width > 1 && r.height > 1 && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.strip, #nav, svg'); }).map(e => e.outerHTML.slice(0, 120))"""

    def box(self, where):
        return self.page.locator(where).first.bounding_box()

    def show(self, width, height, where=""):
        self.page.set_viewport_size({"width": width, "height": height})
        self.go(where)

    def test_nothing_sticks_out(self):
        server.questions.setup(self.cfg)
        self.go()
        for width, height in ((390, 844), (720, 480), (1000, 700), (1280, 860), (1920, 1080), (2000, 1200)):
            self.page.set_viewport_size({"width": width, "height": height})
            for r in EveryPage.ROUTES:
                with self.subTest(route=r, width=width):
                    self.page.evaluate("r => { location.hash = '#/' + r; }", r)
                    self.until("Object.values(UI.data).every(x => x)")
                    self.assertFalse(self.page.evaluate("document.documentElement.scrollWidth > innerWidth"), "scrolls sideways")
                    self.assertEqual(self.page.evaluate(self.OUTSIDE), [])
                    self.assertFalse(self.page.evaluate("[...document.querySelectorAll('.scroll')].some(x => x.scrollWidth > x.clientWidth + 1)"), "a table is cut off")

    def test_narrow_windows_keep_the_sections_in_one_line(self):
        for width in (390, 720, 1000):
            with self.subTest(width=width):
                self.show(width, 560, "privacy")  # the last section
                self.assertLess(self.box("header")["height"], 110)
                # it moves into sight with the next frame after the window changed
                self.until("(r => r.left >= 0 && r.right <= innerWidth)(document.querySelector('#nav .on').getBoundingClientRect())")

    def test_the_entry_stays_in_sight(self):
        self.show(720, 480)
        self.assertGreaterEqual(self.box(".detail")["x"], self.box(".queue")["x"] + self.box(".queue")["width"])
        self.show(390, 844)
        self.button("Show everything").click()
        self.assertLess(self.box(".detail h1")["y"], 844 * .75)

    def test_low_windows_keep_the_foot(self):
        self.show(1100, 480)
        for b in ("#help", "#lang"):
            self.assertLessEqual(self.box(b)["y"] + self.box(b)["height"], 480)

    def test_short_blocks_leave_no_hole(self):
        for width in (1280, 1680, 2560):
            self.show(width, 1000, "structure")
            self.until("document.querySelectorAll('.stack section').length > 3")
            gaps = self.page.evaluate("""[...document.querySelectorAll('.stack')].flatMap(s => [...s.children].slice(1).map(
                e => e.getBoundingClientRect().top - e.previousElementSibling.getBoundingClientRect().bottom))""")
            self.assertTrue(gaps and max(gaps) < 40, (width, gaps))

    def test_large_screens_are_used(self):
        for where in ("", "item/O-0001", "open", "structure", "inbox", "waiting", "knowledge", "read/2026-12-01-shop-newsletter"):
            with self.subTest(route=where):
                self.show(2400, 1300, where)
                self.until("Object.values(UI.data).every(x => x)")
                right = self.page.evaluate("Math.max(...[...document.querySelectorAll('#app .panel')].map(e => e.getBoundingClientRect().right))")
                self.assertGreater(right, 2300)

    def test_the_list_stays_beside_the_entry(self):
        self.show(1680, 1000, "item/O-0001")
        expect(self.page.locator("#list .on")).to_contain_text("Payment at launch")
        expect(self.page.locator(".whole")).to_be_visible()  # what the wiki says now
        self.page.fill("#ans", "Half a thought")
        self.page.locator("#list .q", has_text="Which product category").click()
        expect(self.page.locator("h1").last).to_contain_text("Which product category")
        self.page.go_back()
        expect(self.page.locator("#ans")).to_have_value("Half a thought")
        self.page.set_viewport_size({"width": 1280, "height": 860})
        expect(self.page.locator("#list")).to_be_hidden()

    def test_suggestions_are_a_filter_of_the_questions(self):
        self.go("triage")  # the old address still works
        expect(self.page.locator("h1")).to_have_text("Questions")
        n = self.page.locator("[data-ton]").count()
        self.assertGreater(n, 1)
        self.page.locator("[data-ton]").first.uncheck()
        self.button(f"Apply {n - 1}").click()
        self.saved()
        expect(self.page.locator("[data-ton]")).to_have_count(1)
        self.page.locator("[data-fs=open]").click()
        expect(self.page.locator("#tapply")).to_have_count(0)

    def test_an_answer_fits_the_first_window(self):
        self.show(1280, 860, "item/O-0001")
        save = self.button("Save").bounding_box()
        self.assertLessEqual(save["y"] + save["height"], 860)
        self.assertGreater(self.box(".side")["x"], self.box(".lead")["x"] + self.box(".lead")["width"])


class Answering(Page):
    def test_answer(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "Cards at launch.")
        self.button("Save").click()
        self.saved()
        i = self.item("O-0001")
        self.assertEqual((i["status"], i["last_answer"]["text"]), ("answered", "Cards at launch."))

    def test_draft_survives_leaving_and_language(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "Half a thought")
        self.page.click("#lang")
        expect(self.page.locator("#ans")).to_have_value("Half a thought")
        self.page.evaluate("location.hash = '#/open'")
        expect(self.page.locator("#fq")).to_be_visible()
        self.page.evaluate("location.hash = '#/item/O-0001'")
        expect(self.page.locator("#ans")).to_have_value("Half a thought")

    def test_typing_goes_on_while_something_loads(self):
        self.go("item/O-0001")
        self.page.click("#ans")
        self.page.keyboard.type("The whole answer.")
        self.page.keyboard.press("ArrowLeft")
        self.page.evaluate("keepDraft(); render()")  # what happens when, say, the state of Claude arrives
        self.page.keyboard.type(", really")
        expect(self.page.locator("#ans")).to_have_value("The whole answer, really.")

    def test_news_from_claude_does_not_wipe_what_is_typed(self):
        self.go("item/O-0001")
        server.actions.discard(self.cfg, "O-0002")
        self.page.click("#ans")
        with slow(server.store, "items", 0.3):
            self.page.evaluate("void refresh(false)")
            self.page.keyboard.type("Started just now", delay=40)
            self.until("S.items.find(i => i.id === 'O-0002').status === 'discarded'")
        expect(self.page.locator("#ans")).to_have_value("Started just now")

    def test_nothing_is_lost_when_saving_fails(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "Keep me")
        with mock.patch.object(server.actions, "answer", side_effect=server.actions.Invalid("disk is full")):
            self.button("Save").click()
            expect(self.page.locator(".err")).to_contain_text("disk is full")
        expect(self.page.locator("#ans")).to_have_value("Keep me")

    def test_today_by_keyboard(self):
        self.go()
        first = self.page.inner_text(".q.on")
        self.page.keyboard.press("j")
        self.assertNotEqual(self.page.inner_text(".q.on"), first)
        self.page.keyboard.press("k")
        self.assertEqual(self.page.inner_text(".q.on"), first)

    def test_wide_window_puts_the_form_beside_the_text(self):
        self.go("item/O-0001")
        text, form = self.page.locator(".lead").bounding_box(), self.page.locator(".side").bounding_box()
        self.assertGreater(form["x"], text["x"] + text["width"])
        self.page.set_viewport_size({"width": 860, "height": 900})
        text, form = self.page.locator(".lead").bounding_box(), self.page.locator(".side").bounding_box()
        self.assertGreaterEqual(form["y"], text["y"] + text["height"])


class TheDay(Page):
    def rows(self):
        return self.page.locator(".q")

    def test_a_selection_that_ends(self):
        self.go()
        expect(self.rows()).to_have_count(3)
        self.assertTrue(self.page.title().startswith("(3)"))
        kinds = self.page.evaluate("JSON.parse(localStorage.getItem(mine('vc-day'))).keys.map(k => k.split(':')[0])")
        self.assertGreater(len(set(kinds)), 1, kinds)  # not only questions
        self.page.evaluate("S.items.forEach(i => i.status = 'answered'); S.care = []; S.decisions = []; S.reading = S.reading.slice(0, 1); void 0")
        self.page.evaluate("keep(mine('vc-day'), {date: S.today, keys: ['item:O-0001']}); render()")
        expect(self.page.locator("h2")).to_have_text("That is enough for today")
        self.button("1 more").click()
        expect(self.rows()).to_have_count(1)

    def test_everything_is_one_click_away(self):
        self.go()
        self.button("Show everything").click()
        self.assertGreater(self.rows().count(), 6)
        self.button("Only today’s selection").click()
        expect(self.rows()).to_have_count(3)
        self.page.select_option("#size", "0")
        self.assertGreater(self.rows().count(), 6)
        self.page.reload()
        expect(self.rows().nth(6)).to_be_visible()

    def test_back_after_weeks(self):
        self.go()
        self.assertEqual(self.page.locator("#park").count(), 0)
        self.page.evaluate("keep(mine('vc-seen'), {date: inDays(-40), from: inDays(-50)}); render()")
        expect(self.page.locator(".queue .hint")).to_contain_text("5 weeks")
        chosen = self.page.evaluate("queue().keys")
        self.button("Park them for a month").click()
        self.saved()
        parked = [i["id"] for i in store.items(self.cfg) if i["parked"]]
        self.assertGreater(len(parked), 3)
        self.assertFalse({f"item:{i}" for i in parked} & set(chosen))
        self.assertEqual(self.page.locator("#park").count(), 0)
        self.button("Bring them back").click()
        expect(self.page.locator("[data-unpark]")).to_have_count(0)
        self.assertFalse(any(i["parked"] for i in store.items(self.cfg)))

    def test_overdue_questions_can_be_parked_too(self):
        for i in ("O-0001", "O-0002", "O-0003", "O-0004"):
            p = store.item_path(self.cfg, i)
            server.actions.snooze(self.cfg, i, "2099-01-01", "Kim" if i == "O-0004" else None)
            p.write_text(p.read_text().replace("2099-01-01", "2026-01-02"))
        self.go()
        self.page.evaluate("keep(mine('vc-day'), {date: S.today, keys: ['item:O-0001']}); keep(mine('vc-seen'), {date: inDays(-40), from: inDays(-50)}); render()")
        self.page.locator("#parkdue").check()
        self.button("Park them for a month").click()
        self.saved()
        parked = {i["id"] for i in store.items(self.cfg) if i["parked"]}
        self.assertLessEqual({"O-0002", "O-0003"}, parked)
        self.assertFalse({"O-0001", "O-0004"} & parked)  # chosen for today; Kim owes the answer


class Doubting(Page):
    SRC = "read/2026-12-01-shop-newsletter"

    def test_doubt_check_settle(self):
        self.go(self.SRC)
        expect(self.page.locator(".passage").first).to_contain_text("fewer returns")
        self.button("Doubt").first.click()
        self.page.keyboard.type("Only two shops.")
        self.button("Save, and mark the rest as read").click()
        self.saved()
        d = server.knowledge.doubts(self.cfg)[0]
        self.assertEqual((d["state"], d["why"]), ("open", ["Only two shops."]))
        expect(self.page.locator("h1")).to_have_text("Reading")
        expect(self.page.locator(".chip")).to_have_text("Claude’s turn")
        server.actions.integrated(self.cfg, d["id"])
        self.go("doubt/" + d["id"])
        self.page.reload()
        expect(self.page.locator(".passage")).to_contain_text("fewer returns")  # the evidence next to the verdict
        self.page.fill("#ag", "Still wrong.")
        self.button("The doubt remains").click()
        self.saved()
        self.assertEqual(server.knowledge.doubts(self.cfg)[0]["why"], ["Only two shops.", "Still wrong."])
        server.actions.integrated(self.cfg, d["id"])
        self.page.evaluate("keep('vc-size', 0); location.hash = '#/'")
        self.page.reload()
        self.page.locator(f'[data-q="doubt:{d["id"]}"]').click()
        self.button("Doubt settled").click()
        self.until("!S.doubts.length")
        self.assertEqual(server.knowledge.doubts(self.cfg), [])

    def test_the_rest_of_the_source_stays_unread(self):
        self.go(self.SRC)
        source = self.page.locator("summary", has_text="The whole source")
        source.click()
        self.button("Doubt").first.click()
        expect(self.page.locator(".whole")).to_be_hidden()  # closed by hand stays closed
        source.click()
        self.button("Doubt").first.click()
        self.button("Doubt").first.click()
        expect(self.page.locator(".whole")).to_be_visible()  # still open to quote from
        self.button("Save").first.click()
        self.saved()
        expect(self.page.locator(".claim")).to_have_count(1)
        self.button("Read, no note").click()
        self.until("!S.reading.length")
        self.page.evaluate("location.hash = '#/read/2026-12-01-shop-newsletter'")
        expect(self.page.locator(".whole")).to_contain_text("One shop dropped its app")

    def test_a_doubt_can_be_taken_out_again(self):
        self.go(self.SRC)
        self.button("Doubt").first.click()
        expect(self.page.locator("#db0")).to_be_focused()
        self.button("Doubt").first.click()
        self.button("Read, no note").click()
        self.saved()
        self.assertEqual(server.knowledge.doubts(self.cfg), [])


class WaitingFor(Page):
    def test_ask_wait_and_enter_the_answer(self):
        server.actions.snooze(self.cfg, "O-0002", "2099-01-01", "Sam Miller")
        self.go("waiting")
        expect(self.page.locator(".person h2").first).to_have_text("Sam Miller")
        self.page.get_by_role("link", name="Ask again").click()
        expect(self.page.locator("#m-who")).to_have_value("Sam Miller")
        expect(self.page.locator("#m-text")).to_have_value(re.compile("remind"))
        self.go("waiting")
        self.page.get_by_role("link", name="Enter the answer").click()
        expect(self.page.locator("#by")).to_have_value("Sam Miller")
        self.page.fill("#ans", "Kitchens first.")
        self.button("Save").click()
        self.saved()
        expect(self.page.locator("h1")).to_have_text("Waiting for")  # the next question to the same person is here
        self.assertEqual(self.item("O-0002")["last_answer"]["by"], "Sam Miller")

    def test_somebody_else_said_it(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "Cards only.")
        self.button("Somebody else said this").click()
        self.page.keyboard.type("Kim")
        expect(self.page.locator("#ans")).to_have_value("Cards only.")
        self.button("Save").click()
        self.saved()
        self.assertEqual(self.item("O-0001")["last_answer"]["by"], "Kim")

    def test_the_state_of_claude_does_not_disturb(self):
        with slow(server.connect, "status", 1):
            self.go("item/O-0002/ask")
            self.page.evaluate("document.querySelector('#m-to').dataset.same = 1")
            self.page.fill("#m-to", "sam.miller@example.com")
            self.until("UI.claude")
            self.assertEqual(self.page.get_attribute("#m-to", "data-same"), "1")  # not drawn again
            self.page.locator("#m-to").blur()
            expect(self.page.locator("#m-who")).to_have_value("Sam Miller")
            expect(self.page.locator("#claude")).to_be_visible()

    def test_the_name_comes_from_the_address(self):
        self.go("item/O-0002/ask")
        self.page.fill("#m-to", "sam.miller@example.com")
        self.until("document.querySelector('.whole')")  # what loads meanwhile does not disturb the form
        self.page.locator("#m-to").blur()
        expect(self.page.locator("#m-who")).to_have_value("Sam Miller")


class Finding(Page):
    def open(self):
        self.page.keyboard.press("Meta+k" if self.page.evaluate("MAC") else "Control+k")
        expect(self.page.locator("#fk")).to_be_focused()

    def test_find_by_keyboard(self):
        self.go("open")
        self.open()
        self.page.keyboard.type("payment launch")
        expect(self.page.locator(".hit").first).to_contain_text("Payment")
        self.page.keyboard.press("ArrowDown")
        expect(self.page.locator(".hit").first).to_be_focused()
        self.page.keyboard.press("Enter")
        self.page.wait_for_url("**/#/item/O-0001")
        self.assertFalse(self.page.evaluate("document.querySelector('#find').open"))

    def test_keep_a_thought_and_go_on_writing(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "Half an answer")
        self.page.click("#ans")
        self.open()
        self.page.keyboard.type("Photos sell better than words do in small shops")
        self.page.keyboard.press("Escape")
        self.open()
        expect(self.page.locator("#fk")).to_have_value("Photos sell better than words do in small shops")
        self.page.keyboard.press("ControlOrMeta+Enter")
        self.saved()
        expect(self.page.locator("#ans")).to_have_value("Half an answer")
        self.assertEqual([p.read_text(encoding="utf-8").strip().split("\n")[-1] for p in server.knowledge.thoughts(self.cfg)],
                         ["Photos sell better than words do in small shops"])
        self.go("inbox")
        expect(self.page.locator("#app")).to_contain_text("not placed yet")


    def test_a_thought_can_be_read_again(self):
        path = server.actions.add_thought(self.cfg, "Innocent words of my own.")["path"]
        self.go("waiting")
        self.open()
        self.page.keyboard.type("innocent")
        expect(self.page.locator(".hit").first).to_be_visible()
        self.page.keyboard.press("Enter")
        expect(self.page.locator(".whole")).to_have_text("Innocent words of my own.")
        expect(self.page.locator("#app")).to_contain_text(path)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("h1")).to_have_text("Waiting for")

    def test_escape_leaves_the_field(self):
        self.go()
        self.page.evaluate("keep('vc-size', 0); render()")
        self.page.locator('[data-q="item:O-0001"]').click()
        self.page.click("#ans")
        self.page.keyboard.type("My answer")
        self.page.keyboard.press("Escape")
        self.page.keyboard.press("j")
        self.assertNotEqual(self.page.evaluate("UI.cur"), "item:O-0001")
        self.assertEqual(self.page.evaluate("UI.draft['O-0001']"), "My answer")


class WhatGoesWhere(Page):
    def test_switch_claude_off(self):
        writing.note(self.cfg, "smooth", chars=212, titles=9)
        server.questions.setup(self.cfg)
        self.go("privacy")
        expect(self.page.locator("#app")).to_contain_text("212 characters, 9 page titles")
        self.button("Switch Claude off in the cockpit").click()
        self.saved()
        expect(self.button("Switch Claude on in the cockpit")).to_be_visible()
        self.assertFalse(self.cfg["claude"])
        self.go("check")
        expect(self.page.locator("#app")).to_contain_text("the check cannot run")
        self.assertEqual(self.page.locator("#ckask, #ckgo").count(), 0)


class InABrowser(Page):
    def test_no_dictation_and_only_claude(self):
        self.go("item/O-0001")
        expect(self.button("Dictate")).to_have_count(0)
        expect(self.page.locator(".seg")).to_have_count(0)
        expect(self.page.locator(".told")).to_contain_text("Anthropic")

    def test_claude_smooths_and_the_original_comes_back(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "uh not before January 20")
        with mock.patch.object(writing, "claude", return_value={"text": "Not before January 20."}) as claude:
            self.button("Smooth").click()
            expect(self.page.locator("#ans")).to_have_value("Not before January 20.")
        self.assertEqual(claude.call_args[0][1:], ("smooth", "uh not before January 20", "en"))
        self.button("Back to the original").click()
        expect(self.page.locator("#ans")).to_have_value("uh not before January 20")

    def test_failure_keeps_the_text(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "My words")
        with mock.patch.object(writing, "claude", side_effect=server.actions.Invalid("Claude did not answer in time")):
            self.button("Smooth").click()
            expect(self.page.locator(".told")).to_contain_text("did not answer in time")
        expect(self.page.locator("#ans")).to_have_value("My words")


class InTheMacApp(Page):
    bridge = True

    def test_dictate_then_save_keeps_what_was_said(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "First.")
        self.button("Dictate").click()
        expect(self.page.locator("#ans")).to_have_value("First. uh this")
        expect(self.page.locator(".told")).to_contain_text("Test microphone")
        self.button("Save").click()  # while it listens: only ends the dictation
        expect(self.page.locator("#ans")).to_have_value("First. uh this does not hold before January 20")
        self.assertEqual(self.item("O-0001")["status"], "open")
        self.button("Smooth").click()
        expect(self.page.locator("#ans")).to_have_value("This does not hold before January 20.")
        self.button("Save").click()
        self.saved()
        raw = (self.vault / self.item("O-0001")["last_answer"]["path"]).read_text(encoding="utf-8")
        self.assertIn("> This does not hold before January 20.\n", raw)
        self.assertIn("uh this does not hold before January 20\n", raw)

    def test_warns_when_a_small_word_is_gone(self):
        self.go("item/O-0001")
        self.page.evaluate("answers.local = 'This holds before January 21.'")
        self.page.fill("#ans", "This does not hold before January 20.")
        self.button("Smooth").click()
        for word in ("not", "20", "21"):
            expect(self.page.locator(".told.warn")).to_contain_text(word)

    def test_local_sends_nothing_to_claude(self):
        self.go("item/O-0001")
        self.page.fill("#ans", "words")
        with mock.patch.object(writing, "claude") as claude:
            self.button("Smooth").click()
            expect(self.page.locator("#ans")).to_have_value("This does not hold before January 20.")
        claude.assert_not_called()

    def test_no_microphone(self):
        self.go("item/O-0001")
        self.page.evaluate("answers.denied = 'The microphone is not allowed.'")
        self.page.fill("#ans", "Typed")
        self.button("Dictate").click()
        expect(self.page.locator(".told")).to_contain_text("not allowed")
        expect(self.page.locator("#ans")).to_have_value("Typed")
        expect(self.page.locator("#ans")).to_be_editable()

    def test_leaving_stops_listening(self):
        self.go("item/O-0001")
        self.button("Dictate").click()
        expect(self.button("Stop")).to_be_enabled()
        self.page.evaluate("location.hash = '#/open'")
        self.until("calls.at(-1).do === 'cancel' && !V.key")

    def test_ask_without_recipient(self):
        self.go("item/O-0002")
        self.button("Ask someone").click()
        self.button("Choose mail program").click()
        self.button("Save and open in Outlook").click()
        self.saved()
        url = self.page.evaluate("calls.find(c => c.do === 'mail').url")
        self.assertTrue(url.startswith("mailto:?subject=Which%20product"), url)
        i = self.item("O-0002")
        self.assertEqual(i["status"], "waiting")
        self.assertIn("asked by email", i["history"][-1])

    def test_wrong_address_saves_nothing(self):
        self.go("item/O-0002")
        self.button("Ask someone").click()
        self.page.fill("#m-to", "sam@")
        self.button("Save and open in Mail").click()
        expect(self.page.locator(".err")).to_contain_text("valid email")
        self.assertEqual(self.item("O-0002")["status"], "open")


class LookFirst(Page):
    def prepare(self):
        (self.vault / "cockpit.json").unlink()

    def load(self):
        cfg = config.load(self.vault, init.propose(self.vault)[0])
        cfg.readonly = True
        return cfg

    def test_nothing_is_written_before_the_settings_are_confirmed(self):
        before = {p: p.stat().st_mtime_ns for p in self.vault.rglob("*") if p.is_file()}
        self.go()
        for r in ("setup", "open", "knowledge", "structure", "help"):
            self.go(r)
        self.go("item/O-0001")
        self.page.fill("#ans", "Too early")
        self.button("Save").click()
        self.page.wait_for_url("**/#/setup")
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.vault.rglob("*") if p.is_file()}, before)


if __name__ == "__main__":
    unittest.main()
