import html
import logging
from datetime import datetime
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import ADMIN_ID
from database.queries import (
    approve_user_access, reject_user_access,
    admin_get_stats, admin_list_users, admin_kick_user, admin_unban_user
)
from services.settings import (
    FEATURE_LABELS,
    get_all_settings,
    set_setting,
    get_trial_days,
    count_testers,
    list_users_for_admin,
    get_user_detail_admin,
    set_user_tester,
    reset_user_trial,
    add_trial_for_tester,
    remove_trial_for_tester,
    revoke_user_vip,
    grant_user_days,
)
from bot_instance import bot

logger = logging.getLogger(__name__)
router = Router()


def cek_admin(user_id) -> bool:
    return str(user_id).strip() == str(ADMIN_ID).strip()


def _format_user_identity(u: dict) -> str:
    nama = html.escape(str(u.get("full_name") or u.get("nama") or "Tanpa Nama"))
    uname = (u.get("username") or "").strip()
    uname_str = f" (@{html.escape(uname)})" if uname else ""
    badge = " 🧪" if u.get("is_tester") else ""
    return f"<b>{nama}</b>{uname_str}{badge}"


def _short_label(u: dict) -> str:
    nama = str(u.get("full_name") or u.get("nama") or "User").strip()
    uname = (u.get("username") or "").strip()
    tag = "🧪 " if u.get("is_tester") else "👤 "
    if uname:
        label = f"{tag}{nama} (@{uname})"
    else:
        label = f"{tag}{nama} ({u['user_id']})"
    return label[:42]


# ==========================================
# --- APPROVE / REJECT (LEGACY) ---
# ==========================================

