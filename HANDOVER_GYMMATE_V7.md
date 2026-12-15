=====================================================
BLUEPRINT & HANDOVER PROJECT: GYMMATE TELEGRAM BOT & MINI APP
VERSI: 7.0 (ENTERPRISE - BOT-CENTRIC PAYMENT, SECURITY HARDENING & ANTI-ABUSE)
TANGGAL UPDATE: 15 DESEMBER 2026
=====================================================

[PROMPT SAKTI UNTUK CHAT BARU / CLAUDE]:
"Halo Claude, gw mau lanjutin project GymMate. Tolong baca file HANDOVER_GYMMATE_V7.md ini sampai habis. Pahami arsitektur, aturan, status terbaru, dan daftar tugas yang belum selesai. Setelah itu, kita akan lanjut mengeksekusi sisa tugas yang ada di Blueprint V7 ini. Jangan menghilangkan fitur yang sudah ada, dan selalu kasih full code jika diminta."

[ATURAN KETAT UNTUK AI BARU]:
1. BACA BLUEPRINT INI SAMPAI HABIS SEBELUM NGODING.
2. JANGAN BERHALUSINASI (HALU), JANGAN NGARANG NAMA MODEL/FUNGSI.
3. JANGAN MENGHILANGKAN FITUR YANG SUDAH JALAN (REGRESI DILARANG KERAS).
4. SEMUA LOGIKA PYTHON WAJIB ASYNC/AWAIT (aiogram, asyncpg, FastAPI).
5. JIKA DIMINTA KODE, KASIH FULL CODE (JANGAN CUMA POTONGAN) BIAR GA ERROR.
6. JIKA ADA FILE YANG BERUBAH, SELALU MINTA FILE ASLINYA DULU SEBELUM MENIMPA.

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
- Payment Gateway: Midtrans Sandbox / Production (QRIS)
- Tunnel: Cloudflare Tunnel (cloudflared)

