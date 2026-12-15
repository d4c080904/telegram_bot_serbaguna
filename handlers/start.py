import logging
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from keyboards.menus import (
    buat_menu_utama, teks_menu_utama,
    tombol_kembali, buat_tombol_gender
)
from utils.state import set_onboarding_wizard, get_onboarding_wizard, clear_onboarding_wizard, clear_gym_wizard
from database.queries import (
    get_user_profile, save_user_profile, get_total_air_hari_ini, get_berat_terakhir,
    set_chat_mode, cek_status_vip, get_statistik_user, get_user_full_stats,
    get_user_streak, toggle_reminder, get_total_makro_hari_ini,
    list_payment_packages, activate_trial, get_user_package_type
)
from database.db import get_db
from config import ADMIN_ID

logger = logging.getLogger(__name__)
router = Router()

# ✅ UPDATE URL CLOUDFLARE TUNNEL BARU
WEBAPP_URL = "https://transformation-dental-unit-strengths.trycloudflare.com"

async def buat_ringkasan_dashboard(user_id):
    air = await get_total_air_hari_ini(user_id)
    target_air = 2000
    persen = min((air / target_air) * 100, 100)

    bar_length = 10
    filled = int(bar_length * persen / 100)
    bar = "🟦" * filled + "⬜" * (bar_length - filled)

    berat_data = await get_berat_terakhir(user_id)
    berat_str = f"{berat_data[0]['berat']} kg" if berat_data else "Belum diisi"

    streak = await get_user_streak(user_id)

    # Tambahan: total kalori harian
    total_kalori, _ = await get_total_makro_hari_ini(user_id)

    return (
        "📊 <b>RINGKASAN HARI INI:</b>\n"
        f"🔥 Api (Streak): <b>{streak} Hari</b>\n"
        f"💧 Air: {bar} {int(persen)}% ({air}/{target_air} ml)\n"
        f"⚖️ Berat: {berat_str}\n"
        f"🍽️ Kalori Harian: <b>{total_kalori}</b> kcal\n"
    )

@router.message(Command("start", "menu"))
async def kirim_sambutan(message: Message, state: FSMContext):
    try:
        logger.info(f"User {message.from_user.id} mencet /start")
        await state.clear()
        user_id = str(message.from_user.id)
        await set_chat_mode(user_id, False)
        await clear_gym_wizard(user_id)

        is_admin = (user_id == str(ADMIN_ID))

        # Admin selalu bypass
        if is_admin:
            is_vip_db = True
            is_vip = True
        else:
            is_vip_db = await cek_status_vip(user_id)
            is_vip = is_vip_db

        if not is_vip:
            # USER BELUM BAYAR / EXPIRED - Tampilkan 3 paket
            logger.info(f"User {user_id} bukan VIP/Expired, tampilkan menu 3 paket.")
            packages = await list_payment_packages()

            # Filter hanya yang aktif dan urutkan: trial, vip14, vip30
            package_order = {'trial': 0, 'vip14': 1, 'vip30': 2}
            packages.sort(key=lambda p: package_order.get(p['package_id'], 99))

            teks = (
                "🔒 <b>AKSES TERBATAS</b>\n\n"
                "Untuk menggunakan GymMate, pilih paket di bawah:\n\n"
            )

            builder = InlineKeyboardBuilder()

            for pkg in packages:
                if pkg['package_id'] == 'trial':
                    teks += "🧪 <b>Trial 1 Hari</b> — <b>GRATIS</b>\n"
                    teks += "   Coba semua fitur premium 1 hari penuh\n\n"
                    builder.button(text="🧪 Coba Gratis 1 Hari", callback_data="pkg_trial")
                elif pkg['package_id'] == 'vip14':
                    teks += f"⚡ <b>VIP Hemat 14 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 2 minggu penuh\n\n"
                    builder.button(text=f"⚡ VIP 14 Hari - Rp {pkg['price']:,}", callback_data="pkg_vip14")
                elif pkg['package_id'] == 'vip30':
                    teks += f"👑 <b>VIP Sultan 30 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                    builder.button(text=f"👑 VIP 30 Hari - Rp {pkg['price']:,}", callback_data="pkg_vip30")

            teks += "━━━━━━━━━━━━━━━━━━━━\n"
            teks += "<i>Pilih paket untuk memulai. Trial gratis hanya 1x per akun Telegram.</i>"

            builder.adjust(1)
            builder.button(text="❓ Bantuan", callback_data="menu_help")
            builder.adjust(1)

            await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
            return

        # USER SUDAH VIP / ADMIN
        user = await get_user_profile(user_id)

        if not user:
            logger.info(f"User {user_id} VIP tapi belum punya profil, masuk Onboarding.")
            await set_onboarding_wizard(user_id, 'nama', {})
            await message.answer("Halo bro! 👋 Sebelum mulai, kenalin diri lu dulu ya.\n\nSiapa <b>nama panggilan</b> lu?", parse_mode="HTML")
            return

        logger.info(f"User {user_id} VIP dan punya profil, masuk Dashboard.")
        ringkasan = await buat_ringkasan_dashboard(user_id)
        teks = f"Halo <b>{user['nama']}</b>! 👋\n\n" + teks_menu_utama(ringkasan)
        await message.answer(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, is_vip))
    except Exception as e:
        logger.error(f"[start] error: {e}")

