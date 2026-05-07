"""
Login helper - dùng Chrome subprocess THẬT (không qua selenium) để login,
sau khi Chrome đóng thì đọc cookies trực tiếp từ SQLite + decrypt + lưu JSON.

Cách dùng:  python login_helper.py "Phạm Hải"

Lý do tiếp cận này: undetected-chromedriver WIPE session cookies (c_user, xs)
khi mở profile. Phải dùng Chrome bình thường để login + lưu cookies ngoài profile.
"""
import sys
import time
import json
import shutil
import sqlite3
import subprocess
import logging
from pathlib import Path
from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).parent
PROFILES_DIR = BASE_DIR / "chrome_profiles"
COOKIES_DIR = BASE_DIR / "cookies"
COOKIES_DIR.mkdir(exist_ok=True)


def find_chrome() -> str:
    for binary in ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]:
        p = shutil.which(binary)
        if p:
            return p
    raise RuntimeError("Không tìm thấy Chrome")


def _get_chrome_key():
    """Lấy key encryption từ keyring; fallback 'peanuts'."""
    try:
        import secretstorage
        bus = secretstorage.dbus_init()
        collection = secretstorage.get_default_collection(bus)
        if collection.is_locked():
            collection.unlock()
        for item in collection.get_all_items():
            if item.get_label() == "Chrome Safe Storage":
                return item.get_secret()
    except Exception as e:
        logging.warning(f"secretstorage failed: {e}")
    return b"peanuts"


def _decrypt(encrypted: bytes, derived_key: bytes) -> str:
    if encrypted[:3] in (b"v10", b"v11"):
        encrypted = encrypted[3:]
    iv = b" " * 16
    cipher = AES.new(derived_key, AES.MODE_CBC, iv)
    decrypted = cipher.decrypt(encrypted)
    pad = decrypted[-1]
    decrypted = decrypted[:-pad]
    # Chrome >= v124 thêm 32 bytes SHA256 hash prefix
    if len(decrypted) > 32:
        rest = decrypted[32:].decode("utf-8", errors="replace")
        if all(0x20 <= ord(c) < 0x7f for c in rest):
            return rest
    return decrypted.decode("utf-8", errors="replace")


def read_fb_cookies(profile_dir: Path):
    """Đọc + decrypt cookies Facebook từ SQLite của profile."""
    cookies_db = profile_dir / "Default" / "Cookies"
    if not cookies_db.exists():
        return []
    key = _get_chrome_key()
    derived = PBKDF2(key, b"saltysalt", 16, count=1)
    conn = sqlite3.connect(str(cookies_db))
    cur = conn.cursor()
    cur.execute(
        "SELECT name, host_key, path, expires_utc, is_secure, encrypted_value "
        "FROM cookies WHERE host_key LIKE '%facebook%'"
    )
    out = []
    for name, host, path, exp, sec, enc in cur.fetchall():
        try:
            val = _decrypt(enc, derived)
        except Exception as e:
            logging.warning(f"Decrypt {name} failed: {e}")
            continue
        out.append({
            "name": name, "value": val, "domain": host, "path": path,
            "secure": bool(sec),
            "expiry": (exp // 1000000 - 11644473600) if exp else None,
        })
    conn.close()
    return out


def fix_crashed_profile(profile_dir: Path):
    """Sửa Preferences nếu Chrome đã được đánh dấu là crashed lần trước."""
    pref_file = profile_dir / "Default" / "Preferences"
    if not pref_file.exists():
        return
    try:
        data = json.loads(pref_file.read_text(encoding="utf-8"))
        changed = False
        if "profile" in data:
            if data["profile"].get("exit_type") != "Normal":
                data["profile"]["exit_type"] = "Normal"
                changed = True
            if data["profile"].get("exited_cleanly") is not True:
                data["profile"]["exited_cleanly"] = True
                changed = True
        # Đừng restore session cũ (group URL) — luôn mở tab mới
        data.setdefault("session", {})["restore_on_startup"] = 5
        if changed:
            pref_file.write_text(json.dumps(data), encoding="utf-8")
            print(f"   ✅ Đã sửa flag crashed trong {pref_file.name}")
    except Exception as e:
        print(f"   ⚠️ Không sửa được Preferences: {e}")


def main():
    profile = sys.argv[1] if len(sys.argv) > 1 else "default"
    profile_dir = PROFILES_DIR / profile
    profile_dir.mkdir(parents=True, exist_ok=True)

    fix_crashed_profile(profile_dir)
    # Xóa stale locks
    import os, re
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_file = profile_dir / lock_name
        if lock_file.is_symlink() or lock_file.exists():
            try:
                target = os.readlink(str(lock_file)) if lock_file.is_symlink() else ""
                m = re.search(r"-(\d+)$", target)
                stale = True
                if m:
                    try:
                        os.kill(int(m.group(1)), 0)
                        stale = False
                    except OSError:
                        pass
                if stale:
                    lock_file.unlink()
                    print(f"   Đã xóa stale lock: {lock_name}")
            except Exception:
                pass

    chrome_bin = find_chrome()
    print(f"==> Mở Chrome (binary {chrome_bin}) với profile: {profile}")
    print("="*60)
    print("👉 LOGIN FACEBOOK TRONG CỬA SỔ CHROME VỪA MỞ")
    print("   - Nhập email/password")
    print("   - Hoàn thành captcha/2FA nếu có")
    print("   - SAU KHI ĐÃ LOGIN XONG, ĐÓNG CHROME (bấm X cửa sổ)")
    print("   - Script sẽ tự đọc cookies sau khi bạn đóng")
    print("="*60)

    # Mở Chrome như bình thường (không qua selenium)
    proc = subprocess.Popen([
        chrome_bin,
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://www.facebook.com/",
    ])

    print(f"\n==> Chrome đang chạy (PID {proc.pid}). Chờ bạn đóng...")
    proc.wait()
    print("==> Chrome đã đóng. Đọc cookies từ SQLite...")
    time.sleep(2)  # đợi Chrome flush

    try:
        cookies = read_fb_cookies(profile_dir)
    except Exception as e:
        print(f"❌ Đọc cookies lỗi: {e}")
        print("   Cần cài: pip install browser-cookie3")
        return

    print(f"   Tổng {len(cookies)} cookies facebook.com")
    names = sorted([c["name"] for c in cookies])
    print(f"   Names: {names}")

    if "c_user" not in names:
        print("\n❌ KHÔNG có c_user — bạn chưa đăng nhập đúng cách trong Chrome.")
        print("   Mở Chrome lại, đăng nhập, đảm bảo thấy News Feed của mình rồi đóng.")
        return

    out_file = COOKIES_DIR / f"{profile}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(cookies, f, ensure_ascii=False, indent=2)
    print(f"\n✅ Đã lưu {out_file}")
    print("   Bây giờ chạy lại test_post.py")


if __name__ == "__main__":
    main()
