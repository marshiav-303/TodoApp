"""موارد آزمون فاز دوم (TC01 تا TC23).

نام هر تابع با شناسه مورد آزمون در گزارش یکی است.
با pytest و همچنین unittest استاندارد پایتون اجرا می‌شود.
"""
import os
import sqlite3
import tempfile
import threading
import unittest

from app import create_app

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # آزمون رابط کاربری اختیاری است
    sync_playwright = None

MAX_ID = 2**63 - 1


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "test.db")
        self.app = create_app(self.db)
        self.c = self.app.test_client()

    def rows(self):
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT id, title, description, status FROM tasks ORDER BY id").fetchall()
        finally:
            con.close()

    def add(self, title="کار نمونه", description="", **kw):
        return self.c.post("/tasks", data={"title": title, "description": description}, **kw)

    def assertAccepted(self, response, count=1):
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self.rows()), count)

    def assertRejected(self, response):
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.rows(), [])


class TestCreateAndValidate(Base):
    def test_tc01_create_valid(self):
        self.assertAccepted(self.add("خرید نان", "سنگک"))
        self.assertEqual(self.rows()[0][1:], ("خرید نان", "سنگک", "pending"))

    def test_tc02_title_length_1(self):
        self.assertAccepted(self.add("a"))

    def test_tc03_title_length_100(self):
        self.assertAccepted(self.add("a" * 100))

    def test_tc04_title_length_101(self):
        self.assertRejected(self.add("a" * 101))

    def test_tc05_title_blank(self):
        for title in ("", "   "):
            with self.subTest(title=title):
                self.assertRejected(self.add(title))

    def test_tc06_title_symbols_only(self):
        self.assertRejected(self.add("!!!"))

    def test_tc07_description_length_500(self):
        self.assertAccepted(self.add(description="x" * 500))

    def test_tc08_description_length_501(self):
        self.assertRejected(self.add(description="x" * 501))

    def test_tc09_description_500_with_newlines(self):
        # مرورگر هر خط جدید را به صورت CRLF می‌فرستد؛ کاربر آن را یک نویسه می‌بیند
        self.assertAccepted(self.add(description="a\r\n" * 249 + "aa"))
        self.assertEqual(len(self.rows()[0][2]), 500)

    def test_tc21_title_control_characters(self):
        for title in ("ab\x00cd", "ab\ncd"):
            with self.subTest(title=repr(title)):
                self.assertRejected(self.add(title))


class TestListEditStatusDelete(Base):
    def test_tc10_list_newest_first(self):
        self.add("اول")
        self.add("دوم")
        html = self.c.get("/").get_data(as_text=True)
        self.assertLess(html.index("دوم"), html.index("اول"))

    def test_tc11_empty_list(self):
        self.assertIn("هنوز وظیفه‌ای ثبت نشده است", self.c.get("/").get_data(as_text=True))

    def test_tc12_edit_valid(self):
        self.add("قدیمی")
        r = self.c.post("/tasks/1/edit", data={"title": "  جدید  ", "description": "d"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.rows()[0], (1, "جدید", "d", "pending"))

    def test_tc13_edit_invalid_keeps_data(self):
        self.add("سالم")
        r = self.c.post("/tasks/1/edit", data={"title": "", "description": "d"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.rows()[0], (1, "سالم", "", "pending"))

    def test_tc14_toggle_twice(self):
        self.add()
        self.c.post("/tasks/1/toggle")
        self.assertEqual(self.rows()[0][3], "done")
        self.c.post("/tasks/1/toggle")
        self.assertEqual(self.rows()[0][3], "pending")

    def test_tc15_delete(self):
        self.add("الف")
        self.add("ب")
        self.assertEqual(self.c.post("/tasks/1/delete").status_code, 302)
        self.assertEqual([r[0] for r in self.rows()], [2])


class TestInvalidOperationsAndPersistence(Base):
    def test_tc16_missing_task(self):
        for url in ("/tasks/999/toggle", "/tasks/999/delete", "/tasks/999/edit"):
            with self.subTest(url=url):
                self.assertEqual(self.c.post(url, data={"title": "x"}).status_code, 404)

    def test_tc17_id_boundary(self):
        for task_id in (MAX_ID, MAX_ID + 1):
            with self.subTest(task_id=task_id):
                self.assertEqual(self.c.get(f"/tasks/{task_id}/edit").status_code, 404)
                self.assertEqual(self.c.post(f"/tasks/{task_id}/delete").status_code, 404)

    def test_tc18_persistence(self):
        self.add("الف")
        self.add("ب")
        self.add("ج")
        self.c.post("/tasks/1/edit", data={"title": "الف۲"})
        self.c.post("/tasks/2/toggle")
        self.c.post("/tasks/3/delete")
        html = create_app(self.db).test_client().get("/").get_data(as_text=True)
        self.assertIn("الف۲", html)
        self.assertEqual([(r[0], r[3]) for r in self.rows()], [(1, "pending"), (2, "done")])

    def test_tc19_wrong_method_persian_page(self):
        self.add()
        r = self.c.get("/tasks/1/delete")
        self.assertEqual(r.status_code, 405)
        self.assertIn("بازگشت به فهرست وظایف", r.get_data(as_text=True))
        self.assertEqual(len(self.rows()), 1)


class TestSecurity(Base):
    def test_tc20_cross_origin_post(self):
        for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.add(headers=headers).status_code, 403)
                self.assertEqual(self.rows(), [])
        same = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}
        self.assertAccepted(self.add(headers=same))
        self.assertEqual(self.c.get("/").headers.get("X-Frame-Options"), "DENY")

    def test_tc23_no_public_secret_key(self):
        if os.environ.get("SECRET_KEY"):
            self.skipTest("SECRET_KEY از محیط تنظیم شده است")
        self.assertNotEqual(self.app.config["SECRET_KEY"], "dev-secret-change-me")


@unittest.skipIf(sync_playwright is None, "playwright نصب نیست")
class TestLayout(Base):
    def test_tc22_long_word_on_narrow_screen(self):
        from werkzeug.serving import make_server

        self.add("x" * 100, "y" * 500)
        server = make_server("127.0.0.1", 0, self.app)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 360, "height": 700})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            width = page.evaluate("document.documentElement.scrollWidth")
            browser.close()
        self.assertLessEqual(width, 360)


if __name__ == "__main__":
    unittest.main()
