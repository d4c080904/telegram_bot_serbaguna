import logging
import hashlib
import hmac
import json
import os
import time
import uuid
import base64
from collections import defaultdict
from threading import Lock
from urllib.parse import parse_qsl
import httpx
from aiogram.types import FSInputFile
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# Simple in-memory rate limiter for webhook
_webhook_rate_store = defaultdict(list)
_webhook_rate_lock = Lock()
WEBHOOK_RATE_LIMIT = 10  # max 10 requests
WEBHOOK_RATE_WINDOW = 60  # per 60 seconds

def check_webhook_rate_limit(ip: str) -> bool:
    now = time.time()
    with _webhook_rate_lock:
        timestamps = _webhook_rate_store[ip]
        timestamps[:] = [t for t in timestamps if now - t < WEBHOOK_RATE_WINDOW]
        if len(timestamps) >= WEBHOOK_RATE_LIMIT:
            return False
        timestamps.append(now)
        return True

from database.db import get_db
from database.queries import (
    catat_payment_event, claim_payment_success, aktifkan_premium, get_db as get_db_alias, cek_status_vip,
    tambah_food_log, tambah_air, update_user_weight,
    get_history_makanan_hari_ini, hapus_food_log_by_id, get_unified_history,
    hapus_water_log_by_id, hapus_weight_log_by_id, hapus_workout_log_by_id,
    tambah_workout_log, get_statistik_user,
    get_user_profile, get_gym_profile, update_profile_web, save_gym_profile,
    ambil_chat_history, simpan_chat_message, hapus_chat_history,
    get_user_streak, update_streak,
    get_payment_package, list_payment_packages,
    update_last_ip, record_trial_claim, set_user_trial_ip,
    find_trial_clash, revoke_trial_access, get_user_package_type,
    get_user_subscription_info
)
from services.ai import analisis_foto_makanan, analisis_teks_makanan, estimasi_kalori_olahraga, analisis_alat_gym, rekomendasi_makanan
from services.pt_chat import proses_chat_pt_core
from services.barcode_scanner import decode_barcode, get_product_from_openfoodfacts
from services.pdf_generator import buat_laporan_pdf
from services.referral import (
    calculate_vip30_discount,
    save_payment_metadata,
    get_payment_metadata,
    process_referral_on_vip_payment,
)
from services.timezone import set_user_timezone
from config import (
    WEBHOOK_SECRET, MIDTRANS_SERVER_KEY, MIDTRANS_SIGNATURE_SECRET,
    MIDTRANS_IS_PRODUCTION, ADMIN_ID
)
from bot_instance import bot

logger = logging.getLogger(__name__)
app = FastAPI()

app.mount("/static", StaticFiles(directory="webapp"), name="static")

# Upload size limits (5 MB max per file)
MAX_UPLOAD_SIZE = 5 * 1024 * 1024
VALID_IMAGE_MAGIC = {
    b"\xff\xd8\xff": "jpg",
    b"\x89PNG": "png",
    b"GIF87a": "gif",
    b"GIF89a": "gif",
    b"BM": "bmp",
    b"\x00\x00\x01\x00": "ico",
    b"\x00\x00\x02\x00": "cur",
    b"\x25\x50\x44\x46": "pdf",
}

def _validate_upload(image: UploadFile) -> bytes:
    """Baca file upload dengan batasan ukuran + validasi magic bytes."""
    image_bytes = image.file.read(MAX_UPLOAD_SIZE + 1)
    if len(image_bytes) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="File terlalu besar (maks 5 MB)")
    magic_ok = any(image_bytes.startswith(magic) for magic in VALID_IMAGE_MAGIC)
    if not magic_ok:
        raise HTTPException(status_code=400, detail="File bukan gambar yang valid")
    return image_bytes

