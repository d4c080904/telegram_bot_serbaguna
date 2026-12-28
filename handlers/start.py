import logging
import re
from urllib.parse import quote
from aiogram import Router, F
from aiogram.filters import Command, CommandObject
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
    list_payment_packages, activate_trial, get_user_package_type,
    get_user_reminder_times, set_user_reminder_times,
    save_wizard_state, delete_wizard_state, get_user_subscription_info
)
from database.db import get_db
from services.referral import (
    record_referral_pending,
    get_referral_stats,
    calculate_vip30_discount,
    save_payment_metadata,
)
from services.timezone import get_user_timezone, set_user_timezone
from config import ADMIN_ID, WEBAPP_URL

logger = logging.getLogger(__name__)
router = Router()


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

    total_kalori, _ = await get_total_makro_hari_ini(user_id)

    is_admin = (str(user_id) == str(ADMIN_ID))
    sub = await get_user_subscription_info(user_id, is_admin=is_admin)
    if sub["is_admin"]:
        paket_line = "👑 Paket: <b>Admin (Unlimited)</b>\n"
    elif sub["is_active"]:
        ikon = "⚠️" if sub["is_expiring_soon"] else ("🧪" if sub["package_type"] == "trial" else "👑")
        paket_line = (
            f"{ikon} Masa Aktif ({sub['package_label']}): <b>{sub['remaining_text']}</b>\n"
            f"   <i>Berakhir: {sub['premium_until_wib']}</i>\n"
        )
    else:
        paket_line = "🔒 Masa Aktif: <b>Sudah habis</b>\n"

    return (
        f"{paket_line}\n"
        "📊 <b>RINGKASAN HARI INI:</b>\n"
        f"🔥 Api (Streak): <b>{streak} Hari</b>\n"
        f"💧 Air: {bar} {int(persen)}% ({air}/{target_air} ml)\n"
        f"⚖️ Berat: {berat_str}\n"
        f"🍽️ Kalori Harian: <b>{total_kalori}</b> kcal\n"
    )


async def _build_referral_menu(user_id: str, bot):
    """Susun teks & tombol menu Referral & Diskon VIP 30 Hari."""
    stats = await get_referral_stats(user_id)
    try:
        me = await bot.get_me()
        bot_username = me.username or "GymmateV2_bot"
    except Exception:
        bot_username = "GymmateV2_bot"

    ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}"
    share_text = quote(
        "Cobain GymMate bro! Tinggal foto makanan langsung keluar kalori & protein + ada PT AI pribadi. Daftar lewat link gw:"
    )
    share_url = f"https://t.me/share/url?url={quote(ref_link)}&text={share_text}"

    pts = stats["available_points"]
    disc = stats["discount_amount"]

    if disc > 0:
        status_diskon = (
            f"✅ <b>DISKON SIAP DIPAKAI: Rp {disc:,}</b> ({stats['tier_label']})\n"
            f"   <i>Otomatis kepotong pas beli/perpanjang VIP 30 Hari (kepotong {stats['points_to_spend']} poin saat bayar sukses).</i>"
        )
    else:
        kurang = max(0, 3 - pts)
        status_diskon = f"🔒 Belum kebuka (kurang <b>{kurang} teman bayar VIP lagi</b> buat diskon Rp 5.000)"

    if stats["next_target"] and disc > 0:
        sisa_next = stats["next_target"] - pts
        progress_line = f"📈 Tabung <b>{sisa_next} poin lagi</b> buat naik ke diskon <b>Rp {stats['next_discount']:,}</b>!"
    elif disc >= 15000:
        progress_line = "🏆 Udah mentok di <b>Diskon Maksimal Rp 15.000</b>!"
    else:
        progress_line = "🎯 Target terdekat: <b>3 teman bayar VIP → Diskon Rp 5.000</b>"

    teks = (
        "🎁 <b>PROGRAM REFERRAL & DISKON VIP 30 HARI</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Ajak teman gym lu pakai GymMate! Begitu teman yang lu ajak <b>upgrade VIP pertama kali</b>, lu dapat <b>+1 Poin Referral Sah</b>.\n\n"
        "💸 <b>Tier Diskon (Khusus VIP 30 Hari, mentok Rp 15.000):</b>\n"
        "• <b>3 poin</b> → Diskon <b>Rp 5.000</b> (jadi Rp 44.000)\n"
        "• <b>6 poin</b> → Diskon <b>Rp 10.000</b> (jadi Rp 39.000)\n"
        "• <b>9+ poin</b> → Diskon <b>Rp 15.000 MAX</b> (jadi Rp 34.000)\n\n"
        "📊 <b>Statistik Referral Lu:</b>\n"
        f"• Total klik link: <b>{stats['total_invited']}</b> (Pending: {stats['pending_count']} | Sah: {stats['qualified_count']})\n"
        f"• Poin aktif siap pakai: <b>{pts} poin</b>\n"
        f"• {status_diskon}\n"
        f"• {progress_line}\n\n"
        "🔗 <b>Link Referral Lu (tap untuk copy):</b>\n"
        f"<code>{ref_link}</code>"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="📤 Bagikan Link ke Teman", url=share_url)
    if disc > 0:
        builder.button(text=f"👑 Pakai Diskon Rp {disc:,} (VIP 30 Hari)", callback_data="pay_vip30")
    builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
    builder.adjust(1)
    return teks, builder.as_markup()


