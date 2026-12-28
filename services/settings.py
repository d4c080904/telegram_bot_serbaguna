import logging
from datetime import datetime, timedelta
from database.db import get_db

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = {
    "trial_enabled": "true",
    "trial_days": "1",
    "maintenance_mode": "false",
    "feat_food_vision": "true",
    "feat_pt_chat": "true",
    "feat_meal_planner": "true",
    "feat_scan_alat": "true",
    "feat_pdf_export": "true",
    "feat_gym_program": "true",
}

FEATURE_LABELS = {
    "feat_food_vision": "🍎 Foto & Kalori",
    "feat_pt_chat": "💬 Chat PT AI",
    "feat_meal_planner": "🍳 Meal Planner",
    "feat_scan_alat": "🔍 Scan Alat Gym",
    "feat_pdf_export": "📄 Laporan PDF",
    "feat_gym_program": "💪 Program Gym",
}

# Mapping callback menu user -> key feature toggle
CALLBACK_FEATURE_MAP = {
    "menu_kalori": "feat_food_vision",
    "menu_chat_pt": "feat_pt_chat",
    "menu_meal_planner": "feat_meal_planner",
    "menu_scan_alat": "feat_scan_alat",
    "menu_export": "feat_pdf_export",
    "menu_gym": "feat_gym_program",
}


async def get_setting(key: str, default: str | None = None) -> str:
    fallback = default if default is not None else DEFAULT_SETTINGS.get(key, "")
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow("SELECT value FROM bot_settings WHERE key = $1", key)
            if row and row["value"] is not None:
                return str(row["value"])
    except Exception as e:
        logger.error(f"[get_setting] error key={key}: {e}")
    return fallback


async def set_setting(key: str, value: str) -> bool:
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                INSERT INTO bot_settings (key, value, updated_at)
                VALUES ($1, $2, CURRENT_TIMESTAMP)
                ON CONFLICT (key) DO UPDATE SET
                    value = EXCLUDED.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                key,
                str(value),
            )
        return True
    except Exception as e:
        logger.error(f"[set_setting] error key={key}: {e}")
        return False


async def get_all_settings() -> dict:
    result = dict(DEFAULT_SETTINGS)
    try:
        async with await get_db() as conn:
            rows = await conn.fetch("SELECT key, value FROM bot_settings")
            for row in rows:
                result[row["key"]] = str(row["value"])
    except Exception as e:
        logger.error(f"[get_all_settings] error: {e}")
    return result


async def is_bool_setting(key: str) -> bool:
    val = await get_setting(key, DEFAULT_SETTINGS.get(key, "true"))
    return val.strip().lower() in ("true", "1", "yes", "on")


async def is_trial_enabled() -> bool:
    return await is_bool_setting("trial_enabled")


async def get_trial_days() -> int:
    val = await get_setting("trial_days", "1")
    try:
        days = int(val)
        return max(1, min(days, 30))
    except ValueError:
        return 1


async def is_maintenance_mode() -> bool:
    return await is_bool_setting("maintenance_mode")


async def is_feature_enabled(key: str) -> bool:
    return await is_bool_setting(key)


async def sync_user_identity(user_id: str, username: str | None, full_name: str | None):
    """Simpan username & nama profil Telegram agar Admin mudah mengenali user/tester."""
    try:
        clean_uid = str(user_id).strip()
        clean_username = (username or "").strip() or None
        clean_full_name = (full_name or "").strip() or None
        async with await get_db() as conn:
            await conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, last_active_at)
                VALUES ($1, $2, $3, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id) DO UPDATE SET
                    username = COALESCE(EXCLUDED.username, users.username),
                    full_name = COALESCE(EXCLUDED.full_name, users.full_name)
                """,
                clean_uid,
                clean_username,
                clean_full_name,
            )
    except Exception as e:
        logger.error(f"[sync_user_identity] error uid={user_id}: {e}")


async def is_user_tester(user_id: str) -> bool:
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow(
                "SELECT is_tester FROM users WHERE user_id = $1",
                str(user_id).strip(),
            )
            return bool(row and row["is_tester"])
    except Exception as e:
        logger.error(f"[is_user_tester] error uid={user_id}: {e}")
        return False


async def set_user_tester(user_id: str, is_tester: bool) -> bool:
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                INSERT INTO users (user_id, is_tester)
                VALUES ($1, $2)
                ON CONFLICT (user_id) DO UPDATE SET is_tester = EXCLUDED.is_tester
                """,
                str(user_id).strip(),
                bool(is_tester),
            )
        return True
    except Exception as e:
        logger.error(f"[set_user_tester] error uid={user_id}: {e}")
        return False


async def count_testers() -> int:
    try:
        async with await get_db() as conn:
            val = await conn.fetchval("SELECT COUNT(*) FROM users WHERE is_tester = TRUE")
            return int(val or 0)
    except Exception as e:
        logger.error(f"[count_testers] error: {e}")
        return 0


