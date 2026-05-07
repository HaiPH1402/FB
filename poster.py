"""
Module Selenium đăng bài vào group Facebook.
Sử dụng undetected-chromedriver + Chrome profile riêng cho từng account.
"""
import os
import re
import time
import random
import logging
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    ElementClickInterceptedException,
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
PROFILES_DIR = BASE_DIR / "chrome_profiles"
DEBUG_DIR = BASE_DIR / "debug"
COOKIES_DIR = BASE_DIR / "cookies"
DEBUG_DIR.mkdir(exist_ok=True)
COOKIES_DIR.mkdir(exist_ok=True)


def _cookie_file(profile_name: str) -> Path:
    return COOKIES_DIR / f"{profile_name}.json"


def save_cookies(driver, profile_name: str):
    """Lưu toàn bộ cookies hiện tại ra file JSON."""
    import json
    cookies = driver.get_cookies()
    with open(_cookie_file(profile_name), "w", encoding="utf-8") as f:
        json.dump(cookies, f, ensure_ascii=False, indent=2)
    logger.info(f"Đã lưu {len(cookies)} cookies cho profile '{profile_name}'")


def load_cookies(driver, profile_name: str) -> int:
    """Load cookies từ file JSON vào driver. Trả về số cookie đã load."""
    import json
    f = _cookie_file(profile_name)
    if not f.exists():
        return 0
    with open(f, "r", encoding="utf-8") as fp:
        cookies = json.load(fp)
    # Phải vào domain trước rồi mới add cookie được
    driver.get("https://www.facebook.com/")
    time.sleep(2)
    count = 0
    for c in cookies:
        # Một số field selenium không chấp nhận
        c.pop("sameSite", None)
        c.pop("expiry", None)
        if "expires" in c:
            try:
                c["expiry"] = int(c["expires"])
            except Exception:
                pass
            c.pop("expires", None)
        try:
            driver.add_cookie(c)
            count += 1
        except Exception as e:
            logger.debug(f"Skip cookie {c.get('name')}: {e}")
    logger.info(f"Đã load {count}/{len(cookies)} cookies cho profile '{profile_name}'")
    return count


def _save_debug(driver, tag: str) -> str:
    """Lưu screenshot + HTML khi fail. Trả về path screenshot."""
    ts = time.strftime("%Y%m%d_%H%M%S")
    base = DEBUG_DIR / f"{ts}_{tag}"
    png = base.with_suffix(".png")
    html = base.with_suffix(".html")
    try:
        driver.save_screenshot(str(png))
        with open(html, "w", encoding="utf-8") as f:
            f.write(driver.page_source)
        return str(png)
    except Exception as e:
        logger.warning(f"Không lưu được debug: {e}")
        return ""


SPIN_RE = re.compile(r"\{([^{}]+)\}")


def spin_text(text: str) -> str:
    """Xử lý spin syntax {A|B|C} — random 1 lựa chọn cho mỗi nhóm."""
    def _replace(m):
        choices = m.group(1).split("|")
        return random.choice(choices)

    # Lặp đến khi không còn cặp {} nào (hỗ trợ nested)
    prev = None
    while prev != text:
        prev = text
        text = SPIN_RE.sub(_replace, text)
    return text


def _human_delay(a: float = 0.8, b: float = 2.2):
    time.sleep(random.uniform(a, b))


def _human_type(element, text: str):
    """Gõ ký tự với delay ngẫu nhiên để giả lập người."""
    for ch in text:
        element.send_keys(ch)
        time.sleep(random.uniform(0.02, 0.09))


def detect_chrome_major_version() -> Optional[int]:
    """Detect major version của Chrome đang cài để truyền cho undetected-chromedriver."""
    candidates = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]
    for binary in candidates:
        path = shutil.which(binary) if not binary.startswith("/") else (binary if Path(binary).exists() else None)
        if not path:
            continue
        try:
            out = subprocess.check_output([path, "--version"], stderr=subprocess.STDOUT, timeout=5).decode()
            m = re.search(r"\b(\d+)\.\d+\.\d+\.\d+\b", out)
            if m:
                return int(m.group(1))
        except Exception:
            continue
    return None


