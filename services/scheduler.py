import logging
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from database.db import get_db
from database.queries import (
    get_users_for_custom_reminder,
    set_user_premium,
    auto_clean_expired_trials,
    get_user_reminder_times,
    list_payment_packages,
)
from bot_instance import bot
from aiogram.utils.keyboard import InlineKeyboardBuilder

logger = logging.getLogger(__name__)

# Kunci timezone ke WIB (Asia/Jakarta), tidak bergantung pada timezone sistem VPS
scheduler = AsyncIOScheduler(timezone="Asia/Jakarta")
WIB = scheduler.timezone


def _normalize_hhmm(val: str, default: str) -> str:
    """Rapikan format jam misal '8:00' -> '08:00', fallback ke default jika kosong."""
    if not val:
        return default
    cleaned = str(val).strip()
    if ":" not in cleaned:
        return default
    parts = cleaned.split(":", 1)
    try:
        h = int(parts[0])
        m = int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return f"{h:02d}:{m:02d}"
    except ValueError:
        pass
    return default


def _build_reminder_message(context: str):
    if context == "pagi":
        teks = (
            "🌅 <b>SELAMAT PAGI!</b>\n\n"
            "Jangan lupa sarapan bro. Yuk foto makanan lu sekarang biar api (streak) 🔥 lu tetep nyala!"
        )
    elif context == "siang":
        teks = (
            "☀️ <b>WAKTUNYA MAKAN SIANG!</b>\n\n"
            "Udah makan siang belum? Jangan lupa dicatat ya biar kalori harian lu seimbang."
        )
    else:
        teks = (
            "🌙 <b>PENGINGAT MALAM</b>\n\n"
            "Bro, ini pengingat terakhir hari ini. Jangan sampe lu lupa catat makanan lu ya, biar api (streak) 🔥 lu gak padam besok!"
        )

    builder = InlineKeyboardBuilder()
    builder.button(text=f"🕰️ Ganti Waktu ({context})", callback_data=f"set_reminder_{context}")
    builder.adjust(1)
    return teks, builder.as_markup()


async def send_reminder(context="malam"):
    """Kirim pengingat ke semua user aktif untuk konteks tertentu (manual/backward-compat)."""
    logger.info(f"⏰ Menjalankan pengingat manual: {context}...")
    users = await get_users_for_custom_reminder()
    teks, markup = _build_reminder_message(context)

    for user_row in users:
        user_id = None
        try:
            user_id = user_row if isinstance(user_row, str) else str(user_row["user_id"])
            await bot.send_message(
                chat_id=user_id,
                text=teks,
                parse_mode="HTML",
                reply_markup=markup,
            )
        except Exception as e:
            logger.error(f"Gagal kirim reminder ke {user_id}: {e}")


