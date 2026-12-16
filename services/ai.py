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

# TAMBAHIN FALLBACK MODEL VISION LEBIH BANYAK
MODEL_VISION_LIST = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3.8-27b",
    "meta-llama/llama-3.2-11b-vision-preview",
    "meta-llama/llama-3.2-90b-vision-preview"
]

async def init_models():
    global MODEL_GROQ_LIST
    print("Mengecek daftar model Groq...")
    try:
        daftar_model = await groq_client.models.list()
        semua_model = [m.id for m in daftar_model.data if "whisper" not in m.id and "guard" not in m.id and "orpheus" not in m.id and "tts" not in m.id]
        fallback_models = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        MODEL_GROQ_LIST = []
        for prioritas in PRIORITAS_MODEL:
            if prioritas in semua_model:
                MODEL_GROQ_LIST.append(prioritas)
                semua_model.remove(prioritas)
        MODEL_GROQ_LIST.extend(semua_model)
        if not MODEL_GROQ_LIST:
            MODEL_GROQ_LIST = fallback_models
        logger.info(f"✅ {len(MODEL_GROQ_LIST)} model Groq siap")
        logger.info(f"🥇 Model utama: {MODEL_GROQ_LIST[0]}")
    except Exception as e:
        logger.warning(f"Gagal ambil model Groq: {e}")
        MODEL_GROQ_LIST = ["openai/gpt-oss-20b"]

async def analisis_gym_noob(umur, berat, tinggi):
    bmi = hitung_bmi(berat, tinggi); kategori = kategori_bmi(bmi)
    system_prompt = "Kamu adalah personal trainer berpengalaman yang ramah. Klien kamu BARU MULAI gym, jelaskan sederhana & gaul. WAJIB pakai bahasa Indonesia (bukan Melayu). JANGAN pakai markdown, tulis teks polos. JANGAN mengulang kata yang sama berkali-kali. Berhenti jika sudah selesai."
    user_prompt = f"Data Klien: {umur}th, {berat}kg, {tinggi}cm, BMI: {bmi} ({kategori}). Kasih panduan: 1. Ringkasan kondisi. 2. Program minggu 1. 3. Tips makan. 4. 3 kesalahan pemula. 5. Motivasi. Max 500 kata."
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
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
    alat_label = {'gym_full': 'Gym lengkap', 'home_dumbbell': 'Rumahan + dumbbell', 'home_barbell': 'Rumahan + barbell', 'bodyweight': 'Bodyweight only'}.get(data.get('alat'), data.get('alat', 'N/A'))
    system_prompt = (
        "Kamu adalah personal trainer elite yang ramah dan dekat sama klien. "
        "Klien kamu sudah berpengalaman, jadi jawabnya detail tapi tetep santai, pake bahasa Indonesia gaul (gw/lu) bukan bahasa resmi atau laporan kantor. "
        "Jangan kaku, jangan kayak makalah, tulis kayak obrolan PT ama klien langsung. "
        "WAJIB pakai bahasa Indonesia (bukan Melayu). JANGAN pakai markdown (bintang, garis bawah, backtick, dll). "
        "JANGAN mengulang kata yang sama berkali-kali. Berhenti jika sudah selesai."
    )
    user_prompt = (
        f"Data Pro: {data.get('umur')}th, {data.get('berat')}kg, {data.get('tinggi')}cm, {gender_label}, "
        f"BMI: {bmi} ({kategori}), Target: {data.get('target')}, Level: {data.get('level')}, "
        f"Pengalaman: {data.get('pengalaman')}th, Frekuensi: {data.get('frekuensi')}x/minggu, Alat: {alat_label}. "
        f"Kasih analisis advanced: 1. Analisis komposisi. 2. Split program. 3. Kalori & makro. "
        f"4. Saran periodization. 5. Weak point. 6. Suplemen. Maksimal 700 kata, tulis santai tapi teknis."
    )
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                model=model_name, temperature=0.5, max_tokens=2000, frequency_penalty=0.5, presence_penalty=0.5
            )
            hasil = response.choices[0].message.content.strip()
            if hasil.strip(): return hasil
        except Exception as e: logger.warning(f"Gagal (gym pro) {model_name}: {e}"); continue
    return None

async def rekomendasi_makanan(sisa_kalori, sisa_protein, sisa_karbo, sisa_lemak, target_user):
    prompt = f"Kamu adalah Chef & Ahli Gizi. Target: {target_user}. Sisa kalori: {sisa_kalori} kcal. Protein kurang: {sisa_protein}g. Kasih 1 resep yang kalorinya < sisa kalori, tinggi protein, bahan lokal. Teks polos + emoji. Max 150 kata."
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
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
    prompt_text = "Analisis foto makanan ini sebagai ahli gizi. Berikan output HANYA format JSON murni dengan key: nama_makanan, estimasi_porsi, kalori, protein, karbo, lemak, gula. Perkirakan gula (dalam gram) secara realistis. Caption: " + caption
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
                model=model_name, temperature=0.2, max_tokens=500, response_format={"type": "json_object"}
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
    prompt_text = f"User mengoreksi analisis makanan sebelumnya. Koreksi: '{koreksi_user}'. Ganti HANYA item makanan yang salah koreksi. Hitung ulang TOTAL kalori, makro, dan gula. Output HANYA format JSON murni: nama_makanan (HARUS TEKS STRING), estimasi_porsi, kalori, protein, karbo, lemak, gula."
    for model_name in MODEL_VISION_LIST:
        try:
            response = await groq_client.chat.completions.create(
                messages=[{"role": "user", "content": prompt_text}],
                model=model_name, temperature=0.2, max_tokens=500, response_format={"type": "json_object"}
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.warning(f"Model Vision {model_name} gagal (koreksi): {e}")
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
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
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
        "Gunakan list (meng menggunakan tanda minus '- ') atau angka (1. 2. 3.) untuk daftar gerakan workout atau makanan. "
        "Berikan jarak (enter dua kali) antar paragraf agar tidak menumpuk. Boleh pakai emoji."
    )
    
    messages = [{"role": "system", "content": system_prompt}] + history + [{"role": "user", "content": pesan_baru}]
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    
    for model_name in model_prioritas:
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
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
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
    model_prioritas = MODEL_GROQ_LIST if MODEL_GROQ_LIST else ["openai/gpt-oss-20b"]
    for model_name in model_prioritas:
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