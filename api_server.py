import logging
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict
from threading import Lock
from urllib.parse import parse_qsl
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

# --- IMPORT YANG PERLU DIPERIKSA ---
from database.db import get_db  # <-- PERHATIAN: INI YANG BENER, BUKAN from database.queries
from database.queries import (
    catat_payment_event, aktifkan_premium, get_db as get_db_alias, cek_status_vip,
    tambah_food_log, tambah_air, update_user_weight,
    get_history_makanan_hari_ini, hapus_food_log_by_id, get_unified_history,
    hapus_water_log_by_id, hapus_weight_log_by_id, hapus_workout_log_by_id,
    tambah_workout_log, get_statistik_user,
    get_user_profile, get_gym_profile, update_profile_web, save_gym_profile,
    ambil_chat_history, simpan_chat_message, hapus_chat_history,
    get_user_streak, update_streak,
    get_payment_package, list_payment_packages
)
from services.ai import analisis_foto_makanan, analisis_teks_makanan, estimasi_kalori_olahraga, analisis_alat_gym, rekomendasi_makanan
from services.pt_chat import proses_chat_pt_core
from services.barcode_scanner import decode_barcode, get_product_from_openfoodfacts
from services.pdf_generator import buat_laporan_pdf 
from config import WEBHOOK_SECRET, MIDTRANS_SERVER_KEY
from bot_instance import bot
from services.payment import verify_midtrans_signature, is_signature_recent, verify_midtrans_webhook_signature

logger = logging.getLogger(__name__)
app = FastAPI()

app.mount("/static", StaticFiles(directory="webapp"), name="static")

