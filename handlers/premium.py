import logging
import uuid
import io
import qrcode
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database.queries import get_user_premium_status, catat_payment_event, aktifkan_premium
from services.payment import create_qris_transaction, verify_midtrans_signature

logger = logging.getLogger(__name__)
router = Router()

# --- Tombol "Bayar Sekarang" (real Midtrans QRIS) ---
@router.callback_query(F.data == "menu_premium")
async def callback_menu_premium(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)

        is_premium, expired_at = await get_user_premium_status(user_id)

        if is_premium:
            teks = (
                "👑 <b>STATUS PREMIUM LU</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                f"✅ Akun lu <b>AKTIF</b> sebagai Premium.\n"
                f"📅 Masa aktif sampai: <b>{expired_at.strftime('%d %B %Y')}</b>\n\n"
                "Terima kasih udah support GymMate! 🔥"
            )
            builder = InlineKeyboardBuilder()
            builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
        else:
            teks = (
                "👑 <b>UPGRADE KE PREMIUM</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                "Dapetin akses tanpa batas ke semua fitur GymMate!\n\n"
                "💰 Harga: <b>Rp 50.000 / bulan</b>\n"
                "✅ Unlimited Foto Makanan\n"
                "✅ Unlimited Chat PT AI\n"
                "✅ Laporan PDF Eksklusif\n\n"
                "Silakan klik tombol di bawah untuk generate QRIS pembayaran:"
            )
            builder = InlineKeyboardBuilder()
            trx_id = str(uuid.uuid4())[:8].upper()
            builder.button(text="💳 Bayar Sekarang (QRIS)", callback_data=f"pay_{trx_id}")
            builder.button(text="🔙 Kembali", callback_data="menu_utama")

        builder.adjust(1)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())

    except Exception as e:
        logger.error(f"menu_premium error: {e}")


# --- Proses pembayaran real via Midtrans ---
@router.callback_query(F.data.startswith("pay_"))
async def callback_pay_qris(callback: CallbackQuery):
    try:
        await callback.answer("⏳ Sedang generate QRIS pembayaran...")
        trx_id = callback.data.replace("pay_", "")
        user_id = str(callback.from_user.id)

        # Generate QRIS via Midtrans
        result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=50000)
        if not result:
            await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
            return

        # Store the transaction in DB first (pending) so webhook can complete it
        await catat_payment_event(trx_id, user_id, 50000, "PENDING")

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
            "💳 <b>Pembayaran QRIS GymMate</b>\n\n"
            f"📦 Nominal: Rp 50.000\n"
            f"📋 Order ID: {trx_id}\n\n"
            "Silakan scan QR code di bawah untuk membayar.\n"
            "Setelah selesai, bot akan mengaktifkan premium otomatis."
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="🔄 Cek Status Pembayaran", callback_data=f"check_status_{trx_id}")
        builder.button(text="🔙 Kembali", callback_data="menu_utama")
        builder.adjust(1)

        # Send QR code image + text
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
        logger.error(f"callback_pay_qris error: {e}")
        await callback.answer("❌ Terjadi kesalahan.", show_alert=True)


# --- Cek status pembayaran (polling manual) ---
@router.callback_query(F.data.startswith("check_status_"))
async def callback_check_status(callback: CallbackQuery):
    try:
        await callback.answer("⏳ Sedang cek status...")
        trx_id = callback.data.replace("check_status_", "")
        user_id = str(callback.from_user.id)

        from database.queries import cek_status_vip
        is_premium, expired_at = await cek_status_vip(user_id)

        if is_premium:
            await callback.message.edit_text(
                f"✅ <b>PEMBAYARAN TERVERIFIKASI!</b>\n\n"
                f"Akun lu sekarang Premium hingga {expired_at.strftime('%d %B %Y')}. 🔥",
                parse_mode="HTML",
                reply_markup=InlineKeyboardBuilder().button(text="🔙 Kembali", callback_data="menu_utama").as_markup(),
            )
            return

        # Cek di DB payment_events
        from database.db import get_db
        async with (await get_db()) as conn:
            row = await conn.fetchrow(
                "SELECT status FROM payment_events WHERE transaction_id = $1",
                trx_id,
            )
        status = row['status'] if row else None

        if status == "SUCCESS":
            # Aktifkan premium dan catat event
            await catat_payment_event(trx_id, user_id, 50000, "SUCCESS")
            await aktifkan_premium(user_id, days=30)
            await callback.message.edit_text(
                "✅ <b>PEMBAYARAN BERHASIL!</b>\n\n"
                "Akun lu sekarang udah Premium selama 30 hari bro. 🔥",
                parse_mode="HTML",
                reply_markup=InlineKeyboardBuilder().button(text="🔙 Kembali", callback_data="menu_utama").as_markup(),
            )
        else:
            await callback.message.edit_text(
                f"📊 Status transaksi: <b>{status or 'PENDING'}</b>\n\n"
                "Silakan tunggu konfirmasi pembayaran dari Midtrans, atau coba cek lagi nanti.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardBuilder().button(text="🔄 Cek Lagi", callback_data=f"check_status_{trx_id}").as_markup(),
            )

    except Exception as e:
        logger.error(f"callback_check_status error: {e}")
        await callback.answer("❌ Gagal cek status.", show_alert=True)