def _kill_chrome_holding_profile(profile_dir: Path):
    """Kill bất kỳ Chrome nào đang giữ profile dir này (login_helper Chrome còn mở...)."""
    profile_str = str(profile_dir)
    try:
        out = subprocess.check_output(["pgrep", "-af", f"user-data-dir={profile_str}"]).decode()
    except subprocess.CalledProcessError:
        return  # Không có process nào
    killed = []
    for line in out.splitlines():
        try:
            pid = int(line.split()[0])
            # Bỏ qua zygote/renderer/utility — chỉ giết main process
            if "--type=" in line:
                continue
            os.kill(pid, 15)  # SIGTERM trước
            killed.append(pid)
        except Exception:
            pass
    if killed:
        logger.info(f"Đóng {len(killed)} Chrome đang giữ profile: PIDs {killed}")
        time.sleep(3)  # đợi Chrome tự dọn lock
        # Force kill nếu còn
        for pid in killed:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        time.sleep(1)


def _cleanup_stale_locks(profile_dir: Path):
    """Xóa Singleton lock files nếu PID đã chết — tránh Chrome load profile rỗng."""
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_file = profile_dir / lock_name
        if not lock_file.is_symlink() and not lock_file.exists():
            continue
        try:
            target = os.readlink(str(lock_file)) if lock_file.is_symlink() else ""
            pid_match = re.search(r"-(\d+)$", target)
            stale = True
            if pid_match:
                pid = int(pid_match.group(1))
                try:
                    os.kill(pid, 0)
                    stale = False
                except OSError:
                    stale = True
            if stale:
                lock_file.unlink()
                logger.info(f"Đã xóa stale lock: {lock_name}")
        except Exception as e:
            logger.debug(f"Cleanup lock {lock_name}: {e}")


def make_driver(profile_name: str = "default", headless: bool = False):
    """Tạo Chrome driver với profile riêng cho từng account."""
    profile_dir = PROFILES_DIR / profile_name
    profile_dir.mkdir(parents=True, exist_ok=True)
    _kill_chrome_holding_profile(profile_dir)
    _cleanup_stale_locks(profile_dir)

    options = uc.ChromeOptions()
    options.add_argument(f"--user-data-dir={profile_dir}")
    options.add_argument("--lang=vi-VN")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--start-maximized")
    if headless:
        options.add_argument("--headless=new")

    chrome_major = detect_chrome_major_version()
    if chrome_major:
        logger.info(f"Phát hiện Chrome major version: {chrome_major}")

    driver = uc.Chrome(
        options=options,
        use_subprocess=True,
        version_main=chrome_major,  # None = auto, hoặc đúng version Chrome
    )
    driver.set_page_load_timeout(60)
    driver._fb_profile = profile_name  # gắn tên profile để post_to_group dùng
    return driver


def _find_first(driver, selectors: List[tuple], timeout: int = 10):
    """Thử nhiều selector, trả về element đầu tiên tìm được."""
    end = time.time() + timeout
    last_err = None
    while time.time() < end:
        for by, sel in selectors:
            try:
                el = driver.find_element(by, sel)
                if el.is_displayed():
                    return el
            except Exception as e:
                last_err = e
        time.sleep(0.4)
    raise TimeoutException(f"Không tìm thấy element nào trong selectors: {selectors}")


COMPOSE_TEXTS = [
    "Viết bài", "Bạn viết gì", "Bạn đang nghĩ gì",
    "Write something", "What's on your mind", "What are you thinking",
    "Create a public post", "Create post", "Tạo bài viết",
]
POST_TEXTS = ["Đăng", "Post", "Chia sẻ", "Share now"]
PHOTO_TEXTS = ["Ảnh/video", "Photo/video", "Ảnh", "Photo"]


def _xpath_str(s: str) -> str:
    """Escape string cho XPath an toàn với cả ' và "."""
    if "'" not in s:
        return f"'{s}'"
    if '"' not in s:
        return f'"{s}"'
    parts = s.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


