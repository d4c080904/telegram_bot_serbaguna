=====================================================
BLUEPRINT & HANDOVER PROJECT: GYMMATE TELEGRAM BOT & MINI APP
VERSI: 7.2 (UPDATE 16 DESEMBER 2026 - TARGET BB, FIX GYM PRO, WAKTU WIB)
TANGGAL UPDATE: 16 DESEMBER 2026
=====================================================

[PROMPT SAKTI UNTUK CHAT BARU / CLAUDE]:
"Halo Claude, gw mau lanjutin project GymMate. TOLONG: (1) Baca file HANDOVER_GYMMATE_V7.md ini sampai habis. (2) SEBELUM ngoding, verifikasi dulu isi catatan ini ke code aslinya pakai Grep/Read (jangan langsung percaya 100%). (3) Jangan menghilangkan fitur yang sudah jalan. (4) User adalah pemilik VPS, minta DIA yang eksekusi perintah git/SSH (koding di lokal, push, user pull di VPS)."

[ATURAN KETAT UNTUK AI BARU]:
1. BACA BLUEPRINT INI SAMPAI HABIS SEBELUM NGODING.
2. JANGAN BERHALUSINASI (HALU), JANGAN NGARANG NAMA MODEL/FUNGSI. Selalu cek nama fungsi di code asli dulu (grep).
3. JANGAN MENGHILANGKAN FITUR YANG SUDAH JALAN (REGRESI DILARANG KERAS).
4. SEMUA LOGIKA PYTHON WAJIB ASYNC/AWAIT (aiogram, asyncpg, FastAPI).
5. JIKA DIMINTA KODE, KASIH FULL CODE (JANGAN CUMA POTONGAN) BIAR GA ERROR.
6. JIKA ADA FILE YANG BERUBAH, SELALU MINTA FILE ASLINYA DULU SEBELUM MENIMPA.
7. **ALUR KERJA WAJIB**: Claude coding di laptop (D:/bot_gym) -> commit & push ke GitHub -> USER yang pull & restart di VPS. Claude JANGAN push ke VPS sendiri.
8. Kalau ada editan Claude yang belum ke-push, sebutkan dengan jelas. Jangan klaim "sudah selesai" kalau belum terverifikasi di code.

[TEKNOLOGI YANG DIPAKAI]:
- Python 3.13 (Lokal Windows) / Python 3.10.12 (VPS Ubuntu)
- Framework Bot: aiogram (v3.x)
- Database: PostgreSQL 14 (Native di VPS, BUKAN Docker lagi)
- DB Driver: asyncpg (murni async)
- AI Engine: Groq API (AsyncGroq)
- PDF Generator: fpdf2
- Web Server: FastAPI + Uvicorn (port 8000)
- Frontend Mini App: HTML, Vanilla JS, CSS terpisah, Chart.js, marked.js
- Barcode Scanner: opencv-contrib-python + httpx
- Scheduler: APScheduler (reminder Pagi/Siang/Malam, Auto-cut VIP, Auto-Cleanup Trial)
- Payment Gateway: Midtrans Sandbox (QRIS)
- Tunnel: Cloudflare Tunnel (cloudflared)

