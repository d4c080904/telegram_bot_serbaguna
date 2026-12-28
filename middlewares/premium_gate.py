from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from database.queries import cek_status_vip, update_last_active, get_wizard_state
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import ADMIN_ID
from database.db import get_db
from services.settings import (
    sync_user_identity,
    is_user_tester,
    is_maintenance_mode,
    is_trial_enabled,
    is_feature_enabled,
    CALLBACK_FEATURE_MAP,
    FEATURE_LABELS,
)
import logging

logger = logging.getLogger(__name__)

class PremiumGateMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user_id = str(event.from_user.id).strip()
        admin_id = str(ADMIN_ID).strip()

        # Auto-sync identitas Telegram agar Admin selalu lihat Nama & @username terbaru
        await sync_user_identity(
            user_id,
            getattr(event.from_user, "username", None),
            getattr(event.from_user, "full_name", None),
        )

        # CCTV 1: Deteksi pesan masuk (masking isi pesan agar tidak dicatat plaintext di log)
        text_or_data = event.text if isinstance(event, Message) else event.data
        preview = text_or_data[:80] + "..." if text_or_data and len(text_or_data) > 80 else text_or_data
        logger.info(f"🕵️ Middleware nangkep pesan dari {user_id}: {preview}")

        # 1. ADMIN BEBAS AKSES
        if user_id == admin_id:
            await update_last_active(user_id)
            return await handler(event, data)

        is_tester = await is_user_tester(user_id)

        # 1B. MAINTENANCE MODE (Admin & Tester tetap bebas akses)
        if not is_tester and await is_maintenance_mode():
            # Tetap izinkan Hubungi Admin agar user bisa melapor
            allow_during_maint = isinstance(event, CallbackQuery) and event.data in ("menu_help", "menu_support", "cancel_support")
            if isinstance(event, Message) and await get_wizard_state(user_id, "support_message"):
                allow_during_maint = True
            if not allow_during_maint:
                if isinstance(event, Message):
                    builder = InlineKeyboardBuilder()
                    builder.button(text="📩 Hubungi Admin", callback_data="menu_support")
                    await event.answer(
                        "🚧 <b>BOT SEDANG MAINTENANCE</b>\n\n"
                        "GymMate lagi ditingkatkan bentar ya bro. Coba lagi beberapa saat lagi.",
                        parse_mode="HTML",
                        reply_markup=builder.as_markup(),
                    )
                elif isinstance(event, CallbackQuery):
                    await event.answer("🚧 Bot sedang maintenance. Coba lagi sebentar ya bro.", show_alert=True)
                return

        # 2. DEFINE EXEMPTIONS
        is_exempt = False
        if isinstance(event, Message):
            if event.text and event.text.startswith(('/start', '/help')):
                is_exempt = True
            else:
                # Izinkan user non-VIP mengirim teks/foto saat sedang dalam mode Hubungi Admin
                support_state = await get_wizard_state(user_id, "support_message")
                if support_state:
                    is_exempt = True
        elif isinstance(event, CallbackQuery):
            # Exempt: bantuan, hubungi admin, SEMUA callback pembayaran & trial
            exempt_callbacks = {
                'menu_help',                         # bantuan
                'menu_support', 'cancel_support',    # hubungi admin 2-arah
                'pkg_trial', 'pkg_vip14', 'pkg_vip30',  # pilih paket baru
                'pay_vip14', 'pay_vip30',            # bayar VIP (handler premium.py)
                'check_status_',                     # cek status (prefix)
                'menu_premium',                      # buka menu premium
            }
            # Cek exact match atau prefix (check_status_*)
            if event.data in exempt_callbacks or any(event.data.startswith(p) for p in exempt_callbacks if p.endswith('_')):
                is_exempt = True

            # Kontrol Trial ON/OFF dari Admin Panel (Tester tetap bisa tes!)
            if event.data == 'pkg_trial' and not is_tester and not await is_trial_enabled():
                await event.answer("⏳ Trial gratis sedang ditutup sementara oleh Admin.", show_alert=True)
                return

            # Kontrol Toggle Fitur Utama dari Admin Panel (Tester tetap bisa tes!)
            feat_key = CALLBACK_FEATURE_MAP.get(event.data)
            if feat_key and not is_tester and not await is_feature_enabled(feat_key):
                label = FEATURE_LABELS.get(feat_key, "Fitur ini")
                await event.answer(f"🚧 {label} sedang dinonaktifkan sementara untuk perawatan.", show_alert=True)
                return

        # 3. CEK BANNED (FAIL-CLOSED) - Jika DB error, block request dan log error
        try:
            async with await get_db() as conn:
                row = await conn.fetchrow("SELECT is_banned, banned_reason FROM users WHERE user_id = $1", user_id)
                if row and row['is_banned'] and not is_exempt:
                    reason = row['banned_reason'] or "Pelanggaran sistem"
                    if isinstance(event, Message):
                        builder = InlineKeyboardBuilder()
                        builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
                        await event.answer(
                            f"🚫 <b>AKSES LU DICABUT</b>\n\nAlasan: <i>{reason}</i>\n\nKlik tombol di bawah untuk coba Trial gratis atau beli VIP.",
                            parse_mode="HTML", reply_markup=builder.as_markup()
                        )
                    elif isinstance(event, CallbackQuery):
                        await event.answer("Akses dicabut. Silakan ketik /start untuk minta akses.", show_alert=True)
                    return
        except Exception as e:
            logger.error(f"❌ ERROR DATABASE DI MIDDLEWARE (Banned Check): {e}")
            # Fail-closed: jika error database, anggap akses tidak valid
            if isinstance(event, Message):
                builder = InlineKeyboardBuilder()
                builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
                await event.answer(
                    "🚫 <b>AKSES DITOLAK</b>\n\nKesalahan sistem, silakan coba lagi nanti.",
                    parse_mode="HTML", reply_markup=builder.as_markup()
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("Akses diblok oleh sistem. Coba lagi nanti.", show_alert=True)
            return

        # 4. CEK STATUS VIP
        is_vip = await cek_status_vip(user_id)
        if not is_vip and not is_exempt:
            logger.info(f"⛔ User {user_id} ditolak (Bukan VIP).")
            if isinstance(event, Message):
                builder = InlineKeyboardBuilder()
                builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
                await event.answer(
                    "🔒 <b>AKSES TERBATAS</b>\n\n"
                    "Bot ini eksklusif. Pilih paket Trial gratis atau beli VIP untuk akses penuh.",
                    reply_markup=builder.as_markup(),
                    parse_mode="HTML"
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("Akses terbatas! Silakan ketik /start untuk minta akses.", show_alert=True)
            return

        # 5. LEWATKAN
        logger.info(f"✅ User {user_id} lolos Middleware.")
        await update_last_active(user_id)
        return await handler(event, data)