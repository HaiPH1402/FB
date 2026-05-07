"""
Flask app - Web UI để đăng bài hàng loạt vào group Facebook.
"""
import os
import uuid
import logging
import threading
from datetime import datetime
from pathlib import Path

from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, jsonify, send_from_directory,
)
from werkzeug.utils import secure_filename
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger

import storage
from poster import post_to_many_groups

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("app")

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "change-me-please-" + uuid.uuid4().hex)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB

scheduler = BackgroundScheduler(timezone=os.environ.get("TZ", "Asia/Ho_Chi_Minh"))
scheduler.start()


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT


# ---------- Background runner ----------
def run_post_job(job_id: str):
    job = next((j for j in storage.get_jobs() if j["id"] == job_id), None)
    if not job:
        logger.warning(f"Job {job_id} không tồn tại")
        return

    storage.update_job(job_id, {"status": "running", "started_at": datetime.now().isoformat()})
    storage.add_log({"job_id": job_id, "level": "info", "message": f"Bắt đầu chạy job {job['title']}"})

    def on_result(res):
        storage.add_log({
            "job_id": job_id,
            "level": "info" if res["success"] else "error",
            "message": f"{'✅' if res['success'] else '❌'} {res['group_url']}: {res['message']}",
        })

    try:
        results = post_to_many_groups(
            profile_name=job["profile"],
            group_urls=job["groups"],
            content=job["content"],
            image_paths=job.get("images", []),
            delay_between=tuple(job.get("delay_between", [60, 180])),
            headless=job.get("headless", False),
            spin=job.get("spin", False),
            on_result=on_result,
        )
        success_count = sum(1 for r in results if r["success"])
        storage.update_job(job_id, {
            "status": "done",
            "finished_at": datetime.now().isoformat(),
            "results": results,
            "summary": f"{success_count}/{len(results)} thành công",
        })
        storage.add_log({
            "job_id": job_id,
            "level": "info",
            "message": f"Hoàn tất job {job['title']}: {success_count}/{len(results)} thành công",
        })
    except Exception as e:
        logger.exception("Job lỗi")
        storage.update_job(job_id, {"status": "error", "error": str(e), "finished_at": datetime.now().isoformat()})
        storage.add_log({"job_id": job_id, "level": "error", "message": f"Job lỗi: {e}"})


def schedule_job(job: dict):
    """Lên lịch hoặc chạy ngay 1 job."""
    run_at = job.get("run_at")
    if run_at:
        try:
            run_dt = datetime.fromisoformat(run_at)
            scheduler.add_job(
                run_post_job,
                trigger=DateTrigger(run_date=run_dt),
                args=[job["id"]],
                id=job["id"],
                replace_existing=True,
            )
            logger.info(f"Đã lên lịch job {job['id']} lúc {run_dt}")
            return
        except Exception as e:
            logger.warning(f"run_at không hợp lệ ({run_at}): {e}, chạy ngay.")

    # Chạy ngay trong thread riêng
    threading.Thread(target=run_post_job, args=[job["id"]], daemon=True).start()


# Khôi phục các job pending khi app khởi động
def restore_pending_jobs():
    for j in storage.get_jobs():
        if j.get("status") == "pending" and j.get("run_at"):
            try:
                run_dt = datetime.fromisoformat(j["run_at"])
                if run_dt > datetime.now():
                    scheduler.add_job(
                        run_post_job,
                        trigger=DateTrigger(run_date=run_dt),
                        args=[j["id"]],
                        id=j["id"],
                        replace_existing=True,
                    )
                    logger.info(f"Restored job {j['id']} for {run_dt}")
            except Exception:
                logger.exception(f"Không restore được job {j['id']}")


restore_pending_jobs()


# ---------- Routes ----------
@app.route("/")
def index():
    jobs = sorted(storage.get_jobs(), key=lambda j: j.get("created_at", ""), reverse=True)[:20]
    return render_template(
        "index.html",
        jobs=jobs,
        groups_count=len(storage.get_groups()),
        profiles_count=len(storage.get_profiles()),
    )


@app.route("/groups", methods=["GET", "POST"])
def groups():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            urls_text = request.form.get("urls", "").strip()
            count = 0
            for line in urls_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                # Tách "url | tên" hoặc chỉ url
                if "|" in line:
                    url, name = [x.strip() for x in line.split("|", 1)]
                else:
                    url, name = line, ""
                if storage.add_group(url, name):
                    count += 1
            flash(f"Đã thêm {count} group", "success")
        elif action == "remove":
            storage.remove_group(request.form.get("url", ""))
            flash("Đã xóa group", "info")
        return redirect(url_for("groups"))

    return render_template("groups.html", groups=storage.get_groups())