def verify_telegram_data(init_data: str) -> dict:
    try:
        parsed_data = dict(parse_qsl(init_data))
        if "hash" not in parsed_data: return None
        hash_received = parsed_data.pop("hash")
        data_check_string = "\n".join([f"{k}={v}" for k, v in sorted(parsed_data.items())])
        secret_key = hmac.new(b"WebAppData", bot.token.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if calculated_hash == hash_received:
            return json.loads(parsed_data.get("user", "{}"))
        return None
    except Exception as e:
        logger.error(f"Verify error: {e}")
        return None

async def get_vip_user(request: Request):
    init_data = request.headers.get("X-Telegram-Init-Data")
    if not init_data: raise HTTPException(status_code=401, detail="Bukan dari Telegram")
    user_data = verify_telegram_data(init_data)
    if not user_data: raise HTTPException(status_code=401, detail="Data tidak valid")
    user_id = str(user_data.get("id"))
    is_vip = await cek_status_vip(user_id)
    if not is_vip: raise HTTPException(status_code=403, detail="Akses ditolak: Anda bukan VIP")
    return user_id

@app.post("/webhook/qris")
async def webhook_qris(request: Request):
    try:
        # --- SHA512 Signature Verification (Midtrans) ---
        # Midtrans header: X-Midtrans-Signature = timestamp|signature
        # signature = HMAC-SHA512(server_key, timestamp|order_id|status|gross_amount)
        sig_header = request.headers.get("x-midtrans-signature")
        if not sig_header:
            logger.warning("⚠️ Webhook Midtrans: header x-midtrans-signature tidak ditemukan")
            raise HTTPException(status_code=401, detail="Unauthorized: Missing Signature")

        # Read raw body FIRST (before JSON parsing) for signature verification
        raw_body = await request.body()
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON body")

        # Parse the signature header: timestamp|signature
        parts = sig_header.split("|")
        if len(parts) != 2:
            raise HTTPException(status_code=400, detail="Malformed signature header")
        timestamp, signature = parts

        # Replay protection: timestamp harus recent (default 10 menit)
        if not is_signature_recent(timestamp):
            logger.warning(f"⚠️ Webhook: Signature kadaluarsa dari {request.client.host}")
            raise HTTPException(status_code=401, detail="Signature kadaluarsa")

        # Verify signature: HMAC-SHA512(server_key, timestamp|order_id|status|gross_amount)
        order_id = data.get("transaction_id", "")
        status = data.get("status", "")
        gross_amount = str(data.get("gross_amount", "0"))

        # The raw string Midtrans uses for signing
        raw_to_sign = f"{timestamp}|{order_id}|{status}|{gross_amount}"
        calculated = hmac.new(
            MIDTRANS_SERVER_KEY.encode(), raw_to_sign.encode(), hashlib.sha512
        ).hexdigest()

        if not hmac.compare_digest(calculated, signature):
            logger.warning(f"⚠️ Webhook: Signature tidak valid dari {request.client.host}")
            raise HTTPException(status_code=401, detail="Unauthorized: Invalid Signature")

        # --- Rate Limiting ---
        client_ip = request.client.host if request.client else "unknown"
        if not check_webhook_rate_limit(client_ip):
            logger.warning(f"⚠️ Webhook: Rate limit kena dari IP {client_ip}")
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

        # --- Idempotency Check ---
        trx_id = data.get("transaction_id")
        user_id = data.get("user_id")
        amount = data.get("gross_amount")

        if not trx_id or not user_id:
            raise HTTPException(status_code=400, detail="Missing transaction_id or user_id")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid amount")

        async with await get_db() as conn:
            # Cek duplikat transaksi di database
            existing_tx = await conn.fetchrow(
                "SELECT 1 FROM payment_events WHERE transaction_id = $1",
                str(trx_id)
            )
            if existing_tx:
                logger.info(f"🔁 Webhook: Transaksi {trx_id} sudah diproses, mengabaikan")
                return {"status": "ignored", "message": "Transaksi sudah diproses"}

            # Catat event payment
            catat_success = await catat_payment_event(trx_id, user_id, amount, status)
            if not catat_success:
                return {"status": "ignored", "message": "Gagal mencatat transaksi"}

            # Aktifkan premium 30 hari (hanya jika status settlement/capture/success)
            # Midtrans status: settlement = success, capture = success, pending = menunggu
            if status in ("settlement", "capture", "success"):
                await aktifkan_premium(user_id, days=30)
                return {"status": "success", "message": "VIP Activated"}
            else:
                return {"status": "ignored", "message": f"Status bukan success: {status}"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        raise HTTPException(status_code=500)

@app.get("/api/chart_data")
async def get_chart_data(request: Request):
    user_id = await get_vip_user(request)
    try:
        async with await get_db() as conn:
            daily = await conn.fetch("SELECT tanggal, total_kalori_masuk, total_kalori_keluar, total_air FROM daily_logs WHERE user_id = $1 ORDER BY tanggal DESC LIMIT 7", user_id)
            weight = await conn.fetch("SELECT tanggal, berat FROM weight_logs WHERE user_id = $1 ORDER BY tanggal DESC LIMIT 7", user_id)
            streak = await get_user_streak(user_id) # <--- AMBIL DATA STREAK
            
            return {
                "daily": [dict(row) for row in reversed(daily)], 
                "weight": [dict(row) for row in reversed(weight)],
                "streak": streak # <--- KIRIM KE FRONTEND
            }
    except Exception as e: return {"error": str(e)}

@app.post("/api/log_food")
async def log_food(request: Request, food_text: str = Form(None), food_image: UploadFile = File(None)):
    user_id = await get_vip_user(request)
    try:
        hasil = None
        if food_image:
            image_bytes = await food_image.read()
            hasil = await analisis_foto_makanan(image_bytes, food_text or "")
        elif food_text:
            hasil = await analisis_teks_makanan(food_text)
        
        if not hasil: raise HTTPException(status_code=400, detail="AI gagal menganalisis.")
        berhasil = await tambah_food_log(user_id, 0, 0, None, hasil.get('nama_makanan', 'Makanan'), hasil.get('estimasi_porsi', '1 porsi'), hasil.get('kalori', 0), hasil.get('protein', 0), hasil.get('karbo', 0), hasil.get('lemak', 0), hasil.get('gula', 0))
        
        if not berhasil: raise HTTPException(status_code=500, detail="Gagal simpan ke database")
        
        await update_streak(user_id) # <--- UPDATE STREAK KETIKA LOG MAKANAN DARI WEB
        return {"status": "success", "data": hasil}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/log_barcode")
async def api_log_barcode(request: Request, barcode_image: UploadFile = File(...)):
    user_id = await get_vip_user(request)
    try:
        image_bytes = await barcode_image.read()
        barcode_num = decode_barcode(image_bytes)
        if not barcode_num: raise HTTPException(status_code=400, detail="Barcode gagal dibaca.")
        produk = await get_product_from_openfoodfacts(barcode_num)
        if not produk: raise HTTPException(status_code=404, detail="Produk tidak ditemukan di database.")
        berhasil = await tambah_food_log(user_id, 0, 0, barcode_num, f"{produk['nama']} ({produk['kategori']})", "1 porsi (100g)", produk['kalori'], produk['protein'], produk['karbo'], produk['lemak'], produk['gula'])
        if not berhasil: raise HTTPException(status_code=500, detail="Gagal menyimpan data.")
        await update_streak(user_id) # <--- UPDATE STREAK KETIKA SCAN BARCODE
        return {"status": "success", "data": produk}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/meal_planner")
async def api_meal_planner(request: Request):
    user_id = await get_vip_user(request)
    try:
        user = await get_user_profile(user_id)
        async with await get_db() as conn:
            row = await conn.fetchrow("SELECT total_kalori_masuk, total_kalori_terbakar FROM daily_logs WHERE user_id = $1 AND tanggal = CURRENT_DATE", user_id)
        target = 2500
        masuk = row['total_kalori_masuk'] if row else 0
        keluar = row['total_kalori_terbakar'] if row else 0
        sisa = target - (masuk - keluar)
        resep = await rekomendasi_makanan(sisa, 50, 100, 30, user.get('target', 'recomp'))
        return {"status": "success", "data": resep}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/export_pdf")
async def api_export_pdf(request: Request):
    user_id = await get_vip_user(request)
    try:
        file_path = await buat_laporan_pdf(user_id) 
        with open(file_path, "rb") as f:
            await bot.send_document(chat_id=user_id, document=f, caption="📄 Berikut laporan GymMate lu bro!")
        os.remove(file_path)
        return {"status": "success"}
    except Exception as e: raise HTTPException(status_code=500, detail="Gagal membuat/mengirim PDF")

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
    if await tambah_workout_log(user_id, hasil['olahraga'], hasil['durasi'], hasil['kalori_terbakar']):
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
    image_bytes = await equipment_image.read()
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
    """List available payment packages for VIP"""
    user_id = await get_vip_user(request)
    packages = await list_payment_packages()
    return {"packages": packages}


@app.post("/api/payment/create")
async def api_create_payment(request: Request):
    """Create Midtrans QRIS transaction for a package"""
    user_id = await get_vip_user(request)
    data = await request.json()
    package_id = data.get("package_id", "vip30")

    pkg = await get_payment_package(package_id)
    if not pkg:
        raise HTTPException(status_code=404, detail="Paket tidak ditemukan")

    import uuid
    order_id = str(uuid.uuid4())[:8].upper()

    from services.payment import create_qris_transaction
    result = await create_qris_transaction(order_id=order_id, user_id=user_id, amount=pkg['price'])
    if not result:
        raise HTTPException(status_code=500, detail="Gagal generate transaksi Midtrans")

    # Catat payment event PENDING
    await catat_payment_event(order_id, user_id, pkg['price'], "PENDING")

    return {
        "order_id": order_id,
        "qr_url": result.get("qr_url"),
        "qr_string": result.get("qr_string"),
        "package": pkg,
    }


@app.post("/api/payment/check")
async def api_check_payment(request: Request):
    """Check payment status and activate VIP if success"""
    user_id = await get_vip_user(request)
    data = await request.json()
    order_id = data.get("order_id")

    if not order_id:
        raise HTTPException(status_code=400, detail="Missing order_id")

    from database.db import get_db
    async with (await get_db()) as conn:
        row = await conn.fetchrow(
            "SELECT status FROM payment_events WHERE transaction_id = $1",
            order_id,
        )

    status = row['status'] if row else None

    if status == "SUCCESS":
        # Get package to know days_valid
        pkg = await get_payment_package("vip30")  # default
        days = pkg['days_valid'] if pkg else 30
        await catat_payment_event(order_id, user_id, 50000, "SUCCESS")
        await aktifkan_premium(user_id, days=days)
        return {"status": "success", "message": "VIP Activated"}
    elif status in ("settlement", "capture"):
        # Handle Midtrans statuses
        pkg = await get_payment_package("vip30")
        days = pkg['days_valid'] if pkg else 30
        await catat_payment_event(order_id, user_id, 50000, "SUCCESS")
        await aktifkan_premium(user_id, days=days)
        return {"status": "success", "message": "VIP Activated"}

    return {"status": status or "PENDING", "message": "Menunggu pembayaran"}


@app.get("/", response_class=HTMLResponse)
async def serve_mini_app():
    with open("webapp/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read(), status_code=200)