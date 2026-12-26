import logging
import json
import os
import base64
from bot_instance import groq_client
from config import PRIORITAS_MODEL
from database.queries import cache_get, cache_set, buat_cache_key, get_user_profile, ambil_chat_history
from utils.helpers import hitung_bmi, kategori_bmi

logger = logging.getLogger(__name__)

MODEL_GROQ_LIST = []

# Prioritaskan qwen/qwen3.8-27b (hapus meta-llama/llama-4-scout yang 404)
MODEL_VISION_LIST = [
    "qwen/qwen3.8-27b",
    "meta-llama/llama-3.2-11b-vision-preview",
    "meta-llama/llama-3.2-90b-vision-preview"
]


def get_groq_models():
    """Getter dinamis agar modul lain selalu dapat daftar model Groq yang sudah terisi."""
    return list(MODEL_GROQ_LIST) if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]


async def init_models():
    print("Mengecek daftar model Groq...")
    try:
        daftar_model = await groq_client.models.list()
        semua_model = [m.id for m in daftar_model.data if "whisper" not in m.id and "guard" not in m.id and "orpheus" not in m.id and "tts" not in m.id]
        fallback_models = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        hasil_urut = []
        for prioritas in PRIORITAS_MODEL:
            if prioritas in semua_model:
                hasil_urut.append(prioritas)
                semua_model.remove(prioritas)
        hasil_urut.extend(semua_model)
        if not hasil_urut:
            hasil_urut = fallback_models
        MODEL_GROQ_LIST.clear()
        MODEL_GROQ_LIST.extend(hasil_urut)
        logger.info(f"✅ {len(MODEL_GROQ_LIST)} model Groq siap")
        logger.info(f"🥇 Model utama: {MODEL_GROQ_LIST[0]}")
    except Exception as e:
        logger.warning(f"Gagal ambil model Groq: {e}")
        MODEL_GROQ_LIST.clear()
        MODEL_GROQ_LIST.extend(["openai/gpt-oss-20b"])

async def analisis_gym_noob(umur, berat, tinggi):
    bmi = hitung_bmi(berat, tinggi); kategori = kategori_bmi(bmi)
    system_prompt = "Kamu adalah personal trainer berpengalaman yang ramah. Klien kamu BARU MULAI gym, jelaskan sederhana & gaul. WAJIB pakai bahasa Indonesia (bukan Melayu). JANGAN pakai markdown, tulis teks polos. JANGAN mengulang kata yang sama berkali-kali. Berhenti jika sudah selesai."
    user_prompt = f"Data Klien: {umur}th, {berat}kg, {tinggi}cm, BMI: {bmi} ({kategori}). Kasih panduan: 1. Ringkasan kondisi. 2. Program minggu 1. 3. Tips makan. 4. 3 kesalahan pemula. 5. Motivasi. Max 500 kata."
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                model=model_name, temperature=0.5, max_tokens=1500, frequency_penalty=0.5, presence_penalty=0.5
            )
            hasil = response.choices[0].message.content.strip()
            if hasil: return hasil
        except Exception as e: logger.warning(f"Gagal (gym noob) {model_name}: {e}"); continue
    return None

