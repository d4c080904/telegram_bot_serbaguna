import logging
import re
from database.db import get_db

logger = logging.getLogger(__name__)

_pr_schema_ready = False


async def ensure_pr_schema():
    """Buat tabel exercise_pr_logs otomatis jika belum ada."""
    global _pr_schema_ready
    if _pr_schema_ready:
        return
    try:
        async with await get_db() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS exercise_pr_logs (
                    id SERIAL PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL,
                    exercise_name VARCHAR(120) NOT NULL,
                    exercise_key VARCHAR(120) NOT NULL,
                    weight_kg DOUBLE PRECISION NOT NULL,
                    reps INTEGER NOT NULL,
                    sets INTEGER NOT NULL DEFAULT 1,
                    est_1rm DOUBLE PRECISION NOT NULL,
                    volume DOUBLE PRECISION NOT NULL,
                    is_pr BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pr_user_exercise
                ON exercise_pr_logs (user_id, exercise_key, created_at DESC)
                """
            )
        _pr_schema_ready = True
    except Exception as e:
        logger.error(f"ensure_pr_schema error: {e}")


def _normalize_exercise_key(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", (name or "").strip().lower())
    return cleaned


def _calc_epley_1rm(weight_kg: float, reps: int) -> float:
    if reps <= 1:
        return round(weight_kg, 1)
    return round(weight_kg * (1.0 + reps / 30.0), 1)


def parse_pr_input(text: str) -> dict | None:
    """
    Parse input latihan natural:
    - 'Bench Press 80kg 4x8'
    - 'Squat 100 5x5'
    - 'Deadlift 120kg x 5'
    - 'Incline DB Press 32.5kg 10 rep'
    - 'Lat Pulldown 65kg 12'
    """
    if not text:
        return None
    s = re.sub(r"\s+", " ", text.strip())

    # Pola 1: <gerakan> <beban>[kg] <set>x<rep>
    m = re.match(
        r"^(.+?)\s+(\d+(?:[.,]\d+)?)\s*(?:kg)?\s+(\d+)\s*[xX×]\s*(\d+)\s*(?:reps?|rep)?$",
        s,
    )
    if m:
        name = m.group(1).strip(" -|:")
        weight = float(m.group(2).replace(",", "."))
        sets = int(m.group(3))
        reps = int(m.group(4))
    else:
        # Pola 2: <gerakan> <beban>[kg] x <rep>
        m2 = re.match(
            r"^(.+?)\s+(\d+(?:[.,]\d+)?)\s*(?:kg)?\s*[xX×]\s*(\d+)\s*(?:reps?|rep)?$",
            s,
        )
        if m2:
            name = m2.group(1).strip(" -|:")
            weight = float(m2.group(2).replace(",", "."))
            sets = 1
            reps = int(m2.group(3))
        else:
            # Pola 3: <gerakan> <beban>[kg] <rep> [rep/reps]
            m3 = re.match(
                r"^(.+?)\s+(\d+(?:[.,]\d+)?)\s*(?:kg)?\s+(\d+)\s*(?:reps?|rep)?$",
                s,
            )
            if not m3:
                return None
            name = m3.group(1).strip(" -|:")
            weight = float(m3.group(2).replace(",", "."))
            sets = 1
            reps = int(m3.group(3))

    if not name or len(name) < 2:
        return None
    if not (0.5 <= weight <= 1000) or not (1 <= reps <= 100) or not (1 <= sets <= 30):
        return None

    return {
        "exercise_name": name.title(),
        "exercise_key": _normalize_exercise_key(name),
        "weight_kg": round(weight, 2),
        "sets": sets,
        "reps": reps,
    }


async def log_exercise_pr(
    user_id: str,
    exercise_name: str,
    weight_kg: float,
    reps: int,
    sets: int = 1,
) -> dict | None:
    """Simpan log beban latihan, deteksi New PR otomatis, dan hitung saran progressive overload."""
    await ensure_pr_schema()
    user_id = str(user_id)
    ex_key = _normalize_exercise_key(exercise_name)
    est_1rm = _calc_epley_1rm(weight_kg, reps)
    volume = round(weight_kg * reps * sets, 1)

    try:
        async with await get_db() as conn:
            prev_best = await conn.fetchrow(
                """
                SELECT MAX(weight_kg) AS max_weight, MAX(est_1rm) AS max_1rm, COUNT(*) AS cnt
                FROM exercise_pr_logs
                WHERE user_id = $1 AND exercise_key = $2
                """,
                user_id,
                ex_key,
            )
            prev_last = await conn.fetchrow(
                """
                SELECT weight_kg, reps, sets, est_1rm, volume
                FROM exercise_pr_logs
                WHERE user_id = $1 AND exercise_key = $2
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                user_id,
                ex_key,
            )

            prev_count = int(prev_best["cnt"] or 0) if prev_best else 0
            prev_max_weight = float(prev_best["max_weight"]) if prev_best and prev_best["max_weight"] is not None else 0.0
            prev_max_1rm = float(prev_best["max_1rm"]) if prev_best and prev_best["max_1rm"] is not None else 0.0

            is_first = (prev_count == 0)
            is_weight_pr = (not is_first) and (weight_kg > prev_max_weight)
            is_1rm_pr = (not is_first) and (est_1rm > prev_max_1rm + 0.1)
            is_pr = is_first or is_weight_pr or is_1rm_pr

            await conn.execute(
                """
                INSERT INTO exercise_pr_logs (
                    user_id, exercise_name, exercise_key, weight_kg, reps, sets, est_1rm, volume, is_pr
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                user_id,
                exercise_name,
                ex_key,
                weight_kg,
                reps,
                sets,
                est_1rm,
                volume,
                is_pr,
            )

        # Saran Progressive Overload untuk sesi berikutnya
        next_weight = round(weight_kg + (2.5 if weight_kg >= 20 else 1.25), 2)
        if reps >= 10:
            overload_tip = f"Rep udah tinggi ({reps} rep) — sesi depan coba naik beban ke <b>{next_weight:g} kg</b> x {max(6, reps - 2)}–{reps} rep!"
        else:
            overload_tip = f"Sesi depan coba tambah 1–2 rep jadi <b>{weight_kg:g} kg x {reps + 1}–{reps + 2}</b>, atau naik beban ke <b>{next_weight:g} kg x {reps}</b>."

        return {
            "exercise_name": exercise_name,
            "weight_kg": weight_kg,
            "sets": sets,
            "reps": reps,
            "est_1rm": est_1rm,
            "volume": volume,
            "is_first": is_first,
            "is_pr": is_pr,
            "is_weight_pr": is_weight_pr,
            "is_1rm_pr": is_1rm_pr,
            "prev_max_weight": prev_max_weight,
            "prev_max_1rm": prev_max_1rm,
            "prev_last": dict(prev_last) if prev_last else None,
            "overload_tip": overload_tip,
        }
    except Exception as e:
        logger.error(f"log_exercise_pr error: {e}")
        return None


async def get_user_prs(user_id: str, limit: int = 15) -> list[dict]:
    """Ambil daftar rekor PR terbaik per gerakan untuk user."""
    await ensure_pr_schema()
    user_id = str(user_id)
    try:
        async with await get_db() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT ON (exercise_key)
                    exercise_name,
                    exercise_key,
                    weight_kg,
                    reps,
                    sets,
                    est_1rm,
                    created_at
                FROM exercise_pr_logs
                WHERE user_id = $1
                ORDER BY exercise_key, est_1rm DESC, weight_kg DESC, created_at DESC
                """,
                user_id,
            )
        items = [dict(r) for r in rows]
        items.sort(key=lambda x: x["created_at"], reverse=True)
        return items[:limit]
    except Exception as e:
        logger.error(f"get_user_prs error: {e}")
        return []