async def _build_custom_reminder_menu(user_id: str):
    """Susun teks & keyboard menu Pengingat Custom + Zona Waktu (WIB/WITA/WIT)."""
    times = await get_user_reminder_times(user_id) or {
        "pagi": "08:00",
        "siang": "13:00",
        "malam": "20:00",
    }
    tz_info = await get_user_timezone(user_id)
    tz_label = tz_info["tz_label"]

    enabled = True
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow(
                "SELECT reminder_enabled FROM users WHERE user_id = $1",
                str(user_id),
            )
            if row is not None and row["reminder_enabled"] is not None:
                enabled = bool(row["reminder_enabled"])
    except Exception as e:
        logger.warning(f"Gagal baca reminder_enabled user {user_id}: {e}")

    status_str = "✅ <b>AKTIF</b>" if enabled else "🔕 <b>NONAKTIF</b>"
    toggle_label = "🔕 Matikan Pengingat" if enabled else "🔔 Nyalakan Pengingat"

    teks = (
        f"🕰️ <b>PENGINGAT CUSTOM ({tz_label})</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Status: {status_str}\n"
        f"🌍 Zona Waktu: <b>{tz_label}</b> ({tz_info['tz_name']})\n\n"
        f"🌅 Pagi (Sarapan): <b>{times['pagi']} {tz_label}</b>\n"
        f"☀️ Siang (Makan Siang): <b>{times['siang']} {tz_label}</b>\n"
        f"🌙 Malam (Closing): <b>{times['malam']} {tz_label}</b>\n\n"
        "<i>Pilih jadwal atau zona waktu yang mau lu ubah di bawah:</i>"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text=f"🌅 Ganti Pagi ({times['pagi']})", callback_data="set_reminder_pagi")
    builder.button(text=f"☀️ Ganti Siang ({times['siang']})", callback_data="set_reminder_siang")
    builder.button(text=f"🌙 Ganti Malam ({times['malam']})", callback_data="set_reminder_malam")
    builder.button(text=("✅ WIB" if tz_label == "WIB" else "WIB"), callback_data="set_tz_wib")
    builder.button(text=("✅ WITA" if tz_label == "WITA" else "WITA"), callback_data="set_tz_wita")
    builder.button(text=("✅ WIT" if tz_label == "WIT" else "WIT"), callback_data="set_tz_wit")
    builder.button(text=toggle_label, callback_data="toggle_reminder_btn")
    builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
    builder.adjust(1, 1, 1, 3, 1, 1)
    return teks, builder.as_markup()


