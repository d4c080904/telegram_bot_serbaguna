from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from database.queries import cek_status_vip, update_last_active, get_wizard_state
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import ADMIN_ID
from database.db import get_db
import logging

logger = logging.getLogger(__name__)

class PremiumGateMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user_id = str(event.from_user.id).strip()
        admin_id = str(ADMIN_ID).strip()

        # CCTV 1: Deteksi pesan masuk (masking isi pesan agar tidak dicatat plaintext di log)
        text_or_data = event.text if isinstance(event, Message) else event.data
        preview = text_or_data[:80] + "..." if text_or_data and len(text_or_data) > 80 else text_or_data
        logger.info(f"🕵️ Middleware nangkep pesan dari {user_id}: {preview}")

        # 1. ADMIN BEBAS AKSES
        if user_id == admin_id:
            await update_last_active(user_id)
            return await handler(event, data)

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