@app.route("/profiles", methods=["GET", "POST"])
def profiles():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            name = request.form.get("name", "").strip()
            note = request.form.get("note", "").strip()
            if not name:
                flash("Tên profile không được rỗng", "error")
            elif storage.add_profile(name, note):
                flash(f"Đã thêm profile {name}", "success")
            else:
                flash("Profile đã tồn tại", "error")
        elif action == "remove":
            storage.remove_profile(request.form.get("name", ""))
            flash("Đã xóa profile", "info")
        elif action == "login":
            # Chạy login_helper.py độc lập (detach) để Chrome sống dù Flask bị reload
            name = request.form.get("name", "default")
            import subprocess, sys, os
            script = str(BASE_DIR / "login_helper.py")
            log_file = BASE_DIR / "data" / f"login_{name}.log"
            try:
                with open(log_file, "w") as lf:
                    subprocess.Popen(
                        [sys.executable, "-u", script, name],
                        stdout=lf, stderr=subprocess.STDOUT,
                        start_new_session=True,  # detach khỏi Flask process
                        close_fds=True,
                    )
                flash(
                    f"Đã mở Chrome cho profile '{name}'. "
                    f"Login Facebook xong → ĐÓNG CHROME (X) → cookies tự lưu vào cookies/{name}.json. "
                    f"Log: data/login_{name}.log",
                    "info",
                )
            except Exception as e:
                flash(f"Lỗi: {e}", "error")
        return redirect(url_for("profiles"))

    return render_template("profiles.html", profiles=storage.get_profiles())


@app.route("/compose", methods=["GET", "POST"])
def compose():
    if request.method == "POST":
        title = request.form.get("title", "").strip() or f"Job {datetime.now():%H:%M %d/%m}"
        content = request.form.get("content", "").strip()
        profile = request.form.get("profile", "default")
        selected_groups = request.form.getlist("groups")
        delay_min = int(request.form.get("delay_min", "60"))
        delay_max = int(request.form.get("delay_max", "180"))
        headless = bool(request.form.get("headless"))
        run_at = request.form.get("run_at", "").strip()
        spin_content = bool(request.form.get("spin"))

        if not content:
            flash("Nội dung không được rỗng", "error")
            return redirect(url_for("compose"))
        if not selected_groups:
            flash("Chưa chọn group nào", "error")
            return redirect(url_for("compose"))

        # Lưu ảnh
        image_paths = []
        for f in request.files.getlist("images"):
            if f and f.filename and allowed_file(f.filename):
                fname = f"{uuid.uuid4().hex}_{secure_filename(f.filename)}"
                fpath = UPLOAD_DIR / fname
                f.save(fpath)
                image_paths.append(str(fpath))

        # Convert run_at từ "YYYY-MM-DDTHH:MM" sang ISO
        run_at_iso = ""
        if run_at:
            try:
                run_at_iso = datetime.fromisoformat(run_at).isoformat()
            except Exception:
                flash("Định dạng thời gian không hợp lệ", "error")
                return redirect(url_for("compose"))

        job = {
            "id": uuid.uuid4().hex,
            "title": title,
            "content": content,
            "spin": spin_content,
            "profile": profile,
            "groups": selected_groups,
            "images": image_paths,
            "delay_between": [delay_min, delay_max],
            "headless": headless,
            "run_at": run_at_iso,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
        }
        storage.add_job(job)
        schedule_job(job)
        flash(f"Đã tạo job '{title}' ({'lên lịch' if run_at_iso else 'chạy ngay'})", "success")
        return redirect(url_for("jobs"))

    # Đánh dấu profile nào có cookies (đã login)
    from poster import _cookie_file
    profiles_list = storage.get_profiles()
    for p in profiles_list:
        p["has_cookies"] = _cookie_file(p["name"]).exists()
    return render_template(
        "compose.html",
        groups=storage.get_groups(),
        profiles=profiles_list,
    )


@app.route("/jobs")
def jobs():
    all_jobs = sorted(storage.get_jobs(), key=lambda j: j.get("created_at", ""), reverse=True)
    return render_template("jobs.html", jobs=all_jobs)


@app.route("/jobs/<job_id>/cancel", methods=["POST"])
def cancel_job(job_id):
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass
    storage.update_job(job_id, {"status": "cancelled"})
    flash("Đã hủy job", "info")
    return redirect(url_for("jobs"))


@app.route("/jobs/<job_id>/delete", methods=["POST"])
def delete_job(job_id):
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass
    storage.remove_job(job_id)
    flash("Đã xóa job", "info")
    return redirect(url_for("jobs"))


@app.route("/jobs/<job_id>/run", methods=["POST"])
def run_now(job_id):
    job = next((j for j in storage.get_jobs() if j["id"] == job_id), None)
    if not job:
        flash("Job không tồn tại", "error")
        return redirect(url_for("jobs"))
    threading.Thread(target=run_post_job, args=[job_id], daemon=True).start()
    flash("Đang chạy job ngay...", "info")
    return redirect(url_for("jobs"))


@app.route("/logs")
def logs():
    return render_template("logs.html", logs=storage.get_logs(500))


@app.route("/api/logs")
def api_logs():
    return jsonify(storage.get_logs(200))


@app.route("/uploads/<path:fname>")
def uploads(fname):
    return send_from_directory(UPLOAD_DIR, fname)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5005"))
    app.run(host="127.0.0.1", port=port, debug=False)