@router.message(Command("start", "menu"))
async def kirim_sambutan(message: Message, state: FSMContext, command: CommandObject = None):
    try:
        logger.info(f"User {message.from_user.id} mencet /start")
        await state.clear()
        user_id = str(message.from_user.id)
        await set_chat_mode(user_id, False)
        await clear_gym_wizard(user_id)
        await delete_wizard_state(user_id, "custom_reminder")
        await delete_wizard_state(user_id, "support_message")
        await delete_wizard_state(user_id, "support_reply")

        # Tangkap deep-link referral (?start=ref_<USER_ID>)
        args = (command.args or "").strip() if command else ""
        if args.startswith("ref_"):
            referrer_id = args.replace("ref_", "", 1).strip()
            await record_referral_pending(referrer_id, user_id)

        is_admin = (user_id == str(ADMIN_ID))

        if is_admin:
            is_vip_db = True
            is_vip = True
        else:
            is_vip_db = await cek_status_vip(user_id)
            is_vip = is_vip_db

        if not is_vip:
            logger.info(f"User {user_id} bukan VIP/Expired, tampilkan menu 3 paket.")
            packages = await list_payment_packages()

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
                    disc = await calculate_vip30_discount(user_id, pkg['price'])
                    if disc["discount_amount"] > 0:
                        teks += (
                            f"👑 <b>VIP Sultan 30 Hari</b> — <s>Rp {disc['original_price']:,}</s> "
                            f"<b>Rp {disc['final_price']:,}</b> (🎁 Diskon Referral Rp {disc['discount_amount']:,}!)\n"
                        )
                        teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                        builder.button(text=f"👑 VIP 30 Hari - Rp {disc['final_price']:,} (Diskon!)", callback_data="pkg_vip30")
                    else:
                        teks += f"👑 <b>VIP Sultan 30 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                        teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                        builder.button(text=f"👑 VIP 30 Hari - Rp {pkg['price']:,}", callback_data="pkg_vip30")

            teks += "━━━━━━━━━━━━━━━━━━━━\n"
            teks += "<i>Pilih paket untuk memulai. Trial gratis hanya 1x per akun Telegram.</i>"

            builder.adjust(1)
            builder.button(text="🎁 Referral & Diskon", callback_data="menu_referral")
            builder.button(text="❓ Bantuan", callback_data="menu_help")
            builder.adjust(1)

            await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
            return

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


@router.message(Command("referral"))
async def cmd_referral(message: Message):
    try:
        user_id = str(message.from_user.id)
        teks, markup = await _build_referral_menu(user_id, message.bot)
        await message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[cmd_referral] error: {e}")


@router.callback_query(F.data == "menu_referral")
async def callback_menu_referral(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        teks, markup = await _build_referral_menu(user_id, callback.bot)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=markup)
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[callback_menu_referral] error: {e}")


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
            "<b>💪 Program Gym & PR Tracker</b>\n→ Bikin program latihan (Noob/Pro).\n→ Catat beban & rekor PR pakai <code>/pr Bench Press 80kg 4x8</code>.\n\n"
            "<b>💬 Chat PT AI</b>\n→ Tanya jawab seputar gym & nutrisi layaknya punya PT pribadi.\n\n"
            "<b>🔍 Scan Alat</b>\n→ Foto alat gym buat tau cara pakenya.\n\n"
            "<b>🍳 Meal Planner</b>\n→ Rekomendasi resep sesuai sisa kalori lu.\n\n"
            "<b>🎁 Referral & Diskon</b>\n→ Ajak teman upgrade VIP, kumpulin 3/6/9 poin buat diskon VIP 30 Hari hingga Rp 15.000.\n\n"
            "<b>⚙️ Command Lain:</b>\n"
            "<code>/start</code> — Buka menu utama\n"
            "<code>/gym</code> — Langsung ke menu program gym\n"
            "<code>/pr</code> — Catat beban & cek rekor PR\n"
            "<code>/referral</code> — Cek link & poin referral lu\n"
            "<code>/stats</code> — Lihat statistik lu\n"
            "<code>/myprogress</code> — Progres sepanjang masa\n"
            "<code>/reminder</code> — Pengingat harian & zona waktu (WIB/WITA/WIT)\n"
            "<code>/cancel</code> — Batalin input yang lagi jalan"
        )

        builder = InlineKeyboardBuilder()
        builder.button(text="📩 Hubungi Admin", callback_data="menu_support")
        if not is_vip:
            builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
        builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
        builder.adjust(1)

        await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[cmd_help] error: {e}")


