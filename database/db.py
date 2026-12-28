import asyncpg
import logging
from config import DATABASE_URL

logger = logging.getLogger(__name__)

pool = None

async def create_pool():
    global pool
    if not pool:
        pool = await asyncpg.create_pool(dsn=DATABASE_URL, min_size=1, max_size=10)
        logger.info("✅ Connection Pool PostgreSQL siap")

async def close_pool():
    global pool
    if pool:
        await pool.close()
        logger.info("🔌 Connection Pool ditutup")

async def get_db():
    return pool.acquire()

async def setup_db():
    async with pool.acquire() as conn:
        await conn.execute('''CREATE TABLE IF NOT EXISTS user_profiles (user_id VARCHAR(255) PRIMARY KEY, nama VARCHAR(255), umur INTEGER, berat REAL, tinggi REAL, jenis_kelamin VARCHAR(1), updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS histori_chat (id SERIAL PRIMARY KEY, user_id VARCHAR(255), username VARCHAR(255), teks_asli TEXT, teks_rapi TEXT, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS gym_profile (user_id VARCHAR(255) PRIMARY KEY, mode VARCHAR(50) DEFAULT 'noob', target VARCHAR(50), level VARCHAR(50), pengalaman INTEGER, frekuensi INTEGER, alat VARCHAR(50), updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS gym_logs (id SERIAL PRIMARY KEY, user_id VARCHAR(255), log_teks TEXT, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS cache_ai (key VARCHAR(255) PRIMARY KEY, hasil TEXT, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS chat_sessions (user_id VARCHAR(255) PRIMARY KEY, is_active INTEGER DEFAULT 0, last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS chat_messages (id SERIAL PRIMARY KEY, user_id VARCHAR(255), role VARCHAR(50), content TEXT, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS wizard_states (user_id VARCHAR(255), state_type VARCHAR(50), step VARCHAR(50), data TEXT, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (user_id, state_type))''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS food_logs (id SERIAL PRIMARY KEY, user_id VARCHAR(255), message_id INTEGER, photo_message_id INTEGER, photo_hash VARCHAR(255), tanggal DATE, nama_makanan TEXT, estimasi_porsi VARCHAR(255), kalori INTEGER, protein REAL, karbo REAL, lemak REAL, gula REAL DEFAULT 0.0, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS water_logs (id SERIAL PRIMARY KEY, user_id VARCHAR(255), tanggal DATE, ml INTEGER, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS weight_logs (id SERIAL PRIMARY KEY, user_id VARCHAR(255), tanggal DATE, berat REAL, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS workout_logs (id SERIAL PRIMARY KEY, user_id VARCHAR(255), tanggal DATE, olahraga TEXT, durasi INTEGER, kalori_terbakar INTEGER, waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS users (user_id VARCHAR(255) PRIMARY KEY, nama VARCHAR(255), umur INTEGER, tinggi REAL, gender VARCHAR(1), target_weight REAL, premium_until TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        await conn.execute('''INSERT INTO users (user_id, nama, umur, tinggi, gender) SELECT user_id, nama, umur, tinggi, jenis_kelamin FROM user_profiles ON CONFLICT (user_id) DO NOTHING''')
        await conn.execute('''CREATE OR REPLACE VIEW daily_logs AS SELECT d.user_id, d.tanggal, COALESCE((SELECT SUM(ml) FROM water_logs WHERE user_id = d.user_id AND tanggal = d.tanggal), 0) AS total_air, COALESCE((SELECT SUM(kalori) FROM food_logs WHERE user_id = d.user_id AND tanggal = d.tanggal), 0) AS total_kalori_masuk, COALESCE((SELECT SUM(kalori_terbakar) FROM workout_logs WHERE user_id = d.user_id AND tanggal = d.tanggal), 0) AS total_kalori_keluar FROM (SELECT user_id, tanggal FROM food_logs UNION SELECT user_id, tanggal FROM water_logs UNION SELECT user_id, tanggal FROM workout_logs) d''')
        await conn.execute('''CREATE TABLE IF NOT EXISTS payment_events (id SERIAL PRIMARY KEY, transaction_id VARCHAR(255) UNIQUE, user_id VARCHAR(255), amount INTEGER, status VARCHAR(50), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        # Tabel packages untuk tracking produk pembayaran
        await conn.execute('''CREATE TABLE IF NOT EXISTS payment_packages (
            id SERIAL PRIMARY KEY,
            package_id VARCHAR(50) UNIQUE NOT NULL,
            name VARCHAR(100) NOT NULL,
            description TEXT,
            price INTEGER NOT NULL, -- dalam rupiah
            days_valid INTEGER NOT NULL DEFAULT 30,
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        # Insert default packages - 3 paket baru sesuai Handover V6
        await conn.execute('''INSERT INTO payment_packages (package_id, name, description, price, days_valid)
            VALUES ('trial', 'Trial 1 Hari Gratis', 'Coba semua fitur GymMate selama 1 hari gratis', 0, 1)
            ON CONFLICT (package_id) DO NOTHING''')
        await conn.execute('''INSERT INTO payment_packages (package_id, name, description, price, days_valid)
            VALUES ('vip14', 'VIP Hemat 14 Hari', 'Akses premium 14 hari - Hemat', 25000, 14)
            ON CONFLICT (package_id) DO NOTHING''')
        await conn.execute('''INSERT INTO payment_packages (package_id, name, description, price, days_valid)
            VALUES ('vip30', 'VIP Sultan 30 Hari', 'Akses premium 30 hari - Sultan', 49000, 30)
            ON CONFLICT (package_id) DO NOTHING''')
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_user_id ON histori_chat(user_id)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages(user_id, id)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_food_user ON food_logs(user_id, tanggal)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_water_user ON water_logs(user_id, tanggal)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_weight_user ON weight_logs(user_id, tanggal)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_workout_user ON workout_logs(user_id, tanggal)")
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_food_user_photohash ON food_logs(user_id, photo_hash) WHERE photo_hash IS NOT NULL")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_banned BOOLEAN DEFAULT FALSE")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMP")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS banned_at TIMESTAMP")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS banned_reason TEXT")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_banned ON users(is_banned) WHERE is_banned = TRUE")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_premium ON users(premium_until)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_last_active ON users(last_active_at)")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS current_streak INTEGER DEFAULT 0")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_streak_date DATE")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS reminder_enabled BOOLEAN DEFAULT TRUE")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS reminder_time_pagi VARCHAR(5) DEFAULT '08:00'")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS reminder_time_siang VARCHAR(5) DEFAULT '13:00'")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS reminder_time_malam VARCHAR(5) DEFAULT '20:00'")

        # Package type untuk membedakan Trial vs VIP
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS package_type VARCHAR(20) DEFAULT NULL")

        # Target berat badan user (untuk auto kalkulasi kalori ke target BB)
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS target_weight REAL")

        # Admin Control Panel: identitas Telegram & flag tester
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(255)")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name VARCHAR(255)")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_tester BOOLEAN DEFAULT FALSE")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_tester ON users(is_tester) WHERE is_tester = TRUE")

        # Admin Control Panel: pengaturan runtime (tanpa ubah kode/.env)
        await conn.execute('''CREATE TABLE IF NOT EXISTS bot_settings (
            key VARCHAR(100) PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        default_settings = [
            ("trial_enabled", "true"),
            ("trial_days", "1"),
            ("maintenance_mode", "false"),
            ("feat_food_vision", "true"),
            ("feat_pt_chat", "true"),
            ("feat_meal_planner", "true"),
            ("feat_scan_alat", "true"),
            ("feat_pdf_export", "true"),
            ("feat_gym_program", "true"),
        ]
        for k, v in default_settings:
            await conn.execute(
                "INSERT INTO bot_settings (key, value) VALUES ($1, $2) ON CONFLICT (key) DO NOTHING",
                k, v
            )

        # Anti-Bandel: tabel klaim trial permanen (1x per IP/fingerprint)
        await conn.execute('''CREATE TABLE IF NOT EXISTS trial_claims (
            id SERIAL PRIMARY KEY,
            user_id VARCHAR(255) UNIQUE NOT NULL,
            ip_address VARCHAR(45),
            fingerprint VARCHAR(255),
            claimed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        # Tabel lama (jika terlanjur dibuat dengan NOT NULL) -> longgarkan
        await conn.execute("ALTER TABLE trial_claims ALTER COLUMN ip_address DROP NOT NULL")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_trial_claims_ip ON trial_claims(ip_address)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_trial_claims_user ON trial_claims(user_id)")

        # Anti-Bandel: tracking IP & fingerprint untuk deteksi multi-account
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS trial_ip VARCHAR(45)")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS trial_fingerprint VARCHAR(255)")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_ip VARCHAR(45)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_trial_ip ON users(trial_ip) WHERE trial_ip IS NOT NULL")

        logger.info("✅ Semua tabel PostgreSQL siap")