@router.message(Command("help"))
async def cmd_help(message: Message):
    try:
        user_id = str(message.from_user.id)
        is_vip_db = await cek_status_vip(user_id)
        is_admin = (user_id == str(ADMIN_ID))
        is_vip = is_vip_db or is_admin

        teks = (
            "❓ <b>BANTUAN & PANDUAN GYMBOT</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "<b>🍎 Kalori & Gula</b>\n→ Foto makanan buat hitung kalori otomatis.\n→ Bisa reply pesan hasil foto buat koreksi porsi.\n\n"
            "<b>💧 Progress & Air</b>\n→ Catat minum air & berat badan harian.\n\n"
            "<b>💪 Program Gym</b>\n→ Bikin program latihan (Noob/Pro).\n→ Catat log latihan harian.\n\n"
            "<b>💬 Chat PT AI</b>\n→ Tanya jawab seputar gym & nutrisi layaknya punya PT pribadi.\n\n"
            "<b>🔍 Scan Alat</b>\n→ Foto alat gym buat tau cara pakenya.\n\n"
            "<b>🍳 Meal Planner</b>\n→ Rekomendasi resep sesuai sisa kalori lu.\n\n"
            "<b>⚙️ Command Lain:</b>\n"
            "<code>/start</code> — Buka menu utama\n"
            "<code>/gym</code> — Langsung ke menu program gym\n"
            "<code>/stats</code> — Lihat statistik lu\n"
            "<code>/myprogress</code> — Progres sepanjang masa\n"
            "<code>/reminder</code> — Pengingat harian\n"
            "<code>/cancel</code> — Batalin input yang lagi jalan"
        )

        builder = InlineKeyboardBuilder()
        if not is_vip:
            builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
        builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")

        await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[cmd_help] error: {e}")

@router.message(Command("reminder"))
async def cmd_reminder(message: Message):
    try:
        status = await toggle_reminder(str(message.from_user.id))
        if status:
            await message.answer(
                "✅ Pengingat harian <b>DINYALAKAN</b>.\n\n"
                "Bot bakal ngingetin lu tiap:\n"
                "🌅 08:00 (Sarapan)\n"
                "☀️ 13:00 (Makan Siang)\n"
                "🌙 20:00 (Makan Malam / Closing)\n\n"
                "<i>(Kalau lu udah log makanan dalam 4 jam terakhir, bot bakal diem biar gak spam).</i>",
                parse_mode="HTML"
            )
        else:
            await message.answer("🔕 Pengingat harian <b>DIMATIKAN</b>. Lu gak bakal diganggu lagi.", parse_mode="HTML")
    except Exception as e:
        logger.error(f"[cmd_reminder] error: {e}")

