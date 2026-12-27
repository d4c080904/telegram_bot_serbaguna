import html
import logging
import os
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from aiogram.utils.keyboard import InlineKeyboardBuilder
from groq import AsyncGroq

from database.db import get_db
from database.queries import (
    get_users_for_custom_reminder,
    set_user_premium,
    auto_clean_expired_trials,
    get_user_reminder_times,
    list_payment_packages,
    get_user_streak,
    get_user_subscription_info,
    get_user_weekly_summary,
)
from services.ai import get_groq_models
from services.timezone import get_all_user_timezones, now_in_tz
from config import ADMIN_ID
from bot_instance import bot

logger = logging.getLogger(__name__)

# Kunci timezone scheduler utama ke WIB (Asia/Jakarta), tidak bergantung pada timezone sistem VPS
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


async def _build_renew_markup():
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
    return builder.as_markup()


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


async def check_and_notify_expiring_soon_users():
    """Kirim pengingat 1x saat masa aktif hampir habis (VIP <= 24 jam, Trial <= 3 jam)."""
    try:
        async with await get_db() as conn:
            rows = await conn.fetch(
                """
                SELECT user_id, package_type
                FROM users
                WHERE premium_until IS NOT NULL
                  AND premium_until > CURRENT_TIMESTAMP
                  AND is_banned = FALSE
                  AND COALESCE(expiring_soon_notified, FALSE) = FALSE
                  AND (
                      (package_type = 'trial' AND premium_until <= CURRENT_TIMESTAMP + INTERVAL '3 hours')
                      OR
                      (COALESCE(package_type, 'vip') != 'trial' AND premium_until <= CURRENT_TIMESTAMP + INTERVAL '24 hours')
                  )
                """
            )
            if not rows:
                return

        markup = await _build_renew_markup()

        for row in rows:
            user_id = str(row["user_id"])
            if str(ADMIN_ID) and user_id == str(ADMIN_ID):
                continue

            pkg_type = (row["package_type"] or "vip").lower()
            try:
                async with await get_db() as conn:
                    await conn.execute(
                        "UPDATE users SET expiring_soon_notified = TRUE WHERE user_id = $1",
                        user_id,
                    )

                sub = await get_user_subscription_info(user_id)
                streak = await get_user_streak(user_id)
                sisa_txt = sub.get("remaining_text") or "sebentar lagi"
                until_txt = sub.get("premium_until_wib") or "-"

                if pkg_type == "trial":
                    teks = (
                        "⏳ <b>TRIAL 1 HARI LU HAMPIR HABIS!</b>\n\n"
                        f"Sisa waktu: <b>{sisa_txt}</b>\n"
                        f"Berakhir: <i>{until_txt}</i>\n"
                        f"🔥 Streak lu sekarang: <b>{streak} Hari</b>\n\n"
                        "Upgrade ke VIP sekarang biar semua data & streak lu langsung lanjut tanpa kepotong:"
                    )
                else:
                    teks = (
                        "⚠️ <b>PENGINGAT H-1: VIP LU HAMPIR HABIS!</b>\n\n"
                        f"Sisa masa aktif ({sub.get('package_label', 'VIP')}): <b>{sisa_txt}</b>\n"
                        f"Berakhir: <i>{until_txt}</i>\n"
                        f"🔥 Streak lu sekarang: <b>{streak} Hari</b>\n\n"
                        "Perpanjang sekarang (sisa hari otomatis diakumulasi, nggak hangus!):"
                    )

                await bot.send_message(
                    chat_id=user_id,
                    text=teks,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                logger.info(f"⏳ Notif H-1 / hampir habis ({pkg_type}) terkirim ke user {user_id}")
            except Exception as e:
                logger.error(f"Gagal kirim notif expiring_soon ke {user_id}: {e}")
    except Exception as e:
        logger.error(f"check_and_notify_expiring_soon_users error: {e}")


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

        markup = await _build_renew_markup()

        for row in rows:
            user_id = str(row["user_id"])
            if str(ADMIN_ID) and user_id == str(ADMIN_ID):
                continue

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


async def _generate_weekly_ai_feedback(summary: dict) -> str:
    """Buat evaluasi singkat ala PT AI dalam bahasa Indonesia santai (plain text)."""
    fallback = (
        f"Mantap udah mulai catat {summary['days_active']}/7 hari minggu ini bro! "
        f"Minggu depan coba lebih rutin catat makan, jaga minum minimal 2L/hari, dan gas minimal "
        f"{max(summary['workout_count'] + 1, 3)} sesi latihan ya."
    )
    api_key = os.getenv("GROQ_API_KEY")
    models = get_groq_models()
    if not api_key or not models:
        return fallback

    system_prompt = (
        "Kamu adalah Personal Trainer AI di GymMate Indonesia. "
        "WAJIB menjawab 100% dalam Bahasa Indonesia santai (DILARANG KERAS menjawab dalam bahasa Inggris, "
        "DILARANG pakai kata formal 'Anda'). "
        "Pakai sapaan akrab 'bro/lu' seperti coach gym di Indonesia. "
        "Tulis persis 2 sampai 3 kalimat pendek yang utuh dalam 1 paragraf teks biasa "
        "(tanpa markdown, tanpa simbol * atau #, tanpa bullet, tanpa label 'Pujian:' atau 'Saran:'). "
        "Kalimat pertama beri apresiasi jujur sesuai angka user; kalimat berikutnya beri 1 saran konkret untuk minggu depan. "
        "Contoh gaya bahasa yang benar: "
        "\"Mantap bro, minggu ini lu udah mulai catat makan dan minum airnya juga aman di 2L sehari. "
        "Minggu depan coba tambahin minimal 3 sesi latihan biar pembakaran kalori dan proteinnya makin kerasa.\""
    )

    user_prompt = (
        "Data 7 hari terakhir user:\n"
        f"- Nama: {summary['nama']}\n"
        f"- Target: {summary['target_goal']} (target berat: {summary['target_weight'] or 'belum diisi'} kg)\n"
        f"- Hari aktif mencatat: {summary['days_active']}/7 hari (streak: {summary['streak']} hari)\n"
        f"- Rata-rata kalori/hari aktif: {summary['avg_kalori']} kcal, protein: {summary['avg_protein']} g\n"
        f"- Rata-rata air/hari aktif: {summary['avg_water_ml']} ml\n"
        f"- Total sesi workout: {summary['workout_count']} kali ({summary['total_burned']} kcal terbakar)\n"
        f"- Perubahan berat 7 hari: {summary['start_weight']} -> {summary['end_weight']} kg (selisih: {summary['weight_diff']})\n\n"
        "Tulis evaluasi PT AI 2-3 kalimat dalam 100% Bahasa Indonesia santai (jangan bahasa Inggris)."
    )

    client = AsyncGroq(api_key=api_key)
    for model_name in models[:3]:
        try:
            resp = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.5,
                max_tokens=700,
            )
            content = (resp.choices[0].message.content or "").strip()
            content = content.replace("**", "").replace("*", "").replace("#", "").strip()
            if content:
                return content
        except Exception as e:
            logger.warning(f"Weekly AI review model {model_name} gagal: {e}")
    return fallback


