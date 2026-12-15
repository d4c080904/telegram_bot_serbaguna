=====================================================
BLUEPRINT & HANDOVER PROJECT: GYMMATE TELEGRAM BOT & MINI APP
VERSI: 7.0 (ENTERPRISE - BOT-CENTRIC PAYMENT & ANTI-ABUSE)
TANGGAL UPDATE: 15 DESEMBER 2026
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
STATUS PROJECT: FASE 1-6 SELESAI, FASE 7 HAMPIR SELESAI (TINGGAL 3 TUGAS BERSIH-BERSIH)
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
ALUR LOGIKA SISTEM (WAJIB DIPAHAMI AI BARU - JANGAN DIUBAH SEMBARANGAN)
=====================================================

[A] ALUR /START (handlers/start.py)
- kirim_sambutan(): cek Admin -> bypass. Cek cek_status_vip().
  - Belum VIP -> tampilkan menu 3 paket (dari list_payment_packages(), urut trial, vip14, vip30).
  - Sudah VIP tapi belum profil -> onboarding (set_onboarding_wizard 'nama').
  - Sudah VIP + profil -> dashboard utama (buat_menu_utama + tombol Web Dashboard + tombol Admin Panel khusus admin).

[B] MIDDLEWARE (middlewares/premium_gate.py) - PALING KRITIS, JANGAN DIUBAH TANPA PAHAM
- Urutan: (1) Admin bebas akses. (2) Cek exempt. (3) Cek banned (fail-closed kalau DB error). (4) Cek VIP. (5) Lewatkan + update_last_active.
- **EXEMPT** (boleh lewat walau belum VIP): Message `/start`, `/help`. Callback: menu_help, pkg_trial, pkg_vip14, pkg_vip30, pay_vip14, pay_vip30, check_status_* (prefix), menu_premium.
- **BUG HISTORIS (sudah diperbaiki)**: Sebelumnya pkg_trial/pkg_vip14/pkg_vip30 TIDAK exempt -> user baru klik Trial ditolak "Bukan VIP" (loop selamanya). INI penyebab user harus pakai req_access manual. Jangan sampai regresi: semua callback paket WAJIB exempt.

[C] AKTIFASI TRIAL (callback_pkg_trial di handlers/start.py)
1. Cek get_user_package_type() == 'trial' -> tolak (sudah pernah trial).
2. Cek tabel trial_claims by user_id -> tolak kalau sudah klaim.
3. activate_trial(user_id): INSERT users ... ON CONFLICT DO UPDATE SET premium_until=+1 hari, package_type='trial'.
   - **PENTING**: DULU cuma UPDATE -> user baru yang belum ada di tabel `users` kena 0 baris, trial TIDAK aktif. Sudah diperbaiki pakai INSERT ... ON CONFLICT.
4. record_trial_claim(user_id, ip=None, fingerprint=None) -> IP/fingerprint di-upgrade nanti saat buka Mini App.
5. Belum profil -> onboarding. Sudah profil -> dashboard.

[D] ANTI-BANDEL DI MINI APP (api_server.py POST /api/user/client-info)
- Dipanggil webapp/script.js (capture_ip_fingerprint) saat Mini App pertama dibuka.
- IP diambil server-side: header `cf-connecting-ip` (fallback request.client.host). JANGAN ambil IP dari body JSON (bisa dipalsukan).
- Kalau user package_type='trial': find_trial_clash(user_id, ip, fingerprint) -> kalau ada klaim user LAIN dengan IP/fingerprint sama -> HTTP 403.
- Kalau aman: update_last_ip() + record_trial_claim() (upgrade IP/fingerprint) + set_user_trial_ip().
- **CATATAN**: IP Telegram dari bot polling TIDAK bisa didapat (callback Telegram tidak membawa IP klien). Makanya capture IP HANYA lewat Mini App (HTTP). Jangan coba ambil IP dari CallbackQuery.

