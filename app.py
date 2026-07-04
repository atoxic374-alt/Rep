import time
import random
import os
import sys
import threading
import queue
import json
import base64

# =============================================
# Fix LD_LIBRARY_PATH BEFORE importing Playwright
# Playwright's headless shell needs system libs
# that Nix doesn't automatically put in LD_LIBRARY_PATH
# =============================================
def _build_library_path():
    parts = []

    # Existing Replit Python lib path
    existing = os.environ.get('REPLIT_PYTHON_LD_LIBRARY_PATH', '')
    if existing:
        parts.extend(existing.split(':'))

    # Manually discovered Nix store lib paths
    extra = [
        '/nix/store/gpb87pb8s826aggy1s3f352alp40dkj8-nspr-4.36/lib',
        '/nix/store/2jsrwgic869zynqljiqa4g7dqzpwm2yd-nss-3.101.2/lib64',
        '/nix/store/2jsrwgic869zynqljiqa4g7dqzpwm2yd-nss-3.101.2/lib',
    ]
    parts.extend(extra)

    # Convert HOST_PATH /bin entries → /lib entries (covers glib, gtk, etc.)
    host_path = os.environ.get('HOST_PATH', '')
    for entry in host_path.split(':'):
        if entry.endswith('/bin'):
            lib = entry[:-4] + '/lib'
            if lib not in parts:
                parts.append(lib)
        elif entry.endswith('/bin64'):
            lib = entry[:-6] + '/lib64'
            if lib not in parts:
                parts.append(lib)

    current_ld = os.environ.get('LD_LIBRARY_PATH', '')
    if current_ld:
        for p in current_ld.split(':'):
            if p and p not in parts:
                parts.append(p)

    return ':'.join(filter(None, parts))


_ld = _build_library_path()
os.environ['LD_LIBRARY_PATH'] = _ld

from flask import Flask, render_template, request, Response, jsonify
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

app = Flask(__name__)

USER_DATA_DIR = os.path.join(os.getcwd(), "tiktok_profile")

# System Chromium installed via Nix — bypasses headless-shell library issues
CHROMIUM_PATH = "/nix/store/qa9cnw4v5xkxyip6mb9kxqfq1z4x2dx1-chromium-138.0.7204.100/bin/chromium"

# ─── Global state ──────────────────────────────────────────────────────────────
state = {
    'running': False,
    'status': 'idle',
    'removed_count': 0,
    'logs': [],
    'screenshot': None,
    'qr_code': None,       # cropped QR code image
    'username': '',
}

log_queue = queue.Queue()
login_event = threading.Event()
credentials_event = threading.Event()
captcha_event = threading.Event()          # set when user finishes solving captcha
credentials_data = {'email': '', 'password': ''}

# Global page reference so Flask routes can send input to the browser
_current_page = None
_browser_lock  = threading.Lock()   # serialize all Playwright calls from Flask threads
BROWSER_W = 1366
BROWSER_H = 768

# Captcha CSS/element selectors TikTok uses
CAPTCHA_SELECTORS = [
    '.captcha_verify_container',
    '#captcha-verify-image',
    '.secsdk-captcha-drag-icon',
    '[class*="captcha"]',
    '[id*="captcha"]',
    '.verify-wrap',
    '[class*="verify"]',
]


def add_log(msg, level='info'):
    entry = {'message': msg, 'level': level, 'time': time.time()}
    state['logs'].append(entry)
    log_queue.put(json.dumps(entry))


def take_screenshot(page):
    try:
        data = page.screenshot(type='jpeg', quality=65)
        state['screenshot'] = base64.b64encode(data).decode('utf-8')
    except Exception:
        pass


