<div align="center">

# 🚀 TikTok Repost Remover

![Python](https://img.shields.io/badge/Python-3.8+-blue.svg?logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Automation-green.svg?logo=playwright&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Mac%20%7C%20Linux-lightgrey.svg)
![License](https://img.shields.io/badge/License-MIT-orange.svg)

*A powerful, anti-detect automation tool to clean up your TikTok reposts instantly.*

</div>

---

## 📌 Pengenalan

**TikTok Repost Remover** adalah script otomatisasi berbasis **Python** dan **Playwright** yang dirancang untuk membantu Anda menghapus ribuan *repost* (postingan ulang) di TikTok secara masif dan efisien. 

Pernahkah Anda merepost ratusan video di TikTok dan ingin membersihkannya, tetapi merasa lelah jika harus melakukannya satu per satu? Script ini adalah solusinya! Dibangun dengan teknik **CDP (Chrome DevTools Protocol)**, script ini menggunakan *browser Google Chrome asli* untuk melakukan eksekusi, sehingga sangat aman dan mampu **menghindari deteksi anti-bot (Shadowban)** dari server TikTok.

---

## 🌟 Fitur Utama

- 🛡️ **Anti-Bot Bypass (Native Chrome)**: Tidak menggunakan *headless browser* standar yang mudah terdeteksi bot, melainkan membajak instance Chrome asli. 100% aman dan bertindak layaknya manusia.
- 💾 **Persistent Session**: Login cukup **satu kali**. Session Anda akan tersimpan di folder lokal (`tiktok_profile`), sehingga eksekusi berikutnya tidak perlu login ulang.
- 🤖 **Smart Element Detection**: Secara cerdas mendeteksi *Tab Repost* (meskipun TikTok mengubah bahasa UI-nya) dan mendeteksi icon *Yellow Repost Button* secara otomatis.
- ⏳ **Anti Rate-Limit**: Dilengkapi dengan sistem penundaan (delay) dinamis dan acak antar-penghapusan untuk mencegah pembatasan akses (*rate limit*).
- 🔄 **Auto-Scroll & Resume**: Mampu mengatasi video error/tidak bisa diklik dengan melakukan auto-scroll. Script tidak akan berhenti secara tiba-tiba jika menemukan *error*.
- 🖥️ **Interactive CLI**: Antarmuka Command Line yang ramah pengguna. Cukup jalankan, masukkan username, dan biarkan script bekerja.

---

## 🛠️ Prasyarat (*Requirements*)

Sebelum menjalankan script ini, pastikan sistem operasi Anda telah memenuhi prasyarat berikut:

1. **Python 3.8+** terinstal dan telah didaftarkan ke *Environment Variables (PATH)*.
2. **Google Chrome** (Versi reguler) terinstal di PC Anda (secara default di `C:\Program Files\Google\Chrome\Application\chrome.exe`).
3. Akun TikTok yang dapat diakses (disarankan login menggunakan aplikasi **QR Code**).

---

## 📦 Instalasi

1. **Clone repositori ini** (atau *Download ZIP*):
   ```bash
   git clone https://github.com/Afra4509/tiktok-repost-remover.git
   cd tiktok-repost-remover
   ```

2. **Install semua dependensi yang dibutuhkan:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Install *browser engine* untuk Playwright** (Opsional, hanya jika Playwright meminta):
   ```bash
   playwright install chromium
   ```

---

## 🚀 Cara Penggunaan

1. **Tutup Semua Jendela Google Chrome!**  
   Pastikan benar-benar tidak ada Google Chrome yang terbuka (Anda dapat mengeceknya di *Task Manager*). Script ini membutuhkan Chrome dalam keadaan tertutup agar bisa di-*inject* dengan mode *debugging*.

2. **Jalankan Script:**
   Buka terminal di dalam folder project, lalu ketik:
   ```bash
   python tiktok_repost_remover.py
   ```

3. **Masukkan Username Anda:**
   Program akan meminta **Username TikTok** Anda (Contoh: ketik `afraotwaussie` tanpa awalan `@`).

4. **Proses Login (Hanya pada saat pertama kali):**
   - Jendela Chrome baru akan otomatis terbuka.
   - Jika Anda belum login, lakukan login **menggunakan opsi QR Code** lalu *scan* melalui aplikasi TikTok di HP Anda. (Login manual dengan username/password kadang diblokir/dibatasi oleh TikTok Web).
   - Setelah masuk ke beranda TikTok, kembali ke terminal dan tekan `ENTER`.

5. **Biarkan Sihir Bekerja ✨:**
   Script akan mengambil alih tab browser, masuk ke profil Anda, mencari Tab "Postingan ulang", dan langsung mulai membersihkan repost satu per satu. Anda bisa sambil minum kopi dan melihat progressnya di terminal!

---

## ⚠️ Peringatan & *Disclaimer*

> **Gunakan dengan Risiko Sendiri (Use at your own risk).** 

- Antarmuka web TikTok (*DOM Elements, CSS Selectors*) dapat berubah sewaktu-waktu. Jika script tidak berjalan, kemungkinan ada perubahan *update* dari TikTok.
- Jangan menghapus **terlalu banyak** repost dalam satu waktu (misal > 2000 dalam beberapa menit). Berikan jeda atau lakukan secara bertahap agar algoritma TikTok tidak mendeteksi aktivitas mencurigakan dari akun Anda.
- Pembuat tidak bertanggung jawab atas akun yang di-*banned* atau dibatasi akibat penggunaan *tool* ini.

---

## 🤝 Kontribusi

Proyek ini sangat terbuka untuk kontribusi! Jika Anda memiliki ide pengembangan, menemukan *bug*, atau ingin memperbarui *selector* TikTok yang *outdated*:

1. **Fork** repositori ini
2. Buat *branch* fitur Anda (`git checkout -b fitur-baru-keren`)
3. **Commit** perubahan Anda (`git commit -m 'Menambahkan fitur keren'`)
4. **Push** ke *branch* (`git push origin fitur-baru-keren`)
5. Buka **Pull Request**

---

## 📜 Lisensi

Didistribusikan di bawah lisensi **MIT**. Anda bebas untuk menggunakan, menyalin, memodifikasi, dan mendistribusikan proyek ini untuk tujuan apa pun.

---
<div align="center">
Dibuat dengan ❤️ oleh <b>Afra4509</b>
</div>