@router.callback_query(F.data.startswith("approve_"))
async def handle_approve(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)

    user_id = callback.data.split("_")[1]
    await approve_user_access(user_id, days=3)

    try:
        await bot.send_message(
            user_id,
            "✅ <b>AKSES DISETUJUI!</b>\n\nAdmin telah menyetujui akses Anda.\nSilakan ketik /start untuk mulai menggunakan bot. Anda mendapatkan masa trial gratis selama 3 hari.",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await callback.message.edit_text(f"✅ User <code>{user_id}</code> berhasil disetujui (Trial 3 Hari).", parse_mode="HTML")


@router.callback_query(F.data.startswith("reject_"))
async def handle_reject(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)

    user_id = callback.data.split("_")[1]
    await reject_user_access(user_id)

    try:
        await bot.send_message(user_id, "❌ <b>AKSES DITOLAK</b>\n\nMohon maaf, Admin menolak permintaan Anda.", parse_mode="HTML")
    except Exception:
        pass

    await callback.message.edit_text(f"❌ User <code>{user_id}</code> telah ditolak.", parse_mode="HTML")


# ==========================================
# --- ADMIN DASHBOARD UTAMA ---
# ==========================================

@router.message(Command("admin"))
async def cmd_admin(message: Message):
    if not cek_admin(message.from_user.id):
        return await message.answer("⛔ Anda bukan Admin.")

    await tampilkan_dashboard_admin(message.chat.id, message.message_id, bot, edit=False)


@router.callback_query(F.data == "admin_dash")
async def callback_admin_dash(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()
    await tampilkan_dashboard_admin(callback.message.chat.id, callback.message.message_id, callback.bot, edit=True)


async def tampilkan_dashboard_admin(chat_id, message_id, bot, edit=False):
    stats = await admin_get_stats()
    settings = await get_all_settings()
    tester_count = await count_testers()

    trial_status = "🟢 ON" if settings.get("trial_enabled") == "true" else "🔴 OFF"
    trial_days = settings.get("trial_days", "1")
    maint_status = "🚧 ON" if settings.get("maintenance_mode") == "true" else "🟢 OFF"

    teks = (
        "🔐 <b>ADMIN CONTROL PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Total User: <b>{stats['total']}</b>\n"
        f"✅ Aktif VIP: <b>{stats['active']}</b>\n"
        f"⚠️ Expired: <b>{stats['expired']}</b>\n"
        f"🚫 Banned: <b>{stats['banned']}</b>\n"
        f"🚨 Bandel: <b>{stats['bandel']}</b>\n"
        f"🧪 Tester: <b>{tester_count}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎁 Trial Publik: <b>{trial_status}</b> ({trial_days} hari)\n"
        f"🛠️ Maintenance: <b>{maint_status}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<i>Panel ini khusus Admin. Pilih menu di bawah:</i>"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="🧪 Kelola Tester", callback_data="admin_testers_testers_0")
    builder.button(text="🎁 Kontrol Trial", callback_data="admin_trial_menu")
    builder.button(text="⚙️ Fitur & Maintenance", callback_data="admin_features_menu")
    builder.button(text="👥 Aktif", callback_data="admin_list_active_0")
    builder.button(text="⚠️ Expired", callback_data="admin_list_expired_0")
    builder.button(text="🚨 Bandel", callback_data="admin_list_bandel_0")
    builder.button(text="🚫 Banned", callback_data="admin_list_banned_0")
    builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
    builder.adjust(1, 2, 2, 2, 1)

    if edit:
        try:
            await bot.edit_message_text(teks, chat_id=chat_id, message_id=message_id, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            pass
    else:
        await bot.send_message(chat_id, teks, parse_mode="HTML", reply_markup=builder.as_markup())


# ==========================================
# --- KONTROL TRIAL (ON/OFF & DURASI) ---
# ==========================================

async def _render_trial_menu(message: Message):
    settings = await get_all_settings()
    enabled = settings.get("trial_enabled") == "true"
    days = settings.get("trial_days", "1")

    teks = (
        "🎁 <b>KONTROL TRIAL PUBLIK</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Status Trial: <b>{'🟢 AKTIF' if enabled else '🔴 NONAKTIF'}</b>\n"
        f"Durasi Setting: <b>{days} Hari</b>\n\n"
        "<i>Catatan: Saat Trial OFF, user biasa tidak bisa klaim Trial, "
        "tapi <b>Admin & Tester</b> tetap bisa mengetes.</i>"
    )

    builder = InlineKeyboardBuilder()
    builder.button(
        text="🔴 Matikan Trial" if enabled else "🟢 Nyalakan Trial",
        callback_data="admin_toggle_trial",
    )
    for d in ("1", "3", "7"):
        mark = "✅ " if days == d else ""
        builder.button(text=f"{mark}{d} Hari", callback_data=f"admin_set_trial_days_{d}")
    builder.button(text="🧪 Add / Remove Trial Tester", callback_data="admin_tester_trial_0")
    builder.button(text="🔙 Kembali ke Admin", callback_data="admin_dash")
    builder.adjust(1, 3, 1, 1)

    try:
        await message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())


@router.callback_query(F.data == "admin_trial_menu")
async def callback_admin_trial_menu(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()
    await _render_trial_menu(callback.message)


@router.callback_query(F.data == "admin_toggle_trial")
async def callback_admin_toggle_trial(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    settings = await get_all_settings()
    new_val = "false" if settings.get("trial_enabled") == "true" else "true"
    await set_setting("trial_enabled", new_val)
    await callback.answer(f"Trial diubah jadi {'ON' if new_val == 'true' else 'OFF'}!")
    await _render_trial_menu(callback.message)


@router.callback_query(F.data.startswith("admin_set_trial_days_"))
async def callback_admin_set_trial_days(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    days = callback.data.replace("admin_set_trial_days_", "", 1).strip()
    if days not in ("1", "3", "7"):
        return await callback.answer("Durasi tidak valid.", show_alert=True)
    await set_setting("trial_days", days)
    await callback.answer(f"Durasi trial diatur ke {days} hari!")
    await _render_trial_menu(callback.message)


# ==========================================
# --- MENU ADD / REMOVE TRIAL KHUSUS TESTER ---
# ==========================================

async def _render_tester_trial_menu(message: Message, offset: int = 0):
    users, total = await list_users_for_admin(mode="testers", offset=offset, limit=5)
    trial_days = await get_trial_days()

    lines = [
        "🧪 <b>ADD / REMOVE TRIAL KHUSUS TESTER</b>",
        f"Durasi Trial saat ini: <b>{trial_days} Hari</b> | Total Tester: <b>{total}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
    ]

    builder = InlineKeyboardBuilder()
    sizes = []

    if not users:
        lines.append(
            "<i>Belum ada ID Tester. Pilih dulu user di menu <b>🧪 Kelola Tester → 👥 Semua User</b>.</i>"
        )
    else:
        for u in users:
            uid = u["user_id"]
            ident = _format_user_identity(u)
            is_active = bool(u.get("premium_until") and u["premium_until"] > datetime.now())
            pkg = u.get("package_type") or "-"
            until_str = u["premium_until"].strftime("%d-%m %H:%M") if u.get("premium_until") else "-"
            status_str = f"🟢 Aktif ({pkg} s/d {until_str})" if is_active else "⚪ Non-VIP / Expired"
            lines.append(f"{ident}\n🆔 <code>{uid}</code> | {status_str}\n")

            short_name = str(u.get("full_name") or u.get("nama") or uid)[:16]
            builder.button(text=f"➕ Trial ({short_name})", callback_data=f"admin_tt_add_{uid}_{offset}")
            builder.button(text="🗑️ Hapus Trial", callback_data=f"admin_tt_rem_{uid}_{offset}")
            sizes.append(2)

    if sizes:
        builder.adjust(*sizes)

    nav_row = []
    if offset > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"admin_tester_trial_{offset-5}"))
    if offset + 5 < total:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"admin_tester_trial_{offset+5}"))
    if nav_row:
        builder.row(*nav_row)

    builder.row(InlineKeyboardButton(text="🎁 Kembali ke Kontrol Trial", callback_data="admin_trial_menu"))
    builder.row(InlineKeyboardButton(text="🔙 Kembali ke Admin", callback_data="admin_dash"))

    try:
        await message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())