def _extract_qr_code(page):
    """Try to crop the QR code element and store it as a clear standalone image."""
    qr_element_selectors = [
        "canvas",
        "img[src*='qrcode']",
        "img[alt*='QR']",
        "img[alt*='qr']",
        "[data-e2e='qrcode-image']",
        ".qrcode-image",
        "img[src*='login']",
    ]
    for sel in qr_element_selectors:
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=1500):
                # Take screenshot of just the QR element with padding
                box = el.bounding_box()
                if box and box['width'] > 50:
                    data = page.screenshot(
                        type='png',
                        clip={
                            'x': max(0, box['x'] - 20),
                            'y': max(0, box['y'] - 20),
                            'width': box['width'] + 40,
                            'height': box['height'] + 40,
                        },
                    )
                    state['qr_code'] = base64.b64encode(data).decode('utf-8')
                    return
        except Exception:
            continue
    # Fallback: crop center of page screenshot (where QR usually is)
    try:
        data = page.screenshot(
            type='png',
            clip={'x': 280, 'y': 180, 'width': 700, 'height': 400},
        )
        state['qr_code'] = base64.b64encode(data).decode('utf-8')
    except Exception:
        pass


def random_delay(min_sec=0.5, max_sec=1.2):
    time.sleep(random.uniform(min_sec, max_sec))


def is_captcha_present(page):
    """Check if TikTok captcha is currently visible on the page."""
    # Check URL first (fast)
    url = page.url
    if any(k in url for k in ['captcha', 'verify', 'challenge']):
        return True
    # Check DOM elements
    for sel in CAPTCHA_SELECTORS:
        try:
            if page.locator(sel).first.is_visible(timeout=500):
                return True
        except Exception:
            pass
    return False


def handle_captcha(page):
    """
    If captcha is detected: pause automation, set status='captcha',
    stream fast screenshots, wait for user to solve & confirm.
    Returns True if captcha was handled, False if no captcha found.
    """
    if not is_captcha_present(page):
        return False

    add_log("🔒 تم اكتشاف اختبار Captcha — يرجى حله يدوياً.", 'warning')
    add_log("💡 استخدم أدوات التحكم في صورة المتصفح (سحب/نقر) ثم اضغط '✅ تم الحل'.", 'warning')
    prev_status = state['status']
    state['status'] = 'captcha'
    captcha_event.clear()

    # Fast screenshot loop while waiting
    import threading as _th
    _stop = _th.Event()

    def _fast_ss():
        while not _stop.wait(timeout=0.8):
            if captcha_event.is_set():
                break
            try:
                take_screenshot(page)
            except Exception:
                break

    _th.Thread(target=_fast_ss, daemon=True).start()

    # Wait up to 5 min for user
    captcha_event.wait(timeout=300)
    _stop.set()

    state['status'] = prev_status
    take_screenshot(page)
    add_log("▶️ استُؤنف التشغيل التلقائي بعد حل الكابتشا.", 'success')
    return True


def human_type(page, selector, text):
    """Type text character by character with random delays — looks human to TikTok."""
    el = page.locator(selector).first
    el.click()
    time.sleep(random.uniform(0.3, 0.7))
    for char in text:
        page.keyboard.type(char)
        time.sleep(random.uniform(0.05, 0.18))


def human_move_and_click(page, selector):
    """Move mouse naturally to element then click."""
    el = page.locator(selector).first
    box = el.bounding_box()
    if box:
        # Move in steps to simulate human cursor
        target_x = box['x'] + box['width'] / 2 + random.uniform(-5, 5)
        target_y = box['y'] + box['height'] / 2 + random.uniform(-3, 3)
        page.mouse.move(target_x, target_y, steps=random.randint(8, 20))
        time.sleep(random.uniform(0.1, 0.3))
    el.click()


