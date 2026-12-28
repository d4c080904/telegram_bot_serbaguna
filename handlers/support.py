import html
import logging
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import ADMIN_ID
from database.queries import save_wizard_state, delete_wizard_state, cek_status_vip

logger = logging.getLogger(__name__)
router = Router()


async def _build_after_keyboard(user_id: str) -> InlineKeyboardBuilder:
    is_vip = (await cek_status_vip(user_id)) or (str(user_id).strip() == str(ADMIN_ID).strip())
    builder = InlineKeyboardBuilder()
    builder.button(text="📩 Kirim Pesan Lagi", callback_data="menu_support")
    if is_vip:
        builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
    else:
        builder.button(text="❓ Kembali ke Bantuan", callback_data="menu_help")
        builder.button(text="💎 Coba Trial / Beli VIP", callback_data="menu_premium")
    builder.adjust(1)
    return builder


@router.callback_query(F.data == "menu_support")
async def callback_menu_support(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)

        # Bersihkan state foto lain agar screenshot bukti transfer tidak nyasar ke scan makanan/alat
        await delete_wizard_state(user_id, "waiting_food_photo")
        await delete_wizard_state(user_id, "waiting_equipment_photo")
        await save_wizard_state(user_id, "support_message", "waiting_message", {})

        teks = (
            "📩 <b>HUBUNGI ADMIN GYMMATE</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Silakan ketik pertanyaan, kendala pembayaran (sertakan detail/nominal jika ada), "
            "atau kirim <b>screenshot bukti transfer QRIS</b> langsung di chat ini.\n\n"
            "<i>Pesan lu akan langsung diteruskan ke Admin dan dibalas lewat bot ini.</i>"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="❌ Batal", callback_data="cancel_support")
        builder.adjust(1)

        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[menu_support] error: {e}")