[E] PEMBAYARAN QRIS (handlers/premium.py + handlers/start.py + services/payment.py)
- User klik pay_vip14/pay_vip30 -> create_qris_transaction() ke Midtrans -> catat_payment_event(PENDING) -> kirim foto QRIS (qrcode.make) + tombol "Cek Status Pembayaran" (check_status_{trx_id}).
- Webhook /webhook/qris (api_server.py): rate-limit IP -> cek header x-midtrans-signature (wajib! format timestamp|signature) -> is_signature_recent (max 600 detik) -> cek signature_key di body (HMAC-SHA512 server_key atas "order_id|status|gross_amount") -> cek duplikat payment_events -> catat_payment_event -> kalau status settlement/capture/success -> aktifkan_premium sesuai amount (25000->vip14, 49000/50000->vip30).
- **BUG KECIL BELUM DIPERBAIKI**: handlers/premium.py:163 `is_premium, expired_at = await cek_status_vip(user_id)` -> cek_status_vip() return boolean SAJA (lihat queries.py), bukan tuple. Baris ini akan TypeError kalau dicapai. Perbaiki: pakai get_user_premium_status() atau cek_status_vip() boolean saja.

[F] SCHEDULER (services/scheduler.py, timezone Asia/Jakarta)
- 08:00/13:00/20:00 reminder (get_users_for_reminder: VIP aktif, reminder_enabled, belum log makanan 4 jam).
- 00:05 auto_cut_vip_expired: set premium_until lewat -> set_user_premium(days=0).
- 03:00 run_auto_cleanup_trials -> auto_clean_expired_trials: hapus PERMANEN semua data user package_type='trial' yang premium_until <= sekarang - 3 hari (food_logs, water_logs, weight_logs, workout_logs, user_profiles, gym_profile, histori_chat, chat_messages, chat_sessions, wizard_states, payment_events, gym_logs, users).

[G] ADMIN (handlers/admin.py, hanya user_id == ADMIN_ID dari config)
- /admin atau tombol "🔐 Admin Panel" di menu utama -> dashboard stats (total/active/expired/banned/bandel).
- Filter list user (active/expired/bandel/banned) + pagination 5 + Kick (admin_kick_user: banned + premium_until=now) / Unban (admin_unban_user: +30 hari).
- **Catatan**: Handler approve_/reject_ masih ada (backward-compat dari flow lama), tapi tombol req_access user sudah tidak exempt -> user tidak bisa lagi minta izin manual. Lihat "YANG BELUM DIBERESKAN" no.1.

[H] DATABASE (database/db.py setup_db())
- Semua tabel dibuat di setup_db() saat bot start (CREATE TABLE IF NOT EXISTS + ALTER TABLE ADD COLUMN IF NOT EXISTS). Tidak ada migration terpisah.
- Tabel penting: users (user_id PK, premium_until, package_type, is_banned, banned_reason, trial_ip, trial_fingerprint, last_ip, current_streak, reminder_enabled), user_profiles, payment_packages (seed 3 paket), payment_events, trial_claims (user_id UNIQUE, ip_address NULLABLE, fingerprint), food_logs, water_logs, weight_logs, workout_logs, gym_profile, chat_messages, wizard_states.
- **PERINGATAN**: trial_claims.ip_address dulu NOT NULL -> sudah di-DROP NOT NULL pakai ALTER di setup_db. Kalau tabel lama masih NOT NULL, ALTER di atas yang memperbaikinya. Query INSERT dengan ip=None akan error kalau ALTER belum jalan.

=====================================================
YANG SUDAH SELESAI (TINGGAL VERIFIKASI, JANGAN Dikerjakan ULANG)
=====================================================

