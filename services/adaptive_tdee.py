import logging
from database.queries import get_berat_14_hari_terakhir

logger = logging.getLogger(__name__)

# 1 kg lemak badan ≈ 7700 kkal. Laju aman 0.25-0.5 kg/minggu.
KKAL_PER_KG = 7700

def target_bb_info(berat_sekarang, target_weight):
    """
    Informasi selisih berat ke target BB.
    Return None kalau belum ada target atau berat target tidak valid.
    Selalu dict: {'selisih_kg': ..., 'arah': 'turun'|'naik'|'tercapai', 'target_weight': ...}
    """
    try:
        if berat_sekarang is None or target_weight is None:
            return None
        b = float(berat_sekarang)
        t = float(target_weight)
        if b <= 0 or t <= 0:
            return None
        selisih = b - t  # positif = harus turun
        if abs(selisih) < 0.05:
            arah = 'tercapai'
        elif selisih > 0:
            arah = 'turun'
        else:
            arah = 'naik'
        return {'selisih_kg': round(selisih, 1), 'arah': arah, 'target_weight': t}
    except Exception:
        return None


def kalori_untuk_target_bb(base_tdee, berat_sekarang, target_weight, bmr=None):
    """
    Sesuaikan batas kalori harian berdasarkan jarak ke target BB.
    - Kelebihan BB: defisit bertahap (maks 500 kkal, tidak di bawah BMR kalau diketahui).
    - Kurang BB: surplus bertahap (maks 300 kkal).
    - Sudah di target/tanpa target: kembalikan base_tdee apa adanya.
    """
    try:
        info = target_bb_info(berat_sekarang, target_weight)
        if not info or info['arah'] == 'tercapai':
            return int(base_tdee), info
        jarak = abs(info['selisih_kg'])
        if info['arah'] == 'turun':
            # Defisit proporsion: dekat target lebih pelan, jauh lebih serius (maks 500)
            defisit = min(500, max(150, int(jarak * 50)))
            baru = int(base_tdee) - defisit
            if bmr:
                baru = max(baru, int(bmr))
            return baru, info
        else:
            surplus = min(300, max(100, int(jarak * 30)))
            return int(base_tdee) + surplus, info
    except Exception as e:
        logger.error(f"kalori_untuk_target_bb error: {e}")
        return int(base_tdee), None

async def hitung_adaptive_tdee(user_id, base_bmr_tdee, target_mode, berat_sekarang):
    """
    Menghitung target kalori dinamis berdasarkan tren berat badan 14 hari terakhir.
    """
    try:
        # 1. Ambil data berat badan 14 hari terakhir
        weight_logs = await get_berat_14_hari_terakhir(user_id)
        
        # Kalau data kurang dari 5 (misal baru daftar), balikin target default (statis)
        if len(weight_logs) < 5:
            return base_bmr_tdee, "statis"
            
        # 2. Hitung tren (berat terbaru - berat terlama)
        berat_terlama = weight_logs[0]['berat']
        berat_terbaru = weight_logs[-1]['berat']
        selisih = berat_terbaru - berat_terlama
        
        # Hitung rata-rata selisih per minggu
        # (Ada 14 hari, jadi kita bagi 2 buat dapet rata-rata mingguan)
        tren_mingguan = selisih / 2.0 
        
        target_baru = base_bmr_tdee
        alasan = ""
        
        # 3. Logika Auto-Adjust
        if target_mode == 'cutting':
            # Kalau seminggu gak turun 0.2 kg (stagnan)
            if tren_mingguan > -0.2:
                target_baru -= 200 # Potong kalori 200
                alasan = "Stagnan, potong 200 kcal"
            # Kalau turun terlalu drastis (lebih dari 1 kg/minggu)
            elif tren_mingguan < -1.0:
                target_baru += 200 # Naikin kalori biar otot gak hilang
                alasan = "Turun terlalu cepat, naikkan 200 kcal"
            else:
                alasan = "Tren ideal, target dipertahankan"
                
        elif target_mode == 'bulking':
            # Kalau seminggu gak naik 0.1 kg
            if tren_mingguan < 0.1:
                target_baru += 200
                alasan = "Stagnan, tambah 200 kcal"
            # Kalau naik terlalu drastis (lebih dari 0.8 kg/minggu)
            elif tren_mingguan > 0.8:
                target_baru -= 200
                alasan = "Naik terlalu cepat (lemak), kurangi 200 kcal"
            else:
                alasan = "Tren ideal, target dipertahankan"
                
        else: # Recomp / maintain
            alasan = "Target maintain"

        # 4. Pengaman (Safety Net)
        # Jangan biarin target kalori di bawah BMR (biar gak bahaya)
        batas_bawah = base_bmr_tdee * 0.7 
        if target_baru < batas_bawah:
            target_baru = int(batas_bawah)
            alasan += " (Limit BMR)"
            
        return int(target_baru), alasan
        
    except Exception as e:
        logger.error(f"hitung_adaptive_tdee error: {e}")
        return base_bmr_tdee, "error"