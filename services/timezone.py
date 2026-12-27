import logging
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from database.db import get_db

logger = logging.getLogger(__name__)

_tz_schema_ready = False

TZ_PRESETS = {
    "wib": ("Asia/Jakarta", "WIB", 7),
    "asia/jakarta": ("Asia/Jakarta", "WIB", 7),
    "asia/pontianak": ("Asia/Jakarta", "WIB", 7),
    "wita": ("Asia/Makassar", "WITA", 8),
    "asia/makassar": ("Asia/Makassar", "WITA", 8),
    "asia/ujung_pandang": ("Asia/Makassar", "WITA", 8),
    "asia/singapore": ("Asia/Makassar", "WITA", 8),
    "asia/kuala_lumpur": ("Asia/Makassar", "WITA", 8),
    "wit": ("Asia/Jayapura", "WIT", 9),
    "asia/jayapura": ("Asia/Jayapura", "WIT", 9),
}


def normalize_timezone(tz_input: str) -> tuple[str, str]:
    """Normalisasi input timezone ke (IANA_name, label singkat WIB/WITA/WIT)."""
    raw = (tz_input or "").strip()
    if not raw:
        return ("Asia/Jakarta", "WIB")
    key = raw.lower()
    if key in TZ_PRESETS:
        iana, label, _ = TZ_PRESETS[key]
        return (iana, label)
    try:
        zi = ZoneInfo(raw)
        offset = datetime.now(zi).utcoffset()
        hours = int(offset.total_seconds() // 3600) if offset is not None else 7
        if hours == 7:
            return ("Asia/Jakarta", "WIB")
        if hours == 8:
            return ("Asia/Makassar", "WITA")
        if hours == 9:
            return ("Asia/Jayapura", "WIT")
        sign = "+" if hours >= 0 else ""
        return (raw, f"UTC{sign}{hours}")
    except Exception:
        return ("Asia/Jakarta", "WIB")


def now_in_tz(tz_name: str) -> datetime:
    """Ambil waktu sekarang di timezone tertentu dengan fallback offset aman."""
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        offset_map = {"Asia/Jakarta": 7, "Asia/Makassar": 8, "Asia/Jayapura": 9}
        hrs = offset_map.get(tz_name, 7)
        return datetime.now(timezone(timedelta(hours=hrs)))


async def ensure_timezone_schema():
    """Buat tabel user_timezones secara otomatis jika belum ada."""
    global _tz_schema_ready
    if _tz_schema_ready:
        return
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_timezones (
                    user_id VARCHAR(64) PRIMARY KEY,
                    tz_name VARCHAR(64) NOT NULL DEFAULT 'Asia/Jakarta',
                    tz_label VARCHAR(16) NOT NULL DEFAULT 'WIB',
                    is_manual BOOLEAN NOT NULL DEFAULT FALSE,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        _tz_schema_ready = True
    except Exception as e:
        logger.error(f"ensure_timezone_schema error: {e}")


async def get_user_timezone(user_id: str) -> dict:
    """Ambil timezone user (default WIB / Asia/Jakarta)."""
    await ensure_timezone_schema()
    try:
        async with await get_db() as conn:
            row = await conn.fetchrow(
                "SELECT tz_name, tz_label, is_manual FROM user_timezones WHERE user_id = $1",
                str(user_id),
            )
        if row:
            return {
                "tz_name": row["tz_name"],
                "tz_label": row["tz_label"],
                "is_manual": bool(row["is_manual"]),
            }
    except Exception as e:
        logger.error(f"get_user_timezone error: {e}")
    return {"tz_name": "Asia/Jakarta", "tz_label": "WIB", "is_manual": False}


async def set_user_timezone(user_id: str, tz_input: str, is_manual: bool = False) -> dict:
    """
    Simpan timezone user.
    Jika is_manual=False (auto-detect Mini App) dan user sudah pernah pilih manual di Bot, jangan ditimpa.
    """
    await ensure_timezone_schema()
    user_id = str(user_id)
    tz_name, tz_label = normalize_timezone(tz_input)

    try:
        async with await get_db() as conn:
            if not is_manual:
                existing = await conn.fetchrow(
                    "SELECT tz_name, tz_label, is_manual FROM user_timezones WHERE user_id = $1",
                    user_id,
                )
                if existing and existing["is_manual"]:
                    return {
                        "tz_name": existing["tz_name"],
                        "tz_label": existing["tz_label"],
                        "is_manual": True,
                    }

            await conn.execute(
                """
                INSERT INTO user_timezones (user_id, tz_name, tz_label, is_manual, updated_at)
                VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id) DO UPDATE SET
                    tz_name = EXCLUDED.tz_name,
                    tz_label = EXCLUDED.tz_label,
                    is_manual = EXCLUDED.is_manual,
                    updated_at = CURRENT_TIMESTAMP
                """,
                user_id,
                tz_name,
                tz_label,
                bool(is_manual),
            )
        return {"tz_name": tz_name, "tz_label": tz_label, "is_manual": bool(is_manual)}
    except Exception as e:
        logger.error(f"set_user_timezone error: {e}")
        return {"tz_name": "Asia/Jakarta", "tz_label": "WIB", "is_manual": False}


async def get_all_user_timezones() -> dict[str, dict]:
    """Ambil mapping semua user_id -> {tz_name, tz_label} sekaligus untuk scheduler."""
    await ensure_timezone_schema()
    try:
        async with await get_db() as conn:
            rows = await conn.fetch("SELECT user_id, tz_name, tz_label FROM user_timezones")
        return {
            str(r["user_id"]): {"tz_name": r["tz_name"], "tz_label": r["tz_label"]}
            for r in rows
        }
    except Exception as e:
        logger.error(f"get_all_user_timezones error: {e}")
        return {}