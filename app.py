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
            ]

            try:
                context = p.chromium.launch_persistent_context(
                    USER_DATA_DIR,
                    executable_path=CHROMIUM_PATH,
                    headless=True,
                    args=browser_args,
                    viewport={'width': 1280, 'height': 800},
                    user_agent=(
                        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/120.0.0.0 Safari/537.36'
                    ),
                )
            except Exception as e:
                add_log(f"❌ فشل تشغيل المتصفح: {e}", 'error')
                add_log("💡 تحقق من تثبيت Playwright Chromium بشكل صحيح.", 'warning')
                state['status'] = 'error'
                return

            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15000)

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

                # Auto-click "Use QR code" so QR appears immediately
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
                            page.wait_for_timeout(2000)
                            add_log("📷 تم فتح شاشة QR Code تلقائيًا!", 'success')
                            break
                    except Exception:
                        continue

                take_screenshot(page)
                _extract_qr_code(page)
                add_log("📲 امسح الـ QR Code الظاهر أدناه بتطبيق TikTok على هاتف آخر.", 'warning')
                add_log("✅ بعد تسجيل الدخول، اضغط 'تم تسجيل الدخول' في الصفحة.", 'warning')

                # Keep refreshing QR code while waiting (TikTok QR expires ~60s)
                import threading as _th
                _stop_qr_refresh = _th.Event()

                def _qr_refresh_loop():
                    while not _stop_qr_refresh.wait(timeout=20):
                        if login_event.is_set():
                            break
                        try:
                            take_screenshot(page)
                            _extract_qr_code(page)
                        except Exception:
                            break

                _qr_thread = _th.Thread(target=_qr_refresh_loop, daemon=True)
                _qr_thread.start()

                # Wait up to 5 minutes for user to confirm
                confirmed = login_event.wait(timeout=300)
                _stop_qr_refresh.set()
                if not confirmed:
                    add_log("❌ انتهت مهلة الانتظار (5 دقائق). أوقف وحاول مجددًا.", 'error')
                    state['status'] = 'error'
                    context.close()
                    return

                # Verify login actually succeeded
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