@router.message(Command("reminder"))
async def cmd_reminder(message: Message):
    try:
        user_id = str(message.from_user.id)
        teks, markup = await _build_custom_reminder_menu(user_id)
        await message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[cmd_reminder] error: {e}")


# ==========================================
# --- CUSTOM REMINDER & TIMEZONE HANDLERS ---
# ==========================================

@router.callback_query(F.data.in_({"menu_reminder", "menu_custom_reminder", "custom_reminder", "pengingat_custom"}))
async def callback_menu_reminder(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        await delete_wizard_state(user_id, "custom_reminder")
        teks, markup = await _build_custom_reminder_menu(user_id)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=markup)
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[callback_menu_reminder] error: {e}")


@router.callback_query(F.data.in_({"set_tz_wib", "set_tz_wita", "set_tz_wit"}))
async def callback_set_timezone(callback: CallbackQuery):
    try:
        user_id = str(callback.from_user.id)
        tz_key = callback.data.replace("set_tz_", "")
        saved = await set_user_timezone(user_id, tz_key, is_manual=True)
        await callback.answer(f"✅ Zona waktu diubah ke {saved['tz_label']}!")
        teks, markup = await _build_custom_reminder_menu(user_id)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=markup)
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[callback_set_timezone] error: {e}")
        await callback.answer("❌ Gagal mengubah zona waktu.", show_alert=True)


@router.callback_query(F.data == "toggle_reminder_btn")
async def callback_toggle_reminder(callback: CallbackQuery):
    try:
        user_id = str(callback.from_user.id)
        new_status = await toggle_reminder(user_id)
        await callback.answer("✅ Pengingat dinyalakan!" if new_status else "🔕 Pengingat dimatikan!")
        teks, markup = await _build_custom_reminder_menu(user_id)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=markup)
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[callback_toggle_reminder] error: {e}")


@router.callback_query(F.data.in_({"set_reminder_pagi", "set_reminder_siang", "set_reminder_malam"}))
async def callback_set_reminder_time(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        context = callback.data.replace("set_reminder_", "")
        label_map = {"pagi": "🌅 Pagi", "siang": "☀️ Siang", "malam": "🌙 Malam"}
        contoh_map = {"pagi": "07:30", "siang": "12:30", "malam": "20:30"}
        tz_info = await get_user_timezone(user_id)

        await save_wizard_state(user_id, "custom_reminder", "input_time", {"context": context})

        builder = InlineKeyboardBuilder()
        builder.button(text="❌ Batal", callback_data="cancel_reminder_wizard")
        builder.adjust(1)

        teks = (
            f"🕰️ <b>ATUR WAKTU PENGINGAT {label_map.get(context, context).upper()}</b>\n\n"
            f"Ketik jam baru dalam format <b>HH:MM ({tz_info['tz_label']})</b>.\n"
            f"Contoh: <code>{contoh_map.get(context, '08:00')}</code>\n\n"
            "<i>Ketik /cancel atau pencet tombol Batal di bawah kalau gak jadi.</i>"
        )
        await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[callback_set_reminder_time] error: {e}")
        await callback.answer("❌ Gagal membuka pengaturan waktu.", show_alert=True)


@router.callback_query(F.data == "cancel_reminder_wizard")
async def callback_cancel_reminder_wizard(callback: CallbackQuery):
    try:
        await callback.answer("Dibatalkan")
        user_id = str(callback.from_user.id)
        await delete_wizard_state(user_id, "custom_reminder")
        teks, markup = await _build_custom_reminder_menu(user_id)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=markup)
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.error(f"[callback_cancel_reminder_wizard] error: {e}")