async def analisis_gym_pro(data):
    bmi = hitung_bmi(data.get('berat'), data.get('tinggi')); kategori = kategori_bmi(bmi)
    gender_label = "Laki-laki" if data.get('jenis_kelamin') == 'L' else "Perempuan"
    alat_label = {
        'gym_full': 'Gym lengkap (mesin, cable, barbell, dumbbell)',
        'home_dumbbell': 'Home workout + dumbbell',
        'home_barbell': 'Home workout + barbell',
        'bodyweight': 'Home workout / Bodyweight & Calisthenics (tanpa alat)',
        'resistance_band': 'Home workout + resistance band',
    }.get(data.get('alat'), data.get('alat', 'N/A'))
    system_prompt = (
        "Kamu adalah Personal Trainer & Strength Coach elite berpengalaman (CSCS level) yang akrab sama klien. "
        "Klien lu minta panduan yang LUAS, MENDALAM, dan TEKNIS tapi tetap dibawakan santai pakai bahasa Indonesia gaul (gw/lu), "
        "bukan bahasa resmi atau terjemahan kaku. "
        "WAJIB 100% Bahasa Indonesia (bukan Melayu, bukan Inggris). "
        "JANGAN pakai simbol markdown (bintang **, *, garis bawah _, pagar #, atau backtick `). "
        "Gunakan penomoran rapi, baris baru, dan emoji secukupnya agar enak dibaca di Telegram. "
        "JANGAN mengulang kata/kalimat yang sama berkali-kali. Berhenti jika semua poin sudah tuntas."
    )
    user_prompt = (
        f"Data Klien Pro:\n"
        f"- Umur: {data.get('umur')} tahun, Gender: {gender_label}\n"
        f"- Berat: {data.get('berat')} kg, Tinggi: {data.get('tinggi')} cm, BMI: {bmi} ({kategori})\n"
        f"- Target: {data.get('target')}\n"
        f"- Level: {data.get('level')} (Pengalaman latihan: {data.get('pengalaman')} tahun)\n"
        f"- Frekuensi: {data.get('frekuensi')}x/minggu\n"
        f"- Alat tersedia: {alat_label}\n\n"
        "Buatkan blueprint latihan & nutrisi yang KOMPREHENSIF dan MENDALAM (sekitar 1000-1400 kata) mencakup 6 bagian ini:\n"
        "1. ANALISIS KOMPOSISI & STRATEGI: bedah kondisi BMI/postur saat ini, estimasi TDEE, dan kenapa strategi targetnya harus dijalankan dengan pendekatan tertentu.\n"
        "2. TARGET KALORI, MAKRO & TIMING: angka kalori harian, target protein (g/kg BB), karbo, lemak, hidrasi, serta timing makan pre-workout & post-workout.\n"
        "3. PROGRAM SPLIT LATIHAN LENGKAP PER HARI: sesuaikan dengan frekuensi dan alat yang tersedia! Untuk SETIAP hari latihan, sebutkan 4-6 gerakan spesifik lengkap dengan Set x Rep, Rest Time, dan target RPE/RIR (kalau 7x/minggu, tetap wajib selipkan 1 hari active recovery/mobility biar gak overtraining).\n"
        "4. PROGRESSIVE OVERLOAD & PERIODISASI 8-12 MINGGU: jelaskan metode naik beban/rep/tempo (double progression, mechanical tension, dll) dan kapan harus deload week.\n"
        "5. WEAK POINT, FORM CUE & PENCEGAHAN CEDERA: pemanasan dinamis 5-10 menit, teknik kunci yang sering salah, dan cara ngejar otot yang ketinggalan.\n"
        "6. RECOVERY, TIDUR & SUPLEMEN REALISTIS: kualitas tidur, manajemen kelelahan CNS, serta suplemen yang benar-benar berguna (misal whey, creatine monohydrate, kafein/elektrolit) vs yang cuma buang duit."
    )
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                model=model_name, temperature=0.5, max_tokens=3200, frequency_penalty=0.4, presence_penalty=0.4
            )
            hasil = (response.choices[0].message.content or "").strip()
            if hasil: return hasil
        except Exception as e: logger.warning(f"Gagal (gym pro) {model_name}: {e}"); continue
    return None

async def rekomendasi_makanan(sisa_kalori, sisa_protein, sisa_karbo, sisa_lemak, target_user):
    prompt = f"Kamu adalah Chef & Ahli Gizi. Target: {target_user}. Sisa kalori: {sisa_kalori} kcal. Protein kurang: {sisa_protein}g. Kasih 1 resep yang kalorinya < sisa kalori, tinggi protein, bahan lokal. Teks polos + emoji. Max 150 kata."
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name, temperature=0.7, max_tokens=500
            )
            hasil = response.choices[0].message.content.strip()
            if hasil: return hasil
        except Exception as e:
            logger.error(f"Gagal rekomendasi makanan pake {model_name}: {e}")
            continue
    return None

