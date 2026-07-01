import time
import random
import os
import sys
import threading
import queue
import json
import base64
from flask import Flask, render_template, request, Response, jsonify
from playwright.sync_api import sync_playwright

app = Flask(__name__)

USER_DATA_DIR = os.path.join(os.getcwd(), "tiktok_profile")

# Global automation state
state = {
    'running': False,
    'status': 'idle',  # idle, starting, waiting_login, automating, done, error
    'removed_count': 0,
    'logs': [],
    'screenshot': None,
    'username': '',
    'login_confirmed': False,
}

log_queue = queue.Queue()
login_event = threading.Event()
automation_thread = None


def add_log(msg, level='info'):
    entry = {'message': msg, 'level': level, 'time': time.time()}
    state['logs'].append(entry)
    log_queue.put(json.dumps(entry))


def take_screenshot(page):
    try:
        data = page.screenshot(type='jpeg', quality=70)
        state['screenshot'] = base64.b64encode(data).decode('utf-8')
    except Exception:
        pass


def random_delay(min_sec=0.5, max_sec=1.2):
    time.sleep(random.uniform(min_sec, max_sec))


def run_automation(username):
    state['running'] = True
    state['removed_count'] = 0
    state['login_confirmed'] = False
    login_event.clear()

    try:
        with sync_playwright() as p:
            add_log("🚀 فتح المتصفح...")
            state['status'] = 'starting'

            if not os.path.exists(USER_DATA_DIR):
                os.makedirs(USER_DATA_DIR)

            context = p.chromium.launch_persistent_context(
                USER_DATA_DIR,
                headless=True,
                args=[
                    '--no-sandbox',
                    '--disable-dev-shm-usage',
                    '--disable-blink-features=AutomationControlled',
                    '--disable-infobars',
                ],
                viewport={'width': 1280, 'height': 800},
                user_agent=(
                    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                    'AppleWebKit/537.36 (KHTML, like Gecko) '
                    'Chrome/120.0.0.0 Safari/537.36'
                ),
                locale='ar-SA',
            )

            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15000)

            add_log("🌐 فتح TikTok...")
            page.goto("https://www.tiktok.com/", wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            take_screenshot(page)

            # Check login status
            is_logged_in = False
            try:
                page.wait_for_selector("[data-e2e='profile-icon']", timeout=5000)
                is_logged_in = True
            except Exception:
                pass

            if is_logged_in:
                add_log("✅ أنت مسجّل الدخول بالفعل! جاري المتابعة...", 'success')
                state['status'] = 'automating'
            else:
                add_log("⚠️ يبدو أنك لم تسجّل الدخول بعد.", 'warning')
                add_log("📱 انتقل لصفحة تسجيل الدخول في الصورة أعلاه، وسجّل دخولك بالـ QR Code من تطبيق TikTok.", 'warning')

                # Navigate to login page
                page.goto("https://www.tiktok.com/login/phone-or-email/email", wait_until="domcontentloaded")
                page.wait_for_timeout(3000)
                take_screenshot(page)
                state['status'] = 'waiting_login'

                add_log("⏳ في انتظار تأكيد تسجيل الدخول... اضغط 'تأكيد تسجيل الدخول' بعد الانتهاء.", 'info')
                # Wait up to 5 minutes
                confirmed = login_event.wait(timeout=300)
                if not confirmed:
                    add_log("❌ انتهت مهلة تسجيل الدخول (5 دقائق).", 'error')
                    state['status'] = 'error'
                    context.close()
                    return

                page.wait_for_timeout(2000)
                take_screenshot(page)
                add_log("✅ تم تأكيد تسجيل الدخول! جاري المتابعة...", 'success')
                state['status'] = 'automating'

            # Step: Navigate to profile
            profile_url = f"https://www.tiktok.com/@{username}"
            add_log(f"📋 الانتقال إلى الملف الشخصي: @{username}")
            try:
                page.goto(profile_url, wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(3000)
                take_screenshot(page)
            except Exception as e:
                add_log(f"⚠️ تحميل الملف الشخصي بطيء، المتابعة...", 'warning')

            # Step: Find Reposts tab
            add_log("🔍 البحث عن تبويب 'الريبوستات'...")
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
                add_log("⚠️ لم يتم إيجاد تبويب الريبوستات تلقائيًا. قد لا يكون لديك ريبوستات أو الصفحة تغيّرت.", 'warning')
                take_screenshot(page)

            # Step: Open first video
            add_log("🎬 فتح أول فيديو في الريبوستات...")
            if "/video/" not in page.url:
                try:
                    first_video = page.locator("[data-e2e='user-post-item']").first
                    first_video.wait_for(state="visible", timeout=5000)
                    first_video.click()
                    page.wait_for_timeout(3000)
                    take_screenshot(page)
                except Exception as e:
                    add_log(f"⚠️ لم يتم إيجاد فيديوهات في الريبوستات. ربما لا يوجد ريبوستات!", 'warning')
                    state['status'] = 'done'
                    context.close()
                    return

            # Step: Main removal loop
            add_log("🗑️ بدء عملية حذف الريبوستات...", 'success')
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
                    add_log("🛑 تم إيقاف العملية من قبل المستخدم.", 'warning')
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
                        add_log("⏭️ لا يوجد زر ريبوست، الانتقال للفيديو التالي...")

                    page.keyboard.press("ArrowDown")
                    page.wait_for_timeout(900)
                    consecutive_errors = 0

                    # Take screenshot every 5 videos
                    screenshot_counter += 1
                    if screenshot_counter % 5 == 0:
                        take_screenshot(page)

                except Exception as e:
                    if "Target page, context or browser has been closed" in str(e):
                        add_log("🔴 تم إغلاق المتصفح.", 'error')
                        break

                    consecutive_errors += 1
                    add_log(f"⚠️ توقف مؤقت... ({consecutive_errors}/{max_errors})", 'warning')

                    try:
                        page.keyboard.press("ArrowDown")
                        page.wait_for_timeout(2000)
                    except Exception:
                        break

                    if consecutive_errors >= max_errors:
                        add_log("🏁 لا توجد ريبوستات أخرى أو انتهت القائمة!", 'success')
                        break

            take_screenshot(page)
            context.close()

    except Exception as e:
        add_log(f"❌ خطأ: {str(e)}", 'error')
        state['status'] = 'error'
    finally:
        state['running'] = False
        if state['status'] not in ('error',):
            state['status'] = 'done'
        add_log(f"🎉 انتهت العملية! إجمالي الريبوستات المحذوفة: {state['removed_count']}", 'success')


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/start', methods=['POST'])
def start():
    global automation_thread
    data = request.get_json()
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

    automation_thread = threading.Thread(target=run_automation, args=(username,), daemon=True)
    automation_thread.start()

    return jsonify({'success': True})


@app.route('/api/confirm_login', methods=['POST'])
def confirm_login():
    login_event.set()
    state['login_confirmed'] = True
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


@app.route('/api/logs')
def get_logs():
    since = request.args.get('since', 0, type=int)
    logs = state['logs'][since:]
    return jsonify({'logs': logs, 'total': len(state['logs'])})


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


@app.route('/api/reset', methods=['POST'])
def reset():
    if state['running']:
        return jsonify({'error': 'يجب إيقاف العملية أولاً'}), 400
    state['status'] = 'idle'
    state['logs'] = []
    state['screenshot'] = None
    state['removed_count'] = 0
    state['username'] = ''
    return jsonify({'success': True})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
