HANDOVER PROYEK GYMMATE TELEGRAM BOT & MINI APP — VERSI 4.0
STATUS: FASE 1-5 SELESAI, FASE 6 (REAL PAYMENT GATEWAY) READY
1. TEKNOLOGI YANG DIGUNAKAN
Komponen	Teknologi
Bahasa	Python 3.13 (Lokal) / Python 3.10 (VPS)
Framework Bot	aiogram v3.x
Database	PostgreSQL (Lokal pakai Docker, VPS pakai Native/Service)
DB Driver	asyncpg (murni async)
AI Engine	Groq API (AsyncGroq) — Model: gpt-oss, qwen, llama-scout, whisper
PDF Generator	fpdf2
Web Server	FastAPI + Uvicorn
Frontend Mini App	HTML, Vanilla JS, CSS (dipisah), Chart.js, marked.js
Barcode Scanner	opencv-contrib-python + httpx (OpenFoodFacts)
Scheduler	APScheduler (untuk reminder Pagi/Siang/Malam & Auto-cut VIP)
Payment Gateway	Mock QRIS (siap ganti ke Midtrans/Xendit asli)
2. STRUKTUR FOLDER PENTING
bot_instance.py — Inisialisasi Bot & Groq
main.py — Entry point, daftar Router, setup DB, jalankan Uvicorn & APScheduler
config.py — Load .env: TELEGRAM_TOKEN, GROQ_API_KEY, DATABASE_URL, ADMIN_ID, WEBHOOK_SECRET
api_server.py — FastAPI untuk Mini App & Webhook, sudah include app.mount("/static") untuk CSS/JS
/database/db.py — Connection pool asyncpg, setup tabel & migrasi schema
/database/queries.py — Semua query async, termasuk Admin, Stats, Streak/API, & Reminder
/handlers/ — start.py, calorie.py, progress.py, pt_chat.py, gym.py, equipment.py, meal_planner.py, export.py, admin.py, commands.py, premium.py
/middlewares/premium_gate.py — Satpam VIP, Banned check, dan Last Active tracker
/services/ — ai.py, pdf_generator.py, barcode_scanner.py, pt_chat.py, scheduler.py
/webapp/index.html, style.css, script.js — UI Mini App bersih
/scripts/backup_db.ps1 — Script backup database otomatis
3. FITUR YANG SUDAH SELESAI & JALAN DI VPS
3.1 Bot Telegram
Onboarding VIP — User baru minta akses dulu (VIP check duluan, bukan onboarding langsung).
Kalori Tracker — Foto makanan, Teks bebas, Voice Note, Scan Barcode.
Adaptive TDEE — Auto-adjust kalori.
Progress & Air — Catat minum & berat badan.
Chat PT AI — History & Profil, format Markdown rapi.
Program Gym — Mode Noob & Pro.
Scan Alat Gym & Meal Planner.
Export PDF (Kirim ke chat).
Command Menu — Lengkap termasuk /myprogress untuk lihat total progres seumur hidup.
Statistik & MyProgress.
3.2 Mini App / Web
Dashboard: Ringkasan Kalori, Widget Air, Grafik Chart.js.
Nutrisi: Log Makan, Log Barcode, Air & Berat, Meal Planner.
Gym: Statistik, Program, Log Latihan, Scan Alat.
Timeline Histori: Gabungan Makanan/Air/Berat/Workout. Ada tombol Delete (Hapus DB & Chart auto-refresh).
Chat PT AI di Mini App.
UX Desktop: Sub-tab (seperti Nutrisi/Gym) sekarang bisa di-klik-tahan-geser (Drag) dan di-scroll pakai roda mouse untuk pengguna laptop.
3.3 Admin System
Command /admin khusus ADMIN_ID.
Statistik User: Total, Aktif VIP, Expired, Banned, dan BANDEL (Expired tapi masih aktif dalam 24 jam).
List User dengan Filter & Pagination (Next/Prev).
Fitur KICK (Hard Ban): Mencabut akses, mengubah is_banned = TRUE, memberi alasan banned, dan mengirim notif ke user.
Fitur UNBAN: Mengembalikan akses (default 30 hari) dan menghapus status banned.
Tracking: Kolom last_active_at di DB update setiap kali user berinteraksi dengan bot.
3.4 Scheduler
Reminder Harian (Jam 08:00, 13:00, 20:00).
Auto-Cut VIP Expired.
3.5 Streak (API)
User harus log makanan tiap hari biar api nyala. Log air doang gak nambah streak.
3.6 Data Persistence & Backup
Schema DB Diperluas: is_banned, last_active_at, banned_at, banned_reason di tabel users.
Script scripts/backup_db.ps1: Backup database PostgreSQL ke file .sql lokal.
Git Ignore: Folder backups/ dan *.sql sudah di-ignore, aman dari kebocoran repo.
3.7 Security (Diperbarui)
Invite-Only System: User klik "Minta Izin", Admin approve.
Webhook QRIS dikunci pakai Header x-webhook-secret.
Middleware PremiumGate diupdate: Jika user di-BAN, dia tetap bisa akses /start atau /help untuk minta tolong/akses ulang (gak permanent block).
Fitur Auto-Unban: Jika Admin approve user yang di-ban, status banned otomatis hilang.
Pembersihan .env dari Git history.
4. UPDATE TERBARU (VPS DEPLOYMENT & MOCK PAYMENT)
4.1 Deployment VPS
Bot sudah di-deploy ke VPS (IP: 202.155.143.185, Port: 23054, User: temen).
Database di VPS menggunakan PostgreSQL Native (bukan Docker).
User DB: gymmate, Password: rahasia_gymmate, DB: gymmate_db.
Bot di VPS dijalankan menggunakan screen -S bot_gym agar tetap hidup saat SSH ditutup.
Library libgl1 dan libglib2.0-0 sudah diinstall di VPS untuk memperbaiki error OpenCV (cv2).
4.2 Mock QRIS (Sebelum Real Payment)
File handlers/premium.py sekarang menggunakan Mock QRIS.
Alur: User klik bayar → API generate QR (pakai api.qrserver.com) → User klik simulasi bayar → handler premium nembak webhook lokal http://127.0.0.1:8000/webhook/qris → status VIP aktif.
Webhook di api_server.py sudah siap menerima payload (transaction_id, user_id, amount, status).
5. TUGAS SELANJUTNYA (FASE 6: REAL PAYMENT GATEWAY)
No	Tugas	Detail
1	Daftar akun Midtrans Sandbox atau Xendit	Gratis, tanpa biaya bulanan.
2	Ganti Mock QRIS di handlers/premium.py	Dengan panggilan API asli (buat generate QR string asli).
3	Ganti URL gambar QR di handlers/premium.py	Pakai library QR generator Python (misal qrcode) biar gak bergantung ke api.qrserver.com.
4	Sesuaikan endpoint /webhook/qris di api_server.py	Dengan format payload asli dari Midtrans/Xendit (termasuk verifikasi signature key).
5	Setup Ngrok di VPS	Agar Mini App bisa dibuka (karena URL sebelumnya pakai ngrok lokal).
6	(Opsional) Beli domain murah	Contoh .my.id dan pasang Cloudflare Tunnel/SSL biar URL Mini App permanen.
6. CARA MENJALANKAN & EDIT DI VPS (SOP)
SSH ke VPS: ssh temen@202.155.143.185 -p 23054
Masuk ke project: cd /bot_gym
Aktifkan venv: source venv/bin/activate
Masuk ke screen bot: screen -r bot_gym (Tekan Ctrl+C untuk matiin bot sementara)
Update kode: git pull origin main
Jalanin bot: python main.py
Keluar dari screen (biarin bot jalan di bg): Tekan Ctrl+A lalu D
7. CATATAN PENTING
Jangan hapus file ini.
Git Branch aktif: main.
Repo GitHub: d4c080904/telegram_bot_serbaguna.
Kode lokal di laptop selalu di-push ke GitHub, lalu di-pull di VPS.
Jangan pernah commit file .env atau folder backups/ ke GitHub.
Aturan untuk AI baru / pembantu selanjutnya:
Baca blueprint ini sampai habis sebelum ngoding.
Jangan berhalusinasi (halu), jangan ngarang nama model/fungsi.
Jangan menghilangkan fitur yang sudah jalan (regresi dilarang keras).
Semua logika Python wajib async/await (aiogram, asyncpg, FastAPI).
Jika diminta kode, kasih full code (jangan cuma potongan) biar ga error.
Jika ada file yang berubah, selalu minta file aslinya dulu sebelum menimpa.
8. CATATAN KEAMANAN PEMBAYARAN (WAJIB DIPENUHI SEBELUM REAL PAYMENT)
No	Checklist	Alasan
1	Signature SHA512 diverifikasi di setiap webhook	Mencegah webhook palsu
2	Body mentah digunakan untuk verifikasi (bukan JSON yang sudah di-parse)	Signature dihitung dari body asli
3	order_id unik & sulit ditebak (UUID)	Mencegah order ID ditebak/dipalsukan
4	Cek idempotency (order_id sudah diproses?)	Mencegah double activation dari webhook duplikat
5	Cek gross_amount cocok dengan paket	Mencegah pembayaran kurang dari nominal
6	Hanya status settlement/capture/success yang aktivasi premium	Mencegah aktivasi dari status pending/expired
7	premium_until disimpan di DB, bukan di memori	Persisten setelah restart
8	Tidak log MIDTRANS_SERVER_KEY atau token sensitif	Mencegah kebocoran kredensial
9	Webhook rate-limited (khusus endpoint /webhook/qris)	Mencegah spam/flood
10	Sandbox digunakan untuk testing, Production hanya setelah KYC	Hindari uang nyata sebelum siap
9. LANGSUNGKAN UNTUK AI DI CHAT BARU

Jika kamu adalah AI yang baru diundang untuk melanjutkan proyek ini, silakan:

Baca dokumen di atas sampai habis.
Pahami arsitektur, aturan, dan status terbaru.
Jika diminta kode, berikan full code (jangan cuma potongan).
Jika ada file yang akan diubah, selalu minta file aslinya dulu sebelum menimpa.
Prioritas pertama saat ini: FASE 6 — Real Payment Gateway (Midtrans/Xendit asli, bukan Mock QRIS).