async def analisis_foto_makanan(image_bytes, caption=""):
    base64_image = base64.b64encode(image_bytes).decode('utf-8')
    prompt_text = (
        "Kamu adalah Ahli Gizi profesional yang sangat paham kuliner Indonesia (warteg, nasi padang, ayam penyet/geprek, soto, gorengan, dll) dan makanan internasional.\n"
        "PERHATIKAN FOTO DENGAN SANGAT TELITI! Identifikasi SEMUA komponen/item yang terlihat di piring, mangkuk, atau gelas satu per satu — "
        "JANGAN pernah melewatkan lauk pendamping seperti tempe, tahu, telur, kerupuk, perkedel, sambal (sambal ijo/merah/matah), lalapan (timun, kol, kemangi, selada), saus, kuah, atau minuman jika terlihat.\n"
        "Hitung total kalori, protein, karbo, lemak, dan gula dari PENJUMLAHAN seluruh komponen tersebut secara realistis (termasuk minyak gorengan/sambal).\n"
        f"Caption tambahan dari user (jika ada): '{caption}'\n\n"
        "Output WAJIB HANYA format JSON murni dengan struktur persis ini:\n"
        "{\n"
        '  "nama_makanan": "string (gabungan semua komponen yang terlihat, misal: Ayam Penyet + Nasi Putih + Tempe Goreng 1 ptg + Tahu 1 ptg + Sambal Ijo + Timun)",\n'
        '  "detail_item": ["Ayam goreng penyet 1 ptg (~280 kcal)", "Tempe goreng 1 ptg (~90 kcal)", "Tahu goreng 1 ptg (~75 kcal)", "Sambal ijo 1 sdm (~45 kcal)", "Timun 2 iris (~5 kcal)"],\n'
        '  "estimasi_porsi": "string (misal: 1 piring lengkap)",\n'
        '  "kalori": number,\n'
        '  "protein": number,\n'
        '  "karbo": number,\n'
        '  "lemak": number,\n'
        '  "gula": number\n'
        "}\n"
        "Pastikan semua angka (kalori, protein, karbo, lemak, gula) berupa number realistis dan Bahasa Indonesia."
    )
    user_content = [
        {"type": "text", "text": prompt_text},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
    ]

    # COBA SEMUA MODEL VISION SATU PER SATU
    for model_name in MODEL_VISION_LIST:
        try:
            logger.info(f"Mencoba model vision: {model_name}")
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": user_content}],
                model=model_name, temperature=0.2, max_tokens=900, response_format={"type": "json_object"}
            )
            result = json.loads(response.choices[0].message.content.strip())
            logger.info(f"✅ Vision sukses: {model_name}")
            return result
        except Exception as e:
            logger.warning(f"Model Vision {model_name} gagal (makanan): {e}")
            continue

    logger.error("Semua model vision gagal menganalisis foto makanan")
    return None

async def koreksi_foto_makanan(koreksi_user):
    prompt_text = (
        "Kamu adalah Ahli Gizi profesional spesialis makanan Indonesia & internasional.\n"
        f"User mengoreksi rincian makanannya menjadi: '{koreksi_user}'.\n"
        "Hitung ulang secara teliti dan realistis TOTAL kalori, protein, karbo, lemak, dan gula dari seluruh item yang disebut user.\n"
        "Output WAJIB HANYA format JSON murni dengan struktur:\n"
        "{\n"
        '  "nama_makanan": "string (nama lengkap & rapi dalam Bahasa Indonesia)",\n'
        '  "detail_item": ["item 1 (~xxx kcal)", "item 2 (~xxx kcal)"],\n'
        '  "estimasi_porsi": "string (misal: 1 piring lengkap)",\n'
        '  "kalori": number,\n'
        '  "protein": number,\n'
        '  "karbo": number,\n'
        '  "lemak": number,\n'
        '  "gula": number\n'
        "}\n"
        "Pastikan semua angka berupa number realistis (jangan 0 jika ada daging/telur/tempe/tahu/nasi)."
    )
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt_text}],
                model=model_name, temperature=0.2, max_tokens=700, response_format={"type": "json_object"}
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.warning(f"Model {model_name} gagal (koreksi): {e}")
            continue
    return None

async def analisis_alat_gym(image_bytes):
    base64_image = base64.b64encode(image_bytes).decode('utf-8')
    prompt_text = (
        "Kamu adalah personal trainer berpengalaman. Identifikasi alat gym pada foto ini. "
        "Berikan output teks polos (tanpa markdown) dengan format:\n"
        "🏋️ Nama Alat: [Nama Alat]\n"
        "💪 Otot yang Dilatih: [Otot]\n"
        "📖 Cara Pakai: [Instruksi singkat & aman]\n\n"
        "JANGAN pakai tanda bintang ** atau *."
    )
    user_content = [
        {"type": "text", "text": prompt_text},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
    ]
    for model_name in MODEL_VISION_LIST:
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": user_content}],
                model=model_name, temperature=0.2, max_tokens=500
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.warning(f"Model Vision {model_name} gagal (alat gym): {e}")
            continue
    return None

async def transkripsi_audio(audio_file_path):
    try:
        with open(audio_file_path, "rb") as file:
            transcription = await groq_client.audio.transcriptions.create(
                file=(os.path.basename(audio_file_path), file.read()),
                model="whisper-large-v3-turbo", response_format="text", language="id"
            )
        return transcription.strip()
    except Exception as e:
        logger.error(f"Whisper Error: {e}")
        return None

