import sqlite3

import pytest

from app import create_app


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def client(db_path):
    app = create_app(db_path)
    app.config["TESTING"] = True
    return app.test_client()


def row(db_path, task_id):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        return con.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    finally:
        con.close()


def count(db_path):
    con = sqlite3.connect(db_path)
    try:
        return con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    finally:
        con.close()


def add(client, title="کار نمونه", description=""):
    return client.post("/tasks", data={"title": title, "description": description},
                       follow_redirects=True)


# ======================= اسپرینت ۱ (نباید خراب شده باشند) =======================

def test_empty_list_message(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "هنوز وظیفه‌ای ثبت نشده است" in r.get_data(as_text=True)


def test_add_task_with_description(client):
    html = add(client, "خرید نان", "نان سنگک").get_data(as_text=True)
    assert "خرید نان" in html and "نان سنگک" in html
    assert "انجام‌نشده" in html


def test_add_task_without_description(client):
    assert "فقط عنوان" in add(client, "فقط عنوان").get_data(as_text=True)


@pytest.mark.parametrize("title", ["", "   ", "!!!", "---"])
def test_invalid_title_rejected(client, db_path, title):
    r = client.post("/tasks", data={"title": title, "description": "x"})
    assert r.status_code == 400
    assert count(db_path) == 0


def test_too_long_title_rejected(client):
    assert client.post("/tasks", data={"title": "الف" * 101}).status_code == 400


def test_persistence_after_restart(db_path):
    create_app(db_path).test_client().post("/tasks", data={"title": "ماندگار"})
    html = create_app(db_path).test_client().get("/").get_data(as_text=True)
    assert "ماندگار" in html


def test_html_is_escaped(client):
    client.post("/tasks", data={"title": "<script>alert(1)</script>"})
    assert "<script>alert(1)</script>" not in client.get("/").get_data(as_text=True)


def test_newest_first(client):
    add(client, "اول")
    add(client, "دوم")
    html = client.get("/").get_data(as_text=True)
    assert html.index("دوم") < html.index("اول")


def test_default_status_is_pending(client, db_path):
    add(client, "جدید")
    assert row(db_path, 1)["status"] == "pending"


# ======================= اسپرینت ۲: ویرایش =======================

def test_edit_form_prefilled(client):
    add(client, "عنوان قدیمی", "توضیح قدیمی")
    html = client.get("/tasks/1/edit").get_data(as_text=True)
    assert 'value="عنوان قدیمی"' in html and "توضیح قدیمی" in html


def test_edit_updates_title_and_description(client, db_path):
    add(client, "قدیمی", "توضیح")
    created = row(db_path, 1)["created_at"]
    r = client.post("/tasks/1/edit", data={"title": "  جدید  ", "description": "توضیح تازه"},
                    follow_redirects=True)
    assert r.status_code == 200
    t = row(db_path, 1)
    assert t["title"] == "جدید" and t["description"] == "توضیح تازه"
    assert t["id"] == 1 and t["created_at"] == created  # شناسه و زمان ایجاد ثابت می‌مانند


def test_edit_can_clear_description(client, db_path):
    add(client, "عنوان", "توضیح")
    client.post("/tasks/1/edit", data={"title": "عنوان", "description": ""})
    assert row(db_path, 1)["description"] == ""


@pytest.mark.parametrize("bad", ["", "   ", "!!!", "ب" * 101])
def test_edit_invalid_title_rejected_and_data_unchanged(client, db_path, bad):
    add(client, "سالم", "توضیح")
    r = client.post("/tasks/1/edit", data={"title": bad, "description": "تغییر"})
    assert r.status_code == 400
    t = row(db_path, 1)
    assert t["title"] == "سالم" and t["description"] == "توضیح"


def test_edit_error_keeps_form_values(client):
    add(client, "سالم")
    html = client.post("/tasks/1/edit", data={"title": "", "description": "متن واردشده"}).get_data(as_text=True)
    assert "متن واردشده" in html and "عنوان وظیفه نمی‌تواند خالی باشد" in html


def test_edit_keeps_status(client, db_path):
    add(client, "کار")
    client.post("/tasks/1/toggle")
    client.post("/tasks/1/edit", data={"title": "کار ویرایش‌شده"})
    assert row(db_path, 1)["status"] == "done"


# ======================= اسپرینت ۲: تغییر وضعیت =======================

def test_toggle_to_done_and_back(client, db_path):
    add(client, "کار")
    client.post("/tasks/1/toggle")
    assert row(db_path, 1)["status"] == "done"
    client.post("/tasks/1/toggle")
    assert row(db_path, 1)["status"] == "pending"


def test_toggle_shown_in_list(client):
    add(client, "کار")
    client.post("/tasks/1/toggle")
    html = client.get("/").get_data(as_text=True)
    assert "انجام‌شده" in html and "بازگرداندن به انجام‌نشده" in html


def test_toggle_only_affects_target(client, db_path):
    add(client, "الف")
    add(client, "ب")
    client.post("/tasks/2/toggle")
    assert row(db_path, 1)["status"] == "pending"
    assert row(db_path, 2)["status"] == "done"


def test_stats_counts(client):
    add(client, "الف")
    add(client, "ب")
    add(client, "ج")
    client.post("/tasks/1/toggle")
    html = client.get("/").get_data(as_text=True)
    assert "<b>3</b><span>کل وظایف</span>" in html
    assert "<b>2</b><span>انجام‌نشده</span>" in html
    assert "<b>1</b><span>انجام‌شده</span>" in html


# ======================= اسپرینت ۲: حذف =======================

def test_delete_removes_task(client, db_path):
    add(client, "الف")
    add(client, "ب")
    r = client.post("/tasks/1/delete", follow_redirects=True)
    assert r.status_code == 200
    assert row(db_path, 1) is None and row(db_path, 2) is not None
    assert count(db_path) == 1
    assert "<b>1</b><span>کل وظایف</span>" in client.get("/").get_data(as_text=True)


def test_deleted_id_not_reused(client, db_path):
    add(client, "الف")
    client.post("/tasks/1/delete")
    add(client, "ب")
    assert row(db_path, 1) is None and row(db_path, 2)["title"] == "ب"


def test_delete_requires_post(client, db_path):
    add(client, "الف")
    assert client.get("/tasks/1/delete").status_code == 405
    assert count(db_path) == 1


# ======================= اسپرینت ۲: وظیفه ناموجود =======================

@pytest.mark.parametrize("method,url", [
    ("get", "/tasks/999/edit"),
    ("post", "/tasks/999/edit"),
    ("post", "/tasks/999/toggle"),
    ("post", "/tasks/999/delete"),
    ("get", "/tasks/abc/edit"),
    ("get", "/no-such-page"),
])
def test_missing_task_returns_friendly_404(client, method, url):
    r = getattr(client, method)(url, data={"title": "x"})
    assert r.status_code == 404
    assert "چیزی پیدا نشد" in r.get_data(as_text=True)


def test_edit_deleted_task_is_404(client):
    add(client, "الف")
    client.post("/tasks/1/delete")
    assert client.get("/tasks/1/edit").status_code == 404


def test_missing_task_does_not_change_db(client, db_path):
    add(client, "الف")
    client.post("/tasks/999/delete")
    client.post("/tasks/999/toggle")
    assert count(db_path) == 1 and row(db_path, 1)["status"] == "pending"


# ======================= اسپرینت ۲: ماندگاری تغییرات =======================

def test_all_changes_persist_after_restart(db_path):
    c1 = create_app(db_path).test_client()
    add(c1, "الف", "توضیح الف")
    add(c1, "ب")
    add(c1, "ج")
    c1.post("/tasks/1/edit", data={"title": "الف ویرایش‌شده", "description": "جدید"})
    c1.post("/tasks/2/toggle")
    c1.post("/tasks/3/delete")

    c2 = create_app(db_path).test_client()  # شبیه‌سازی اجرای مجدد برنامه
    assert count(db_path) == 2
    t1, t2 = row(db_path, 1), row(db_path, 2)
    assert t1["title"] == "الف ویرایش‌شده" and t1["description"] == "جدید"
    assert t1["status"] == "pending" and t2["status"] == "done"
    assert row(db_path, 3) is None
    html = c2.get("/").get_data(as_text=True)
    assert "الف ویرایش‌شده" in html