@router.callback_query(F.data.startswith("admin_tester_trial_"))
async def callback_admin_tester_trial(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()
    raw_offset = callback.data.replace("admin_tester_trial_", "", 1).strip()
    offset = int(raw_offset) if raw_offset.isdigit() else 0
    await _render_tester_trial_menu(callback.message, offset=offset)


@router.callback_query(F.data.startswith("admin_tt_add_"))
async def callback_admin_tt_add(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    parts = callback.data.split("_")
    target_uid = parts[3]
    offset_raw = parts[4] if len(parts) > 4 else "0"
    from_detail = (offset_raw == "detail")

    trial_days = await get_trial_days()
    new_until = await add_trial_for_tester(target_uid, days=trial_days)
    if new_until:
        try:
            await bot.send_message(
                int(target_uid),
                f"🧪 <b>Trial Tester Diaktifkan ({trial_days} Hari)!</b>\n"
                f"Aktif sampai: <code>{new_until.strftime('%d-%m-%Y %H:%M')}</code>\n\n"
                "Ketik /start untuk langsung testing GymMate.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer(f"✅ Trial {trial_days} hari ditambahkan ke tester!", show_alert=True)
    else:
        await callback.answer("❌ Gagal — pastikan user berstatus Tester.", show_alert=True)

    if from_detail:
        await _render_user_detail(callback.message, target_uid)
    else:
        offset = int(offset_raw) if offset_raw.isdigit() else 0
        await _render_tester_trial_menu(callback.message, offset=offset)


@router.callback_query(F.data.startswith("admin_tt_rem_"))
async def callback_admin_tt_rem(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    parts = callback.data.split("_")
    target_uid = parts[3]
    offset_raw = parts[4] if len(parts) > 4 else "0"
    from_detail = (offset_raw == "detail")

    ok = await remove_trial_for_tester(target_uid)
    if ok:
        await callback.answer("🗑️ Trial tester dihapus! Status balik ke Non-VIP.", show_alert=True)
    else:
        await callback.answer("❌ Gagal — pastikan user berstatus Tester.", show_alert=True)

    if from_detail:
        await _render_user_detail(callback.message, target_uid)
    else:
        offset = int(offset_raw) if offset_raw.isdigit() else 0
        await _render_tester_trial_menu(callback.message, offset=offset)


# ==========================================
# --- KONTROL FITUR & MAINTENANCE ---
# ==========================================

async def _render_features_menu(message: Message):
    settings = await get_all_settings()
    maint = settings.get("maintenance_mode") == "true"

    lines = [
        "⚙️ <b>KONTROL FITUR & MAINTENANCE</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
        f"🛠️ Maintenance Mode: <b>{'🚧 ON (Cuma Admin & Tester)' if maint else '🟢 OFF (Publik Normal)'}</b>",
        "",
        "<b>Status Fitur Utama (untuk user non-Tester):</b>",
    ]
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🟢 Matikan Maintenance" if maint else "🚧 Nyalakan Maintenance",
        callback_data="admin_toggle_setting_maintenance_mode",
    )

    for key, label in FEATURE_LABELS.items():
        on = settings.get(key, "true") == "true"
        lines.append(f"• {label}: <b>{'🟢 ON' if on else '🔴 OFF'}</b>")
        builder.button(
            text=f"{'🟢' if on else '🔴'} {label}",
            callback_data=f"admin_toggle_setting_{key}",
        )

    builder.button(text="🔙 Kembali ke Admin", callback_data="admin_dash")
    builder.adjust(1, 2, 2, 2, 1)

    lines.append("")
    lines.append("<i>Admin & Tester selalu tetap bisa mengakses semua fitur untuk testing.</i>")

    try:
        await message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())


@router.callback_query(F.data == "admin_features_menu")
async def callback_admin_features_menu(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()
    await _render_features_menu(callback.message)


@router.callback_query(F.data.startswith("admin_toggle_setting_"))
async def callback_admin_toggle_setting(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    key = callback.data.replace("admin_toggle_setting_", "", 1).strip()
    if key != "maintenance_mode" and key not in FEATURE_LABELS:
        return await callback.answer("Setting tidak dikenal.", show_alert=True)

    settings = await get_all_settings()
    current = settings.get(key, "false" if key == "maintenance_mode" else "true")
    new_val = "false" if current == "true" else "true"
    await set_setting(key, new_val)

    label = "Maintenance Mode" if key == "maintenance_mode" else FEATURE_LABELS[key]
    await callback.answer(f"{label}: {'ON' if new_val == 'true' else 'OFF'}")
    await _render_features_menu(callback.message)


# ==========================================
# --- KELOLA TESTER (NAMA + @USERNAME + ID) ---
# ==========================================

@router.callback_query(F.data.startswith("admin_testers_"))
async def callback_admin_testers(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()

    parts = callback.data.split("_")
    mode = parts[2] if len(parts) > 2 else "testers"
    offset = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0

    users, total = await list_users_for_admin(mode=mode, offset=offset, limit=5)

    title = "🧪 DAFTAR TESTER AKTIF" if mode == "testers" else "👥 PILIH USER / TESTER"
    lines = [
        f"<b>{title}</b>",
        f"Total: <b>{total}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
    ]

    builder = InlineKeyboardBuilder()
    if mode == "testers":
        builder.button(text="✅ Tester", callback_data="admin_testers_testers_0")
        builder.button(text="👥 Semua User", callback_data="admin_testers_all_0")
    else:
        builder.button(text="🧪 Tester", callback_data="admin_testers_testers_0")
        builder.button(text="✅ Semua User", callback_data="admin_testers_all_0")

    if not users:
        lines.append(
            "<i>Belum ada tester yang dipilih. Klik tombol <b>👥 Semua User</b> di bawah untuk memilih ID yang mau dijadikan tester.</i>"
            if mode == "testers"
            else "<i>Belum ada user di database.</i>"
        )
    else:
        for u in users:
            uid = u["user_id"]
            ident = _format_user_identity(u)
            is_active = bool(u.get("premium_until") and u["premium_until"] > datetime.now())
            status_str = "🚫 Banned" if u.get("is_banned") else ("👑 VIP/Trial Aktif" if is_active else "⚠️ Expired")
            lines.append(f"{ident}\n🆔 <code>{uid}</code> | {status_str}\n")
            builder.button(text=_short_label(u), callback_data=f"admin_user_{uid}")

    sizes = [2] + [1] * len(users)
    builder.adjust(*sizes)

    nav_row = []
    if offset > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"admin_testers_{mode}_{offset-5}"))
    if offset + 5 < total:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"admin_testers_{mode}_{offset+5}"))
    if nav_row:
        builder.row(*nav_row)

    builder.row(InlineKeyboardButton(text="🎁 Add / Remove Trial Tester", callback_data="admin_tester_trial_0"))
    builder.row(InlineKeyboardButton(text="🔙 Kembali ke Admin", callback_data="admin_dash"))

    try:
        await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        await callback.message.answer("\n".join(lines), parse_mode="HTML", reply_markup=builder.as_markup())


async def _render_user_detail(message: Message, target_uid: str):
    u = await get_user_detail_admin(target_uid)
    if not u:
        return await message.edit_text(
            f"User <code>{html.escape(target_uid)}</code> tidak ditemukan.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🔙 Kembali", callback_data="admin_testers_all_0")]]
            ),
        )

    nama_profil = html.escape(str(u.get("full_name") or "-"))
    nama_app = html.escape(str(u.get("nama") or "-"))
    uname = (u.get("username") or "").strip()
    uname_str = f"@{html.escape(uname)}" if uname else "(tidak ada username)"
    is_tester = bool(u.get("is_tester"))
    is_active = bool(u.get("premium_until") and u["premium_until"] > datetime.now())
    until_str = u["premium_until"].strftime("%d-%m-%Y %H:%M") if u.get("premium_until") else "-"
    trial_str = "Sudah pernah klaim" if u.get("has_claimed_trial") else "Belum pernah klaim"
    trial_days = await get_trial_days()

    teks = (
        "👤 <b>DETAIL USER & KONTROL TESTER</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"• Nama Telegram: <b>{nama_profil}</b>\n"
        f"• Nama Onboarding: <b>{nama_app}</b>\n"
        f"• Username: <b>{uname_str}</b>\n"
        f"• User ID: <code>{target_uid}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"• Role Tester: <b>{'🧪 YA (Bypass Maintenance & Toggle)' if is_tester else '❌ Bukan'}</b>\n"
        f"• Status VIP: <b>{'🚫 BANNED' if u.get('is_banned') else ('✅ Aktif' if is_active else '⚠️ Expired')}</b>\n"
        f"• Masa Aktif s/d: <code>{until_str}</code>\n"
        f"• Riwayat Trial: <b>{trial_str}</b>\n"
    )

    builder = InlineKeyboardBuilder()
    sizes = []

    if is_tester:
        builder.button(text="❌ Hapus Status Tester", callback_data=f"admin_settester_{target_uid}_0")
        sizes.append(1)
        builder.button(text=f"➕ Kasih Trial ({trial_days} Hr)", callback_data=f"admin_tt_add_{target_uid}_detail")
        builder.button(text="🗑️ Hapus Trial", callback_data=f"admin_tt_rem_{target_uid}_detail")
        sizes.append(2)
    else:
        builder.button(text="🧪 Jadikan Tester", callback_data=f"admin_settester_{target_uid}_1")
        sizes.append(1)

    builder.button(text="🔄 Reset Trial User Ini", callback_data=f"admin_resettrial_{target_uid}")
    sizes.append(1)

    builder.button(text="➕1 Hari", callback_data=f"admin_grant_{target_uid}_1")
    builder.button(text="➕7 Hari", callback_data=f"admin_grant_{target_uid}_7")
    builder.button(text="➕30 Hari", callback_data=f"admin_grant_{target_uid}_30")
    sizes.append(3)

    if is_active:
        builder.button(text="⏬ Cabut VIP (Tanpa Ban)", callback_data=f"admin_revokevip_{target_uid}")
        sizes.append(1)

    builder.button(text="↩️ Balas / Kirim Pesan", callback_data=f"reply_support_{target_uid}")
    if u.get("is_banned"):
        builder.button(text="✅ Unban User", callback_data=f"admin_unban_{target_uid}")
    else:
        builder.button(text="🚫 Kick / Ban User", callback_data=f"admin_kick_{target_uid}")
    sizes.append(2)

    builder.button(text="🔙 Daftar Tester/User", callback_data="admin_testers_all_0")
    sizes.append(1)

    builder.adjust(*sizes)

    try:
        await message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        await message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())