async def list_users_for_admin(mode: str = "all", offset: int = 0, limit: int = 5):
    """Ambil daftar user beserta nama profil, @username, status VIP, dan flag tester."""
    try:
        async with await get_db() as conn:
            where = "WHERE is_tester = TRUE" if mode == "testers" else ""
            total = await conn.fetchval(f"SELECT COUNT(*) FROM users {where}")
            rows = await conn.fetch(
                f"""
                SELECT user_id, nama, full_name, username, premium_until,
                       package_type, is_banned, is_tester, last_active_at
                FROM users
                {where}
                ORDER BY is_tester DESC NULLS LAST, last_active_at DESC NULLS LAST, created_at DESC NULLS LAST
                LIMIT $1 OFFSET $2
                """,
                limit,
                offset,
            )
            return [dict(r) for r in rows], int(total or 0)
    except Exception as e:
        logger.error(f"[list_users_for_admin] error mode={mode}: {e}")
        return [], 0


async def get_user_detail_admin(user_id: str) -> dict | None:
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow(
                """
                SELECT u.user_id, u.nama, u.full_name, u.username, u.premium_until,
                       u.package_type, u.is_banned, u.is_tester, u.last_active_at,
                       EXISTS(SELECT 1 FROM trial_claims t WHERE t.user_id = u.user_id) AS has_claimed_trial
                FROM users u
                WHERE u.user_id = $1
                """,
                str(user_id).strip(),
            )
            return dict(row) if row else None
    except Exception as e:
        logger.error(f"[get_user_detail_admin] error uid={user_id}: {e}")
        return None


async def reset_user_trial(user_id: str) -> bool:
    """Hapus riwayat klaim trial agar user/tester bisa tes klaim trial dari awal."""
    try:
        clean_uid = str(user_id).strip()
        async with await get_db() as conn:
            await conn.execute("DELETE FROM trial_claims WHERE user_id = $1", clean_uid)
            await conn.execute(
                """
                UPDATE users
                SET package_type = CASE WHEN package_type = 'trial' THEN NULL ELSE package_type END,
                    premium_until = CASE WHEN package_type = 'trial' THEN NULL ELSE premium_until END
                WHERE user_id = $1
                """,
                clean_uid,
            )
        return True
    except Exception as e:
        logger.error(f"[reset_user_trial] error uid={user_id}: {e}")
        return False


async def add_trial_for_tester(user_id: str, days: int | None = None) -> datetime | None:
    """Khusus ID Tester: aktifkan trial selama `days` hari (default sesuai setting trial_days)."""
    try:
        clean_uid = str(user_id).strip()
        if not await is_user_tester(clean_uid):
            return None
        durasi = int(days) if days is not None else await get_trial_days()
        new_until = datetime.now() + timedelta(days=durasi)
        async with await get_db() as conn:
            await conn.execute("DELETE FROM trial_claims WHERE user_id = $1", clean_uid)
            await conn.execute(
                """
                UPDATE users
                SET premium_until = $2,
                    package_type = 'trial',
                    is_banned = FALSE,
                    banned_reason = NULL
                WHERE user_id = $1
                """,
                clean_uid,
                new_until,
            )
        return new_until
    except Exception as e:
        logger.error(f"[add_trial_for_tester] error uid={user_id}: {e}")
        return None


async def remove_trial_for_tester(user_id: str) -> bool:
    """Khusus ID Tester: cabut trial & bersihkan klaim agar balik ke status Non-VIP."""
    try:
        clean_uid = str(user_id).strip()
        if not await is_user_tester(clean_uid):
            return False
        async with await get_db() as conn:
            await conn.execute("DELETE FROM trial_claims WHERE user_id = $1", clean_uid)
            await conn.execute(
                """
                UPDATE users
                SET premium_until = NULL,
                    package_type = NULL
                WHERE user_id = $1
                """,
                clean_uid,
            )
        return True
    except Exception as e:
        logger.error(f"[remove_trial_for_tester] error uid={user_id}: {e}")
        return False


async def revoke_user_vip(user_id: str) -> bool:
    """Cabut masa aktif VIP/Trial user tanpa melakukan ban (riwayat trial tetap aman)."""
    try:
        clean_uid = str(user_id).strip()
        async with await get_db() as conn:
            await conn.execute(
                """
                UPDATE users
                SET premium_until = NULL,
                    package_type = NULL
                WHERE user_id = $1
                """,
                clean_uid,
            )
        return True
    except Exception as e:
        logger.error(f"[revoke_user_vip] error uid={user_id}: {e}")
        return False


async def grant_user_days(user_id: str, days: int, package_type: str = "vip30") -> datetime | None:
    """Tambah masa aktif user (akumulatif jika masih aktif)."""
    try:
        clean_uid = str(user_id).strip()
        async with await get_db() as conn:
            row = await conn.fetchrow("SELECT premium_until FROM users WHERE user_id = $1", clean_uid)
            now = datetime.now()
            base = row["premium_until"] if (row and row["premium_until"] and row["premium_until"] > now) else now
            new_until = base + timedelta(days=int(days))
            await conn.execute(
                """
                UPDATE users
                SET premium_until = $2,
                    package_type = $3,
                    is_banned = FALSE,
                    banned_reason = NULL
                WHERE user_id = $1
                """,
                clean_uid,
                new_until,
                package_type,
            )
            return new_until
    except Exception as e:
        logger.error(f"[grant_user_days] error uid={user_id}: {e}")
        return None