def verify_telegram_data(init_data: str) -> dict:
    try:
        parsed_data = dict(parse_qsl(init_data))
        if "hash" not in parsed_data: return None
        hash_received = parsed_data.pop("hash")
        auth_date = parsed_data.get("auth_date")
        if auth_date:
            try:
                if abs(time.time() - int(auth_date)) > 86400:
                    logger.warning("⚠️ Telegram initData kadaluarsa (> 24 jam)")
                    return None
            except (ValueError, TypeError):
                return None
        data_check_string = "\n".join([f"{k}={v}" for k, v in sorted(parsed_data.items())])
        secret_key = hmac.new(b"WebAppData", bot.token.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(calculated_hash, hash_received):
            return json.loads(parsed_data.get("user", "{}"))
        return None
    except Exception as e:
        logger.error(f"Verify error: {e}")
        return None

async def get_authenticated_user(request: Request) -> str:
    """Validasi X-Telegram-Init-Data tanpa mewajibkan status VIP (untuk endpoint payment)."""
    init_data = request.headers.get("X-Telegram-Init-Data")
    if not init_data or len(init_data) < 10:
        raise HTTPException(status_code=401, detail="Unauthorized: Missing Telegram Init Data")

    user_data = verify_telegram_data(init_data)
    if not user_data or not user_data.get("id"):
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid Telegram Data")

    return str(user_data.get("id"))

async def get_vip_user(request: Request) -> str:
    user_id = await get_authenticated_user(request)

    if str(ADMIN_ID) and user_id == str(ADMIN_ID):
        return user_id

    is_vip = await cek_status_vip(user_id)
    if not is_vip: raise HTTPException(status_code=403, detail="Akses ditolak: Anda bukan VIP")
    return user_id


# ==========================================
# --- ANTI-BANDEL: CAPTURE IP + FINGERPRINT + AUTO-TIMEZONE ---
# ==========================================
@app.post("/api/user/client-info")
async def api_client_info(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    fingerprint = data.get("fingerprint")
    tz_raw = data.get("timezone")

    client_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else None)
    if not client_ip:
        raise HTTPException(status_code=400, detail="IP tidak terdeteksi")

    async with await get_db() as conn:
        row = await conn.fetchrow("SELECT package_type FROM users WHERE user_id = $1", str(user_id))
        is_trial = row and row['package_type'] == 'trial'

    if is_trial:
        clash_owner = await find_trial_clash(str(user_id), client_ip, fingerprint)
        if clash_owner:
            await revoke_trial_access(str(user_id), "Multi-account terdeteksi (IP/fingerprint duplikat)")
            raise HTTPException(
                status_code=403,
                detail="IP/fingerprint sudah digunakan user lain (multi-account terdeteksi)"
            )

    await update_last_ip(str(user_id), client_ip)
    if is_trial:
        await record_trial_claim(str(user_id), client_ip, fingerprint)
        await set_user_trial_ip(str(user_id), client_ip, fingerprint)

    if tz_raw:
        try:
            await set_user_timezone(str(user_id), tz_raw, is_manual=False)
        except Exception as tz_err:
            logger.warning(f"⚠️ Gagal simpan auto-timezone untuk user {user_id}: {tz_err}")

    return {"status": "ok"}

@app.post("/webhook/qris")
async def webhook_qris(request: Request):
    try:
        client_ip = request.headers.get("cf-connecting-ip") or (
            request.client.host if request.client else "unknown"
        )
        if not check_webhook_rate_limit(client_ip):
            logger.warning(f"⚠️ Webhook: Rate limit kena dari IP {client_ip}")
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

        raw_body = await request.body()
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON body")

        order_id = data.get("order_id", "")
        status_code = data.get("status_code", "")
        gross_amount = data.get("gross_amount", "")
        signature_key = data.get("signature_key", "")
        transaction_status = data.get("transaction_status", "")

        if not all([order_id, status_code, gross_amount, signature_key]):
            logger.warning(f"⚠️ Webhook: Field wajib tidak lengkap dari {client_ip}: {list(data.keys())}")
            raise HTTPException(status_code=400, detail="Missing required fields")

        # Verifikasi pakai Signature Secret Key ATAU Server Key
        keys_to_try = []
        if MIDTRANS_SIGNATURE_SECRET:
            keys_to_try.append(MIDTRANS_SIGNATURE_SECRET)
        if MIDTRANS_SERVER_KEY and MIDTRANS_SERVER_KEY not in keys_to_try:
            keys_to_try.append(MIDTRANS_SERVER_KEY)

        valid_sig = False
        for key in keys_to_try:
            payload = f"{order_id}{status_code}{gross_amount}{key}"
            calculated = hashlib.sha512(payload.encode()).hexdigest()
            if hmac.compare_digest(calculated, signature_key):
                valid_sig = True
                break

        if not valid_sig:
            logger.warning(f"⚠️ Webhook: Signature tidak valid untuk order {order_id} dari {client_ip}")
            raise HTTPException(status_code=401, detail="Invalid Signature")

        try:
            amount = int(float(gross_amount))
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid gross_amount")

        async with await get_db() as conn:
            tx = await conn.fetchrow(
                "SELECT user_id, status FROM payment_events WHERE transaction_id = $1",
                order_id
            )
            if not tx:
                logger.warning(f"⚠️ Webhook: Order {order_id} tidak ditemukan di payment_events")
                raise HTTPException(status_code=404, detail="Order not found")
            if tx["status"] == "SUCCESS":
                logger.info(f"🔁 Webhook: Order {order_id} sudah SUCCESS, diabaikan")
                return {"status": "ignored", "message": "Already processed"}
            user_id = tx["user_id"]

        if transaction_status in ("settlement", "capture"):
            claimed = await claim_payment_success(order_id, user_id, amount)
            if not claimed:
                logger.info(f"🔁 Webhook: Order {order_id} sudah diproses request lain, diabaikan")
                return {"status": "ignored", "message": "Already processed"}

            meta = await get_payment_metadata(order_id)
            if meta and meta.get("package_id"):
                pkg_type = meta["package_id"]
                pkg = await get_payment_package(pkg_type)
                days = pkg["days_valid"] if pkg else (14 if pkg_type == "vip14" else 30)
            else:
                pkg = None
                pkg_type = "vip30"
                if amount == 25000:
                    pkg = await get_payment_package("vip14")
                    pkg_type = "vip14"
                elif amount in (34000, 39000, 44000, 49000, 50000):
                    pkg = await get_payment_package("vip30")
                    pkg_type = "vip30"
                days = pkg["days_valid"] if pkg else (14 if amount == 25000 else 30)

            await aktifkan_premium(user_id, days=days, package_type=pkg_type)
            await process_referral_on_vip_payment(user_id, order_id, bot=bot)
            logger.info(f"✅ VIP aktif {days} hari untuk user {user_id} (order {order_id}, amount {amount})")
            return {"status": "success", "message": f"VIP Activated ({days} days)"}
        else:
            await catat_payment_event(order_id, user_id, amount, transaction_status.upper() or "UNKNOWN")
            logger.info(f"ℹ️ Webhook: Order {order_id} status {transaction_status}, tidak aktifkan VIP")
            return {"status": "ignored", "message": f"Status: {transaction_status}"}

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Webhook error: {e}")
        raise HTTPException(status_code=500)

@app.get("/api/chart_data")
async def get_chart_data(request: Request):
    user_id = await get_vip_user(request)
    try:
        async with await get_db() as conn:
            daily = await conn.fetch("SELECT tanggal, total_kalori_masuk, total_kalori_keluar, total_air FROM daily_logs WHERE user_id = $1 ORDER BY tanggal DESC LIMIT 7", user_id)
            weight = await conn.fetch("SELECT tanggal, berat FROM weight_logs WHERE user_id = $1 ORDER BY tanggal DESC LIMIT 7", user_id)
            streak = await get_user_streak(user_id)
            is_admin = bool(str(ADMIN_ID) and str(user_id) == str(ADMIN_ID))
            subscription = await get_user_subscription_info(user_id, is_admin=is_admin)

            return {
                "daily": [dict(row) for row in reversed(daily)],
                "weight": [dict(row) for row in reversed(weight)],
                "streak": streak,
                "subscription": subscription
            }
    except Exception as e: return {"error": str(e)}

@app.post("/api/log_food")
async def log_food(request: Request, food_text: str = Form(None), food_image: UploadFile = File(None)):
    user_id = await get_vip_user(request)
    try:
        hasil = None
        if food_image:
            image_bytes = _validate_upload(food_image)
            hasil = await analisis_foto_makanan(image_bytes, food_text or "")
        elif food_text:
            hasil = await analisis_teks_makanan(food_text)

        if not hasil: raise HTTPException(status_code=400, detail="AI gagal menganalisis.")
        berhasil = await tambah_food_log(user_id, 0, 0, None, hasil.get('nama_makanan', 'Makanan'), hasil.get('estimasi_porsi', '1 porsi'), hasil.get('kalori', 0), hasil.get('protein', 0), hasil.get('karbo', 0), hasil.get('lemak', 0), hasil.get('gula', 0))

        if not berhasil: raise HTTPException(status_code=500, detail="Gagal simpan ke database")

        await update_streak(user_id)
        return {"status": "success", "data": hasil}
    except HTTPException:
        raise
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/log_barcode")
async def api_log_barcode(request: Request, barcode_image: UploadFile = File(...)):
    user_id = await get_vip_user(request)
    try:
        image_bytes = _validate_upload(barcode_image)
        barcode_num = decode_barcode(image_bytes)
        if not barcode_num: raise HTTPException(status_code=400, detail="Barcode gagal dibaca.")
        produk = await get_product_from_openfoodfacts(barcode_num)
        if not produk: raise HTTPException(status_code=404, detail="Produk tidak ditemukan di database.")
        berhasil = await tambah_food_log(user_id, 0, 0, barcode_num, f"{produk['nama']} ({produk['kategori']})", "1 porsi (100g)", produk['kalori'], produk['protein'], produk['karbo'], produk['lemak'], produk['gula'])
        if not berhasil: raise HTTPException(status_code=500, detail="Gagal menyimpan data.")
        await update_streak(user_id)
        return {"status": "success", "data": produk}
    except HTTPException:
        raise
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

# ==========================================
# FIX: meal_planner pakai total_kalori_keluar (bukan total_kalori_terbakar)
# ==========================================
@app.get("/api/meal_planner")
async def api_meal_planner(request: Request):
    user_id = await get_vip_user(request)
    try:
        user = await get_user_profile(user_id)
        async with await get_db() as conn:
            row = await conn.fetchrow(
                "SELECT total_kalori_masuk, total_kalori_keluar FROM daily_logs "
                "WHERE user_id = $1 AND tanggal = CURRENT_DATE",
                user_id
            )
        target = 2500
        masuk = row['total_kalori_masuk'] if row else 0
        keluar = row['total_kalori_keluar'] if row else 0
        sisa = target - (masuk - keluar)

        # Clamp biar AI gak dikasih angka negatif kalau user udah over target
        if sisa < 300:
            sisa = 300

        target_user = user.get('target', 'recomp') if user else 'recomp'

        resep = await rekomendasi_makanan(sisa, 50, 100, 30, target_user)
        if not resep:
            logger.warning(f"⚠️ meal_planner: AI gagal generate resep untuk user {user_id}")
            raise HTTPException(status_code=502, detail="AI sedang sibuk, coba lagi sebentar")

        return {"status": "success", "data": resep}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"meal_planner error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/export_pdf")
