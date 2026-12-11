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

# Fix encoding for Windows
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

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


async def test_signature_generation():
    """Test generate signature"""
    print("=" * 60)
    print("TEST MIDTRANS WEBHOOK SIGNATURE GENERATION")
    print("=" * 60)

    order_id = "TEST1234"
    status = "settlement"
    gross_amount = "25000"
    timestamp = str(int(time.time()))

    # Test format lama (tanpa timestamp)
    sig_old = generate_midtrans_signature(order_id, status, gross_amount)
    print(f"\n📝 Format Lama (SHA512):")
    print(f"   Order ID: {order_id}")
    print(f"   Status: {status}")
    print(f"   Amount: {gross_amount}")
    print(f"   Signature: {sig_old}")

    # Test format baru (dengan timestamp) - ini yang dipakai webhook api_server.py
    sig_new = generate_midtrans_webhook_signature(timestamp, order_id, status, gross_amount)
    print(f"\n📝 Format Baru (HMAC-SHA512 dengan timestamp):")
    print(f"   Timestamp: {timestamp}")
    print(f"   Order ID: {order_id}")
    print(f"   Status: {status}")
    print(f"   Amount: {gross_amount}")
    print(f"   Signature Header: {timestamp}|{sig_new}")

    return timestamp, sig_new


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
        signature = generate_midtrans_webhook_signature(timestamp, order_id, status, gross_amount)

        payload = create_test_webhook_payload(order_id, status, gross_amount)
        headers = {
            "x-midtrans-signature": f"{timestamp}|{signature}",
            "Content-Type": "application/json"
        }

        print(f"\n📤 Mengirim request ke /webhook/qris...")
        print(f"   Order ID: {order_id}")
        print(f"   Signature: {timestamp}|{signature[:32]}...")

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

    except ImportError:
        print("⚠️  FastAPI TestClient tidak tersedia. Skip test lokal.")
    except Exception as e:
        import traceback
        print(f"\n❌ Error saat test webhook lokal: {e}")
        traceback.print_exc()


async def test_payment_api():
    """Test API pembayaran create & check"""
    print("\n" + "=" * 60)
    print("TEST API PEMBAYARAN (create & check)")
    print("=" * 60)

    try:
        from fastapi.testclient import TestClient
        from api_server import app

        client = TestClient(app, raise_server_exceptions=False)

        # Test GET packages
        print("\n📦 Test GET /api/payment/packages...")
        # Note: butuh auth, akan return 401 kalau tidak ada initData
        response = client.get("/api/payment/packages")
        print(f"   Status: {response.status_code}")
        if response.status_code == 200:
            print(f"   Packages: {response.json()}")

        # Test POST create payment (butuh auth)
        print("\n💳 Test POST /api/payment/create...")
        response = client.post("/api/payment/create", json={"package_id": "vip14"})
        print(f"   Status: {response.status_code}")
        if response.status_code == 200:
            data = response.json()
            print(f"   Order ID: {data.get('order_id')}")
            print(f"   QR URL: {data.get('qr_url', 'N/A')[:50]}...")
        elif response.status_code == 401:
            print("   Butuh authentication (initData)")

    except Exception as e:
        print(f"❌ Error test API: {e}")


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
{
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


async def main():
    print("🚀 Mulai Test Payment Midtrans...")

    # Test 1: Generate signatures
    await test_signature_generation()

    # Test 2: Local webhook test
    await test_webhook_locally()

    # Test 3: Payment API test
    await test_payment_api()

    # Test 4: Manual verification helper
    verify_signature_manual()

    print("\n" + "=" * 60)
    print("SELESAI")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())