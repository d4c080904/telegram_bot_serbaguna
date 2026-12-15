#!/usr/bin/env python3
"""
Test script untuk Midtrans Webhook Signature SHA512
Digunakan untuk testing webhook tanpa perlu bayar beneran.

Cara pakai:
1. Pastikan .env sudah benar (MIDTRANS_SERVER_KEY)
2. Jalankan: python test_payment.py
"""

import hashlib
import hmac
import json
import time
import asyncio
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import MIDTRANS_SERVER_KEY

def generate_midtrans_signature(order_id: str, status: str, gross_amount: str) -> str:
    """
    Generate signature untuk Midtrans webhook (format lama - tanpa timestamp).
    Rumus: SHA512(order_id + status + gross_amount + ServerKey)
    """
    raw = f"{order_id}{status}{gross_amount}{MIDTRANS_SERVER_KEY}"
    return hashlib.sha512(raw.encode()).hexdigest()

def generate_midtrans_webhook_signature(timestamp: str, order_id: str, status: str, gross_amount: str) -> str:
    """
    Generate signature untuk Midtrans webhook (format baru - dengan timestamp).
    Rumus: HMAC-SHA512(ServerKey, timestamp|order_id|status|gross_amount)
    """
    raw = f"{timestamp}|{order_id}|{status}|{gross_amount}"
    calculated_hash = hmac.new(
        MIDTRANS_SERVER_KEY.encode(), raw.encode(), hashlib.sha512
    ).hexdigest()
    return calculated_hash

def create_test_webhook_payload(order_id: str, status: str = "settlement", gross_amount: str = "25000") -> dict:
    """Buat payload webhook Midtrans untuk testing"""
    return {
        "transaction_id": order_id,
        "order_id": order_id,
        "status": status,
        "gross_amount": gross_amount,
        "payment_type": "qris",
        "transaction_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "transaction_status": status,
        "fraud_status": "accept",
        "currency": "IDR",
        "user_id": "123456789",  # dummy user_id
    }

async def test_webhook_locally():
    """Test webhook secara lokal dengan FastAPI TestClient"""
    print("\n" + "=" * 60)
    print("TEST WEBHOOK LOKAL (FastAPI TestClient)")
    print("=" * 60)

    try:
        from fastapi.testclient import TestClient
        from api_server import app

        client = TestClient(app, raise_server_exceptions=False)

        order_id = "TEST" + str(int(time.time()))[-6:]
        status = "settlement"
        gross_amount = "25000"
        timestamp = str(int(time.time()))
        # Generate signature sesuai standar Midtrans (dengan timestamp di header)
        raw = f"{timestamp}|{order_id}|{status}|{gross_amount}"
        calculated_hash = hmac.new(MIDTRANS_SERVER_KEY.encode(), raw.encode(), hashlib.sha512).hexdigest()
        signature = f"{timestamp}|{calculated_hash}"

        payload = create_test_webhook_payload(order_id, status, gross_amount)
        headers = {
            "x-midtrans-signature": f"{timestamp}|{signature}",
            "Content-Type": "application/json"
        }

        print(f"\n📤 Mengirim request ke /webhook/qris...")
        print(f"   Order ID: {order_id}")
        print(f"   Timestamp: {timestamp}")
        print(f"   Signature: {signature[:16]}...")

        response = client.post("/webhook/qris", json=payload, headers=headers)

        print(f"\n📥 Response:")
        print(f"   Status Code: {response.status_code}")
        if response.status_code != 200:
            print(f"   Body (text): {response.text}")
        else:
            print(f"   Body: {response.json()}")

        if response.status_code == 200:
            print("\n✅ Webhook test BERHASIL!")
        else:
            print("\n❌ Webhook test GAGAL!")

    except Exception as e:
        import traceback
        print(f"\n❌ Error saat test webhook lokal: {e}")
        traceback.print_exc()

def verify_signature_manual():
    """Manual verification helper untuk testing di Postman/curl"""
    print("\n" + "=" * 60)
    print("MANUAL VERIFICATION HELPER")
    print("=" * 60)

    print("""
Untuk testing di Postman/curl, gunakan header berikut:

Header: x-midtrans-signature
Value: {timestamp}|{signature}

Contoh payload JSON:
{{
    "transaction_id": "ORDER123",
    "order_id": "ORDER123",
    "status": "settlement",
    "gross_amount": "25000",
    "payment_type": "qris",
    "transaction_time": "2026-12-11 10:30:00",
    "transaction_status": "settlement",
    "fraud_status": "accept",
    "currency": "IDR",
    "user_id": "123456789"
}

Rumus signature (HMAC-SHA512):
signature = HMAC-SHA512(MIDTRANS_SERVER_KEY, f"{timestamp}|{order_id}|{status}|{gross_amount}")

Server Key (Sandbox): {MIDTRANS_SERVER_KEY[:20]}...
""")

def main():
    print("🚀 Mulai Test Payment Midtrans...")

    # Test 1: Generate signatures
    print("\n📝 Format Lama (SHA512):")
    sig_old = generate_midtrans_signature("TEST1234", "settlement", "25000")
    print(f"   Signature: {sig_old}")

    print("\n📝 Format Baru (HMAC-SHA512 dengan timestamp):")
    timestamp = str(int(time.time()))
    sig_new = generate_midtrans_webhook_signature(timestamp, "TEST1234", "settlement", "25000")
    print(f"   Signature Header: {timestamp}|{sig_new[:16]}...")

    # Test 2: Manual verification helper
    verify_signature_manual()

    print("\n" + "=" * 60)
    print("SELESAI")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(main())