async def proses_onboarding(message: Message, wizard: dict):
    user_id = str(message.from_user.id)
    step = wizard['step']
    data = wizard['data']
    teks = message.text.strip()

    if step == 'nama':
        data['nama'] = teks
        await set_onboarding_wizard(user_id, 'umur', data)
        await message.answer(f"Oke <b>{teks}</b>! Umur lu berapa tahun? (Ketik angka aja)", parse_mode="HTML")
    elif step == 'umur':
        try:
            umur = int(teks)
            if umur < 10 or umur > 100:
                await message.answer("Umur harus antara 10-100 ya.")
                return
            data['umur'] = umur
            await set_onboarding_wizard(user_id, 'berat', data)
            await message.answer("Berat badan lu berapa kg? (Contoh: 65.5)")
        except ValueError:
            await message.answer("Tolong ketik angka aja ya.")
    elif step == 'berat':
        try:
            berat = float(teks.replace(',', '.'))
            data['berat'] = berat
            await set_onboarding_wizard(user_id, 'tinggi', data)
            await message.answer("Tinggi badan lu berapa cm? (Contoh: 170)")
        except ValueError:
            await message.answer("Tolong ketik angka aja ya.")
    elif step == 'tinggi':
        try:
            tinggi = float(teks.replace(',', '.'))
            data['tinggi'] = tinggi
            await set_onboarding_wizard(user_id, 'gender', data)
            await message.answer("Terakhir nih, jenis kelamin lu apa? Pencet tombol di bawah ya 👇", reply_markup=buat_tombol_gender())
        except ValueError:
            await message.answer("Tolong ketik angka aja ya.")

@router.callback_query(F.data.startswith("onboard_gender_"))
async def callback_gender(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        wizard = await get_onboarding_wizard(user_id)

        if not wizard or wizard['step'] != 'gender':
            await callback.message.answer("Sesi onboarding lu udah berakhir. Ketik /start lagi ya.")
            return

        data = wizard['data']
        gender = "L" if callback.data == "onboard_gender_L" else "P"

        await save_user_profile(user_id, data['nama'], data['umur'], data['berat'], data['tinggi'], gender)
        await clear_onboarding_wizard(user_id)

        ringkasan = await buat_ringkasan_dashboard(user_id)

        is_vip_db = await cek_status_vip(user_id)
        is_admin = (user_id == str(ADMIN_ID))
        is_vip = is_vip_db or is_admin

        if not is_vip:
            builder = InlineKeyboardBuilder()
            builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
            teks = f"✅ Mantap! Data lu udah disimpen.\n\nTapi untuk masuk, lu harus pilih paket dulu (Trial gratis atau beli VIP)."
            await callback.message.edit_text(teks, reply_markup=builder.as_markup())
            return

        teks = f"✅ Mantap! Data lu udah disimpen.\n\nHalo <b>{data['nama']}</b>! 👋\n\n" + teks_menu_utama(ringkasan)

        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, is_vip))
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, is_vip))

    except Exception as e:
        logger.error(f"[callback_gender] error: {e}")

@router.callback_query(F.data == "menu_utama")
async def callback_menu_utama(callback: CallbackQuery, state: FSMContext):
    try:
        await state.clear()
        await callback.answer()
        user_id = str(callback.from_user.id)
        await set_chat_mode(user_id, False)
        await clear_gym_wizard(user_id)

        user = await get_user_profile(user_id)
        nama = user['nama'] if user else "Bro"

        ringkasan = await buat_ringkasan_dashboard(user_id)

        is_vip_db = await cek_status_vip(user_id)
        is_admin = (user_id == str(ADMIN_ID))
        is_vip = is_vip_db or is_admin

        teks = f"Halo <b>{nama}</b>! 👋\n\n" + teks_menu_utama(ringkasan)

        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, is_vip))
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, is_vip))
    except Exception as e:
        logger.error(f"[menu_utama] error: {e}")

@router.message(Command("stats"))
async def cmd_stats(message: Message):
    try:
        user_id = str(message.from_user.id)
        stats = await get_statistik_user(user_id)

        teks = (
            "📊 <b>STATISTIK GYM LU</b>\n"
            "━━━━━━━━━━━━━━━━━━━\n\n"
            f"🍎 Log Makanan: <b>{stats['makanan']} kali</b>\n"
            f"💧 Log Air Minum: <b>{stats['air']} kali</b>\n"
            f"💪 Log Latihan: <b>{stats['gym']} kali</b>\n\n"
            "<i>Terus pakai bot ini biar badan makin gede!</i> 🚀"
        )
        await message.answer(teks, parse_mode="HTML", reply_markup=tombol_kembali())
    except Exception as e:
        logger.error(f"[cmd_stats] error: {e}")

