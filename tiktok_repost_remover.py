import time
import random
import os
import subprocess
import sys
from playwright.sync_api import sync_playwright

# ==========================================
# CONFIGURATION
# ==========================================
USERNAME = "" # Kosongkan jika ingin menginput secara manual saat program berjalan
USER_DATA_DIR = os.path.join(os.getcwd(), "tiktok_profile")

def random_delay(min_sec=0.1, max_sec=0.3):
    time.sleep(random.uniform(min_sec, max_sec))

def get_tiktok_page(browser):
    """Mencari tab yang sedang membuka TikTok."""
    for context in browser.contexts:
        for page in context.pages:
            if "tiktok.com" in page.url:
                return page
    # Jika tidak ada, kembalikan page terakhir
    if browser.contexts and browser.contexts[0].pages:
        return browser.contexts[0].pages[-1]
    return browser.contexts[0].new_page()

def main():
    global USERNAME
    
    if not USERNAME:
        print("="*50)
        print(" TIKTOK REPOST REMOVER ".center(50))
        print("="*50)
        USERNAME = input("[?] Masukkan username TikTok Anda (tanpa @): ").strip()
        if not USERNAME:
            print("[!] Username tidak boleh kosong. Script dibatalkan.")
            sys.exit(1)
            
    # Hapus @ jika user tidak sengaja menambahkannya
    USERNAME = USERNAME.replace("@", "")

    if not os.path.exists(USER_DATA_DIR):
        os.makedirs(USER_DATA_DIR)

    with sync_playwright() as p:
        print("[*] Menyiapkan Chrome asli...")
        
        try:
            # Coba connect jika sudah terbuka
            browser = p.chromium.connect_over_cdp("http://localhost:9222")
        except:
            print("[*] Membuka Chrome...")
            chrome_path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if not os.path.exists(chrome_path):
                chrome_path = r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
                
            # Buka Chrome secara native
            subprocess.Popen([
                chrome_path,
                "https://www.tiktok.com/", 
                "--remote-debugging-port=9222",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-infobars",
                f"--user-data-dir={USER_DATA_DIR}"
            ])
            # Tunggu dan coba connect berkali-kali
            for i in range(10):
                try:
                    time.sleep(2)
                    browser = p.chromium.connect_over_cdp("http://localhost:9222")
                    break
                except Exception as e:
                    if i == 9:
                        print("\n[!] Gagal terhubung ke Chrome. Pastikan Chrome tertutup sepenuhnya sebelum menjalankan script.")
                        sys.exit(1)
            
        page = get_tiktok_page(browser)
        page.set_default_timeout(10000)
        page.bring_to_front()

        # Step 1: Tunggu pengguna login
        print("[*] Chrome terhubung. Mengecek status login...")
        
        is_logged_in = False
        try:
            page.wait_for_selector("[data-e2e='profile-icon']", timeout=5000)
            is_logged_in = True
        except:
            pass

        if not is_logged_in:
            print("\n" + "="*50)
            print(" PENTING: SEPERTINYA ANDA BELUM LOGIN / MASIH DI HALAMAN AWAL")
            print(" Jika Anda sudah login, abaikan pesan ini.")
            print(" Jika belum, silakan login sekarang (Sangat disarankan pakai QR Code).")
            print("="*50 + "\n")
            input(">>> Setelah berhasil login dan masuk ke Feed TikTok, tekan ENTER di sini... ")
            
            print("[*] Mengambil alih tab...")
            page = get_tiktok_page(browser)
            page.bring_to_front()
            page.wait_for_timeout(2000)
        else:
            print("[+] Anda sudah login! Melanjutkan...")

        # Step 2: Ke Profil
        profile_url = f"https://www.tiktok.com/@{USERNAME}"
        if USERNAME.lower() not in page.url.lower():
            print(f"[*] Menuju profil: {profile_url}")
            try:
                page.goto(profile_url, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_selector("[data-e2e='user-post-item']", timeout=10000)
            except: 
                print("[-] Loading profil agak lambat, lanjut eksekusi...")
        else:
            print("[*] Anda sudah berada di halaman profil.")

        # Step 3: Cari Tab Repost
        print("[*] Mencari tab postingan ulang (Reposts)...")
        page.wait_for_timeout(3000)
        
        tab_selectors = [
            "text=Postingan ulang", 
            "text=Reposts", 
            "text=Repost",
            "[data-e2e='repost-tab']",
            "[data-e2e='profile-repost-tab']",
            "[data-e2e='user-reposted-tab']",
            "p:has-text('Postingan ulang')",
            "span:has-text('Postingan ulang')"
        ]
        
        found_tab = False
        for selector in tab_selectors:
            try:
                elem = page.locator(selector).first
                if elem.is_visible(timeout=1500):
                    elem.click()
                    print(f"[+] Tab Repost ditemukan dengan selector: {selector}")
                    found_tab = True
                    break
            except: 
                continue
        
        if not found_tab:
            print("\n[!] Script tidak dapat menemukan Tab 'Postingan ulang' otomatis.")
            print("    Silakan klik tab bergambar 'Dua Panah' (Repost) secara MANUAL di browser Anda.")
            print("    Menunggu Anda mengklik... (Maksimal 30 detik)")
            
            # Tunggu user klik secara manual
            for _ in range(15):
                # Kita cek jika url berubah atau user membuka video
                if "/video/" in page.url:
                    found_tab = True
                    break
                time.sleep(2)
            
            if not found_tab:
                input(">>> Jika Anda sudah berada di tab Postingan Ulang/Reposts, tekan ENTER untuk melanjutkan... ")

        print("\n[*] Mulai proses hapus repost...")
        removed_count = 0
        
        # Step 4: Klik video pertama di tab Repost (jika belum di dalam video player)
        if "/video/" not in page.url:
            try:
                print("[*] Membuka video pertama...")
                first_video = page.locator("[data-e2e='user-post-item'], .tiktok-x6f6za-DivVideoContainer").first
                first_video.wait_for(state="visible", timeout=5000)
                first_video.click()
                page.wait_for_timeout(3000)
            except Exception as e:
                print("[-] Grid video tidak ditemukan. Jika sudah dalam video, script akan lanjut otomatis.")
        else:
            print("[*] Anda sudah berada di dalam video player.")

        # Step 5: Loop Penghapusan di dalam Video Player
        # Pastikan path ini sesuai dengan icon centang kuning (Reposted)
        svg_path = "M27.9 21.82 24.4 27.3a1.35 1.35 0 0 1-2.14.17l-2.3-2.57a.54.54 0 0 1 .03-.76l1.2-1.08c.23-.2.57-.18.77.04l1.12 1.38 2.56-4.12c.16-.25.5-.32.75-.16l1.36.87c.25.16.32.5.16.75Z"
        yellow_btn_selector = f"svg:has(path[d='{svg_path}'])"
        
        consecutive_errors = 0
        max_errors = 5 # Berapa kali mentok tanpa aksi sebelum script berhenti
        
        while True:
            try:
                # Cari tombol kuning
                yellow_btn = page.locator(yellow_btn_selector).first
                if yellow_btn.is_visible(timeout=1000):
                    # Temukan tombol dan klik
                    yellow_btn.click(force=True)
                    
                    # VERIFIKASI: Tunggu sampai tombol kuning hilang
                    try:
                        yellow_btn.wait_for(state="hidden", timeout=1500)
                    except:
                        # Jika masih kuning, klik sekali lagi
                        yellow_btn.click(force=True)
                        page.wait_for_timeout(500)
                        
                    removed_count += 1
                    print(f"[+] Berhasil hapus repost ke-{removed_count}")
                    
                    # Jeda acak
                    random_delay(0.6, 1.2)
                else:
                    # Jika tidak ada tombol kuning (mungkin bukan repost atau sudah dihapus)
                    print("[-] Tombol kuning tidak ada, lanjut ke video berikutnya...")
                
                # Scroll kebawah ke video selanjutnya
                page.keyboard.press("ArrowDown")
                page.wait_for_timeout(800) # Tunggu animasi scroll
                consecutive_errors = 0
                
            except Exception as e:
                if "Target page, context or browser has been closed" in str(e):
                    print("[!] Browser ditutup oleh pengguna. Menghentikan script...")
                    break
                    
                consecutive_errors += 1
                print(f"[!] Mentok atau loading... ({consecutive_errors}/{max_errors}).")
                
                # Coba scroll paksa
                try:
                    page.keyboard.press("ArrowDown")
                    page.wait_for_timeout(2000)
                except:
                    break
                
                if consecutive_errors >= max_errors:
                    print("\n[+] Selesai! Sudah mentok di bawah atau tidak ada video lagi.")
                    break

        print(f"\n==========================================")
        print(f"[*] PROSES SELESAI.")
        print(f"[*] Total repost yang dihapus: {removed_count}")
        print(f"==========================================\n")
        
        try:
            browser.disconnect()
        except:
            pass

if __name__ == "__main__":
    main()