async def check_and_notify_expired_users():
    """Kirim notifikasi 1x ke user yang masa Trial/VIP-nya baru saja habis."""
    try:
        async with await get_db() as conn:
            rows = await conn.fetch(
                """
                SELECT user_id, package_type
                FROM users
                WHERE premium_until IS NOT NULL
                  AND premium_until <= CURRENT_TIMESTAMP
                  AND is_banned = FALSE
                  AND COALESCE(expired_notified, FALSE) = FALSE
                """
            )
            if not rows:
                return

        packages = await list_payment_packages()
        vip14 = next((p for p in packages if p["package_id"] == "vip14"), None)
        vip30 = next((p for p in packages if p["package_id"] == "vip30"), None)

        builder = InlineKeyboardBuilder()
        if vip14:
            builder.button(text=f"⚡ VIP 14 Hari - Rp {vip14['price']:,}", callback_data="pay_vip14")
        else:
            builder.button(text="⚡ VIP 14 Hari", callback_data="pay_vip14")
        if vip30:
            builder.button(text=f"👑 VIP 30 Hari - Rp {vip30['price']:,}", callback_data="pay_vip30")
        else:
            builder.button(text="👑 VIP 30 Hari", callback_data="pay_vip30")
        builder.adjust(1)
        markup = builder.as_markup()

        for row in rows:
            user_id = str(row["user_id"])
            pkg_type = row["package_type"] or ""
            try:
                async with await get_db() as conn:
                    await conn.execute(
                        "UPDATE users SET expired_notified = TRUE WHERE user_id = $1",
                        user_id,
                    )

                if pkg_type == "trial":
                    teks = (
                        "⏰ <b>MASA TRIAL 1 HARI LU UDAH HABIS!</b>\n\n"
                        "Makasih udah nyobain GymMate bro! 💪\n"
                        "Data progres lu tetap aman disimpan selama <b>3 hari ke depan</b>.\n\n"
                        "Mau lanjut pakai semua fitur VIP tanpa batas? Pilih paket perpanjangan di bawah:"
                    )
                else:
                    teks = (
                        "⏰ <b>MASA AKTIF VIP LU UDAH HABIS!</b>\n\n"
                        "Langganan VIP GymMate lu baru aja berakhir.\n"
                        "Perpanjang sekarang biar streak 🔥 dan progres gym lu tetap lanjut:"
                    )

                await bot.send_message(
                    chat_id=user_id,
                    text=teks,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                logger.info(f"📩 Notif expired ({pkg_type or 'vip'}) terkirim ke user {user_id}")
            except Exception as e:
                logger.error(f"Gagal kirim notif expired ke {user_id}: {e}")
    except Exception as e:
        logger.error(f"check_and_notify_expired_users error: {e}")


async def check_and_send_custom_reminders():
    """Cek setiap menit (WIB): kirim pengingat custom + cek user yang baru expired."""
    now_hhmm = datetime.now(WIB).strftime("%H:%M")
    users = await get_users_for_custom_reminder()

    for user_row in users:
        user_id = None
        try:
            if isinstance(user_row, str):
                user_id = user_row
                user_times = await get_user_reminder_times(user_id) or {}
                waktu_pagi = _normalize_hhmm(user_times.get("pagi"), "08:00")
                waktu_siang = _normalize_hhmm(user_times.get("siang"), "13:00")
                waktu_malam = _normalize_hhmm(user_times.get("malam"), "20:00")
            else:
                user_id = str(user_row["user_id"])
                waktu_pagi = _normalize_hhmm(user_row.get("reminder_time_pagi"), "08:00")
                waktu_siang = _normalize_hhmm(user_row.get("reminder_time_siang"), "13:00")
                waktu_malam = _normalize_hhmm(user_row.get("reminder_time_malam"), "20:00")

            contexts_to_send = []
            if now_hhmm == waktu_pagi:
                contexts_to_send.append("pagi")
            if now_hhmm == waktu_siang:
                contexts_to_send.append("siang")
            if now_hhmm == waktu_malam:
                contexts_to_send.append("malam")

            for ctx in contexts_to_send:
                teks, markup = _build_reminder_message(ctx)
                await bot.send_message(
                    chat_id=user_id,
                    text=teks,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                logger.info(f"⏰ Reminder {ctx} ({now_hhmm} WIB) terkirim ke {user_id}")
        except Exception as e:
            logger.error(f"Gagal kirim custom reminder ke {user_id}: {e}")

    # Sekalian cek user yang masa aktif Trial/VIP-nya baru saja habis
    await check_and_notify_expired_users()


async def auto_cut_vip_expired():
    """Auto-cut masa aktif VIP yang sudah lewat tanggal setiap hari pukul 00:05 WIB."""
    logger.info("🔄 Mulai auto-cut masa aktif VIP yang lewat (WIB)")
    try:
        async with await get_db() as conn:
            rows = await conn.fetch(
                "SELECT user_id FROM users WHERE premium_until <= CURRENT_TIMESTAMP AND is_banned = FALSE"
            )
            for row in rows:
                user_id = str(row["user_id"])
                try:
                    await set_user_premium(user_id, days=0)
                    logger.info(f"✅ VIP {user_id} auto-cut masa aktif (sudah lewat)")
                except Exception as e:
                    logger.error(f"Error auto-cut VIP {user_id}: {e}")
    except Exception as e:
        logger.error(f"Error mengambil data auto-cut: {e}")


async def run_auto_cleanup_trials():
    """Jalankan auto-cleanup trial expired > 3 hari setiap hari jam 03:00 WIB."""
    logger.info("🧹 Mulai auto-cleanup trial expired > 3 hari (WIB)...")
    deleted = await auto_clean_expired_trials()
    if deleted > 0:
        logger.info(f"✅ Auto-cleanup selesai: {deleted} user trial dihapus permanen")
    else:
        logger.info("✅ Auto-cleanup selesai: Tidak ada user trial yang perlu dihapus")


def start_scheduler():
    # Cek custom reminder + notif expired tiap menit dalam timezone WIB (Asia/Jakarta)
    scheduler.add_job(
        check_and_send_custom_reminders,
        CronTrigger(minute="*", timezone=WIB),
        id="custom_reminders_wib",
        replace_existing=True,
        max_instances=1,
    )
    # Jadwal Auto-cut VIP (00:05 WIB setiap hari)
    scheduler.add_job(
        auto_cut_vip_expired,
        CronTrigger(hour=0, minute=5, timezone=WIB),
        id="auto_cut_vip_wib",
        replace_existing=True,
        max_instances=1,
    )
    # Jadwal Auto-cleanup Trial (03:00 WIB setiap hari)
    scheduler.add_job(
        run_auto_cleanup_trials,
        CronTrigger(hour=3, minute=0, timezone=WIB),
        id="auto_cleanup_trials_wib",
        replace_existing=True,
        max_instances=1,
    )

    scheduler.start()
    logger.info(
        f"✅ Scheduler WIB ({WIB}) aktif: Custom Reminder & Expired Notif per-menit, Auto-cut VIP (00:05 WIB), Auto-cleanup Trial (03:00 WIB)"
    )