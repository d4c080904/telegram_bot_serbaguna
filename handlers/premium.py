import logging
import uuid
import io
import qrcode
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database.queries import get_user_premium_status, catat_payment_event, aktifkan_premium, list_payment_packages, get_payment_package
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
            # Tampilkan 3 paket dari database
            packages = await list_payment_packages()
            package_order = {'trial': 0, 'vip14': 1, 'vip30': 2}
            packages.sort(key=lambda p: package_order.get(p['package_id'], 99))

            teks = (
                "👑 <b>PILIH PAKET PREMIUM</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                "Dapetin akses tanpa batas ke semua fitur GymMate!\n\n"
            )

            builder = InlineKeyboardBuilder()

            for pkg in packages:
                if pkg['package_id'] == 'trial':
                    # Trial hanya untuk user baru, di sini tidak ditampilkan jika sudah expired
                    teks += "🧪 <b>Trial 1 Hari</b> — <b>GRATIS</b> (Hanya untuk user baru)\n\n"
                elif pkg['package_id'] == 'vip14':
                    teks += f"⚡ <b>VIP Hemat 14 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 2 minggu penuh\n\n"
                    builder.button(text=f"⚡ VIP 14 Hari - Rp {pkg['price']:,}", callback_data=f"pay_vip14")
                elif pkg['package_id'] == 'vip30':
                    teks += f"👑 <b>VIP Sultan 30 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                    builder.button(text=f"👑 VIP 30 Hari - Rp {pkg['price']:,}", callback_data=f"pay_vip30")

            teks += "━━━━━━━━━━━━━━━━━━━━\n"
            teks += "<i>Pilih paket untuk generate QRIS pembayaran.</i>"

            builder.adjust(1)
            builder.button(text="🔙 Kembali", callback_data="menu_utama")

        builder.adjust(1)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())

    except Exception as e:
        logger.error(f"menu_premium error: {e}")


# --- Proses pembayaran real via Midtrans (Generic) ---
async def generate_qris_payment(callback: CallbackQuery, package_id: str, trx_id: str):
    """Helper function untuk generate QRIS untuk package tertentu"""
    user_id = str(callback.from_user.id)

    pkg = await get_payment_package(package_id)
    if not pkg:
        await callback.answer("❌ Paket tidak ditemukan.", show_alert=True)
        return

    result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=pkg['price'])
    if not result:
        await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
        return

    # Store the transaction in DB first (pending) so webhook can complete it
    await catat_payment_event(trx_id, user_id, pkg['price'], "PENDING")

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
        f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
        f"📦 Nominal: <b>Rp {pkg['price']:,}</b>\n"
        f"📋 Order ID: {trx_id}\n\n"
        "Silakan scan QR code di bawah untuk membayar.\n"
        "Setelah selesai, bot akan mengaktifkan VIP otomatis."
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


@router.callback_query(F.data == "pay_vip14")
async def callback_pay_vip14(callback: CallbackQuery):
    """User pilih VIP 14 Hari - Generate QRIS"""
    try:
        await callback.answer("⏳ Sedang generate QRIS pembayaran...")
        trx_id = str(uuid.uuid4())[:8].upper()
        await generate_qris_payment(callback, "vip14", trx_id)
    except Exception as e:
        logger.error(f"callback_pay_vip14 error: {e}")
        await callback.answer("❌ Terjadi kesalahan.", show_alert=True)


@router.callback_query(F.data == "pay_vip30")
async def callback_pay_vip30(callback: CallbackQuery):
    """User pilih VIP 30 Hari - Generate QRIS"""
    try:
        await callback.answer("⏳ Sedang generate QRIS pembayaran...")
        trx_id = str(uuid.uuid4())[:8].upper()
        await generate_qris_payment(callback, "vip30", trx_id)
    except Exception as e:
        logger.error(f"callback_pay_vip30 error: {e}")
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
                "SELECT status, amount FROM payment_events WHERE transaction_id = $1",
                trx_id,
            )
        status = row['status'] if row else None
        amount = row['amount'] if row else 0

        # Ambil package berdasarkan amount untuk tau durasi
        pkg = None
        if amount == 25000:
            pkg = await get_payment_package("vip14")
        elif amount == 49000:
            pkg = await get_payment_package("vip30")
        days = pkg['days_valid'] if pkg else 30

        if status == "SUCCESS":
            # Aktifkan premium dan catat event
            await catat_payment_event(trx_id, user_id, amount, "SUCCESS")
            await aktifkan_premium(user_id, days=days)
            await callback.message.edit_text(
                f"✅ <b>PEMBAYARAN BERHASIL!</b>\n\n"
                f"Akun lu sekarang udah Premium selama {days} hari bro. 🔥",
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