[STRUKTUR FOLDER PENTING SAAT INI]:
- bot_instance.py, main.py, config.py
- api_server.py (FastAPI: /api/*, /webhook/qris, app.mount static)
- /database/db.py, /database/queries.py
- /handlers/ (start.py, calorie.py, progress.py, premium.py, admin.py, dll)
- /middlewares/premium_gate.py (VIP check, banned check, last active)
- /services/ (ai.py, scheduler.py, payment.py (Midtrans API), pt_chat.py, pdf_generator.py, barcode_scanner.py)
- /webapp/index.html, style.css, script.js (UI Chart Premium)
- test_payment.py (Testing Webhook Signature Midtrans)
- /scripts/backup_db.ps1

=====================================================
STATUS PROJECT: FASE 1-7 SELESAI + AUDIT KEAMANAN SELESAI
=====================================================

[RINGKASAN FITUR & PEMBARUAN YANG SUDAH KELAR (FASE 7 + AUDIT KEAMANAN)]:

1. **Database & Paket Pembayaran**:
   - Kolom `package_type` ditambahkan pada tabel `users`.
   - 3 paket resmi di database `payment_packages`:
     • 🧪 `trial` (Rp 0, 1 Hari) — Gratis untuk user baru.
     • ⚡ `vip14` (Rp 25.000, 14 Hari) — VIP Hemat.
     • 👑 `vip30` (Rp 49.000, 30 Hari) — VIP Sultan.

2. **Auto-Cleanup Trial Expired**:
   - Fungsi `auto_clean_expired_trials()` di `database/queries.py`.
   - Scheduler harian di `services/scheduler.py` berjalan setiap jam 03:00 pagi.
   - Menghapus PERMANEN seluruh data user (profile, food_logs, water, weight, workout, chat_history) bagi user trial yang expired > 3 hari.

3. **Bot-Centric Payment & Gatekeeper UI**:
   - `handlers/start.py`: User non-VIP / expired ditampilkan pilihan 3 paket (Trial, VIP 14 Hari, VIP 30 Hari).
   - User memilih Trial -> Langsung aktif 1 hari + masuk onboarding.
   - User memilih VIP14/VIP30 -> Bot mengirimkan QRIS Midtrans sesuai harga & durasi.
   - `handlers/premium.py`: Menampilkan paket dinamis dari DB dan menggenerate QRIS.

4. **Perbaikan Keamanan & Auth API (Hasil Audit)**:
   - **Fix Error 403 Web Dashboard Admin**: `get_vip_user()` di `api_server.py` menambahkan verifikasi `ADMIN_ID` dari `initData`, sehingga Admin selalu memiliki akses penuh tanpa error 403.
   - **Penutupan Auth Bypass**: Hapus total fallback `?user_id=` yang tidak aman pada API Mini App. Semua request wajib membawa header `X-Telegram-Init-Data`.
   - **Perlindungan Replay Attack & Timing Attack**:
     • `verify_telegram_data()` menggunakan `hmac.compare_digest()`.
     • Validasi `auth_date` pada Telegram `initData` (maksimal 24 jam).
   - **Standardisasi Webhook Midtrans**:
     • Verifikasi HMAC-SHA512 `signature_key` dari body JSON + verifikasi timestamp header.
     • Rate-limiter `check_webhook_rate_limit()` dipindahkan ke baris paling awal handler.
   - **Fix Broken Object Ownership**:
     • Endpoint `/api/payment/check` memfilter `AND user_id = $2` pada database query.
     • Durasi VIP dihitung berdasarkan `amount` transaksi yang dicatat, bukan hardcode.
   - **Upload Security**:
     • Endpoint `/api/log_food`, `/api/log_barcode`, `/api/scan_equipment` membatasi ukuran file max 5 MB dan memvalidasi magic bytes header gambar (JPEG/PNG/GIF/BMP).
   - **Fail-Closed Middleware & Masking Log**:
     • `PremiumGateMiddleware` memblokir akses jika terjadi error database (fail-closed).
     • Pencatatan log pesan user dikoreksi dengan masking/truncating.
   - **Hardcoding Configuration Removed**:
     • `config.py` mewajibkan variabel `.env` (`ADMIN_ID`, `WEBHOOK_SECRET`, `MIDTRANS_SERVER_KEY`, `PAYMENT_CALLBACK_URL`), raise error jika kosong.

=====================================================
TUGAS SELANJUTNYA (FASE 8: DEPLOYMENT, ANTI-BANDEL & OPERASIONAL)
=====================================================

1. [ ] **Commit & Deploy Perbaikan ke VPS**:
   - Commit & push perubahan terbaru dari lokal ke GitHub:
     ```bash
     git add -A
     git commit -m "Security fixes & Handover V7 update"
     git push origin main
     ```
   - Di VPS:
     ```bash
     cd /root/bot_gym
     git pull origin main
     pkill -9 -f "python main.py"
     nohup venv/bin/python main.py > bot.log 2>&1 &
     ```

2. [ ] **Kelola File .env di VPS**:
   - Pastikan `.env` VPS memuat semua variabel wajib:
     ```env
     TELEGRAM_TOKEN=...
     GROQ_API_KEY=...
     DATABASE_URL=...
     ADMIN_ID=7193308926
     WEBHOOK_SECRET=...
     MIDTRANS_SERVER_KEY=...
     PAYMENT_CALLBACK_URL=https://<domain_vps>/webhook/qris
     ```

3. [ ] **Pengaturan BotFather**:
   - Set **Menu Button URL** ke Cloudflare Tunnel URL aktif (contoh: `https://seasonal-receipt-national-cant.trycloudflare.com`).

4. [ ] **Sistem Anti-Bandel / Anti Multi-Account (Lanjutan)**:
   - Pencatatan IP Address user saat `/start` dan saat akses Mini App ke database.
   - Penambahan Device Fingerprinting di `webapp/script.js` (misal menggunakan FingerprintJS) untuk memblokir klaim Trial berulang dari HP/Device yang sama.

5. [ ] **Pembersihan Git History & Secrets Rotation**:
   - Jalankan `git filter-repo` atau BFG Repo Cleaner untuk menghapus file data sensitive `laporan_gymmate_7193308926.pdf` dari seluruh Git history.
   - Rotasi `WEBHOOK_SECRET` dan `MIDTRANS_SERVER_KEY`.
   - Ubah repositori GitHub dari Public menjadi Private.

=====================================================
SOP DEPLOYMENT DI VPS
=====================================================
1. SSH ke VPS: `ssh temen@202.155.143.190 -p 21068` (Pass: Temen@Sandbox26)
2. Masuk project: `cd /root/bot_gym`
3. Update kode dari GitHub: `git pull origin main`
4. Restart bot:
   ```bash
   pkill -9 -f "python main.py"
   rm bot.log
   nohup venv/bin/python main.py > bot.log 2>&1 &
   ```
5. Cek Log: `tail -f bot.log`
6. Jalankan Cloudflare Tunnel (di terminal terpisah jika tidak menggunakan service background):
   ```bash
   ./cloudflared tunnel --url http://localhost:8000
   ```
   *(Update `WEBAPP_URL` di `handlers/start.py` & BotFather jika URL tunnel berubah).*

=====================================================
CATATAN KEAMANAN PEMBAYARAN MIDTRANS
=====================================================
- Signature webhook diverifikasi secara ganda (Header timestamp age check + Body HMAC-SHA512).
- Pemanggilan `/api/payment/check` wajib menyertakan `user_id` yang terverifikasi dari `initData`.
- Jangan pernah mencetak atau men-log `MIDTRANS_SERVER_KEY` di log publik.
=====================================================