async def api_export_pdf(request: Request):
    user_id = await get_vip_user(request)
    file_path = None
    try:
        file_path = await buat_laporan_pdf(user_id)
        if not file_path or not os.path.exists(file_path):
            raise HTTPException(status_code=500, detail="File PDF gagal dibuat")
        await bot.send_document(
            chat_id=user_id,
            document=FSInputFile(file_path),
            caption="📄 Berikut laporan GymMate lu bro!"
        )
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"api_export_pdf error untuk user {user_id}: {e}")
        raise HTTPException(status_code=500, detail="Gagal membuat/mengirim PDF")
    finally:
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as cleanup_err:
                logger.warning(f"Gagal hapus file PDF sementara {file_path}: {cleanup_err}")

@app.post("/api/log_water")
async def log_water(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    if await tambah_air(user_id, int(data.get("ml", 0))): return {"status": "success"}
    raise HTTPException(status_code=500)

@app.post("/api/log_weight")
async def log_weight(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    try: berat = float(data.get("berat", 0))
    except (TypeError, ValueError): raise HTTPException(status_code=400, detail="Berat harus berupa angka")
    if not (20 <= berat <= 300): raise HTTPException(status_code=400, detail="Berat gak masuk akal (harus 20-300 kg)")
    if await update_user_weight(user_id, berat): return {"status": "success"}
    raise HTTPException(status_code=500)

@app.post("/api/log_workout")
async def log_workout(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    teks = data.get("teks")
    profil = await get_user_profile(user_id)
    berat = profil['berat'] if profil else 70
    hasil = await estimasi_kalori_olahraga(teks, berat)
    if hasil and await tambah_workout_log(user_id, hasil['olahraga'], hasil['durasi'], hasil['kalori_terbakar']):
        return {"status": "success", "data": hasil}
    raise HTTPException(status_code=500)

@app.get("/api/get_stats")
async def get_stats(request: Request):
    user_id = await get_vip_user(request)
    return {"stats": await get_statistik_user(user_id)}

@app.get("/api/profile")
async def api_get_profile(request: Request):
    user_id = await get_vip_user(request)
    profil = await get_gym_profile(user_id)
    if not profil:
        raise HTTPException(status_code=404, detail="Profil tidak ditemukan")
    bmi = profil['berat'] / ((profil['tinggi']/100) ** 2) if profil['berat'] and profil['tinggi'] else 0
    return {"nama": profil['nama'], "umur": profil['umur'], "berat": profil['berat'], "tinggi": profil['tinggi'], "target": profil['target'] or 'recomp', "bmi": round(bmi, 1)}

@app.post("/api/profile")
async def api_update_profile(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    try:
        berat = float(data['berat']); tinggi = float(data['tinggi'])
    except (TypeError, ValueError, KeyError):
        raise HTTPException(status_code=400, detail="Berat/Tinggi harus diisi angka")
    if not (20 <= berat <= 300): raise HTTPException(status_code=400, detail="Berat gak masuk akal (harus 20-300 kg)")
    if not (50 <= tinggi <= 250): raise HTTPException(status_code=400, detail="Tinggi gak masuk akal (harus 50-250 cm)")
    if await update_profile_web(user_id, berat, tinggi, data['target']): return {"status": "success"}
    raise HTTPException(status_code=500)

@app.post("/api/gym_profile")
async def api_gym_profile(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    if await save_gym_profile(user_id, data): return {"status": "success"}
    raise HTTPException(status_code=500)

@app.post("/api/scan_equipment")
async def api_scan_equipment(request: Request, equipment_image: UploadFile = File(...)):
    user_id = await get_vip_user(request)
    image_bytes = _validate_upload(equipment_image)
    return {"status": "success", "data": await analisis_alat_gym(image_bytes)}

@app.get("/api/chat/history")
async def api_chat_history(request: Request):
    user_id = await get_vip_user(request)
    return {"history": await ambil_chat_history(user_id)}

@app.post("/api/chat/send")
async def api_chat_send(request: Request):
    user_id = await get_vip_user(request)
    data = await request.json()
    result = await proses_chat_pt_core(user_id, data.get("pesan", ""))
    if result["status"] == "success": return {"response": result["data"]}
    raise HTTPException(status_code=500)

@app.delete("/api/chat/clear")
async def api_chat_clear(request: Request):
    user_id = await get_vip_user(request)
    await hapus_chat_history(user_id)
    return {"status": "success"}

@app.get("/api/unified_history")
async def api_unified_history(request: Request):
    user_id = await get_vip_user(request)
    return {"history": await get_unified_history(user_id)}

@app.delete("/api/delete_log/{log_type}/{log_id}")
async def delete_log(request: Request, log_type: str, log_id: int):
    user_id = await get_vip_user(request)
    if log_type == 'food': berhasil = await hapus_food_log_by_id(user_id, log_id)
    elif log_type == 'water': berhasil = await hapus_water_log_by_id(user_id, log_id)
    elif log_type == 'weight': berhasil = await hapus_weight_log_by_id(user_id, log_id)
    elif log_type == 'workout': berhasil = await hapus_workout_log_by_id(user_id, log_id)
    else: raise HTTPException(status_code=400, detail="Tipe log tidak valid")
    if not berhasil: raise HTTPException(status_code=404, detail="Log tidak ditemukan")
    return {"status": "success"}

@app.get("/api/payment/packages")
async def api_payment_packages(request: Request):
    user_id = await get_authenticated_user(request)
    packages = await list_payment_packages()
    vip30 = next((p for p in packages if p["package_id"] == "vip30"), None)
    referral_discount = await calculate_vip30_discount(user_id, vip30["price"]) if vip30 else None
    return {"packages": packages, "referral_discount": referral_discount}

@app.post("/api/payment/create")
async def api_create_payment(request: Request):
    user_id = await get_authenticated_user(request)
    data = await request.json()
    package_id = data.get("package_id", "vip30")

    pkg = await get_payment_package(package_id)
    if not pkg:
        raise HTTPException(status_code=404, detail="Paket tidak ditemukan")

    original_price = int(pkg["price"])
    discount_amount = 0
    points_to_spend = 0
    final_price = original_price

    if package_id == "vip30":
        disc = await calculate_vip30_discount(user_id, original_price)
        discount_amount = disc["discount_amount"]
        points_to_spend = disc["points_to_spend"]
        final_price = disc["final_price"]

    order_id = str(uuid.uuid4())[:8].upper()

    from services.payment import create_qris_transaction
    result = await create_qris_transaction(order_id=order_id, user_id=user_id, amount=final_price)
    if not result:
        raise HTTPException(status_code=500, detail="Gagal generate transaksi Midtrans")

    await catat_payment_event(order_id, user_id, final_price, "PENDING")
    await save_payment_metadata(
        order_id, user_id, package_id, original_price, discount_amount, final_price, points_to_spend
    )

    return {
        "order_id": order_id,
        "qr_url": result.get("qr_url"),
        "qr_string": result.get("qr_string"),
        "package": pkg,
        "original_price": original_price,
        "discount_amount": discount_amount,
        "final_price": final_price,
        "points_to_spend": points_to_spend,
    }

@app.post("/api/payment/check")
async def api_check_payment(request: Request):
    user_id = await get_authenticated_user(request)
    data = await request.json()
    order_id = data.get("order_id")

    if not order_id:
        raise HTTPException(status_code=400, detail="Missing order_id")

    async with await get_db() as conn:
        row = await conn.fetchrow(
            "SELECT status, amount FROM payment_events WHERE transaction_id = $1 AND user_id = $2",
            order_id, user_id,
        )

    if not row:
        raise HTTPException(status_code=404, detail="Order tidak ditemukan")

    status = row['status']
    amount = row['amount'] or 0

    if status in ("SUCCESS", "settlement", "capture"):
        return {"status": "success", "message": "VIP sudah aktif"}

    # Fallback cek langsung ke Midtrans API
    base_url = "https://api.midtrans.com" if MIDTRANS_IS_PRODUCTION else "https://api.sandbox.midtrans.com"
    token = base64.b64encode(f"{MIDTRANS_SERVER_KEY}:".encode()).decode()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(
                f"{base_url}/v2/{order_id}/status",
                headers={"Authorization": f"Basic {token}", "Accept": "application/json"},
            )
        if r.status_code == 200:
            mdata = r.json()
            mstatus = str(mdata.get("transaction_status", "")).lower()
            if mstatus in ("settlement", "capture"):
                status = "SUCCESS"
                if not amount:
                    try:
                        amount = int(float(mdata.get("gross_amount", 0)))
                    except Exception:
                        amount = 0
    except Exception as e:
        logger.warning(f"⚠️ check_payment fallback Midtrans error: {e}")

    if status == "SUCCESS":
        claimed = await claim_payment_success(order_id, user_id, amount)
        if not claimed:
            return {"status": "success", "message": "VIP sudah aktif"}

        meta = await get_payment_metadata(order_id)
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

        await aktifkan_premium(user_id, days=days, package_type=pkg_type)
        await process_referral_on_vip_payment(user_id, order_id, bot=bot)
        logger.info(f"✅ VIP aktif via /api/payment/check: user {user_id}, order {order_id}, {days} hari")
        return {"status": "success", "message": f"VIP Activated ({days} days)"}

    return {"status": status or "PENDING", "message": "Menunggu pembayaran"}

@app.get("/", response_class=HTMLResponse)
async def serve_mini_app():
    with open("webapp/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read(), status_code=200)

@app.get("/info", response_class=HTMLResponse)
async def serve_landing_page():
    with open("webapp/landing.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read(), status_code=200)