@router.message(Command("myprogress"))
async def cmd_myprogress(message: Message):
    try:
        import datetime
        user_id = str(message.from_user.id)
        stats = await get_user_full_stats(user_id)

        if not stats or stats['days_active'] == 0:
            await message.answer("📊 <b>Belum ada data progres</b>\n\nMulai catat makanan, air minum, atau latihan dulu ya.", parse_mode="HTML", reply_markup=tombol_kembali())
            return

        weight_str = "Belum ada data"
        if stats['first_weight'] and stats['last_weight']:
            diff = stats['last_weight'] - stats['first_weight']
            if diff > 0: weight_str = f"{stats['first_weight']} → {stats['last_weight']} kg (🔴 +{diff:.1f} kg)"
            elif diff < 0: weight_str = f"{stats['first_weight']} → {stats['last_weight']} kg (🟢 {diff:.1f} kg)"
            else: weight_str = f"{stats['first_weight']} → {stats['last_weight']} kg (⚪ Stabil)"
        elif stats['last_weight']: weight_str = f"{stats['last_weight']} kg"

        teks = (
            "📊 <b>PROGRES LU SEJAUH INI</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📅 Aktif sejak: <b>{stats['first_date']}</b>\n"
            f"⏱️ Total hari aktif: <b>{stats['days_active']} hari</b>\n\n"
            f"🍽️ <b>MAKANAN</b>\n   • Dicatat: <b>{stats['total_food']} kali</b>\n   • Total kalori: <b>{stats['total_kalori']:,} kcal</b>\n\n"
            f"💧 <b>AIR MINUM</b>\n   • Dicatat: <b>{stats['total_water']} kali</b>\n   • Total air: <b>{stats['total_water_ml']:,} ml</b>\n\n"
            f"🏋️ <b>LATIHAN</b>\n   • Dicatat: <b>{stats['total_workout']} kali</b>\n   • Total kalori terbakar: <b>{stats['total_burned']:,} kcal</b>\n\n"
            f"⚖️ <b>BERAT BADAN</b>\n   • {weight_str}\n\n"
            "━━━━━━━━━━━━━━━━━━━\nTerus konsisten ya bro! 💪"
        )
        await message.answer(teks, parse_mode="HTML", reply_markup=tombol_kembali())
    except Exception as e:
        logger.error(f"[cmd_myprogress] error: {e}")
        await message.answer("❌ Gagal ambil data progres. Coba lagi nanti.")

@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    try:
        await state.clear()
        await message.answer("✅ Aksi berhasil dibatalkan.\nKetik /start atau klik tombol di bawah untuk kembali ke menu utama.", reply_markup=tombol_kembali())
    except Exception as e:
        logger.error(f"[cmd_cancel] error: {e}")

@router.callback_query(F.data == "menu_stats")
async def callback_menu_stats(callback: CallbackQuery):
    try:
        user_id = str(callback.from_user.id)
        stats = await get_statistik_user(user_id)
        await callback.answer()
        teks = (
            "📊 <b>STATISTIK GYM LU</b>\n"
            "━━━━━━━━━━━━━━━━━━━\n\n"
            f"🍎 Log Makanan: <b>{stats['makanan']} kali</b>\n"
            f"💧 Log Air Minum: <b>{stats['air']} kali</b>\n"
            f"💪 Log Latihan: <b>{stats['gym']} kali</b>\n\n"
            "<i>Terus pakai bot ini biar badan makin gede!</i> 🚀"
        )
        try: await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=tombol_kembali())
        except Exception: await callback.message.answer(teks, parse_mode="HTML", reply_markup=tombol_kembali())
    except Exception as e: logger.error(f"[menu_stats] error: {e}")

