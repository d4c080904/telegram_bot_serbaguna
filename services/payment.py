import base64
import hashlib
import hmac
import logging
import time
from typing import Optional

import httpx
from config import MIDTRANS_SERVER_KEY, MIDTRANS_IS_PRODUCTION, MIDTRANS_VIP_PRICE, PAYMENT_CALLBACK_URL

logger = logging.getLogger(__name__)

MIDTRANS_BASE_URL = (
    "https://api.midtrans.com"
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


class MidtransError(Exception):
    pass


async def create_qris_transaction(order_id: str, user_id: str, amount: int = None) -> Optional[dict]:
    """Buat transaksi Midtrans (sandbox/production) dan kembalikan data
    termasuk qr_url (dari action generate-qr-code) dan response_url."""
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
        "callback_url": PAYMENT_CALLBACK_URL,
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
            "response_url": data.get("response_url"),
        }
    except Exception as e:
        logger.error(f"create_qris_transaction error: {e}")
        return None


def verify_midtrans_signature(order_id: str, status_code: str, gross_amount: str, signature_key: str) -> bool:
    """Verifikasi signature webhook Midtrans (SHA512).
    Rumus resmi Midtrans: SHA512 hex = HMAC-SHA512(server_key, order_id|status|gross_amount)
    NOTE: The webhook uses timestamp|order_id|status|gross_amount, but this function
    is kept for backward compatibility with the old formula. Webhook uses its own verification."""
    if not MIDTRANS_SERVER_KEY or not signature_key:
        return False
    raw = f"{order_id}|{status_code}|{gross_amount}"
    calculated_hash = hmac.new(
        MIDTRANS_SERVER_KEY.encode(), raw.encode(), hashlib.sha512
    ).hexdigest()
    return hmac.compare_digest(calculated_hash, signature_key)


def verify_midtrans_webhook_signature(timestamp: str, order_id: str, status_code: str, gross_amount: str, signature: str) -> bool:
    """Verifikasi signature webhook Midtrans (SHA512) with timestamp.
    Rumus resmi Midtrans: HMAC-SHA512(server_key, timestamp|order_id|status|gross_amount)"""
    if not MIDTRANS_SERVER_KEY or not signature:
        return False
    raw = f"{timestamp}|{order_id}|{status_code}|{gross_amount}"
    calculated_hash = hmac.new(
        MIDTRANS_SERVER_KEY.encode(), raw.encode(), hashlib.sha512
    ).hexdigest()
    return hmac.compare_digest(calculated_hash, signature)


def parse_midtrans_signature(payload: str, signature_field: str) -> tuple:
    """Parse 'timestamp|signature' menjadi (timestamp, signature)."""
    parts = signature_field.split("|")
    if len(parts) != 2:
        raise MidtransError("Malformed signature")
    return parts[0], parts[1]


def is_signature_recent(timestamp: str, max_age: int = 600) -> bool:
    try:
        ts = int(timestamp)
        return abs(time.time() - ts) <= max_age
    except (ValueError, TypeError):
        return False
