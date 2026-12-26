import logging
import uuid
import io
import base64
import qrcode
import httpx
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database.db import get_db
from database.queries import (
    get_user_premium_status, catat_payment_event, claim_payment_success,
    aktifkan_premium, list_payment_packages, get_payment_package
)
from services.payment import create_qris_transaction
from services.referral import (
    calculate_vip30_discount,
    save_payment_metadata,
    get_payment_metadata,
    process_referral_on_vip_payment,
)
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
            builder.button(text="🎁 Referral & Diskon", callback_data="menu_referral")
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
                    disc = await calculate_vip30_discount(user_id, pkg['price'])
                    if disc["discount_amount"] > 0:
                        teks += (
                            f"👑 <b>VIP Sultan 30 Hari</b> — <s>Rp {disc['original_price']:,}</s> "
                            f"<b>Rp {disc['final_price']:,}</b> (🎁 Diskon Referral Rp {disc['discount_amount']:,}!)\n"
                        )
                        teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                        builder.button(text=f"👑 VIP 30 Hari - Rp {disc['final_price']:,} (Diskon!)", callback_data="pay_vip30")
                    else:
                        teks += f"👑 <b>VIP Sultan 30 Hari</b> — <b>Rp {pkg['price']:,}</b>\n"
                        teks += "   Akses premium 1 bulan penuh (Best Value!)\n\n"
                        builder.button(text=f"👑 VIP 30 Hari - Rp {pkg['price']:,}", callback_data="pay_vip30")

            teks += "━━━━━━━━━━━━━━━━━━━━\n"
            teks += "<i>Pilih paket untuk generate QRIS pembayaran.</i>"

            builder.adjust(1)
            builder.button(text="🎁 Referral & Diskon", callback_data="menu_referral")
            builder.button(text="🔙 Kembali", callback_data="menu_utama")

        builder.adjust(1)
        await safe_edit_message(callback, teks, reply_markup=builder.as_markup())

    except Exception as e:
        logger.error(f"menu_premium error: {e}")


# --- Proses pembayaran real via Midtrans (Generic) ---
async def generate_qris_payment(callback: CallbackQuery, package_id: str, trx_id: str):
    """Helper function untuk generate QRIS untuk package tertentu (auto diskon referral untuk vip30)."""
    user_id = str(callback.from_user.id)

    pkg = await get_payment_package(package_id)
    if not pkg:
        await callback.answer("❌ Paket tidak ditemukan.", show_alert=True)
        return

    original_price = int(pkg['price'])
    discount_amount = 0
    points_to_spend = 0
    final_price = original_price

    if package_id == "vip30":
        disc = await calculate_vip30_discount(user_id, original_price)
        discount_amount = disc["discount_amount"]
        points_to_spend = disc["points_to_spend"]
        final_price = disc["final_price"]

    result = await create_qris_transaction(order_id=trx_id, user_id=user_id, amount=final_price)
    if not result:
        await callback.answer("❌ Gagal generate QRIS ke Midtrans.", show_alert=True)
        return

    await catat_payment_event(trx_id, user_id, final_price, "PENDING")
    await save_payment_metadata(
        trx_id, user_id, package_id, original_price, discount_amount, final_price, points_to_spend
    )

    # ✅ FIX: Prioritaskan qr_string (payload EMVCo 000201...) buat di-encode jadi QR
    qr_payload = result.get("qr_string") or result.get("qr_url")
    if not qr_payload:
        await callback.answer("❌ QRIS tidak tersedia dari Midtrans.", show_alert=True)
        return

    qr_img = qrcode.make(qr_payload)
    buf = io.BytesIO()
    qr_img.save(buf, format="PNG")
    buf.seek(0)

    if discount_amount > 0:
        harga_block = (
            f"🏷️ Harga Normal: <s>Rp {original_price:,}</s>\n"
            f"🎁 Diskon Referral ({points_to_spend} poin): <b>-Rp {discount_amount:,}</b>\n"
            f"📦 Total Bayar: <b>Rp {final_price:,}</b>\n"
        )
    else:
        harga_block = f"📦 Nominal: <b>Rp {final_price:,}</b>\n"

    teks = (
        f"💳 <b>Pembayaran {pkg['name']}</b>\n\n"
        f"{harga_block}"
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

        # Cek di DB payment_events (wajib cocok user_id pemilik order)
        async with (await get_db()) as conn:
            row = await conn.fetchrow(
                "SELECT status, amount FROM payment_events WHERE transaction_id = $1 AND user_id = $2",
                trx_id, user_id,
            )

        if not row:
            builder = InlineKeyboardBuilder()
            builder.button(text="🔙 Kembali", callback_data="menu_utama")
            await safe_edit_message(
                callback,
                "❌ <b>Order tidak ditemukan</b> untuk akun lu.",
                reply_markup=builder.as_markup(),
            )
            return

        status = row['status']
        amount = row['amount'] or 0

        # Kalau order ini sudah SUCCESS di DB, langsung tampilkan tanpa aktivasi ulang
        if status in ("SUCCESS", "settlement", "capture"):
            is_premium, expired_at = await get_user_premium_status(user_id)
            exp_str = expired_at.strftime('%d %B %Y') if is_premium and expired_at else "aktif"
            builder = InlineKeyboardBuilder()
            builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
            await safe_edit_message(
                callback,
                f"✅ <b>PEMBAYARAN TERVERIFIKASI!</b>\n\n"
                f"Akun lu sekarang Premium hingga <b>{exp_str}</b>. 🔥",
                reply_markup=builder.as_markup(),
            )
            return

        # Kalau DB masih PENDING, cek langsung ke Midtrans API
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

        # Tentukan durasi paket dari metadata order terlebih dahulu (agar diskon 44k/39k/34k tetap jadi vip30)
        meta = await get_payment_metadata(trx_id)
        if meta and meta.get("package_id"):
            pkg_type = meta["package_id"]
            pkg = await get_payment_package(pkg_type)
            days = pkg['days_valid'] if pkg else (14 if pkg_type == "vip14" else 30)
        else:
            pkg = None
            pkg_type = "vip30"
            if amount == 25000:
                pkg = await get_payment_package("vip14")
                pkg_type = "vip14"
            elif amount in (34000, 39000, 44000, 49000, 50000):
                pkg = await get_payment_package("vip30")
                pkg_type = "vip30"
            days = pkg['days_valid'] if pkg else (14 if amount == 25000 else 30)

        builder = InlineKeyboardBuilder()
        if status == "SUCCESS":
            claimed = await claim_payment_success(trx_id, user_id, amount)
            if claimed:
                await aktifkan_premium(user_id, days=days, package_type=pkg_type)
                await process_referral_on_vip_payment(user_id, trx_id, bot=callback.bot)
                logger.info(f"✅ VIP aktif manual via tombol cek status: user {user_id}, order {trx_id}, {days} hari")

            is_premium2, expired_at2 = await get_user_premium_status(user_id)
            exp_str = expired_at2.strftime('%d %B %Y') if is_premium2 and expired_at2 else f"{days} hari ke depan"

            builder.button(text="🔙 Kembali ke Menu Utama", callback_data="menu_utama")
            await safe_edit_message(
                callback,
                f"✅ <b>PEMBAYARAN BERHASIL!</b>\n\n"
                f"Akun lu sekarang Premium ({days} hari) sampai <b>{exp_str}</b>. 🔥",
                reply_markup=builder.as_markup(),
            )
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