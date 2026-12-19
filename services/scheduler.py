import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from database.db import get_db
from database.queries import get_users_for_custom_reminder, set_user_premium, auto_clean_expired_trials, get_user_reminder_times, save_wizard_state
from bot_instance import bot
from aiogram.utils.keyboard import InlineKeyboardBuilder

logger = logging.getLogger(__name__)
scheduler = AsyncIOScheduler(timezone="Asia/Jakarta")


async def send_reminder(context="malam"):
    logger.info(f"⏰ Menjalankan pengingat: {context}...")
    users = await get_users_for_custom_reminder()

    for user_row in users:
        user_id = None
        try:
            # --- FIX: Extract user_id string dari record (bukan pakai dict mentah) ---
            # get_users_for_custom_reminder() return list of records (dict-like).
            # Kalau di-loop langsung, user_row itu record, bukan string.
            if isinstance(user_row, str):
                user_id = user_row
                waktu_pagi = waktu_siang = waktu_malam = None
            else:
                user_id = str(user_row['user_id'])
                # Coba ambil waktu kustom langsung dari record (kalau ada)
                try:
                    waktu_pagi = user_row['reminder_time_pagi']
                    waktu_siang = user_row['reminder_time_siang']
                    waktu_malam = user_row['reminder_time_malam']
                except (KeyError, IndexError, TypeError):
                    waktu_pagi = waktu_siang = waktu_malam = None

            # Fallback: kalau record gak bawa waktu kustom, query ulang via helper
            if not any([waktu_pagi, waktu_siang, waktu_malam]):
                user_times = await get_user_reminder_times(user_id)
                if not user_times:
                    logger.warning(f"⚠️ User {user_id} gak punya reminder times, skip")
                    continue
                waktu_pagi = user_times.get('pagi', '08:00')
                waktu_siang = user_times.get('siang', '13:00')
                waktu_malam = user_times.get('malam', '20:00')

            if context == "pagi":
                teks = "🌅 <b>SELAMAT PAGI!</b>\n\nJangan lupa sarapan bro. Yuk foto makanan lu sekarang biar api (streak) 🔥 lu tetep nyala!"
            elif context == "siang":
                teks = "☀️ <b>WAKTUNYA MAKAN SIANG!</b>\n\nUdah makan siang belum? Jangan lupa dicatat ya biar kalori harian lu seimbang."
            else:
                teks = "🌙 <b>PENGINGAT MALAM</b>\n\nBro, ini pengingat terakhir hari ini. Jangan sampe lu lupa catat makanan lu ya, biar api (streak) 🔥 lu gak padam besok!"

            builder = InlineKeyboardBuilder()
            builder.button(text=f"🕰️ Ganti Waktu ({context})", callback_data=f"set_reminder_{context}")
            builder.adjust(1)

            await bot.send_message(
                chat_id=user_id,
                text=teks,
                parse_mode="HTML",
                reply_markup=builder.as_markup()
            )
        except Exception as e:
            logger.error(f"Gagal kirim reminder ke {user_id}: {e}")


async def auto_cut_vip_expired():
    """Auto-cut masa aktif VIP yang sudah lewat tanggal setiap hari pukul 00:05"""
    logger.info("🔄 Mulai auto-cut masa aktif VIP yang lewat")
    try:
        async with await get_db() as conn:
            rows = await conn.fetch(
                "SELECT user_id FROM users WHERE premium_until <= CURRENT_TIMESTAMP AND is_banned = FALSE"
            )
            for row in rows:
                user_id = str(row['user_id'])
                try:
                    await set_user_premium(user_id, days=0)
                    logger.info(f"✅ VIP {user_id} auto-cut masa aktif (sudah lewat)")
                except Exception as e:
                    logger.error(f"Error auto-cut VIP {user_id}: {e}")
    except Exception as e:
        logger.error(f"Error mengambil data auto-cut: {e}")


async def run_auto_cleanup_trials():
    """Jalankan auto-cleanup trial expired > 3 hari setiap hari jam 03:00"""
    logger.info("🧹 Mulai auto-cleanup trial expired > 3 hari...")
    deleted = await auto_clean_expired_trials()
    if deleted > 0:
        logger.info(f"✅ Auto-cleanup selesai: {deleted} user trial dihapus permanen")
    else:
        logger.info("✅ Auto-cleanup selesai: Tidak ada user trial yang perlu dihapus")


def start_scheduler():
    # Jadwal Pagi (08:00)
    scheduler.add_job(send_reminder, CronTrigger(hour=8, minute=0), args=["pagi"])
    # Jadwal Siang (13:00)
    scheduler.add_job(send_reminder, CronTrigger(hour=13, minute=0), args=["siang"])
    # Jadwal Malam (20:00)
    scheduler.add_job(send_reminder, CronTrigger(hour=20, minute=0), args=["malam"])
    # Jadwal Auto-cut VIP (00:05 setiap hari)
    scheduler.add_job(auto_cut_vip_expired, CronTrigger(hour=0, minute=5), args=(), max_instances=1)
    # Jadwal Auto-cleanup Trial (03:00 setiap hari)
    scheduler.add_job(run_auto_cleanup_trials, CronTrigger(hour=3, minute=0), args=(), max_instances=1)

    scheduler.start()
    logger.info("✅ Scheduler Reminder (Pagi, Siang, Malam), Auto-cut VIP, dan Auto-cleanup Trial berhasil dijalankan")