@router.callback_query(F.data.startswith("admin_user_"))
async def callback_admin_user_detail(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()
    target_uid = callback.data.replace("admin_user_", "", 1).strip()
    await _render_user_detail(callback.message, target_uid)


@router.callback_query(F.data.startswith("admin_settester_"))
async def callback_admin_set_tester(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    parts = callback.data.split("_")
    target_uid = parts[2]
    flag = parts[3] == "1"
    await set_user_tester(target_uid, flag)
    await callback.answer("✅ Status Tester diperbarui!" if flag else "Status Tester dicabut.")
    await _render_user_detail(callback.message, target_uid)


@router.callback_query(F.data.startswith("admin_resettrial_"))
async def callback_admin_reset_trial(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    target_uid = callback.data.replace("admin_resettrial_", "", 1).strip()
    ok = await reset_user_trial(target_uid)
    await callback.answer("✅ Trial user direset! User bisa klaim trial ulang." if ok else "❌ Gagal reset trial.", show_alert=True)
    await _render_user_detail(callback.message, target_uid)


@router.callback_query(F.data.startswith("admin_revokevip_"))
async def callback_admin_revokevip(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    target_uid = callback.data.replace("admin_revokevip_", "", 1).strip()
    u = await get_user_detail_admin(target_uid)
    ident = _format_user_identity(u) if u else f"<code>{html.escape(target_uid)}</code>"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Ya, Cabut VIP", callback_data=f"admin_do_revokevip_{target_uid}")],
        [InlineKeyboardButton(text="❌ Batal", callback_data=f"admin_user_{target_uid}")],
    ])
    await callback.message.edit_text(
        f"⏬ Yakin mau mencabut VIP dari {ident} (<code>{html.escape(target_uid)}</code>)?\n\n"
        "<i>User tidak di-ban — statusnya hanya kembali ke Non-VIP / Expired dan masih bisa perpanjang kapan saja.</i>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("admin_do_revokevip_"))
async def callback_admin_do_revokevip(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    target_uid = callback.data.replace("admin_do_revokevip_", "", 1).strip()

    if await revoke_user_vip(target_uid):
        try:
            await bot.send_message(
                int(target_uid),
                "ℹ️ <b>Status VIP Dinonaktifkan</b>\n\n"
                "Masa aktif VIP akun lu telah dicabut oleh Admin. "
                "Kalau mau mengaktifkan kembali atau ada pertanyaan, ketik /start atau hubungi Admin lewat menu Bantuan.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer("⏬ VIP user berhasil dicabut (tanpa ban).", show_alert=True)
    else:
        await callback.answer("❌ Gagal mencabut VIP user.", show_alert=True)

    await _render_user_detail(callback.message, target_uid)


@router.callback_query(F.data.startswith("admin_grant_"))
async def callback_admin_grant_days(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    parts = callback.data.split("_")
    target_uid = parts[2]
    days = int(parts[3])
    pkg_type = "trial" if days == 1 else ("vip14" if days == 7 else "vip30")
    new_until = await grant_user_days(target_uid, days, package_type=pkg_type)
    if new_until:
        try:
            await bot.send_message(
                int(target_uid),
                f"🎁 <b>Admin menambahkan masa aktif +{days} hari!</b>\n"
                f"Aktif sampai: <code>{new_until.strftime('%d-%m-%Y %H:%M')}</code>\n\n"
                "Ketik /start untuk langsung pakai GymMate.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer(f"✅ +{days} hari ditambahkan!", show_alert=True)
    else:
        await callback.answer("❌ Gagal menambah masa aktif.", show_alert=True)
    await _render_user_detail(callback.message, target_uid)


# ==========================================
# --- FILTER USER (AKTIF/EXPIRED/BANDEL/BANNED) ---
# ==========================================

@router.callback_query(F.data.startswith("admin_list_"))
async def callback_admin_list(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)
    await callback.answer()

    parts = callback.data.split("_")
    filter_type = parts[2]
    offset = int(parts[3])

    users, total = await admin_list_users(filter_type, offset, limit=5)

    if not users:
        return await callback.message.edit_text(
            f"Tidak ada user di kategori <b>{filter_type}</b>.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🔙 Kembali", callback_data="admin_dash")]]
            ),
        )

    teks = f"📋 <b>DAFTAR USER ({filter_type.upper()})</b>\nTotal: {total}\n━━━━━━━━━━━━━━━━━━━━\n\n"
    builder = InlineKeyboardBuilder()

    for u in users:
        uid = u['user_id']
        detail = await get_user_detail_admin(uid) or u
        ident = _format_user_identity(detail)

        if u['is_banned']:
            status = "🚫 BANNED"
        elif u['premium_until'] and u['premium_until'] > datetime.now():
            status = "✅ Aktif"
        else:
            status = "⚠️ Expired"

        last_act = "Belum pernah"
        if u['last_active_at']:
            diff = datetime.now() - u['last_active_at']
            if diff.days > 0:
                last_act = f"{diff.days} hari lalu"
            elif diff.seconds // 3600 > 0:
                last_act = f"{diff.seconds // 3600} jam lalu"
            else:
                last_act = f"{diff.seconds // 60} menit lalu"

        teks += f"👤 {ident} (<code>{uid}</code>)\n"
        teks += f"📊 Status: {status} | ⏱️ Akses: {last_act}\n\n"

        builder.button(text=f"⚙️ Kelola {_short_label(detail)}", callback_data=f"admin_user_{uid}")

    nav_row = []
    if offset > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"admin_list_{filter_type}_{offset-5}"))
    if offset + 5 < total:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"admin_list_{filter_type}_{offset+5}"))

    builder.adjust(1)
    if nav_row:
        builder.row(*nav_row)
    builder.row(InlineKeyboardButton(text="🔙 Kembali ke Dash", callback_data="admin_dash"))

    try:
        await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception:
        pass