@router.callback_query(F.data == "cancel_support")
async def callback_cancel_support(callback: CallbackQuery):
    try:
        await callback.answer("Dibatalkan.")
        user_id = str(callback.from_user.id)
        await delete_wizard_state(user_id, "support_message")
        await delete_wizard_state(user_id, "support_reply")

        is_vip = (await cek_status_vip(user_id)) or (user_id == str(ADMIN_ID).strip())
        builder = InlineKeyboardBuilder()
        if is_vip:
            builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
        else:
            builder.button(text="❓ Kembali ke Bantuan", callback_data="menu_help")
        builder.adjust(1)

        try:
            await callback.message.edit_text("❌ Mode pesan ke Admin dibatalkan.", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer("❌ Mode pesan ke Admin dibatalkan.", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[cancel_support] error: {e}")


@router.callback_query(F.data.startswith("reply_support_"))
async def callback_reply_support(callback: CallbackQuery):
    try:
        user_id = str(callback.from_user.id).strip()
        admin_id = str(ADMIN_ID).strip()
        if user_id != admin_id:
            await callback.answer("Khusus Admin.", show_alert=True)
            return

        await callback.answer()
        target_user_id = callback.data.replace("reply_support_", "", 1).strip()

        await delete_wizard_state(user_id, "waiting_food_photo")
        await delete_wizard_state(user_id, "waiting_equipment_photo")
        await save_wizard_state(user_id, "support_reply", "waiting_reply", {"target_user_id": target_user_id})

        builder = InlineKeyboardBuilder()
        builder.button(text="❌ Batal Balas", callback_data="cancel_support")
        builder.adjust(1)

        await callback.message.answer(
            f"↩️ <b>MODE BALAS USER</b> (<code>{html.escape(target_user_id)}</code>)\n\n"
            "Ketik balasan lu (atau kirim foto) di sini. Bot akan langsung meneruskannya ke user tersebut.",
            parse_mode="HTML",
            reply_markup=builder.as_markup()
        )
    except Exception as e:
        logger.error(f"[reply_support] error: {e}")


async def proses_pesan_support(message: Message):
    """Meneruskan pesan teks atau foto dari user ke ADMIN_ID."""
    user_id = str(message.from_user.id)
    admin_id = int(str(ADMIN_ID).strip())

    await delete_wizard_state(user_id, "support_message")

    nama_safe = html.escape(message.from_user.full_name or "User")
    username_safe = f"@{html.escape(message.from_user.username)}" if message.from_user.username else "(tanpa username)"
    is_vip = await cek_status_vip(user_id)
    status_label = "👑 VIP" if is_vip else "🔒 Non-VIP"

    header = (
        f"📩 <b>PESAN SUPPORT BARU</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 Nama: <b>{nama_safe}</b> ({username_safe})\n"
        f"🆔 ID: <code>{user_id}</code> | {status_label}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
    )

    admin_kb = InlineKeyboardBuilder()
    admin_kb.button(text="↩️ Balas User", callback_data=f"reply_support_{user_id}")
    admin_kb.adjust(1)

    try:
        if message.photo:
            caption_user = html.escape((message.caption or "(tanpa keterangan)").strip())
            full_caption = f"{header}📝 Pesan:\n{caption_user}"
            if len(full_caption) > 1000:
                full_caption = full_caption[:997] + "..."
            await message.bot.send_photo(
                chat_id=admin_id,
                photo=message.photo[-1].file_id,
                caption=full_caption,
                parse_mode="HTML",
                reply_markup=admin_kb.as_markup()
            )
        else:
            isi_pesan = html.escape((message.text or "").strip())
            await message.bot.send_message(
                chat_id=admin_id,
                text=f"{header}💬 Pesan:\n{isi_pesan}",
                parse_mode="HTML",
                reply_markup=admin_kb.as_markup()
            )

        user_kb = await _build_after_keyboard(user_id)
        await message.answer(
            "✅ <b>Pesan terkirim ke Admin!</b>\n\n"
            "Terima kasih bro, Admin akan segera membalas langsung lewat bot ini.",
            parse_mode="HTML",
            reply_markup=user_kb.as_markup()
        )
    except Exception as e:
        logger.error(f"[proses_pesan_support] gagal kirim ke admin: {e}")
        await message.answer("❌ Gagal mengirim pesan ke Admin. Coba lagi sebentar ya bro.")


async def proses_balasan_admin(message: Message, state_data: dict):
    """Meneruskan balasan teks atau foto dari Admin ke target_user_id."""
    user_id = str(message.from_user.id).strip()
    admin_id = str(ADMIN_ID).strip()

    await delete_wizard_state(user_id, "support_reply")

    if user_id != admin_id:
        return

    target_user_id = str(state_data.get("data", {}).get("target_user_id", "")).strip()
    if not target_user_id.isdigit():
        await message.answer("❌ Target user ID tidak valid.")
        return

    user_kb = InlineKeyboardBuilder()
    user_kb.button(text="📩 Balas Admin", callback_data="menu_support")
    user_kb.adjust(1)

    header = (
        "📩 <b>BALASAN DARI ADMIN GYMMATE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
    )

    try:
        if message.photo:
            caption_admin = html.escape((message.caption or "").strip())
            full_caption = f"{header}{caption_admin}" if caption_admin else header.strip()
            if len(full_caption) > 1000:
                full_caption = full_caption[:997] + "..."
            await message.bot.send_photo(
                chat_id=int(target_user_id),
                photo=message.photo[-1].file_id,
                caption=full_caption,
                parse_mode="HTML",
                reply_markup=user_kb.as_markup()
            )
        else:
            isi_balasan = html.escape((message.text or "").strip())
            await message.bot.send_message(
                chat_id=int(target_user_id),
                text=f"{header}{isi_balasan}",
                parse_mode="HTML",
                reply_markup=user_kb.as_markup()
            )

        again_kb = InlineKeyboardBuilder()
        again_kb.button(text="↩️ Balas Lagi", callback_data=f"reply_support_{target_user_id}")
        again_kb.adjust(1)

        await message.answer(
            f"✅ Balasan berhasil dikirim ke user <code>{target_user_id}</code>.",
            parse_mode="HTML",
            reply_markup=again_kb.as_markup()
        )
    except Exception as e:
        logger.error(f"[proses_balasan_admin] gagal kirim ke {target_user_id}: {e}")
        await message.answer(
            f"❌ Gagal mengirim balasan ke user <code>{target_user_id}</code> "
            "(kemungkinan user memblokir bot).",
            parse_mode="HTML"
        )