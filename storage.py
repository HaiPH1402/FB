"""JSON file storage cho groups, jobs, logs."""
import json
import threading
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

GROUPS_FILE = DATA_DIR / "groups.json"
JOBS_FILE = DATA_DIR / "jobs.json"
LOGS_FILE = DATA_DIR / "logs.json"
PROFILES_FILE = DATA_DIR / "profiles.json"

_lock = threading.Lock()


def _read(path: Path, default):
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return default


def _write(path: Path, data):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


# ---------------- Groups ----------------
def get_groups():
    return _read(GROUPS_FILE, [])


def save_groups(groups):
    with _lock:
        _write(GROUPS_FILE, groups)


def add_group(url: str, name: str = ""):
    groups = get_groups()
    if any(g["url"] == url for g in groups):
        return False
    groups.append({"url": url, "name": name or url, "added_at": datetime.now().isoformat()})
    save_groups(groups)
    return True


def remove_group(url: str):
    groups = [g for g in get_groups() if g["url"] != url]
    save_groups(groups)


# ---------------- Profiles (FB accounts) ----------------
def get_profiles():
    return _read(PROFILES_FILE, [{"name": "default", "note": "Profile mặc định"}])


def save_profiles(profiles):
    with _lock:
        _write(PROFILES_FILE, profiles)


def add_profile(name: str, note: str = ""):
    profiles = get_profiles()
    if any(p["name"] == name for p in profiles):
        return False
    profiles.append({"name": name, "note": note})
    save_profiles(profiles)
    return True


def remove_profile(name: str):
    profiles = [p for p in get_profiles() if p["name"] != name]
    save_profiles(profiles)


# ---------------- Jobs (scheduled posts) ----------------
def get_jobs():
    return _read(JOBS_FILE, [])


def save_jobs(jobs):
    with _lock:
        _write(JOBS_FILE, jobs)


def add_job(job: dict):
    jobs = get_jobs()
    jobs.append(job)
    save_jobs(jobs)


def update_job(job_id: str, patch: dict):
    jobs = get_jobs()
    for j in jobs:
        if j["id"] == job_id:
            j.update(patch)
            break
    save_jobs(jobs)


def remove_job(job_id: str):
    jobs = [j for j in get_jobs() if j["id"] != job_id]
    save_jobs(jobs)


# ---------------- Logs ----------------
def get_logs(limit: int = 200):
    logs = _read(LOGS_FILE, [])
    return logs[-limit:][::-1]


def add_log(entry: dict):
    with _lock:
        logs = _read(LOGS_FILE, [])
        entry.setdefault("time", datetime.now().isoformat())
        logs.append(entry)
        # Giữ tối đa 2000 log
        if len(logs) > 2000:
            logs = logs[-2000:]
        _write(LOGS_FILE, logs)


def clear_logs():
    save_jobs  # noqa
    with _lock:
        _write(LOGS_FILE, [])