[STRUKTUR FOLDER PENTING SAAT INI]:
- bot_instance.py, main.py, config.py
- api_server.py (FastAPI: /api/*, /webhook/qris, app.mount static)
- /database/db.py (setup_db: semua CREATE TABLE + ALTER), /database/queries.py (SEMUA query DB di sini)
- /handlers/ (start.py, calorie.py, progress.py, premium.py, pt_chat.py, gym.py, equipment.py, barcode.py, meal_planner.py, export.py, voice.py, admin.py, commands.py, router.py)
- /middlewares/premium_gate.py (VIP check, banned check, last active)
- /services/ (ai.py, scheduler.py, payment.py (Midtrans API), pt_chat.py, meal_tracker.py, pdf_generator.py, dll)
- /keyboards/menus.py (buat_menu_utama, tombol_kembali, buat_tombol_gender)
- /webapp/index.html, style.css, script.js (UI Chart Premium)
- /scripts/backup_db.ps1
- test_payment.py (test webhook Midtrans manual)

=====================================================
STATUS PROJECT: FASE 1-7 SELESAI
=====================================================

[KONSEP BISNIS - BOT CENTRIC PAYMENT]:
1. **Semua Transaksi di Bot**: User TIDAK perlu buka web untuk bayar. Semua menu pembayaran, QRIS, dan aktivasi dilakukan di dalam chat Telegram.
2. **Paket Harga (Wajib di Database, tabel `payment_packages`)**:
   - 🧪 Trial: 1 Hari (Gratis, Rp 0).
   - ⚡ VIP Hemat: 14 Hari (Rp 25.000).
   - 👑 VIP Sultan: 30 Hari (Rp 49.000).
3. **Alur User Baru (Belum Bayar)**:
   - User ketik `/start` -> Bot tampilkan menu penawaran: [Trial 1 Hari Gratis], [VIP 14 Hari - 25k], [VIP 30 Hari - 49k].
   - Jika pilih Trial -> Bot langsung aktifkan (Auto-Approve), user wajib Onboarding (isi data).
   - Jika pilih VIP -> Bot kirim QRIS Midtrans.
4. **Alur User VIP/Trial Aktif**:
   - User ketik `/start` -> Masuk Dashboard utama.
   - Tombol "Web Dashboard (VIP)" TETAP ADA di dalam chat.
5. **Aturan Expired & Auto-Cleanup**:
   - Kalau Trial habis, user gak bisa akses fitur. Harus bayar.
   - **AUTO-CLEANUP**: Jika 3 hari setelah Trial habis user belum bayar, SEMUA DATA user (profil, makanan, air, berat) DIHAPUS PERMANEN dari database via Scheduler (jam 03:00 WIB).
6. **Anti-Bandel (Anti Multi-Account)**:
   - Wajib pakai `user_id` Telegram. Dilarang pakai Ref ID manual.
   - Klaim Trial dicatat di tabel `trial_claims` (1 user_id = 1 klaim permanen).
   - IP Address dicatat saat buka Mini App dari header Cloudflare `CF-Connecting-IP` (bukan dari body client!).
   - Device Fingerprint dicatat di Mini App (localStorage `gymmate_fingerprint`).
   - Kalau IP/Fingerprint terbentur klaim user LAIN, akses ditolak (HTTP 403 di endpoint client-info).

=====================================================
FITUR TERBARU (16 DESEMBER 2026)
=====================================================
1. **Fitur Target BB**: User bisa set target BB. Kalori di dashboard kalori (via `adaptive_tdee`) disesuaikan secara otomatis untuk mencapai target tersebut (defisit/surplus bertahap, aman dari BMR). Tombol di menu Progress.
2. **Fix Gym Pro**: Alat latihan sekarang bebas teks, tidak kaku (validasi fleksibel).
3. **Waktu Indonesia (WIB)**: Log makanan, air, berat, workout sekarang disimpan dengan waktu WIB (via helper `now_wib`), bukan UTC.

=====================================================
YANG SUDAH SELESAI
=====================================================

1. [x] **Update Database (SQL)**: 3 paket, package_type users, target_weight di users.
2. [x] **Sistem Auto-Cleanup**: auto_clean_expired_trials() + jadwal jam 03:00.
3. [x] **Cabut Bypass Darurat**: Verifikasi initData WebAppData asli.
4. [x] **Update UI Bot (Gatekeeper)**.
5. [x] **Anti-Bandel**: IP/fingerprint clash, endpoint client-info, revoke_trial_access.
6. [x] **Test Webhook Midtrans**: test_payment.py.
7. [x] **Clean up req_access**: Tombol mati dihapus.
8. [x] **Fix bug premium.py**: Gunakan get_user_premium_status (tuple).
9. [x] **Fitur Target BB**: Atur/hapus di Progress, kalori sesuaikan (adaptive_tdee), tampil di Dashboard & Profil Gym.
10. [x] **Fix Gym Pro**: Alat latihan fleksibel.
11. [x] **Waktu WIB (Log)**: Insert log pakai waktu WIB.

=====================================================
YANG BELUM DIBERESKAN / PERLU PERHATIAN
=====================================================

1. [ ] **Error AI Gym Pro (/gym)**: Sering error tanpa panggil Groq API. Diduga issue import `MODEL_GROQ_LIST` (nilainya kosong karena init-nya asynchronous di main.py tapi di-import saat module-load). **Prioritas: Perbaiki cara akses `MODEL_GROQ_LIST` supaya dinamis/getter**.
2. [ ] **Test Webhook Midtrans di VPS**: Jalankan test_payment.py di VPS.
3. [ ] **WEBAPP_URL**: Saat ini hardcode di handlers/start.py:26. Setiap ganti tunnel Cloudflare, WAJIB update URL ini + restart bot. (Opsional diperbaiki: pindah ke config.py/env.)