# ─── Core automation (runs in background thread) ───────────────────────────────
def run_automation(username):
    state['running'] = True
    state['removed_count'] = 0
    state['status'] = 'starting'
    login_event.clear()

    try:
        with sync_playwright() as p:
            add_log("🚀 جاري فتح المتصفح...")

            if not os.path.exists(USER_DATA_DIR):
                os.makedirs(USER_DATA_DIR)

            # Remove stale SingletonLock that blocks relaunch
            for lock_file in ['SingletonLock', 'SingletonCookie', 'SingletonSocket']:
                lock_path = os.path.join(USER_DATA_DIR, lock_file)
                if os.path.exists(lock_path):
                    try:
                        os.remove(lock_path)
                    except Exception:
                        pass

            # Launch with persistent context so sessions are saved
            browser_args = [
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--disable-blink-features=AutomationControlled',
                '--disable-infobars',
                '--disable-extensions',
                '--disable-plugins',
                '--disable-web-security',
                '--window-size=1366,768',
                '--start-maximized',
                '--disable-features=IsolateOrigins,site-per-process',
            ]

            try:
                context = p.chromium.launch_persistent_context(
                    USER_DATA_DIR,
                    executable_path=CHROMIUM_PATH,
                    headless=True,
                    args=browser_args,
                    viewport={'width': 1366, 'height': 768},
                    locale='en-US',
                    timezone_id='America/New_York',
                    user_agent=(
                        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/124.0.0.0 Safari/537.36'
                    ),
                )
            except Exception as e:
                add_log(f"❌ فشل تشغيل المتصفح: {e}", 'error')
                add_log("💡 تحقق من تثبيت Playwright Chromium بشكل صحيح.", 'warning')
                state['status'] = 'error'
                return

            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15000)
            global _current_page
            _current_page = page

            # Apply stealth — hides navigator.webdriver, plugins, canvas fingerprint, etc.
            try:
                Stealth().apply_stealth_sync(page)
                add_log("🛡️ وضع التخفي مفعّل (stealth mode)", 'info')
            except Exception as e:
                add_log(f"⚠️ تعذّر تفعيل Stealth: {e}", 'warning')

            # ── Step 1: Check login status ────────────────────────────────────
            add_log("🌐 فتح TikTok والتحقق من تسجيل الدخول...")
            try:
                page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(3000)
            except Exception:
                add_log("⚠️ التحميل بطيء، المتابعة...", 'warning')

            take_screenshot(page)

            is_logged_in = False
            try:
                page.wait_for_selector("[data-e2e='profile-icon']", timeout=6000)
                is_logged_in = True
            except Exception:
                pass

            if is_logged_in:
                add_log("✅ أنت مسجّل الدخول! المتابعة تلقائيًا...", 'success')
            else:
                # ── Not logged in: show login page and wait ───────────────
                add_log("⚠️ لم يتم اكتشاف تسجيل دخول.", 'warning')
                add_log("📱 جارٍ فتح صفحة تسجيل الدخول... انتظر الصورة.", 'info')
                state['status'] = 'waiting_login'

                try:
                    page.goto(
                        "https://www.tiktok.com/login",
                        wait_until="domcontentloaded",
                        timeout=20000,
                    )
                    page.wait_for_timeout(3000)
                except Exception:
                    pass

                take_screenshot(page)
                add_log("🔑 اختر طريقة تسجيل الدخول في الصفحة.", 'warning')

                # ── Wait for user action: QR confirm OR email/password ────
                import threading as _th

                # Auto-click "Use QR code" to show it immediately (background)
                def _try_show_qr():
                    qr_selectors = [
                        "text=Use QR code",
                        "[data-e2e='qrcode-login-button']",
                        "div:has-text('Use QR code')",
                        "span:has-text('Use QR code')",
                    ]
                    for sel in qr_selectors:
                        try:
                            elem = page.locator(sel).first
                            if elem.is_visible(timeout=2000):
                                elem.click()
                                page.wait_for_timeout(1500)
                                add_log("📷 ظهر QR Code — يمكنك مسحه أو استخدام الإيميل/الباسورد أدناه.", 'success')
                                take_screenshot(page)
                                _extract_qr_code(page)
                                return
                        except Exception:
                            continue

                _th.Thread(target=_try_show_qr, daemon=True).start()
                page.wait_for_timeout(3000)
                take_screenshot(page)
                _extract_qr_code(page)

                # QR refresh loop
                _stop_qr_refresh = _th.Event()
                def _qr_refresh_loop():
                    while not _stop_qr_refresh.wait(timeout=20):
                        if login_event.is_set() or credentials_event.is_set():
                            break
                        try:
                            take_screenshot(page)
                            _extract_qr_code(page)
                        except Exception:
                            break
                _qr_thread = _th.Thread(target=_qr_refresh_loop, daemon=True)
                _qr_thread.start()

                add_log("📲 امسح الـ QR أو أدخل الإيميل والباسورد أدناه.", 'warning')

                # Wait for EITHER QR confirm or credentials (5 min)
                credentials_event.clear()
                while True:
                    if login_event.wait(timeout=1):
                        break
                    if credentials_event.wait(timeout=0):
                        break
                    if not state['running']:
                        break
                    # check total timeout via a counter
                    if not hasattr(_try_show_qr, '_waited'):
                        _try_show_qr._waited = 0
                    _try_show_qr._waited += 1
                    if _try_show_qr._waited > 300:
                        break

                _stop_qr_refresh.set()

                # ── Email/password path ───────────────────────────────────
                if credentials_event.is_set() and not login_event.is_set():
                    email = credentials_data.get('email', '')
                    password = credentials_data.get('password', '')
                    add_log(f"🔑 جاري تسجيل الدخول بالإيميل: {email[:3]}***", 'info')

                    try:
                        # Navigate to email login
                        page.goto("https://www.tiktok.com/login/phone-or-email/email",
                                  wait_until="domcontentloaded", timeout=20000)
                        page.wait_for_timeout(3000)
                        take_screenshot(page)

                        # Scroll page slightly — looks human
                        page.mouse.wheel(0, random.randint(80, 200))
                        time.sleep(random.uniform(0.5, 1.2))

                        # Fill identifier (phone / email / username) — human typing
                        id_selectors = [
                            "input[name='username']",
                            "input[placeholder*='Email']",
                            "input[placeholder*='email']",
                            "input[placeholder*='phone']",
                            "input[placeholder*='Phone']",
                            "input[type='text']",
                        ]
                        filled_email = False
                        for sel in id_selectors:
                            try:
                                el = page.locator(sel).first
                                if el.is_visible(timeout=2000):
                                    human_type(page, sel, email)
                                    add_log("✅ تم إدخال المعرّف.", 'success')
                                    filled_email = True
                                    break
                            except Exception:
                                continue

                        if not filled_email:
                            add_log("❌ لم يتم إيجاد حقل المعرّف.", 'error')
                            state['status'] = 'error'
                            context.close()
                            return

                        time.sleep(random.uniform(0.6, 1.4))

                        # Fill password — human typing
                        pw_selectors = [
                            "input[type='password']",
                            "input[placeholder*='Password']",
                            "input[placeholder*='password']",
                        ]
                        filled_pw = False
                        for sel in pw_selectors:
                            try:
                                el = page.locator(sel).first
                                if el.is_visible(timeout=2000):
                                    human_type(page, sel, password)
                                    add_log("✅ تم إدخال الباسورد.", 'success')
                                    filled_pw = True
                                    break
                            except Exception:
                                continue

                        if not filled_pw:
                            add_log("❌ لم يتم إيجاد حقل الباسورد.", 'error')
                            state['status'] = 'error'
                            context.close()
                            return

                        time.sleep(random.uniform(0.8, 1.5))
                        take_screenshot(page)

                        # Click login — human mouse movement
                        login_btn_selectors = [
                            "button[data-e2e='login-button']",
                            "button:has-text('Log in')",
                            "button[type='submit']",
                            "form button",
                        ]
                        for sel in login_btn_selectors:
                            try:
                                el = page.locator(sel).first
                                if el.is_visible(timeout=2000):
                                    human_move_and_click(page, sel)
                                    add_log("🚀 تم الضغط على زر تسجيل الدخول...", 'info')
                                    break
                            except Exception:
                                continue

                        add_log("⏳ جاري المراقبة بعد الضغط على تسجيل الدخول...", 'info')

                        # ── Watch loop: fast screenshots + captcha detection ──
                        # Runs for up to 30s, detects captcha OR login success
                        import threading as _th2
                        _watch_stop = _th2.Event()
                        _watch_captcha_found = [False]

                        def _watch_loop():
                            for _ in range(60):           # 60 × 0.5s = 30s max
                                if _watch_stop.is_set():
                                    break
                                try:
                                    take_screenshot(page)
                                except Exception:
                                    break
                                if is_captcha_present(page):
                                    _watch_captcha_found[0] = True
                                    _watch_stop.set()
                                    break
                                # Check login success
                                try:
                                    if page.locator("[data-e2e='profile-icon']").first.is_visible(timeout=200):
                                        _watch_stop.set()
                                        break
                                except Exception:
                                    pass
                                time.sleep(0.5)

                        _wt = _th2.Thread(target=_watch_loop, daemon=True)
                        _wt.start()
                        _wt.join(timeout=32)
                        _watch_stop.set()

                        take_screenshot(page)

                        # If captcha found → pause, give user control, wait
                        if _watch_captcha_found[0] or is_captcha_present(page):
                            add_log("🔒 ظهر اختبار Captcha! حل الاختبار في الصورة أدناه ثم اضغط '✅ تم الحل'.", 'warning')
                            prev_st = state['status']
                            state['status'] = 'captcha'
                            captcha_event.clear()

                            # Keep updating screenshot while user solves
                            _cap_stop = _th2.Event()
                            def _cap_ss():
                                while not _cap_stop.wait(timeout=0.9):
                                    if captcha_event.is_set():
                                        break
                                    try:
                                        take_screenshot(page)
                                    except Exception:
                                        break
                            _th2.Thread(target=_cap_ss, daemon=True).start()

                            captcha_event.wait(timeout=300)
                            _cap_stop.set()
                            state['status'] = prev_st
                            take_screenshot(page)
                            add_log("▶️ تم حل الكابتشا — جاري الاستمرار...", 'success')

                    except Exception as e:
                        add_log(f"❌ خطأ في تسجيل الدخول بالإيميل: {e}", 'error')
                        state['status'] = 'error'
                        context.close()
                        return

                elif not login_event.is_set():
                    add_log("❌ انتهت مهلة الانتظار (5 دقائق).", 'error')
                    state['status'] = 'error'
                    context.close()
                    return

                # Verify login succeeded
                page.wait_for_timeout(3000)
                take_screenshot(page)
                try:
                    page.wait_for_selector("[data-e2e='profile-icon']", timeout=8000)
                    add_log("✅ تم التحقق من تسجيل الدخول بنجاح!", 'success')
                except Exception:
                    add_log("⚠️ لم يتم التحقق من الدخول — سنحاول المتابعة على أي حال...", 'warning')

            state['status'] = 'automating'

            # ── Step 2: Navigate to profile ────────────────────────────────────
            profile_url = f"https://www.tiktok.com/@{username}"
            add_log(f"📋 الانتقال إلى الملف الشخصي: @{username}")
            try:
                page.goto(profile_url, wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(3000)
                take_screenshot(page)
            except Exception:
                add_log("⚠️ تحميل الملف بطيء، المتابعة...", 'warning')

            # ── Step 3: Find Reposts tab ────────────────────────────────────────
            add_log("🔍 البحث عن تبويب الريبوستات...")
            page.wait_for_timeout(2000)

            tab_selectors = [
                "text=Reposts",
                "text=Repost",
                "text=Postingan ulang",
                "[data-e2e='repost-tab']",
                "[data-e2e='profile-repost-tab']",
                "[data-e2e='user-reposted-tab']",
                "p:has-text('Reposts')",
                "span:has-text('Reposts')",
                "p:has-text('Postingan ulang')",
            ]

            found_tab = False
            for selector in tab_selectors:
                try:
                    elem = page.locator(selector).first
                    if elem.is_visible(timeout=2000):
                        elem.click()
                        add_log(f"✅ تم إيجاد تبويب الريبوستات!", 'success')
                        found_tab = True
                        page.wait_for_timeout(2000)
                        take_screenshot(page)
                        break
                except Exception:
                    continue

            if not found_tab:
                add_log("⚠️ لم يُعثر على تبويب الريبوستات. ربما لا يوجد ريبوستات أو تغيّر تصميم TikTok.", 'warning')
                take_screenshot(page)

            # ── Step 4: Open first video ────────────────────────────────────────
            add_log("🎬 فتح أول فيديو في الريبوستات...")
            if "/video/" not in page.url:
                try:
                    first_video = page.locator("[data-e2e='user-post-item']").first
                    first_video.wait_for(state="visible", timeout=6000)
                    first_video.click()
                    page.wait_for_timeout(3000)
                    take_screenshot(page)
                except Exception:
                    add_log("⚠️ لم يُعثر على فيديوهات. ربما لا يوجد ريبوستات!", 'warning')
                    state['status'] = 'done'
                    add_log(f"🎉 اكتملت العملية. إجمالي المحذوف: {state['removed_count']}", 'success')
                    context.close()
                    return

            # ── Step 5: Main deletion loop ──────────────────────────────────────
            add_log("🗑️ بدء عملية الحذف التلقائي للريبوستات...", 'success')

            # SVG path of the yellow "Reposted" button (same as original script)
            svg_path = (
                "M27.9 21.82 24.4 27.3a1.35 1.35 0 0 1-2.14.17l-2.3-2.57a.54.54 "
                "0 0 1 .03-.76l1.2-1.08c.23-.2.57-.18.77.04l1.12 1.38 2.56-4.12c"
                ".16-.25.5-.32.75-.16l1.36.87c.25.16.32.5.16.75Z"
            )
            yellow_btn_selector = f"svg:has(path[d='{svg_path}'])"

            consecutive_errors = 0
            max_errors = 5
            screenshot_counter = 0

            while True:
                if not state['running']:
                    add_log("🛑 تم طلب الإيقاف من المستخدم.", 'warning')
                    break

                try:
                    yellow_btn = page.locator(yellow_btn_selector).first
                    if yellow_btn.is_visible(timeout=1200):
                        yellow_btn.click(force=True)
                        try:
                            yellow_btn.wait_for(state="hidden", timeout=1500)
                        except Exception:
                            yellow_btn.click(force=True)
                            page.wait_for_timeout(500)

                        state['removed_count'] += 1
                        add_log(f"✅ تم حذف الريبوست رقم {state['removed_count']}", 'success')
                        random_delay(0.6, 1.2)
                    else:
                        add_log("⏭️ لا يوجد زر ريبوست أصفر، الانتقال للتالي...")

                    page.keyboard.press("ArrowDown")
                    page.wait_for_timeout(900)
                    consecutive_errors = 0

                    screenshot_counter += 1
                    if screenshot_counter % 5 == 0:
                        take_screenshot(page)
                        # Check for captcha every 5 videos
                        handle_captcha(page)

                except Exception as e:
                    err_str = str(e)
                    if "Target page, context or browser has been closed" in err_str:
                        add_log("🔴 المتصفح أُغلق.", 'error')
                        break

                    consecutive_errors += 1
                    add_log(f"⚠️ توقف مؤقت ({consecutive_errors}/{max_errors})...", 'warning')
                    try:
                        page.keyboard.press("ArrowDown")
                        page.wait_for_timeout(2000)
                    except Exception:
                        break

                    if consecutive_errors >= max_errors:
                        add_log("🏁 انتهت القائمة أو لا توجد ريبوستات أخرى.", 'success')
                        break

            take_screenshot(page)
            context.close()

    except Exception as e:
        add_log(f"❌ خطأ غير متوقع: {e}", 'error')
        state['status'] = 'error'

    finally:
        state['running'] = False
        if state['status'] not in ('error', 'done'):
            state['status'] = 'done'
        add_log(
            f"🎉 انتهت العملية! إجمالي الريبوستات المحذوفة: {state['removed_count']}",
            'success',
        )


# ─── Flask routes ───────────────────────────────────────────────────────────────
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/start', methods=['POST'])
def start():
    data = request.get_json() or {}
    username = data.get('username', '').strip().replace('@', '')

    if not username:
        return jsonify({'error': 'يرجى إدخال اسم المستخدم'}), 400
    if state['running']:
        return jsonify({'error': 'العملية جارية بالفعل'}), 400

    state['username'] = username
    state['logs'] = []
    state['screenshot'] = None
    state['status'] = 'starting'
    login_event.clear()

    t = threading.Thread(target=run_automation, args=(username,), daemon=True)
    t.start()

    return jsonify({'success': True})


@app.route('/api/captcha/done', methods=['POST'])
def captcha_done():
    """User signals captcha is solved — resume automation."""
    captcha_event.set()
    add_log("✅ تم استلام إشارة حل الكابتشا — جاري الاستمرار...", 'success')
    return jsonify({'success': True})


@app.route('/api/submit_credentials', methods=['POST'])
def submit_credentials():
    if not state['running']:
        return jsonify({'error': 'لا توجد عملية جارية، اضغط ابدأ أولاً'}), 400
    if state['status'] != 'waiting_login':
        return jsonify({'error': 'لست في مرحلة تسجيل الدخول الآن'}), 400
    data = request.get_json() or {}
    identifier = data.get('identifier', '').strip()
    password   = data.get('password', '')
    if not identifier or not password:
        return jsonify({'error': 'يرجى إدخال المعرّف وكلمة المرور'}), 400
    credentials_data['email']    = identifier
    credentials_data['password'] = password
    credentials_event.set()
    add_log(f"🔑 تم استلام بيانات الدخول — جاري التشغيل...", 'success')
    return jsonify({'success': True})


@app.route('/api/confirm_login', methods=['POST'])
def confirm_login():
    if not state['running']:
        return jsonify({'error': 'لا توجد عملية جارية، أعد الضغط على ابدأ أولاً'}), 400
    if state['status'] != 'waiting_login':
        return jsonify({'error': f'الحالة الحالية: {state["status"]} — لست في مرحلة تسجيل الدخول'}), 400
    login_event.set()
    add_log("✅ تم استلام تأكيد تسجيل الدخول، جاري التحقق...", 'success')
    return jsonify({'success': True})


@app.route('/api/stop', methods=['POST'])
def stop():
    state['running'] = False
    add_log("🛑 تم طلب الإيقاف...", 'warning')
    return jsonify({'success': True})


@app.route('/api/status')
def get_status():
    return jsonify({
        'status': state['status'],
        'running': state['running'],
        'removed_count': state['removed_count'],
        'username': state['username'],
    })


@app.route('/api/screenshot')
def get_screenshot():
    return jsonify({'screenshot': state['screenshot']})


@app.route('/api/qrcode')
def get_qrcode():
    return jsonify({'qr_code': state['qr_code']})


@app.route('/api/logs')
def get_logs():
    since = request.args.get('since', 0, type=int)
    return jsonify({'logs': state['logs'][since:], 'total': len(state['logs'])})


def _pct_to_px(xp, yp):
    """Convert percentage coords (0-100) to absolute browser pixels."""
    return int(xp * BROWSER_W / 100), int(yp * BROWSER_H / 100)


def _grab_screenshot():
    """Thread-safe screenshot grab — returns base64 jpeg string or None."""
    global _current_page
    if not _current_page:
        return state.get('screenshot')
    with _browser_lock:
        try:
            raw = _current_page.screenshot(type='jpeg', quality=75)
            b64 = base64.b64encode(raw).decode('utf-8')
            state['screenshot'] = b64
            return b64
        except Exception:
            return state.get('screenshot')


@app.route('/api/browser/screenshot/fast')
def fast_screenshot():
    return jsonify({'screenshot': _grab_screenshot()})


@app.route('/api/browser/click', methods=['POST'])
def browser_click():
    if not _current_page:
        return jsonify({'error': 'المتصفح غير متاح'}), 400
    d = request.get_json() or {}
    x, y = _pct_to_px(d.get('x', 0), d.get('y', 0))
    add_log(f"🖱️ نقر على ({x}, {y})", 'info')
    try:
        with _browser_lock:
            _current_page.mouse.move(x, y)
            time.sleep(0.05)
            _current_page.mouse.down()
            time.sleep(random.uniform(0.05, 0.12))
            _current_page.mouse.up()
        time.sleep(0.25)
        ss = _grab_screenshot()
        return jsonify({'ok': True, 'x': x, 'y': y, 'screenshot': ss})
    except Exception as e:
        add_log(f"❌ خطأ في النقر: {e}", 'error')
        return jsonify({'error': str(e)}), 500


@app.route('/api/browser/drag', methods=['POST'])
def browser_drag():
    if not _current_page:
        return jsonify({'error': 'المتصفح غير متاح'}), 400
    d = request.get_json() or {}
    x1, y1 = _pct_to_px(d.get('x1', 0), d.get('y1', 0))
    x2, y2 = _pct_to_px(d.get('x2', 0), d.get('y2', 0))
    steps   = max(20, int(d.get('steps', 40)))
    add_log(f"↔️ سحب ({x1},{y1}) → ({x2},{y2})", 'info')
    try:
        with _browser_lock:
            _current_page.mouse.move(x1, y1)
            _current_page.mouse.down()
            time.sleep(0.12)
            for i in range(1, steps + 1):
                mx = int(x1 + (x2 - x1) * i / steps)
                my = int(y1 + (y2 - y1) * i / steps)
                _current_page.mouse.move(mx, my)
                time.sleep(random.uniform(0.008, 0.018))
            time.sleep(0.15)
            _current_page.mouse.up()
        time.sleep(0.25)
        ss = _grab_screenshot()
        return jsonify({'ok': True, 'screenshot': ss})
    except Exception as e:
        add_log(f"❌ خطأ في السحب: {e}", 'error')
        return jsonify({'error': str(e)}), 500


@app.route('/api/browser/scroll', methods=['POST'])
def browser_scroll():
    if not _current_page:
        return jsonify({'error': 'المتصفح غير متاح'}), 400
    d = request.get_json() or {}
    x, y  = _pct_to_px(d.get('x', 50), d.get('y', 50))
    delta = int(d.get('delta', 300))   # positive = down
    try:
        with _browser_lock:
            _current_page.mouse.wheel(0, delta)
        time.sleep(0.25)
        ss = _grab_screenshot()
        return jsonify({'ok': True, 'screenshot': ss})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/browser/key', methods=['POST'])
def browser_key():
    if not _current_page:
        return jsonify({'error': 'المتصفح غير متاح'}), 400
    d   = request.get_json() or {}
    key = d.get('key', 'Enter')
    try:
        with _browser_lock:
            _current_page.keyboard.press(key)
        time.sleep(0.25)
        ss = _grab_screenshot()
        return jsonify({'ok': True, 'screenshot': ss})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/browser/type', methods=['POST'])
def browser_type():
    if not _current_page:
        return jsonify({'error': 'المتصفح غير متاح'}), 400
    d    = request.get_json() or {}
    text = d.get('text', '')
    try:
        with _browser_lock:
            for ch in text:
                _current_page.keyboard.type(ch)
                time.sleep(random.uniform(0.04, 0.10))
        time.sleep(0.2)
        ss = _grab_screenshot()
        return jsonify({'ok': True, 'screenshot': ss})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/reset', methods=['POST'])
def reset():
    if state['running']:
        return jsonify({'error': 'أوقف العملية أولاً'}), 400
    state.update({
        'status': 'idle',
        'logs': [],
        'screenshot': None,
        'qr_code': None,
        'removed_count': 0,
        'username': '',
    })
    credentials_data['email'] = ''
    credentials_data['password'] = ''
    credentials_event.clear()
    login_event.clear()
    return jsonify({'success': True})


@app.route('/api/stream')
def stream():
    def event_stream():
        while True:
            try:
                msg = log_queue.get(timeout=30)
                yield f"data: {msg}\n\n"
            except queue.Empty:
                yield f"data: {json.dumps({'ping': True})}\n\n"
    return Response(event_stream(), mimetype='text/event-stream')


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
