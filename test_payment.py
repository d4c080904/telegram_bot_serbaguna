#!/usr/bin/env python3
"""
Test script untuk Midtrans Webhook SHA512
Rumus RESMI: SHA512(order_id + status_code + gross_amount + ServerKey)
"""

import hashlib
import time
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import MIDTRANS_SERVER_KEY


def generate_midtrans_signature(order_id: str, status_code: str, gross_amount: str) -> str:
    """Rumus RESMI Midtrans: SHA512 plain concatenation."""
    raw = f"{order_id}{status_code}{gross_amount}{MIDTRANS_SERVER_KEY}"
    return hashlib.sha512(raw.encode()).hexdigest()


def create_test_webhook_payload(
    order_id: str,
    transaction_status: str = "settlement",
    status_code: str = "200",
    gross_amount: str = "25000.00",
) -> dict:
    """Payload webhook Midtrans (tanpa user_id, tanpa header signature)."""
    return {
        "order_id": order_id,
        "transaction_id": f"midtrans-uuid-{order_id}",
        "status_code": status_code,
        "gross_amount": gross_amount,
        "transaction_status": transaction_status,
        "payment_type": "qris",
        "transaction_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fraud_status": "accept",
        "currency": "IDR",
    }


async def test_webhook_locally():
    print("\n" + "=" * 60)
    print("TEST WEBHOOK LOKAL (FastAPI TestClient)")
    print("=" * 60)

    try:
        from fastapi.testclient import TestClient
        from api_server import app

        client = TestClient(app, raise_server_exceptions=False)

        order_id = input("Masukkan order_id yang sudah ada di payment_events (PENDING): ").strip()
        if not order_id:
            print("❌ order_id wajib diisi.")
            return

        transaction_status = "settlement"
        status_code = "200"
        gross_amount = "25000.00"

        signature_key = generate_midtrans_signature(order_id, status_code, gross_amount)

        payload = create_test_webhook_payload(order_id, transaction_status, status_code, gross_amount)
        payload["signature_key"] = signature_key

        print(f"\n📤 Mengirim ke /webhook/qris...")
        print(f"   order_id: {order_id}")
        print(f"   status_code: {status_code}")
        print(f"   gross_amount: {gross_amount}")
        print(f"   signature_key: {signature_key[:16]}...")

        response = client.post("/webhook/qris", json=payload)

        print(f"\n📥 Response:")
        print(f"   Status Code: {response.status_code}")
        print(f"   Body: {response.text}")

        if response.status_code == 200 and response.json().get("status") == "success":
            print("\n✅ Webhook BERHASIL! Cek DB: SELECT status FROM payment_events WHERE transaction_id='...'")
        else:
            print("\n❌ Webhook GAGAL / diabaikan. Cek log api_server.py.")

    except Exception as e:
        import traceback
        print(f"\n❌ Error: {e}")
        traceback.print_exc()


def main():
    print("🚀 Test Payment Midtrans (Rumus Resmi SHA512)")
    print("\nContoh signature untuk order_id=TEST1234, status_code=200, gross_amount=25000.00:")
    sig = generate_midtrans_signature("TEST1234", "200", "25000.00")
    print(f"   {sig}")

    asyncio.run(test_webhook_locally())


if __name__ == "__main__":
    main()