@router.callback_query(F.data.startswith("admin_kick_"))
async def callback_admin_kick(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)

    user_id = callback.data.split("_")[2]

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Ya, Tendang!", callback_data=f"admin_do_kick_{user_id}")],
        [InlineKeyboardButton(text="❌ Batal", callback_data="admin_dash")]
    ])
    await callback.message.edit_text(
        f"⚠️ Yakin mau menendang (kick) user <code>{user_id}</code>?\n\nAkses user akan dicabut dan harus bayar lagi untuk masuk.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("admin_do_kick_"))
async def callback_admin_do_kick(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)

    user_id = callback.data.split("_")[3]

    if await admin_kick_user(user_id, "Akses dicabut oleh Admin (Telat bayar / Bandel)"):
        try:
            await bot.send_message(
                user_id,
                "🚫 <b>AKSES LU DICABUT</b>\n\nAdmin telah mencabut akses Anda karena masa aktif habis atau pelanggaran.\nSilakan hubungi admin / bayar langganan untuk mengaktifkan kembali.",
                parse_mode="HTML",
            )
        except Exception:
            pass

        await callback.answer("✅ User berhasil ditendang!", show_alert=True)
        await tampilkan_dashboard_admin(callback.message.chat.id, callback.message.message_id, callback.bot, edit=True)
    else:
        await callback.answer("❌ Gagal menendang user.", show_alert=True)


@router.callback_query(F.data.startswith("admin_unban_"))
async def callback_admin_unban(callback: CallbackQuery):
    if not cek_admin(callback.from_user.id):
        return await callback.answer("Anda bukan Admin!", show_alert=True)

    user_id = callback.data.split("_")[2]

    if await admin_unban_user(user_id, days=30):
        try:
            await bot.send_message(
                user_id,
                "✅ <b>AKSES DIPULIHKAN!</b>\n\nAdmin telah mengaktifkan kembali akun Anda selama 30 hari. Ketik /start untuk mulai.",
                parse_mode="HTML",
            )
        except Exception:
            pass

        await callback.answer("✅ User berhasil di-unban (30 Hari)!", show_alert=True)
        await tampilkan_dashboard_admin(callback.message.chat.id, callback.message.message_id, callback.bot, edit=True)
    else:
        await callback.answer("❌ Gagal unban user.", show_alert=True)