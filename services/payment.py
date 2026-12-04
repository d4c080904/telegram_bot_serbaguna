import base64
import hashlib
import hmac
import logging
import os
from typing import Dict, Any
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

MIDTRANS_SERVER_KEY = os.getenv("MIDTRANS_SERVER_KEY", "")
MIDTRANS_IS_PRODUCTION = os.getenv("MIDTRANS_IS_PRODUCTION", "false").lower() == "true"
MIDTRANS_VIP_PRICE = int(os.getenv("MIDTRANS_VIP_PRICE", "50000"))

MIDTRANS_BASE_URL = (
    "https://app.midtrans.com"
    if MIDTRANS_IS_PRODUCTION
    else "https://app.sandbox.midtrans.com"
)

def _auth_header() -> dict:
    token = base64.b64encode(f"{MIDTRANS_SERVER_KEY}:".encode()).decode()
    return {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

async def create_qris_transaction(order_id: str, user_id: str, amount: int = None) -> Optional[dict]:
    """Buat transaksi Midtrans (sandbox)"""
    if not MIDTRANS_SERVER_KEY:
        logger.error("MIDTRANS_SERVER_KEY belum di-set di .env")
        return None

    amount = amount or MIDTRANS_VIP_PRICE
    payload = {
        "payment_type": "qris",
        "transaction_details": {"order_id": order_id, "gross_amount": amount},
        "qris": {"acquirer": "gopay"},
        "item_details": [{
            "id": "vip30",
            "price": amount,
            "quantity": 1,
            "name": "GymMate VIP 30 hari",
        }],
        "customer_details": {"user_id": str(user_id)},
        "custom_expiry": {"expiry_duration": 1, "unit": "hour"},
    }

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{MIDTRANS_BASE_URL}/v2/charge",
                json=payload,
                headers=_auth_header(),
            )
        if resp.status_code not in (200, 201):
            logger.error(f"Midtrans charge gagal: {resp.status_code} {resp.text}")
            return None

        data = resp.json()
        qr_url = None
        for action in data.get("actions", []):
            if action.get("name") == "generate-qr-code":
                qr_url = action.get("url")

        return {
            "order_id": order_id,
            "transaction_id": data.get("transaction_id"),
            "qr_url": qr_url,
            "qr_string": data.get("qr_string"),
            "status": data.get("transaction_status"),
        }
    except Exception as e:
        logger.error(f"create_qris_transaction error: {e}")
        return None

def verify_midtrans_signature(order_id: str, status_code: str, gross_amount: str, signature_key: str) -> bool:
    """Verifikasi signature webhook Midtrans (SHA512).
    Rumus resmi: SHA512(order_id + status_code + gross_amount + server_key)"""
    if not MIDTRANS_SERVER_KEY or not signature_key:
        return False
    raw = f"{order_id}{status_code}{gross_amount}{MIDTRANS_SERVER_KEY}"
    calculated_hash = hashlib.sha512(raw.encode()).hexdigest()
    return hmac.compare_digest(calculated_hash, signature_key)

def create_qris_string(transaction_id: str, amount: int) -> str:
    """Buat QRIS string untuk Midtrans"""
    return f"https://midtrans.co/checkout?transaction_id={transaction_id}&amount={amount}"

# Helper function
def _sign_and_send(self, payload: dict) -> dict:
    # Simulasi pemanggilan API Midtrans (di produksi ini harus pakai request)
    # Di sini kita skip implementasi detail, cukup return mock data
    return {
        "transaction_token": "tx_123456789",
        "signature": "HMAC_SHA256=abc123...",
        "status_url": "https://midtrans.co/status",
        "qr_string": self.create_qr_string("tx_123456789", 10000)
    }