@router.callback_query(F.data == "menu_help")
async def callback_menu_help(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        is_vip_db = await cek_status_vip(user_id)
        is_admin = (user_id == str(ADMIN_ID))
        is_vip = is_vip_db or is_admin
        teks = (
            "❓ <b>BANTUAN & PANDUAN GYMBOT</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "<b>🍎 Kalori & Gula</b>\n→ Foto makanan buat hitung kalori otomatis.\n→ Bisa reply pesan hasil foto buat koreksi porsi.\n\n"
            "<b>💧 Progress & Air</b>\n→ Catat minum air & berat badan harian.\n\n"
            "<b>💪 Program Gym</b>\n→ Bikin program latihan (Noob/Pro).\n→ Catat log latihan harian.\n\n"
            "<b>💬 Chat PT AI</b>\n→ Tanya jawab seputar gym & nutrisi layaknya punya PT pribadi.\n\n"
            "<b>🔍 Scan Alat</b>\n→ Foto alat gym buat tau cara pakenya.\n\n"
            "<b>🍳 Meal Planner</b>\n→ Rekomendasi resep sesuai sisa kalori lu.\n\n"
            "<b>⚙️ Command Lain:</b>\n"
            "<code>/start</code> — Buka menu utama\n<code>/gym</code> — Langsung ke menu program gym\n<code>/stats</code> — Lihat statistik lu\n<code>/myprogress</code> — Progres sepanjang masa\n<code>/reminder</code> — Pengingat harian\n<code>/cancel</code> — Batalin input yang lagi jalan"
        )
        builder = InlineKeyboardBuilder()
        if not is_vip: builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
        builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
        try: await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception: await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e: logger.error(f"[menu_help] error: {e}")


# ==========================================
# --- CALLBACK HANDLERS UNTUK PAKET PEMBAYARAN ---
# ==========================================

@router.callback_query(F.data == "pkg_trial")
async def callback_pkg_trial(callback: CallbackQuery):
    """User pilih Trial 1 Hari Gratis - Auto activate (anti-bandel: 1x per user)"""
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)

        # Cek apakah user sudah pernah trial (1x per akun Telegram)
        existing_pkg = await get_user_package_type(user_id)
        if existing_pkg == 'trial':
            await callback.answer("❌ Lu udah pernah pakai Trial gratis sebelumnya!", show_alert=True)
            return

        # Cek klaim trial di tabel trial_claims (anti-bandel multi-account)
        # IP/fingerprint tidak tersedia di Telegram polling, cuma lewat Mini App (HTTP).
        # Di sini cuma cek user_id-nya sudah pernah klaim apa belum.
        from database.queries import has_already_claimed_trial
        # IP tidak diketahui di sini, cek pakai user_id saja di trial_claims
        async with await get_db() as conn:
            row = await conn.fetchrow("SELECT id FROM trial_claims WHERE user_id = $1", str(user_id))
            if row:
                await callback.answer("❌ Lu udah pernah klaim Trial gratis!", show_alert=True)
                return

        # Aktifkan trial
        success = await activate_trial(user_id)
        if not success:
            await callback.answer("❌ Gagal mengaktifkan trial. Coba lagi nanti.", show_alert=True)
            return

        # Catat klaim Trial untuk anti-bandel (IP/fingerprint diisi saat buka Mini App)
        from database.queries import record_trial_claim
        await record_trial_claim(user_id, ip=None, fingerprint=None)

        # Langsung minta onboarding jika belum punya profil
        user = await get_user_profile(user_id)
        if not user:
            await set_onboarding_wizard(user_id, 'nama', {})
            await callback.message.edit_text(
                "🎉 <b>TRIAL 1 HARI DIAKTIFKAN!</b>\n\n"
                "Selamat! Lu sekarang bisa akses semua fitur GymMate selama 1 hari GRATIS! 🔥\n\n"
                "Sebelum mulai, kenalin diri lu dulu ya.\n\nSiapa <b>nama panggilan</b> lu?",
                parse_mode="HTML"
            )
            return

        # Sudah punya profil, masuk dashboard
        from keyboards.menus import buat_menu_utama, teks_menu_utama
        ringkasan = await buat_ringkasan_dashboard(user_id)
        teks = f"🎉 <b>TRIAL 1 HARI DIAKTIFKAN!</b>\n\nSelamat! Lu sekarang bisa akses semua fitur GymMate selama 1 hari GRATIS! 🔥\n\nHalo <b>{user['nama']}</b>! 👋\n\n" + teks_menu_utama(ringkasan)

        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, True))
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, True))

    except Exception as e:
        logger.error(f"[pkg_trial] error: {e}")
        await callback.answer("❌ Terjadi kesalahan.", show_alert=True)