def _find_compose_box(driver, timeout: int = 20):
    """Tìm ô 'Viết bài...' trong group. Hỗ trợ nhiều biến thể UI."""
    text_conds = " or ".join([f"contains(., {_xpath_str(t)})" for t in COMPOSE_TEXTS])
    text_conds_span = " or ".join([f"contains(text(), {_xpath_str(t)})" for t in COMPOSE_TEXTS])
    aria_conds = " or ".join([f"contains(@aria-label, {_xpath_str(t)})" for t in COMPOSE_TEXTS])

    selectors = [
        # Button có aria-label (case phổ biến nhất với UI mới — VD aria-label="Write something...")
        (By.XPATH, f"//*[(@role='button' or @role='textbox') and @aria-label and ({aria_conds})]"),
        # Ô input ảo dạng button có inner text
        (By.XPATH, f"//div[@role='button' and ({text_conds})]"),
        (By.XPATH, f"//span[{text_conds_span}]/ancestor::div[@role='button'][1]"),
        # Placeholder dạng div thường
        (By.XPATH, f"//div[({text_conds})][not(ancestor::div[@role='dialog'])]"),
    ]
    return _find_first(driver, selectors, timeout)


def _find_post_dialog_textarea(driver, timeout: int = 20):
    """Tìm textarea trong dialog soạn bài."""
    selectors = [
        # Trong dialog
        (By.CSS_SELECTOR, "div[role='dialog'] div[contenteditable='true'][role='textbox']"),
        (By.CSS_SELECTOR, "div[role='dialog'] div[contenteditable='true']"),
        (By.XPATH, "//div[@role='dialog']//div[@contenteditable='true']"),
        # Một số UI mới không dùng dialog mà mở inline
        (By.CSS_SELECTOR, "div[contenteditable='true'][role='textbox'][aria-label]"),
        (By.CSS_SELECTOR, "div[contenteditable='true'][data-lexical-editor='true']"),
    ]
    return _find_first(driver, selectors, timeout)


def _find_photo_button(driver, timeout: int = 10):
    aria_eq = " or ".join([f"@aria-label={_xpath_str(t)}" for t in PHOTO_TEXTS])
    aria_partial = " or ".join([f"contains(@aria-label, {_xpath_str(t)})" for t in PHOTO_TEXTS])
    selectors = [
        (By.XPATH, f"//div[@role='dialog']//div[{aria_eq}]"),
        (By.XPATH, f"//div[@role='dialog']//*[{aria_partial}]"),
        (By.XPATH, f"//*[{aria_eq}]"),
    ]
    return _find_first(driver, selectors, timeout)


def _find_post_button(driver, timeout: int = 20):
    aria_eq = " or ".join([f"@aria-label={_xpath_str(t)}" for t in POST_TEXTS])
    text_eq = " or ".join([f"text()={_xpath_str(t)}" for t in POST_TEXTS])
    selectors = [
        (By.XPATH, f"//div[@role='dialog']//div[({aria_eq}) and @role='button']"),
        (By.XPATH, f"//div[@role='dialog']//span[{text_eq}]/ancestor::div[@role='button'][1]"),
        (By.XPATH, f"//div[({aria_eq}) and @role='button']"),
        (By.XPATH, f"//span[{text_eq}]/ancestor::div[@role='button'][1]"),
    ]
    return _find_first(driver, selectors, timeout)