1. [x] **Update Database (SQL)**: 3 paket (trial 0/1 hari, vip14 25000/14 hari, vip30 49000/30 hari) di tabel payment_packages + kolom package_type di users. (database/db.py)
2. [x] **Sistem Auto-Cleanup**: auto_clean_expired_trials() di queries.py + jadwal jam 03:00 di scheduler.py.
3. [x] **Cabut Bypass Darurat**: Di api_server.py TIDAK ADA lagi `return "7193308926"`. get_vip_user() verifikasi initData asli (HMAC-SHA256 WebAppData) + anti-replay auth_date >24 jam ditolak. Admin bypass HANYA dari initData terverifikasi (user_id == ADMIN_ID).
4. [x] **Update UI Bot (Gatekeeper)**:
   - handlers/start.py: belum VIP -> menu 3 paket; VIP -> menu utama.
   - handlers/premium.py: generate QRIS Midtrans pakai qrcode.
   - keyboards/menus.py: tombol "Web Dashboard (VIP)" tetap ada untuk VIP/Admin + tombol "🔐 Admin Panel" khusus admin.
5. [x] **Fix pkg_trial ditolak middleware**: semua callback paket (pkg_*, pay_*, check_status_*, menu_premium) sudah exempt.
6. [x] **Fix activate_trial**: INSERT ... ON CONFLICT DO UPDATE (user baru langsung aktif trial).
7. [x] **Anti-Bandel**: tabel trial_claims + find_trial_clash + record_trial_claim + endpoint POST /api/user/client-info + capture fingerprint di webapp/script.js. (commit 6330d4f, sudah di-push & ditarik VPS)
8. [x] **Test Webhook Midtrans**: test_payment.py sudah ada (generate signature HMAC-SHA512 + kirim ke /webhook/qris). BELUM dijalankan di VPS (lihat tugas no.3 di bawah).

=====================================================
YANG BELUM DIBERESKAN (KERJAKAN INI, URUTAN PRIORITAS)
=====================================================

1. [ ] **Bersihkan sisa flow lama `req_access` (tombol mati)**:
   - Handler `req_access` di handlers/admin.py SUDAH DIHAPUS, tapi TOMBOLNYA masih ada di:
     - handlers/start.py:156, :245, :387 (tombol "🔓 Minta Izin Akses")
     - middlewares/premium_gate.py:53, :66, :81 (tombol saat banned/DB error/bukan VIP)
   - Tombol ini MATI (tidak ada handler, tidak exempt) -> user klik tidak ada respons. Ganti tombolnya jadi callback `menu_premium` atau `pkg_trial` / arahkan ke menu paket. Jangan biarkan tombol mati.
   - Handler approve_/reject_ di admin.py boleh dibiarkan (tidak berbahaya, hanya admin yang bisa akses) ATAU dihapus sekalian. Kalau dihapus, hapus juga import approve_user_access/reject_user_access dari admin.py.

2. [ ] **Panggil revoke_trial_access() di endpoint client-info**:
   - Fungsi revoke_trial_access() SUDAH ADA di queries.py:588 dan SUDAH DI-IMPORT di api_server.py:42, TAPI BELUM DIPANGGIL di mana-mana.
   - Di endpoint POST /api/user/client-info: saat find_trial_clash() menemukan tabrakan, sebelum raise HTTPException(403), panggil `await revoke_trial_access(user_id, "Multi-account terdeteksi (IP/fingerprint duplikat)")` supaya trial bandel langsung dicabut (is_banned=TRUE, premium_until=sekarang).
   - Ingat: revoke_trial_access hanya bekerja kalau package_type='trial'.

3. [ ] **Test Webhook Midtrans di VPS**:
   - Jalankan test_payment.py di VPS (lihat SOP di bawah) untuk memastikan /webhook/qris menerima signature valid dan mengaktifkan premium.
   - Perhatikan: test_payment.py saat ini generate signature format `timestamp|HMAC` di header `x-midtrans-signature` DAN `signature_key` di body. Webhook di api_server.py cek KEDUANYA. Kalau test gagal, samakan rumusnya dengan yang ada di webhook (baca api_server.py dulu), jangan ubah webhook membabi buta.