async def send_weekly_ai_review(target_user_id: str = None):
    """Kirim Weekly AI Review tiap Minggu jam 20:00 WIB (bisa dipanggil manual untuk 1 user)."""
    logger.info("📊 Menjalankan Weekly AI Review (WIB)...")
    try:
        if target_user_id:
            user_ids = [str(target_user_id)]
        else:
            async with await get_db() as conn:
                rows = await conn.fetch(
                    """
                    SELECT user_id FROM users
                    WHERE premium_until > CURRENT_TIMESTAMP
                      AND is_banned = FALSE
                    """
                )
            user_ids = [str(r["user_id"]) for r in rows]

        builder = InlineKeyboardBuilder()
        builder.button(text="🏠 Buka Menu Utama", callback_data="menu_utama")
        builder.adjust(1)
        markup = builder.as_markup()

        for user_id in user_ids:
            try:
                summary = await get_user_weekly_summary(user_id)
                if not summary:
                    continue

                nama_safe = html.escape(str(summary["nama"]))
                if summary["days_active"] == 0:
                    teks = (
                        f"📊 <b>RAPOR MINGGUAN GYMMATE</b>\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n\n"
                        f"Halo <b>{nama_safe}</b>! Minggu ini belum ada catatan makan, air, atau latihan yang masuk nih.\n\n"
                        "Yuk mulai fresh lagi besok—cukup foto 1 makanan buat nyalain api streak 🔥 lu lagi!"
                    )
                else:
                    if summary["start_weight"] is not None and summary["end_weight"] is not None:
                        diff = summary["weight_diff"] or 0.0
                        tanda = "+" if diff > 0 else ""
                        weight_line = f"{summary['start_weight']} → {summary['end_weight']} kg ({tanda}{diff:.1f} kg)"
                    else:
                        weight_line = "Belum ada timbang minggu ini"

                    ai_note = await _generate_weekly_ai_feedback(summary)
                    ai_note_safe = html.escape(ai_note)

                    teks = (
                        f"📊 <b>RAPOR MINGGUAN GYMMATE (7 HARI)</b>\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n\n"
                        f"Halo <b>{nama_safe}</b>, ini rekap perjuangan lu minggu ini:\n\n"
                        f"📅 Hari Aktif: <b>{summary['days_active']}/7 hari</b> (🔥 Streak: <b>{summary['streak']}</b>)\n"
                        f"🍽️ Rata-rata Kalori: <b>{summary['avg_kalori']:,} kcal/hari</b> ({summary['food_count']} log)\n"
                        f"🥩 Rata-rata Protein: <b>{summary['avg_protein']} g/hari</b>\n"
                        f"💧 Rata-rata Air: <b>{summary['avg_water_ml']:,} ml/hari</b>\n"
                        f"🏋️ Latihan: <b>{summary['workout_count']} sesi</b> ({summary['total_burned']:,} kcal terbakar)\n"
                        f"⚖️ Tren Berat: <b>{weight_line}</b>\n\n"
                        f"🤖 <b>Catatan PT AI:</b>\n"
                        f"<i>{ai_note_safe}</i>"
                    )

                await bot.send_message(
                    chat_id=user_id,
                    text=teks,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                logger.info(f"📊 Weekly AI Review terkirim ke user {user_id}")
            except Exception as e:
                logger.error(f"Gagal kirim Weekly AI Review ke {user_id}: {e}")
    except Exception as e:
        logger.error(f"send_weekly_ai_review error: {e}")


async def check_and_send_custom_reminders():
    """Cek setiap menit: kirim pengingat custom sesuai zona waktu masing-masing user (WIB/WITA/WIT) + H-1 + expired."""
    users = await get_users_for_custom_reminder()
    tz_map = await get_all_user_timezones()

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

            tz_info = tz_map.get(user_id, {"tz_name": "Asia/Jakarta", "tz_label": "WIB"})
            user_hhmm = now_in_tz(tz_info["tz_name"]).strftime("%H:%M")

            contexts_to_send = []
            if user_hhmm == waktu_pagi:
                contexts_to_send.append("pagi")
            if user_hhmm == waktu_siang:
                contexts_to_send.append("siang")
            if user_hhmm == waktu_malam:
                contexts_to_send.append("malam")

            for ctx in contexts_to_send:
                teks, markup = _build_reminder_message(ctx)
                await bot.send_message(
                    chat_id=user_id,
                    text=teks,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                logger.info(f"⏰ Reminder {ctx} ({user_hhmm} {tz_info['tz_label']}) terkirim ke {user_id}")
        except Exception as e:
            logger.error(f"Gagal kirim custom reminder ke {user_id}: {e}")

    # Sekalian cek user yang hampir habis (H-1 VIP / H-3 jam Trial) & yang baru habis
    await check_and_notify_expiring_soon_users()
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
    # Cek custom reminder (WIB/WITA/WIT) + notif H-1 + notif expired tiap menit
    scheduler.add_job(
        check_and_send_custom_reminders,
        CronTrigger(minute="*", timezone=WIB),
        id="custom_reminders_wib",
        replace_existing=True,
        max_instances=1,
    )
    # Weekly AI Review setiap Minggu jam 20:00 WIB
    scheduler.add_job(
        send_weekly_ai_review,
        CronTrigger(day_of_week="sun", hour=20, minute=0, timezone=WIB),
        id="weekly_ai_review_wib",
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
        f"✅ Scheduler WIB ({WIB}) aktif: Custom Reminder (WIB/WITA/WIT), H-1 & Expired Notif per-menit, Weekly AI Review (Minggu 20:00 WIB), Auto-cut VIP (00:05 WIB), Auto-cleanup Trial (03:00 WIB)"
    )