def _find_file_input(driver, timeout: int = 10):
    """Input file ẩn trong dialog soạn bài (ưu tiên trong dialog, có accept='image')."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            # Ưu tiên 1: input trong dialog với accept image
            inputs = driver.find_elements(
                By.CSS_SELECTOR,
                "div[role='dialog'] input[type='file']"
            )
            for inp in inputs:
                accept = (inp.get_attribute("accept") or "").lower()
                if "image" in accept or "video" in accept:
                    return inp
            # Ưu tiên 2: bất kỳ input file image trên page
            inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
            for inp in inputs:
                accept = (inp.get_attribute("accept") or "").lower()
                if "image" in accept or "video" in accept:
                    return inp
        except Exception:
            pass
        time.sleep(0.3)
    raise TimeoutException("Không tìm thấy input[type=file]")


def _wait_image_uploaded(driver, expected_count: int, timeout: int = 60) -> int:
    """Đợi cho đến khi thấy >= expected_count ảnh preview trong dialog."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            # Ảnh preview thường là <img> trong dialog (không tính avatar user)
            imgs = driver.find_elements(
                By.CSS_SELECTOR,
                "div[role='dialog'] img[src*='blob:'], "
                "div[role='dialog'] img[src*='scontent'], "
                "div[role='dialog'] [aria-label*='hoto'], "
                "div[role='dialog'] [aria-label*='ảnh']"
            )
            # Filter ảnh có kích thước đáng kể
            visible = [i for i in imgs if i.is_displayed()]
            if len(visible) >= expected_count:
                return len(visible)
        except Exception:
            pass
        time.sleep(0.5)
    return 0


def post_to_group(
    driver,
    group_url: str,
    content: str,
    image_paths: Optional[List[str]] = None,
) -> dict:
    """
    Đăng bài vào 1 group.
    Trả về dict: {"success": bool, "message": str, "group_url": str}
    """
    image_paths = image_paths or []
    result = {"success": False, "message": "", "group_url": group_url}

    try:
        logger.info(f"Mở group: {group_url}")
        driver.get(group_url)
        _human_delay(4, 7)

        # Nếu thấy bị logout, thử reload cookies từ file
        cookies = driver.get_cookies()
        if not any(c["name"] == "c_user" for c in cookies):
            logger.warning("Không thấy session FB — thử reload cookies từ file")
            # profile name lưu trong driver._fb_profile (set bởi make_driver)
            profile = getattr(driver, "_fb_profile", None)
            if profile and load_cookies(driver, profile):
                driver.get(group_url)
                _human_delay(4, 6)

        # Đóng popup login/notification nếu có
        try:
            for sel in ["//div[@aria-label='Đóng']", "//div[@aria-label='Close']"]:
                els = driver.find_elements(By.XPATH, sel)
                for el in els[:2]:
                    if el.is_displayed():
                        try:
                            el.click()
                        except Exception:
                            pass
        except Exception:
            pass

        # Scroll xuống để feed group load đầy đủ
        driver.execute_script("window.scrollTo(0, 200);")
        _human_delay(1, 2)
        driver.execute_script("window.scrollTo(0, 0);")
        _human_delay(1, 2)

        # Click ô soạn bài
        try:
            compose_btn = _find_compose_box(driver, timeout=20)
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", compose_btn)
            _human_delay(0.5, 1.2)
            try:
                compose_btn.click()
            except ElementClickInterceptedException:
                driver.execute_script("arguments[0].click();", compose_btn)
        except TimeoutException:
            png = _save_debug(driver, "compose_not_found")
            result["message"] = (
                "Không tìm thấy ô 'Viết bài'. Kiểm tra: "
                "(1) account đã join group? (2) group có cho member đăng bài không? "
                f"Screenshot debug: {png}"
            )
            return result

        _human_delay(2, 3.5)

        # Gõ nội dung
        try:
            textarea = _find_post_dialog_textarea(driver, timeout=20)
            try:
                textarea.click()
            except Exception:
                driver.execute_script("arguments[0].click();", textarea)
            _human_delay(0.5, 1.0)
            _human_type(textarea, content)
            _human_delay(0.5, 1.2)
        except TimeoutException:
            png = _save_debug(driver, "dialog_not_found")
            result["message"] = f"Không mở được dialog soạn bài. Screenshot: {png}"
            return result

        # Upload ảnh nếu có
        if image_paths:
            abs_paths = [str(Path(p).resolve()) for p in image_paths if Path(p).exists()]
            if not abs_paths:
                logger.warning("Image paths không tồn tại, bỏ qua upload")
            else:
                # Click nút Photo/video để hiện file input
                try:
                    photo_btn = _find_photo_button(driver, timeout=8)
                    try:
                        photo_btn.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", photo_btn)
                    _human_delay(1.5, 2.5)
                except TimeoutException:
                    logger.warning("Không thấy nút ảnh, thử upload trực tiếp qua input file")

                # Tìm input file và send paths
                try:
                    file_input = _find_file_input(driver, timeout=10)
                    logger.info(f"Upload {len(abs_paths)} ảnh: {[Path(p).name for p in abs_paths]}")
                    # Send từng dòng cho multi file
                    file_input.send_keys("\n".join(abs_paths))
                    # Đợi preview ảnh xuất hiện trong dialog
                    found = _wait_image_uploaded(driver, expected_count=1, timeout=45)
                    if found:
                        logger.info(f"Đã thấy {found} ảnh preview trong dialog")
                        _save_debug(driver, "after_upload")
                        # Đợi thêm để FB upload xong lên server (nút Post sẽ enable)
                        _human_delay(3, 5)
                    else:
                        png = _save_debug(driver, "upload_no_preview")
                        result["message"] = f"Upload ảnh không thấy preview. Screenshot: {png}"
                        return result
                except TimeoutException:
                    png = _save_debug(driver, "upload_input_not_found")
                    result["message"] = f"Không tìm thấy input file. Screenshot: {png}"
                    return result

        # Click Đăng
        try:
            post_btn = _find_post_button(driver, timeout=20)
            # Đợi nút active (nếu có ảnh thì đợi lâu hơn vì ảnh phải upload xong)
            wait_iters = 120 if image_paths else 30
            for _ in range(wait_iters):
                aria_disabled = post_btn.get_attribute("aria-disabled")
                if aria_disabled != "true":
                    break
                time.sleep(0.5)
            try:
                post_btn.click()
            except ElementClickInterceptedException:
                driver.execute_script("arguments[0].click();", post_btn)
            _human_delay(5, 8)
            # Lưu screenshot sau khi đăng để xác nhận
            _save_debug(driver, "after_post_click")
            result["success"] = True
            result["message"] = "Đăng thành công"
            return result
        except TimeoutException:
            png = _save_debug(driver, "post_btn_not_found")
            result["message"] = f"Không tìm thấy nút Đăng. Screenshot: {png}"
            return result

    except Exception as e:
        logger.exception("Lỗi không xác định khi đăng")
        png = _save_debug(driver, "exception")
        result["message"] = f"Exception: {e}. Screenshot: {png}"
        return result