async def proses_voice_note(teks):
    prompt = f"""
    Kamu adalah asisten AI khusus GYM & NUTRISI. User baru saja mengirim pesan suara dengan transkripsi berikut:
    "{teks}"
    Output HANYA JSON murni dengan format:
    {{
      "food_data": {{"nama_makanan": "string", "estimasi_porsi": "string", "kalori": number, "protein": number, "karbo": number, "lemak": number, "gula": number}} atau null,
      "gym_data": "string (deskripsi latihan)" atau null
    }}
    PENTING:
    - Jika user mencatat makanan/minuman, isi `food_data`. Kosongkan `gym_data`.
    - Jika user mencatat latihan gym/olahraga, isi `gym_data`. Kosongkan `food_data`.
    - Jika user cuma ngobrol atau nanya hal di luar gym/makanan, kosongkan KEDUANYA (set null).
    """
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name, temperature=0.1, max_tokens=500, response_format={"type": "json_object"}
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.warning(f"Model {model_name} gagal (voice note): {e}")
            continue
    return None

async def chat_dengan_pt(user_id, pesan_baru):
    history = await ambil_chat_history(user_id)
    user = await get_user_profile(user_id)

    profil_str = ""
    if user:
        profil_str = f"User bernama {user['nama']}, BB {user['berat']}kg, TB {user['tinggi']}cm, Umur {user['umur']}th."

    system_prompt = (
        f"Kamu adalah Personal Trainer (PT) AI profesional, ramah, dan suportif. {profil_str} "
        "Tugasmu adalah menjawab pertanyaan user seputar gym, latihan (workout), nutrisi, diet, dan motivasi. "
        "Pakai bahasa Indonesia gaul (gw/lu) tapi tetap sopan dan berwibawa seperti PT asli. "
        "Jawab dengan jelas, SINGKAT, dan to-the-point. MAKSIMAL 3 paragraf pendek atau 5 poin saja. "
        "DILARANG KERAS mengulang kata yang sama berkali-kali. Berhenti menjawab jika sudah selesai. "
        "Kalau user nanya di luar topik fitness/kesehatan, tolak dengan halus dan arahkan kembali ke topik gym. "
        "ATURAN FORMAT: WAJIB gunakan format Markdown agar mudah dibaca. "
        "Gunakan **bold** untuk nama latihan, angka penting, atau poin utama. "
        "Gunakan list (menggunakan tanda minus '- ') atau angka (1. 2. 3.) untuk daftar gerakan workout atau makanan. "
        "Berikan jarak (enter dua kali) antar paragraf agar tidak menumpuk. Boleh pakai emoji."
    )

    messages = [{"role": "system", "content": system_prompt}] + history + [{"role": "user", "content": pesan_baru}]

    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=messages, model=model_name, temperature=0.3, max_tokens=800, frequency_penalty=0.5, presence_penalty=0.5
            )
            hasil = response.choices[0].message.content.strip()
            if hasil: return hasil
        except Exception as e:
            logger.warning(f"Model {model_name} gagal (chat PT): {e}"); continue
    return None

async def analisis_teks_makanan(teks):
    prompt = f"""
    Kamu adalah Ahli Gizi. User mengetik catatan makanan seperti ini:
    "{teks}"
    Tugasmu: Ekstrak teks di atas jadi JSON murni. Jika teks tersebut JELAS berisi makanan/minuman, isi datanya.
    Jika teks tersebut BUKAN makanan (misal cuma nanya, atau ngobrol), balikin "is_food": false.
    Output HARUS JSON murni format ini:
    {{
      "is_food": boolean,
      "nama_makanan": "string",
      "estimasi_porsi": "string",
      "kalori": number,
      "protein": number,
      "karbo": number,
      "lemak": number,
      "gula": number
    }}
    """
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name, temperature=0.1, max_tokens=500, response_format={"type": "json_object"}
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.warning(f"Model {model_name} gagal (analisis teks makanan): {e}")
            continue
    return None

async def estimasi_kalori_olahraga(teks_olahraga, berat_badan):
    prompt = f"""
    User berat {berat_badan} kg, mengetik catatan olahraga: "{teks_olahraga}"

    Tugasmu: Ekstrak jadi JSON murni. Estimasi durasi dalam menit, dan kalori yang terbakar.
    Output HANYA format JSON:
    {{
      "olahraga": "nama olahraga",
      "durasi": number (menit),
      "kalori_terbakar": number
    }}
    """
    for model_name in get_groq_models():
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model_name, temperature=0.1, max_tokens=200, response_format={"type": "json_object"}
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.warning(f"Model {model_name} gagal (estimasi olahraga): {e}")
            continue
    return None