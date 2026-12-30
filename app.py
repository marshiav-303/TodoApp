"""فهرست‌کار — برنامه مدیریت وظایف (اسپرینت ۱ و ۲)

اسپرینت ۱: افزودن، نمایش، اعتبارسنجی ورودی، ذخیره‌سازی دائمی
اسپرینت ۲: ویرایش، تغییر وضعیت، حذف، مدیریت وظیفه ناموجود
"""
import os
import secrets
import sqlite3
import unicodedata
from datetime import datetime
from urllib.parse import urlsplit

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "tasks.db")

MAX_TITLE_LEN = 100
MAX_DESC_LEN = 500

STATUS_PENDING = "pending"
STATUS_DONE = "done"

MAX_DB_ID = 2**63 - 1  # بزرگ‌ترین عدد صحیح در SQLite

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL
);
"""


def _has_control_chars(text, allowed=""):
    return any(unicodedata.category(ch) == "Cc" and ch not in allowed for ch in text)


def validate_task(title, description):
    """عنوان و توضیحات را بررسی می‌کند.

    خروجی: (عنوان تمیزشده، توضیحات تمیزشده، فهرست پیام‌های خطا)
    قواعد ثبت وظیفه و ویرایش وظیفه یکسان است.
    """
    title = (title or "").strip()
    # مرورگر خط جدید را CRLF می‌فرستد؛ باید مثل کاربر آن را یک نویسه شمرد
    description = (description or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    errors = []
    if not title:
        errors.append("عنوان وظیفه نمی‌تواند خالی باشد.")
    elif len(title) > MAX_TITLE_LEN:
        errors.append(f"عنوان نباید بیش از {MAX_TITLE_LEN} نویسه باشد.")
    elif not any(ch.isalnum() for ch in title):
        errors.append("عنوان باید حداقل شامل یک حرف یا عدد باشد.")
    if _has_control_chars(title) or _has_control_chars(description, allowed="\n\t"):
        errors.append("متن شامل نویسه کنترلی غیرمجاز است.")
    if len(description) > MAX_DESC_LEN:
        errors.append(f"توضیحات نباید بیش از {MAX_DESC_LEN} نویسه باشد.")
    return title, description, errors


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["DATABASE"] = db_path or os.environ.get("TODO_DB", DEFAULT_DB)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

    # ---------- امنیت ----------
    @app.before_request
    def block_cross_site_writes():
        """درخواست‌های تغییردهنده‌ای که از سایت دیگر می‌آیند رد می‌شوند (CSRF)."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            abort(403)
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)

    @app.after_request
    def security_headers(response):
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # ---------- پایگاه داده ----------
    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        get_db().executescript(SCHEMA)
        get_db().commit()

    def all_tasks():
        return get_db().execute(
            "SELECT * FROM tasks ORDER BY created_at DESC, id DESC"
        ).fetchall()

    def get_task_or_404(task_id):
        if task_id > MAX_DB_ID:
            abort(404)
        task = get_db().execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if task is None:
            abort(404)
        return task

    def render_index(errors=None, form=None, status=200):
        tasks = all_tasks()
        done = sum(1 for t in tasks if t["status"] == STATUS_DONE)
        stats = {"total": len(tasks), "done": done, "pending": len(tasks) - done}
        return render_template(
            "index.html", tasks=tasks, stats=stats, errors=errors or [],
            form=form or {}, max_title=MAX_TITLE_LEN, max_desc=MAX_DESC_LEN,
        ), status

    # ---------- اسپرینت ۱: افزودن و نمایش ----------
    @app.route("/", methods=["GET"])
    def index():
        return render_index()

    @app.route("/tasks", methods=["POST"])
    def add_task():
        title, description, errors = validate_task(
            request.form.get("title"), request.form.get("description")
        )
        if errors:
            return render_index(
                errors=errors, status=400,
                form={"title": request.form.get("title", ""),
                      "description": request.form.get("description", "")},
            )
        db = get_db()
        db.execute(
            "INSERT INTO tasks (title, description, status, created_at) VALUES (?, ?, ?, ?)",
            (title, description, STATUS_PENDING,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        db.commit()
        flash("وظیفه با موفقیت ثبت شد.")
        return redirect(url_for("index"))

    # ---------- اسپرینت ۲: ویرایش ----------
    @app.route("/tasks/<int:task_id>/edit", methods=["GET"])
    def edit_form(task_id):
        task = get_task_or_404(task_id)
        return render_template(
            "edit.html", task=task, errors=[],
            form={"title": task["title"], "description": task["description"]},
            max_title=MAX_TITLE_LEN, max_desc=MAX_DESC_LEN,
        )

    @app.route("/tasks/<int:task_id>/edit", methods=["POST"])
    def edit_task(task_id):
        task = get_task_or_404(task_id)
        title, description, errors = validate_task(
            request.form.get("title"), request.form.get("description")
        )
        if errors:
            return render_template(
                "edit.html", task=task, errors=errors,
                form={"title": request.form.get("title", ""),
                      "description": request.form.get("description", "")},
                max_title=MAX_TITLE_LEN, max_desc=MAX_DESC_LEN,
            ), 400
        db = get_db()
        db.execute(
            "UPDATE tasks SET title = ?, description = ? WHERE id = ?",
            (title, description, task_id),
        )
        db.commit()
        flash("تغییرات وظیفه ذخیره شد.")
        return redirect(url_for("index"))

    # ---------- اسپرینت ۲: تغییر وضعیت ----------
    @app.route("/tasks/<int:task_id>/toggle", methods=["POST"])
    def toggle_task(task_id):
        task = get_task_or_404(task_id)
        new_status = STATUS_PENDING if task["status"] == STATUS_DONE else STATUS_DONE
        db = get_db()
        db.execute("UPDATE tasks SET status = ? WHERE id = ?", (new_status, task_id))
        db.commit()
        flash("وظیفه «انجام‌شده» شد." if new_status == STATUS_DONE
              else "وظیفه به «انجام‌نشده» برگشت.")
        return redirect(url_for("index"))

    # ---------- اسپرینت ۲: حذف ----------
    @app.route("/tasks/<int:task_id>/delete", methods=["POST"])
    def delete_task(task_id):
        get_task_or_404(task_id)
        db = get_db()
        db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        db.commit()
        flash("وظیفه حذف شد.")
        return redirect(url_for("index"))

    # ---------- مدیریت وظیفه ناموجود / آدرس نامعتبر ----------
    @app.errorhandler(404)
    def not_found(_err):
        return render_template("not_found.html"), 404

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return render_template("not_found.html"), 405

    return app


if __name__ == "__main__":
    create_app().run(debug=os.environ.get("FLASK_DEBUG") == "1")
