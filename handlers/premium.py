import logging
import uuid
import io
import base64
import qrcode
import httpx
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database.queries import (
    get_user_premium_status, catat_payment_event, aktifkan_premium,
    list_payment_packages, get_payment_package
)
from services.payment import create_qris_transaction
from config import MIDTRANS_SERVER_KEY, MIDTRANS_IS_PRODUCTION

logger = logging.getLogger(__name__)
router = Router()


async def safe_edit_message(callback: CallbackQuery, text: str, reply_markup=None):
    """Edit pesan dengan aman: foto -> edit_caption, teks -> edit_text, fallback -> answer."""
    try:
        if callback.message.photo:
            await callback.message.edit_caption(
                caption=text,
                parse_mode="HTML",
                reply_markup=reply_markup
            )
        else:
            await callback.message.edit_text(
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup
            )
    except Exception as e:
        logger.warning(f"safe_edit_message fallback to answer: {e}")
        await callback.message.answer(
            text,
            parse_mode="HTML",
            reply_markup=reply_markup
        )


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
                    teks += "🧪 <b>Trial 1 Hari</b> — <b>GRATIS</b> (Hanya untuk user baru)\n\n"
                elif pkg['package_id'] == 'vip14':
                    teks += f"⚡ <b>VIP Hemat 14 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 2 minggu penuh\n\n"
                    builder.button(text=f"⚡ VIP 14 Hari - Rp {pkg['price']:,}", callback_data="pay_vip14")
                elif pkg['package_id'] == 'vip30':
                    teks += f"👑 <b>VIP Sultan 30 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                    teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                    builder.button(text=f"👑 VIP 30 Hari - Rp {pkg['price']:,}", callback_data="pay_vip30")

            teks += "━━━━━━━━━━━━━━━━━━━━\n"
            teks += "<i>Pilih paket untuk generate QRIS pembayaran.</i>"

            builder.adjust(1)
            builder.button(text="🔙 Kembali", callback_data="menu_utama")

        builder.adjust(1)
        await safe_edit_message(callback, teks, reply_markup=builder.as_markup())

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

    await catat_payment_event(trx_id, user_id, pkg['price'], "PENDING")

    # ✅ FIX: Prioritaskan qr_string (payload EMVCo 000201...) buat di-encode jadi QR
    qr_payload = result.get("qr_string") or result.get("qr_url")
    if not qr_payload:
        await callback.answer("❌ QRIS tidak tersedia dari Midtrans.", show_alert=True)
        return

    qr_img = qrcode.make(qr_payload)
    buf = io.BytesIO()
    qr_img.save(buf, format="PNG")
    buf.seek(0)

    teks = (
        f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
        f"📦 Nominal: <b>Rp {pkg['price']:,}</b>\n"
        f"📋 Order ID: <code>{trx_id}</code>\n\n"
        "Silakan scan QR code di bawah untuk membayar.\n"
        "Setelah selesai, bot akan mengaktifkan VIP otomatis."
    )
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Cek Status Pembayaran", callback_data=f"check_status_{trx_id}")
    builder.button(text="🔙 Kembali", callback_data="menu_utama")
    builder.adjust(1)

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


# --- Cek status pembayaran (polling manual + fallback Midtrans API) ---
@router.callback_query(F.data.startswith("check_status_"))
async def callback_check_status(callback: CallbackQuery):
    try:
        await callback.answer("⏳ Sedang cek status...")
        trx_id = callback.data.replace("check_status_", "")
        user_id = str(callback.from_user.id)

        is_premium, expired_at = await get_user_premium_status(user_id)

        if is_premium:
            builder = InlineKeyboardBuilder()
            builder.button(text="🔙 Kembali", callback_data="menu_utama")
            await safe_edit_message(
                callback,
                f"✅ <b>PEMBAYARAN TERVERIFIKASI!</b>\n\n"
                f"Akun lu sekarang Premium hingga <b>{expired_at.strftime('%d %B %Y')}</b>. 🔥",
                reply_markup=builder.as_markup(),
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

        # ✅ FIX: Kalau DB masih PENDING, cek langsung ke Midtrans API
        if status not in ("SUCCESS", "settlement", "capture"):
            base_url = "https://api.midtrans.com" if MIDTRANS_IS_PRODUCTION else "https://api.sandbox.midtrans.com"
            token = base64.b64encode(f"{MIDTRANS_SERVER_KEY}:".encode()).decode()
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    r = await client.get(
                        f"{base_url}/v2/{trx_id}/status",
                        headers={"Authorization": f"Basic {token}", "Accept": "application/json"},
                    )
                if r.status_code == 200:
                    mdata = r.json()
                    mstatus = str(mdata.get("transaction_status", "")).lower()
                    logger.info(f"🔍 Midtrans status {trx_id}: {mstatus}")
                    if mstatus in ("settlement", "capture"):
                        status = "SUCCESS"
                        if not amount:
                            try:
                                amount = int(float(mdata.get("gross_amount", 0)))
                            except Exception:
                                amount = 0
            except Exception as e:
                logger.warning(f"⚠️ Cek status Midtrans error: {e}")

        # Tentukan durasi paket dari amount
        pkg = None
        if amount == 25000:
            pkg = await get_payment_package("vip14")
        elif amount in (49000, 50000):
            pkg = await get_payment_package("vip30")
        days = pkg['days_valid'] if pkg else 14

        builder = InlineKeyboardBuilder()
        if status == "SUCCESS":
            await catat_payment_event(trx_id, user_id, amount, "SUCCESS")
            await aktifkan_premium(user_id, days=days)

            is_premium2, expired_at2 = await get_user_premium_status(user_id)
            exp_str = expired_at2.strftime('%d %B %Y') if is_premium2 and expired_at2 else f"{days} hari ke depan"

            builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
            await safe_edit_message(
                callback,
                f"✅ <b>PEMBAYARAN BERHASIL!</b>\n\n"
                f"Akun lu sekarang Premium ({days} hari) sampai <b>{exp_str}</b>. 🔥",
                reply_markup=builder.as_markup(),
            )
            logger.info(f"✅ VIP aktif manual via tombol cek status: user {user_id}, order {trx_id}, {days} hari")
        else:
            builder.button(text="🔄 Cek Lagi", callback_data=f"check_status_{trx_id}")
            builder.button(text="🔙 Kembali", callback_data="menu_utama")
            builder.adjust(1)
            await safe_edit_message(
                callback,
                f"📊 Status transaksi: <b>{status or 'PENDING'}</b>\n\n"
                "Silakan tunggu konfirmasi pembayaran dari Midtrans, atau coba cek lagi nanti.",
                reply_markup=builder.as_markup(),
            )

    except Exception as e:
        logger.error(f"callback_check_status error: {e}")
        await callback.answer("❌ Gagal cek status.", show_alert=True)