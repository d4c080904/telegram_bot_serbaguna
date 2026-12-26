import logging
from database.db import get_db

logger = logging.getLogger(__name__)

_schema_ready = False

# Hard cap diskon VIP 30 Hari: mentok di Rp 15.000 (9 poin), tidak berlaku kelipatan
REFERRAL_TIERS = [
    (9, 15000, "Tier 3 (9+ Referral • MAX)"),
    (6, 10000, "Tier 2 (6 Referral)"),
    (3, 5000, "Tier 1 (3 Referral)"),
]


async def ensure_referral_schema():
    """Buat tabel referral secara otomatis jika belum ada (aman dipanggil berulang)."""
    global _schema_ready
    if _schema_ready:
        return
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS referrals (
                    id SERIAL PRIMARY KEY,
                    referrer_id VARCHAR(64) NOT NULL,
                    referred_id VARCHAR(64) UNIQUE NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    qualified_at TIMESTAMP
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS referral_payment_meta (
                    transaction_id VARCHAR(64) PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL,
                    package_id VARCHAR(32) NOT NULL,
                    original_price INTEGER NOT NULL,
                    discount_amount INTEGER NOT NULL DEFAULT 0,
                    final_price INTEGER NOT NULL,
                    points_to_spend INTEGER NOT NULL DEFAULT 0,
                    points_spent BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS referral_redemptions (
                    id SERIAL PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL,
                    transaction_id VARCHAR(64) UNIQUE NOT NULL,
                    points_spent INTEGER NOT NULL,
                    discount_amount INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        _schema_ready = True
    except Exception as e:
        logger.error(f"ensure_referral_schema error: {e}")


async def record_referral_pending(referrer_id: str, referred_id: str) -> bool:
    """Catat referral baru berstatus pending (anti self-referral & hanya untuk user baru)."""
    await ensure_referral_schema()
    referrer_id = str(referrer_id).strip()
    referred_id = str(referred_id).strip()

    if not referrer_id or not referred_id or referrer_id == referred_id:
        return False
    if not referrer_id.isdigit():
        return False

    try:
        async with await get_db() as conn:
            # Cek apakah pengundang memang user valid di DB
            ref_exists = await conn.fetchval(
                "SELECT 1 FROM users WHERE user_id = $1",
                referrer_id,
            )
            if not ref_exists:
                return False

            # Cek apakah user yang diundang sudah pernah bayar VIP sebelumnya (bukan user baru)
            ever_paid = await conn.fetchval(
                "SELECT 1 FROM payment_events WHERE user_id = $1 AND status IN ('SUCCESS', 'settlement', 'capture') LIMIT 1",
                referred_id,
            )
            if ever_paid:
                return False

            res = await conn.execute(
                """
                INSERT INTO referrals (referrer_id, referred_id, status)
                VALUES ($1, $2, 'pending')
                ON CONFLICT (referred_id) DO NOTHING
                """,
                referrer_id,
                referred_id,
            )
            inserted = (res == "INSERT 0 1")
            if inserted:
                logger.info(f"🎁 Referral pending tercatat: {referrer_id} -> {referred_id}")
            return inserted
    except Exception as e:
        logger.error(f"record_referral_pending error: {e}")
        return False


async def get_referral_stats(user_id: str) -> dict:
    """Ambil statistik referral & poin aktif user."""
    await ensure_referral_schema()
    user_id = str(user_id)
    try:
        async with await get_db() as conn:
            pending_count = await conn.fetchval(
                "SELECT COUNT(*) FROM referrals WHERE referrer_id = $1 AND status = 'pending'",
                user_id,
            ) or 0
            qualified_count = await conn.fetchval(
                "SELECT COUNT(*) FROM referrals WHERE referrer_id = $1 AND status = 'qualified'",
                user_id,
            ) or 0
            spent_points = await conn.fetchval(
                "SELECT COALESCE(SUM(points_spent), 0) FROM referral_redemptions WHERE user_id = $1",
                user_id,
            ) or 0
            redemption_count = await conn.fetchval(
                "SELECT COUNT(*) FROM referral_redemptions WHERE user_id = $1",
                user_id,
            ) or 0

        available_points = max(0, int(qualified_count) - int(spent_points))

        discount_amount = 0
        points_to_spend = 0
        tier_label = "Belum ada diskon"
        for req_pts, disc, label in REFERRAL_TIERS:
            if available_points >= req_pts:
                discount_amount = disc
                points_to_spend = req_pts
                tier_label = label
                break

        next_target = None
        next_discount = None
        if available_points < 3:
            next_target, next_discount = 3, 5000
        elif available_points < 6:
            next_target, next_discount = 6, 10000
        elif available_points < 9:
            next_target, next_discount = 9, 15000

        return {
            "pending_count": int(pending_count),
            "qualified_count": int(qualified_count),
            "total_invited": int(pending_count) + int(qualified_count),
            "spent_points": int(spent_points),
            "available_points": available_points,
            "redemption_count": int(redemption_count),
            "discount_amount": discount_amount,
            "points_to_spend": points_to_spend,
            "tier_label": tier_label,
            "next_target": next_target,
            "next_discount": next_discount,
        }
    except Exception as e:
        logger.error(f"get_referral_stats error: {e}")
        return {
            "pending_count": 0,
            "qualified_count": 0,
            "total_invited": 0,
            "spent_points": 0,
            "available_points": 0,
            "redemption_count": 0,
            "discount_amount": 0,
            "points_to_spend": 0,
            "tier_label": "Belum ada diskon",
            "next_target": 3,
            "next_discount": 5000,
        }


async def calculate_vip30_discount(user_id: str, base_price: int) -> dict:
    """Hitung harga final VIP 30 Hari setelah diskon referral (cap mentok Rp 15.000)."""
    stats = await get_referral_stats(user_id)
    discount = min(int(stats["discount_amount"]), 15000, max(0, int(base_price) - 1000))
    points_to_spend = int(stats["points_to_spend"]) if discount > 0 else 0
    final_price = max(1000, int(base_price) - discount)
    return {
        "original_price": int(base_price),
        "discount_amount": discount,
        "final_price": final_price,
        "points_to_spend": points_to_spend,
        "available_points": stats["available_points"],
        "tier_label": stats["tier_label"],
    }


async def save_payment_metadata(
    transaction_id: str,
    user_id: str,
    package_id: str,
    original_price: int,
    discount_amount: int,
    final_price: int,
    points_to_spend: int,
):
    """Simpan metadata paket & diskon referral per order agar aktivasi & potong poin akurat."""
    await ensure_referral_schema()
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                INSERT INTO referral_payment_meta (
                    transaction_id, user_id, package_id, original_price,
                    discount_amount, final_price, points_to_spend, points_spent
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, FALSE)
                ON CONFLICT (transaction_id) DO NOTHING
                """,
                str(transaction_id),
                str(user_id),
                str(package_id),
                int(original_price),
                int(discount_amount),
                int(final_price),
                int(points_to_spend),
            )
    except Exception as e:
        logger.error(f"save_payment_metadata error: {e}")


async def get_payment_metadata(transaction_id: str) -> dict | None:
    """Ambil metadata paket & diskon referral dari order ID."""
    await ensure_referral_schema()
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM referral_payment_meta WHERE transaction_id = $1",
                str(transaction_id),
            )
            return dict(row) if row else None
    except Exception as e:
        logger.error(f"get_payment_metadata error: {e}")
        return None


async def process_referral_on_vip_payment(user_id: str, transaction_id: str, bot=None):
    """
    Dipanggil SEKALI setelah pembayaran VIP berhasil diklaim (claim_payment_success == True):
    1. Jika order ini memakai diskon referral, potong poin si pembeli (idempotent).
    2. Jika si pembeli ini dulu masuk lewat link referral, ubah status jadi 'qualified' (+1 poin ke pengundang) & kirim notif.
    """
    await ensure_referral_schema()
    user_id = str(user_id)
    transaction_id = str(transaction_id)

    try:
        async with await get_db() as conn:
            # 1. Potong poin jika order ini memakai diskon VIP 30 Hari
            meta = await conn.fetchrow(
                "SELECT points_to_spend, discount_amount, points_spent FROM referral_payment_meta WHERE transaction_id = $1 AND user_id = $2",
                transaction_id,
                user_id,
            )
            if meta and int(meta["points_to_spend"]) > 0 and not meta["points_spent"]:
                await conn.execute(
                    """
                    INSERT INTO referral_redemptions (user_id, transaction_id, points_spent, discount_amount)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (transaction_id) DO NOTHING
                    """,
                    user_id,
                    transaction_id,
                    int(meta["points_to_spend"]),
                    int(meta["discount_amount"]),
                )
                await conn.execute(
                    "UPDATE referral_payment_meta SET points_spent = TRUE WHERE transaction_id = $1",
                    transaction_id,
                )
                logger.info(
                    f"🎟️ Poin referral dipotong: user {user_id} (-{meta['points_to_spend']} poin, diskon Rp {meta['discount_amount']:,}, order {transaction_id})"
                )

            # 2. Ubah status pending -> qualified jika pembeli ini diundang oleh seseorang
            ref_row = await conn.fetchrow(
                """
                UPDATE referrals
                SET status = 'qualified', qualified_at = CURRENT_TIMESTAMP
                WHERE referred_id = $1 AND status = 'pending'
                RETURNING referrer_id
                """,
                user_id,
            )

        if ref_row:
            referrer_id = str(ref_row["referrer_id"])
            logger.info(f"🎉 Referral SAH! Pengundang {referrer_id} dapat +1 poin dari user {user_id}")
            if bot:
                try:
                    stats = await get_referral_stats(referrer_id)
                    pts = stats["available_points"]
                    disc = stats["discount_amount"]

                    if pts in (3, 6, 9):
                        teks = (
                            "🎉 <b>MILESTONE REFERRAL TERCAPAI!</b>\n\n"
                            "1 teman yang lu ajak baru aja upgrade VIP! 🔥\n"
                            f"🎁 Poin Referral aktif lu sekarang: <b>{pts} poin</b>\n"
                            f"💸 Diskon VIP 30 Hari yang kebuka: <b>Rp {disc:,}</b> "
                            f"(mentok di Rp 15.000)\n\n"
                            "Diskon otomatis kepotong pas lu perpanjang <b>VIP 30 Hari</b>, atau tabung lagi sampai 9 poin buat diskon maksimal Rp 15.000!"
                        )
                    else:
                        if stats["next_target"]:
                            sisa = stats["next_target"] - pts
                            extra = f"Kurang <b>{sisa} teman lagi</b> buat buka diskon <b>Rp {stats['next_discount']:,}</b> di paket VIP 30 Hari!"
                        else:
                            extra = "Diskon maksimal <b>Rp 15.000</b> buat VIP 30 Hari udah siap lu pakai kapan aja!"
                        teks = (
                            "🎁 <b>+1 POIN REFERRAL SAH!</b>\n\n"
                            "Teman yang lu undang baru aja upgrade VIP! 💪\n"
                            f"Total poin aktif lu sekarang: <b>{pts} poin</b>.\n"
                            f"{extra}"
                        )

                    await bot.send_message(chat_id=referrer_id, text=teks, parse_mode="HTML")
                except Exception as e:
                    logger.warning(f"Gagal kirim notif referral ke {referrer_id}: {e}")
    except Exception as e:
        logger.error(f"process_referral_on_vip_payment error: {e}")