async def proses_custom_reminder_wizard(message: Message, wizard: dict):
    """Dipanggil dari handlers/router.py saat user sedang input jam custom reminder."""
    user_id = str(message.from_user.id)
    teks = message.text.strip().replace(".", ":")
    context = (wizard.get("data") or {}).get("context", "pagi")
    tz_info = await get_user_timezone(user_id)
    tz_label = tz_info["tz_label"]

    match = re.fullmatch(r"(\d{1,2}):(\d{2})", teks)
    if not match:
        await message.reply(
            "❌ Format jam salah bro.\n\n"
            f"Ketik dengan format <b>HH:MM</b> ({tz_label}), contoh: <code>07:30</code> atau <code>20:00</code>.\n"
            "<i>Atau ketik /cancel untuk batal.</i>",
            parse_mode="HTML",
        )
        return

    jam = int(match.group(1))
    menit = int(match.group(2))
    if not (0 <= jam <= 23 and 0 <= menit <= 59):
        await message.reply(
            f"❌ Jam harus antara <b>00:00</b> sampai <b>23:59</b> {tz_label} ya bro.",
            parse_mode="HTML",
        )
        return

    waktu_rapi = f"{jam:02d}:{menit:02d}"

    if context == "pagi":
        ok = await set_user_reminder_times(user_id, waktu_pagi=waktu_rapi)
    elif context == "siang":
        ok = await set_user_reminder_times(user_id, waktu_siang=waktu_rapi)
    else:
        ok = await set_user_reminder_times(user_id, waktu_malam=waktu_rapi)

    await delete_wizard_state(user_id, "custom_reminder")

    if not ok:
        await message.reply("❌ Gagal menyimpan waktu pengingat. Coba lagi nanti ya.")
        return

    label_map = {"pagi": "🌅 Pagi", "siang": "☀️ Siang", "malam": "🌙 Malam"}
    builder = InlineKeyboardBuilder()
    builder.button(text="🕰️ Lihat Semua Jadwal", callback_data="menu_reminder")
    builder.button(text="🔙 Menu Utama", callback_data="menu_utama")
    builder.adjust(1)

    await message.reply(
        f"✅ Jadwal pengingat <b>{label_map.get(context, context)}</b> berhasil diubah jadi <b>{waktu_rapi} {tz_label}</b>!",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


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
        await delete_wizard_state(user_id, "custom_reminder")
        await delete_wizard_state(user_id, "support_message")
        await delete_wizard_state(user_id, "support_reply")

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
        user_id = str(message.from_user.id)
        await state.clear()
        await clear_gym_wizard(user_id)
        await delete_wizard_state(user_id, "custom_reminder")
        await delete_wizard_state(user_id, "support_message")
        await delete_wizard_state(user_id, "support_reply")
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
            "<b>💪 Program Gym & PR Tracker</b>\n→ Bikin program latihan (Noob/Pro).\n→ Catat beban & rekor PR pakai <code>/pr Bench Press 80kg 4x8</code>.\n\n"
            "<b>💬 Chat PT AI</b>\n→ Tanya jawab seputar gym & nutrisi layaknya punya PT pribadi.\n\n"
            "<b>🔍 Scan Alat</b>\n→ Foto alat gym buat tau cara pakenya.\n\n"
            "<b>🍳 Meal Planner</b>\n→ Rekomendasi resep sesuai sisa kalori lu.\n\n"
            "<b>🎁 Referral & Diskon</b>\n→ Ajak teman upgrade VIP, kumpulin 3/6/9 poin buat diskon VIP 30 Hari hingga Rp 15.000.\n\n"
            "<b>⚙️ Command Lain:</b>\n"
            "<code>/start</code> — Buka menu utama\n<code>/gym</code> — Langsung ke menu program gym\n<code>/pr</code> — Catat beban & cek rekor PR\n<code>/referral</code> — Cek link & poin referral lu\n<code>/stats</code> — Lihat statistik lu\n<code>/myprogress</code> — Progres sepanjang masa\n<code>/reminder</code> — Pengingat harian & zona waktu (WIB/WITA/WIT)\n<code>/cancel</code> — Batalin input yang lagi jalan"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="📩 Hubungi Admin", callback_data="menu_support")
        if not is_vip: builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
        builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
        builder.adjust(1)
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
        user_id = str(callback.from_user.id)

        existing_pkg = await get_user_package_type(user_id)
        if existing_pkg == 'trial':
            await callback.answer("❌ Lu udah pernah pakai Trial gratis sebelumnya!", show_alert=True)
            return

        async with await get_db() as conn:
            row = await conn.fetchrow("SELECT id FROM trial_claims WHERE user_id = $1", str(user_id))
            if row:
                await callback.answer("❌ Lu udah pernah klaim Trial gratis!", show_alert=True)
                return

        success = await activate_trial(user_id)
        if not success:
            await callback.answer("❌ Gagal mengaktifkan trial. Coba lagi nanti.", show_alert=True)
            return

        await callback.answer("🎉 Trial 1 Hari aktif!")

        from database.queries import record_trial_claim
        await record_trial_claim(user_id, ip=None, fingerprint=None)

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

        from keyboards.menus import buat_menu_utama, teks_menu_utama
        ringkasan = await buat_ringkasan_dashboard(user_id)
        teks = f"🎉 <b>TRIAL 1 HARI DIAKTIFKAN!</b>\n\nSelamat! Lu sekarang bisa akses semua fitur GymMate selama 1 hari GRATIS! 🔥\n\nHalo <b>{user['nama']}</b>! 👋\n\n" + teks_menu_utama(ringkasan)

        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, True))
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=buat_menu_utama(user_id, WEBAPP_URL, True))

    except Exception as e:
        logger.error(f"[pkg_trial] error: {e}")
        try:
            await callback.answer("❌ Terjadi kesalahan.", show_alert=True)
        except Exception:
            pass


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

        from database.queries import catat_payment_event
        await catat_payment_event(trx_id, user_id, pkg['price'], "PENDING")
        await save_payment_metadata(trx_id, user_id, "vip14", pkg['price'], 0, pkg['price'], 0)

        qr_payload = result.get("qr_string") or result.get("qr_url")
        if not qr_payload:
            await callback.answer("❌ QRIS tidak tersedia dari Midtrans.", show_alert=True)
            return

        qr_img = qrcode.make(qr_payload)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        buf.seek(0)

        teks = (
            f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
            f"📦 Nominal: <b>Rp {pkg['price']:,}</b>\n"
            f"📋 Order ID: <code>{trx_id}</code>\n\n"
            "Silakan scan QR code di bawah untuk membayar.\n"
            "Setelah selesai, bot akan mengaktifkan VIP otomatis."
        )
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
    """User pilih VIP Sultan 30 Hari - Arahkan ke pembayaran (auto diskon referral jika punya)"""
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

        disc = await calculate_vip30_discount(user_id, pkg['price'])
        final_price = disc["final_price"]

        trx_id = str(uuid.uuid4())[:8].upper()
        result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=final_price)
        if not result:
            await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
            return

        from database.queries import catat_payment_event
        await catat_payment_event(trx_id, user_id, final_price, "PENDING")
        await save_payment_metadata(
            trx_id, user_id, "vip30",
            disc["original_price"], disc["discount_amount"], final_price, disc["points_to_spend"]
        )

        qr_payload = result.get("qr_string") or result.get("qr_url")
        if not qr_payload:
            await callback.answer("❌ QRIS tidak tersedia dari Midtrans.", show_alert=True)
            return

        qr_img = qrcode.make(qr_payload)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        buf.seek(0)

        if disc["discount_amount"] > 0:
            harga_block = (
                f"🏷️ Harga Normal: <s>Rp {disc['original_price']:,}</s>\n"
                f"🎁 Diskon Referral ({disc['points_to_spend']} poin): <b>-Rp {disc['discount_amount']:,}</b>\n"
                f"📦 Total Bayar: <b>Rp {final_price:,}</b>\n"
            )
        else:
            harga_block = f"📦 Nominal: <b>Rp {final_price:,}</b>\n"

        teks = (
            f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
            f"{harga_block}"
            f"📋 Order ID: <code>{trx_id}</code>\n\n"
            "Silakan scan QR code di bawah untuk membayar.\n"
            "Setelah selesai, bot akan mengaktifkan VIP otomatis."
        )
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