def post_to_many_groups(
    profile_name: str,
    group_urls: List[str],
    content: str,
    image_paths: Optional[List[str]] = None,
    delay_between: tuple = (60, 180),
    headless: bool = False,
    spin: bool = False,
    on_result=None,
) -> List[dict]:
    """
    Đăng bài vào nhiều group bằng 1 profile.
    delay_between: tuple (min, max) giây nghỉ giữa các group, để tránh spam.
    spin: nếu True, mỗi group sẽ random 1 phiên bản từ syntax {A|B|C}.
    on_result: callback nhận từng dict kết quả (để log realtime).
    """
    results = []
    driver = None
    try:
        driver = make_driver(profile_name=profile_name, headless=headless)
        # Load cookies từ JSON ngay từ đầu (fix vụ FB invalidate session khi đóng Chrome)
        if _cookie_file(profile_name).exists():
            try:
                load_cookies(driver, profile_name)
            except Exception as e:
                logger.warning(f"Load cookies lỗi: {e}")
        for idx, url in enumerate(group_urls):
            this_content = spin_text(content) if spin else content
            res = post_to_group(driver, url, this_content, image_paths)
            res["content_used"] = this_content
            results.append(res)
            if on_result:
                try:
                    on_result(res)
                except Exception:
                    logger.exception("on_result callback lỗi")

            if idx < len(group_urls) - 1:
                wait = random.uniform(*delay_between)
                logger.info(f"Nghỉ {wait:.0f}s trước group tiếp theo")
                time.sleep(wait)
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
    return results
