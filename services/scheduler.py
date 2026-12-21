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


async def check_and_send_custom_reminders():
    """Cek setiap menit (WIB) dan kirim pengingat hanya ke user yang jadwal custom-nya cocok."""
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
    # Cek custom reminder tiap menit dalam timezone WIB (Asia/Jakarta)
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
        f"✅ Scheduler WIB ({WIB}) aktif: Custom Reminder per-menit, Auto-cut VIP (00:05 WIB), Auto-cleanup Trial (03:00 WIB)"
    )