4. [ ] **Perbaiki bug handlers/premium.py:163**:
   - `is_premium, expired_at = await cek_status_vip(user_id)` -> cek_status_vip() return bool saja.
   - Ganti pakai get_user_premium_status(user_id) (return tuple) atau cek boolean saja. Import yang benar sudah ada? Cek import di premium.py dulu.

5. [ ] **BotFather (MANUAL oleh user, bukan Claude)**:
   - Hapus settingan Web App URL di Menu Button (biar tombol kiri bawah jadi `/start` biasa).
   - Set URL Mini App yang benar sesuai tunnel Cloudflare yang sedang aktif.

6. [ ] **WEBAPP_URL**: Saat ini hardcode di handlers/start.py:26. Setiap ganti tunnel Cloudflare, WAJIB update URL ini + restart bot. (Opsional diperbaiki: pindah ke config.py/env.)

=====================================================
CARA MENJALANKAN & EDIT DI VPS (SOP V7)
=====================================================

1. SSH ke VPS: `ssh temen@202.155.143.190 -p 21068` (Pass: Temen@Sandbox26)
2. Masuk project: `cd /root/bot_gym`
3. Update kode dari laptop: `git pull origin main`
4. Restart bot:
   ```bash
   pkill -9 -f "python main.py"
   rm bot.log
   nohup venv/bin/python main.py > bot.log 2>&1 &
   ```
5. Cek log:
   ```bash
   tail -f bot.log        # real-time, Ctrl+C untuk keluar
   tail -100 bot.log      # 100 baris terakhir
   ```
6. Jalankan Cloudflare Tunnel (di terminal terpisah):
   ```bash
   ./cloudflared tunnel --url http://localhost:8000
   ```
   *(Catat URL HTTPS yang muncul, update `WEBAPP_URL` di `handlers/start.py` & BotFather).*

[PERINTAH GIT DARI LAPTOP (Windows PowerShell)]:
```powershell
cd D:\bot_gym
git status
git add <file-yang-diubah>
git commit -m "pesan commit"
git push origin main
```

[PERINTAH TEST WEBHOOK (jalankan di VPS setelah bot nyala)]:
```bash
cd /root/bot_gym
venv/bin/python test_payment.py
```

=====================================================
CATATAN PENTING KEAMANAN PEMBAYARAN
=====================================================
- **JANGAN LUPA**: Di `api_server.py` kita pakai SHA512 Webhook Midtrans yang memvalidasi `signature_key` dari body.
- Webhook juga WAJIB header `x-midtrans-signature` format `timestamp|signature` (HMAC-SHA512 server_key atas timestamp|order_id|status|gross_amount), dan timestamp tidak boleh lebih tua 600 detik (is_signature_recent).
- Saat testing webhook manual, hitung signature dengan rumus Midtrans: `SHA512(order_id + status_code + gross_amount + ServerKey)` UNTUK signature_key di body. Untuk header, pakai format timestamp di atas. Baca api_server.py sebelum menebak rumus.
- Jangan pernah log `MIDTRANS_SERVER_KEY` ke console publik.
- .env di VPS berisi MIDTRANS_IS_PRODUCTION=true saat ini -> pastikan Server Key yang dipakai sesuai environment (sandbox vs production). Jangan tertukar.

=====================================================
RIWAYATsingkat PERUBAHAN (git log terakhir)
=====================================================
- 6330d4f feat: Anti-Bandel (multi-account: catat IP + fingerprint, tolak Trial kalau duplikat)
- 5f4ad78 Fix: Trial activation + remove old request access flow
- 9662195 Fix: Exempt payment/trial callbacks from middleware block
- ef790e4 Fix: add missing ADMIN_ID import in api_server.py
Branch: main. Remote: origin (GitHub telegram_bot_serbaguna).