@router.callback_query(F.data == "pkg_vip14")
async def callback_pkg_vip14(callback: CallbackQuery):
    """User pilih VIP Hemat 14 Hari - Arahkan ke pembayaran"""
    try:
        await callback.answer("⏳ Mengambil detail paket...")
        user_id = str(callback.from_user.id)

        from database.queries import get_payment_package
        from services.payment import create_qris_transaction
        import uuid, io, qrcode
        from aiogram.types import BufferedInputFile

        pkg = await get_payment_package("vip14")
        if not pkg:
            await callback.answer("❌ Paket tidak ditemukan.", show_alert=True)
            return

        trx_id = str(uuid.uuid4())[:8].upper()
        result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=pkg['price'])
        if not result:
            await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
            return

        # Store the transaction in DB first (pending) so webhook can complete it
        from database.queries import catat_payment_event
        await catat_payment_event(trx_id, user_id, pkg['price'], "PENDING")

        qr_url = result.get("qr_url") or result.get("qr_string")
        if not qr_url:
            await callback.answer("❌ QRIS URL tidak tersedia dari Midtrans.", show_alert=True)
            return

        # Generate QR code image from the QRIS string/URL
        qr_img = qrcode.make(qr_url)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        buf.seek(0)

        teks = (
            f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
            f"📦 Nominal: <b>Rp {pkg['price']:,}</b>\n"
            f"📋 Order ID: {trx_id}\n\n"
            "Silakan scan QR code di bawah untuk membayar.\n"
            "Setelah selesai, bot akan mengaktifkan VIP otomatis."
        )
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        builder = InlineKeyboardBuilder()
        builder.button(text="🔄 Cek Status Pembayaran", callback_data=f"check_status_{trx_id}")
        builder.button(text="🔙 Kembali ke Menu Paket", callback_data="menu_utama")
        builder.adjust(1)

        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer_photo(
            BufferedInputFile(buf.read(), filename=f"qris_{trx_id}.png"),
            caption=teks,
            parse_mode="HTML",
            reply_markup=builder.as_markup(),
        )

    except Exception as e:
        logger.error(f"[pkg_vip14] error: {e}")
        await callback.answer("❌ Terjadi kesalahan.", show_alert=True)


@router.callback_query(F.data == "pkg_vip30")
async def callback_pkg_vip30(callback: CallbackQuery):
    """User pilih VIP Sultan 30 Hari - Arahkan ke pembayaran"""
    try:
        await callback.answer("⏳ Mengambil detail paket...")
        user_id = str(callback.from_user.id)

        from database.queries import get_payment_package
        from services.payment import create_qris_transaction
        import uuid, io, qrcode
        from aiogram.types import BufferedInputFile

        pkg = await get_payment_package("vip30")
        if not pkg:
            await callback.answer("❌ Paket tidak ditemukan.", show_alert=True)
            return

        trx_id = str(uuid.uuid4())[:8].upper()
        result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=pkg['price'])
        if not result:
            await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
            return

        # Store the transaction in DB first (pending) so webhook can complete it
        from database.queries import catat_payment_event
        await catat_payment_event(trx_id, user_id, pkg['price'], "PENDING")

        qr_url = result.get("qr_url") or result.get("qr_string")
        if not qr_url:
            await callback.answer("❌ QRIS URL tidak tersedia dari Midtrans.", show_alert=True)
            return

        # Generate QR code image from the QRIS string/URL
        qr_img = qrcode.make(qr_url)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        buf.seek(0)

        teks = (
            f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
            f"📦 Nominal: <b>Rp {pkg['price']:,}</b>\n"
            f"📋 Order ID: {trx_id}\n\n"
            "Silakan scan QR code di bawah untuk membayar.\n"
            "Setelah selesai, bot akan mengaktifkan VIP otomatis."
        )
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        builder = InlineKeyboardBuilder()
        builder.button(text="🔄 Cek Status Pembayaran", callback_data=f"check_status_{trx_id}")
        builder.button(text="🔙 Kembali ke Menu Paket", callback_data="menu_utama")
        builder.adjust(1)

        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer_photo(
            BufferedInputFile(buf.read(), filename=f"qris_{trx_id}.png"),
            caption=teks,
            parse_mode="HTML",
            reply_markup=builder.as_markup(),
        )

    except Exception as e:
        logger.error(f"[pkg_vip30] error: {e}")
        await callback.answer("❌ Terjadi kesalahan.", show_alert=True)