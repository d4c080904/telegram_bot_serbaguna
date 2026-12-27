import html
import logging
import re
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.queries import get_gym_profile, save_gym_profile
from database.db import get_db
from services.ai import analisis_gym_noob, analisis_gym_pro, get_groq_models
from services.pr_tracker import parse_pr_input, log_exercise_pr, get_user_prs
from utils.helpers import hitung_bmi, kategori_bmi, strip_markdown, md_to_tg_html
from utils.state import set_gym_wizard, get_gym_wizard, clear_gym_wizard
from bot_instance import groq_client

logger = logging.getLogger(__name__)
router = Router()


def _split_long_text(text: str, max_len: int = 3800) -> list[str]:
    """Pecah teks panjang secara rapi per baris agar tidak memotong tengah kata/tag HTML."""
    if len(text) <= max_len:
        return [text]
    chunks = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > max_len and current:
            chunks.append(current.strip())
            current = line
        else:
            current += line
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _format_pr_result(res: dict) -> str:
    ex_safe = html.escape(res["exercise_name"])
    w = f"{res['weight_kg']:g}"
    est = f"{res['est_1rm']:g}"
    vol = f"{res['volume']:,.0f}"

    if res["is_first"]:
        badge = "🆕 <b>PR PERTAMA TERCATAT!</b>"
    elif res["is_weight_pr"] and res["is_1rm_pr"]:
        diff_w = round(res["weight_kg"] - res["prev_max_weight"], 2)
        badge = f"🏆 <b>NEW PR! REKOR BEBAN (+{diff_w:g} kg) &amp; 1RM!</b> 🔥"
    elif res["is_weight_pr"]:
        diff_w = round(res["weight_kg"] - res["prev_max_weight"], 2)
        badge = f"🏆 <b>NEW WEIGHT PR! (+{diff_w:g} kg dari rekor lama)</b> 🔥"
    elif res["is_1rm_pr"]:
        diff_1rm = round(res["est_1rm"] - res["prev_max_1rm"], 1)
        badge = f"🏆 <b>NEW EST. 1RM PR! (+{diff_1rm:g} kg)</b> 🔥"
    else:
        badge = "✅ <b>LATIHAN TERCATAT!</b>"

    prev_line = ""
    if res["prev_last"]:
        pl = res["prev_last"]
        prev_line = f"⏮️ Sesi sebelumnya: <b>{pl['weight_kg']:g} kg</b> ({pl['sets']}x{pl['reps']} | Est. 1RM: {pl['est_1rm']:g} kg)\n"

    return (
        f"{badge}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🏋️ Gerakan: <b>{ex_safe}</b>\n"
        f"⚖️ Beban: <b>{w} kg</b> × <b>{res['sets']} set × {res['reps']} rep</b>\n"
        f"📈 Est. 1RM: <b>{est} kg</b> | Volume: <b>{vol} kg</b>\n"
        f"{prev_line}\n"
        f"💡 <b>Progressive Overload:</b>\n{res['overload_tip']}"
    )


async def tampil_menu_pr(chat_id, user_id, message_id=None, bot=None):
    prs = await get_user_prs(user_id, limit=8)
    teks = (
        "🏆 <b>PR &amp; PROGRESSIVE OVERLOAD TRACKER</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    if not prs:
        teks += (
            "Belum ada rekor beban yang dicatat nih bro.\n\n"
            "Catat beban latihan lu biar bot otomatis deteksi <b>New PR 🏆</b> &amp; kasih target naik beban untuk sesi berikutnya!\n\n"
            "<i>Shortcut cepat:</i> <code>/pr Bench Press 80kg 4x8</code>"
        )
    else:
        teks += "<b>Rekor Terbaik Lu:</b>\n"
        for i, item in enumerate(prs, 1):
            ex_safe = html.escape(str(item["exercise_name"]))
            w = f"{float(item['weight_kg']):g}"
            est = f"{float(item['est_1rm']):g}"
            teks += f"{i}. <b>{ex_safe}</b>: {w}kg ({item['sets']}x{item['reps']}) • 1RM ~{est}kg\n"
        teks += "\n<i>Shortcut cepat:</i> <code>/pr Squat 100kg 5x5</code>"

    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Catat Beban / PR", callback_data="gym_pr_input")
    builder.button(text="📋 Semua Rekor PR", callback_data="gym_pr_list")
    builder.button(text="🔙 Menu Gym", callback_data="menu_gym_mode")
    builder.adjust(2, 1)

    try:
        if message_id:
            await bot.edit_message_text(teks, chat_id=chat_id, message_id=message_id, parse_mode="HTML", reply_markup=builder.as_markup())
        else:
            await bot.send_message(chat_id, teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"tampil_menu_pr error: {e}")


async def tampil_menu_gym(chat_id, user_id, message_id=None, bot=None):
    profil = await get_gym_profile(user_id)

    if profil:
        nama = profil.get('nama') or "Bro"
        data_text = f"{profil.get('umur') or '-'}th, {profil.get('berat') or '-'}kg, {profil.get('tinggi') or '-'}cm"
    else:
        nama = "Bro"
        data_text = "Belum diisi"

    teks = (
        f"💪 <b>ASISTEN GYM PRIBADI</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Halo <b>{nama}</b>!\n"
        f"Data saat ini: {data_text}\n\n"
        "Pilih mode program latihan lu:"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="🆕 Mode Baru Gym", callback_data="gym_noob_start")
    builder.button(text="💪 Mode Pro Gym", callback_data="gym_pro_start")
    builder.button(text="🏆 PR Tracker", callback_data="gym_pr_menu")
    builder.button(text="📊 Profil Saya", callback_data="gym_view_profile")
    builder.button(text="📝 Log Latihan", callback_data="gym_log_info")
    builder.button(text="🔙 Kembali ke MENU UTAMA", callback_data="menu_utama")
    builder.adjust(2, 2, 1, 1)

    try:
        if message_id:
            await bot.edit_message_text(teks, chat_id=chat_id, message_id=message_id, parse_mode="HTML", reply_markup=builder.as_markup())
        else:
            await bot.send_message(chat_id, teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"tampil_menu_gym error: {e}")

@router.callback_query(F.data == "menu_gym_mode")
async def callback_menu_gym_mode(callback: CallbackQuery, state: FSMContext):
    try:
        await state.clear()
        await clear_gym_wizard(str(callback.from_user.id))
        await callback.answer()
        await tampil_menu_gym(callback.message.chat.id, str(callback.from_user.id), callback.message.message_id, callback.bot)
    except Exception as e:
        logger.error(f"[menu_gym_mode] error: {e}")


@router.message(Command("pr"))
async def cmd_pr(message: Message):
    try:
        user_id = str(message.from_user.id)
        teks_arg = message.text.replace("/pr", "", 1).strip()
        if not teks_arg:
            await tampil_menu_pr(message.chat.id, user_id, bot=message.bot)
            return

        parsed = parse_pr_input(teks_arg)
        if not parsed:
            await message.reply(
                "❌ Format belum kebaca bro.\n\n"
                "<b>Contoh format:</b>\n"
                "• <code>/pr Bench Press 80kg 4x8</code>\n"
                "• <code>/pr Squat 100 5x5</code>\n"
                "• <code>/pr Deadlift 120kg x 5</code>",
                parse_mode="HTML",
            )
            return

        res = await log_exercise_pr(
            user_id, parsed["exercise_name"], parsed["weight_kg"], parsed["reps"], parsed["sets"]
        )
        if not res:
            await message.reply("❌ Gagal menyimpan PR ke database. Coba lagi ya.")
            return

        builder = InlineKeyboardBuilder()
        builder.button(text="➕ Catat Gerakan Lain", callback_data="gym_pr_input")
        builder.button(text="🏆 Lihat PR Tracker", callback_data="gym_pr_menu")
        builder.adjust(2)
        await message.reply(_format_pr_result(res), parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[cmd_pr] error: {e}")
        await message.reply("❌ Ada error di fitur PR Tracker.")


@router.callback_query(F.data == "gym_pr_menu")
async def callback_gym_pr_menu(callback: CallbackQuery):
    try:
        await callback.answer()
        await clear_gym_wizard(str(callback.from_user.id))
        await tampil_menu_pr(callback.message.chat.id, str(callback.from_user.id), callback.message.message_id, callback.bot)
    except Exception as e:
        logger.error(f"[gym_pr_menu] error: {e}")


@router.callback_query(F.data == "gym_pr_input")
async def callback_gym_pr_input(callback: CallbackQuery):
    try:
        await set_gym_wizard(str(callback.from_user.id), 'pr_log', 'input_pr')
        await callback.answer("🏆 Siap catat beban!")
        teks = (
            "➕ <b>CATAT BEBAN &amp; PR LATIHAN</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Ketik langsung nama gerakan + beban + set/rep:\n\n"
            "📌 <b>Contoh:</b>\n"
            "• <code>Bench Press 80kg 4x8</code>\n"
            "• <code>Squat 100 5x5</code>\n"
            "• <code>Deadlift 120kg x 5</code>\n"
            "• <code>Incline DB Press 32.5kg 3x10</code>\n\n"
            "<i>Ketik /cancel kalau mau batal</i>"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="❌ Batal", callback_data="gym_pr_menu")
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[gym_pr_input] error: {e}")


@router.callback_query(F.data == "gym_pr_list")
async def callback_gym_pr_list(callback: CallbackQuery):
    try:
        await callback.answer()
        user_id = str(callback.from_user.id)
        prs = await get_user_prs(user_id, limit=25)
        if not prs:
            teks = "🏆 <b>SEMUA REKOR PR LU</b>\n━━━━━━━━━━━━━━━━━━━━\n\nBelum ada data PR yang tercatat."
        else:
            teks = "🏆 <b>SEMUA REKOR PR LU</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            for i, item in enumerate(prs, 1):
                ex_safe = html.escape(str(item["exercise_name"]))
                w = f"{float(item['weight_kg']):g}"
                est = f"{float(item['est_1rm']):g}"
                tgl = item["created_at"].strftime("%d/%m") if item.get("created_at") else "-"
                teks += f"{i}. <b>{ex_safe}</b> — <b>{w} kg</b> ({item['sets']}x{item['reps']}) | 1RM ~{est}kg <i>({tgl})</i>\n"

        builder = InlineKeyboardBuilder()
        builder.button(text="➕ Catat Beban / PR", callback_data="gym_pr_input")
        builder.button(text="🔙 PR Tracker", callback_data="gym_pr_menu")
        builder.adjust(2)
        try:
            await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception:
            await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"[gym_pr_list] error: {e}")


async def tampil_profil_gym(chat_id, user_id, message_id=None, bot=None):
    profil = await get_gym_profile(user_id)

    if not profil:
        teks = "⚠️ <b>Lu belum punya profil Gym.</b>\n\nIsi profil dulu di menu awal ya."
        builder = InlineKeyboardBuilder()
        builder.button(text="🔙 Kembali", callback_data="menu_gym_mode")
        try:
            if message_id: await bot.edit_message_text(teks, chat_id=chat_id, message_id=message_id, parse_mode="HTML", reply_markup=builder.as_markup())
            else: await bot.send_message(chat_id, teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception: pass
        return

    bmi = hitung_bmi(profil.get('berat'), profil.get('tinggi'))
    kategori = kategori_bmi(bmi)
    mode_label = "🆕 Baru Gym" if profil.get('mode') == 'noob' else "💪 Pro Gym"

    teks = (
        f"📊 <b>PROFIL GYM LU</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Mode: <b>{mode_label}</b>\n\n"
        f"👤 Umur: <b>{profil.get('umur') or 'N/A'}</b> tahun\n"
        f"⚖️ Berat: <b>{profil.get('berat') or 'N/A'}</b> kg\n"
        f"📏 Tinggi: <b>{profil.get('tinggi') or 'N/A'}</b> cm\n"
        f"📈 BMI: <b>{bmi or 'N/A'}</b> ({kategori})\n"
    )

    if profil.get('mode') == 'pro' or profil.get('target_weight'):
        teks += (
            f"\n🎯 Target Paket: <b>{profil.get('target') or 'N/A'}</b>\n"
            f"⚖️ Target BB: <b>{profil.get('target_weight') or 'Belum diatur'} kg</b>\n"
            f"🎓 Level: <b>{profil.get('level') or 'N/A'}</b>\n"
            f"⏳ Pengalaman: <b>{profil.get('pengalaman') or 'N/A'}</b> tahun\n"
            f"📅 Frekuensi: <b>{profil.get('frekuensi') or 'N/A'}</b>x/minggu\n"
            f"🏋️ Alat: <b>{profil.get('alat') or 'N/A'}</b>\n"
        )

    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Daftar Ulang", callback_data=f"gym_{profil.get('mode')}_start")
    builder.button(text="📝 Log Latihan", callback_data="gym_log_info")
    builder.button(text="🔙 Menu Gym", callback_data="menu_gym_mode")
    builder.adjust(2, 1)

    try:
        if message_id: await bot.edit_message_text(teks, chat_id=chat_id, message_id=message_id, parse_mode="HTML", reply_markup=builder.as_markup())
        else: await bot.send_message(chat_id, teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e: logger.error(f"tampil_profil_gym error: {e}")

@router.message(Command("gym"))
async def handler_gym(message: Message):
    try:
        user_id = str(message.from_user.id)
        teks_perintah = message.text.replace("/gym", "").strip()

        if not teks_perintah:
            await tampil_menu_gym(message.chat.id, user_id, bot=message.bot)
            return

        profil = await get_gym_profile(user_id)
        if not profil:
            await message.reply("⚠️ Lu belum punya profil Gym nih.\n\nBikin dulu dengan ketik /gym (tanpa teks).", parse_mode="HTML")
            return

        async with await get_db() as conn:
            await conn.execute("INSERT INTO gym_logs (user_id, log_teks) VALUES ($1, $2)", user_id, teks_perintah)

        await message.bot.send_chat_action(message.chat.id, 'typing')
        pesan_tunggu = await message.reply("⏳ <i>PT AI lu lagi evaluasi...</i>", parse_mode="HTML")

        mode = profil.get('mode')
        if mode == 'noob':
            system_prompt = (
                f"Kamu adalah asisten gym ramah untuk pemula. "
                f"Klien: umur {profil.get('umur')}th, BB {profil.get('berat')}kg, TB {profil.get('tinggi')}cm. "
                f"Evaluasi laporan latihan/makan dia dengan bahasa sederhana & motivasi. "
                f"JANGAN pakai markdown (** atau * atau `). Tulis teks polos aja."
            )
        else:
            system_prompt = (
                f"Kamu adalah personal trainer elite untuk klien berpengalaman. "
                f"Klien: umur {profil.get('umur')}th, BB {profil.get('berat')}kg, TB {profil.get('tinggi')}cm, "
                f"target {profil.get('target')}, level {profil.get('level')}, "
                f"frekuensi {profil.get('frekuensi')}x/minggu, alat {profil.get('alat')}. "
                f"Evaluasi laporan dia dengan detail teknis. "
                f"JANGAN pakai markdown (** atau * atau `). Tulis teks polos aja."
            )

        hasil = None
        for model_name in get_groq_models():
            try:
                response = await groq_client.chat.completions.create(
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": teks_perintah}
                    ],
                    model=model_name,
                    temperature=0.7,
                    max_tokens=1024,
                    frequency_penalty=0.5,
                    presence_penalty=0.5
                )
                hasil = response.choices[0].message.content.strip()
                if hasil.strip(): break
            except Exception as e:
                logger.warning(f"Model {model_name} gagal (gym log): {e}")
                continue
            if not hasil.strip():
                logger.warning(f"Model {model_name} balikin konten kosong (gym log)")
                continue

        if hasil and hasil.strip():
            try: await pesan_tunggu.edit_text(md_to_tg_html(hasil), parse_mode="HTML")
            except Exception: await pesan_tunggu.edit_text(strip_markdown(hasil))
        else:
            logger.warning("Semua model Groq balikin konten kosong untuk /gym log, coba prompt fallback")
            try:
                response = await groq_client.chat.completions.create(
                    messages=[
                        {"role": "system", "content": "Kamu adalah personal trainer. Evaluasi laporan latihan user dengan bahasa Indonesia gaul. Tulis teks polos tanpa markdown."},
                        {"role": "user", "content": f"Laporan latihan: {teks_perintah}"}
                    ],
                    model="openai/gpt-oss-20b",
                    temperature=0.7,
                    max_tokens=1024
                )
                fallback = response.choices[0].message.content.strip()
                if fallback and fallback.strip():
                    try: await pesan_tunggu.edit_text(md_to_tg_html(fallback), parse_mode="HTML")
                    except Exception: await pesan_tunggu.edit_text(strip_markdown(fallback))
                else:
                    await pesan_tunggu.edit_text("❌ Semua model AI lagi lemot/kosong. Coba lagi bentar ya.")
            except Exception as e:
                logger.error(f"Fallback model gagal: {e}")
                await pesan_tunggu.edit_text("❌ Semua model AI lagi lemot/kosong. Coba lagi bentar ya.")

    except Exception as e:
        logger.error(f"[gym] error: {e}")
        try: await message.reply("❌ Ada error di fitur gym. Coba lagi nanti.")
        except Exception: pass

async def proses_gym_wizard(message: Message, wizard: dict):
    user_id = str(message.from_user.id)
    teks = message.text.strip()
    mode = (wizard.get('data') or {}).get('mode') or wizard.get('mode')

    if mode == 'pr_log':
        parsed = parse_pr_input(teks)
        if not parsed:
            await message.reply(
                "❌ Format beban belum kebaca bro.\n\n"
                "Coba ketik kayak gini:\n"
                "• <code>Bench Press 80kg 4x8</code>\n"
                "• <code>Squat 100 5x5</code>\n"
                "• <code>Deadlift 120kg x 5</code>\n\n"
                "<i>Atau ketik /cancel untuk batal.</i>",
                parse_mode="HTML",
            )
            return

        await clear_gym_wizard(user_id)
        res = await log_exercise_pr(
            user_id, parsed["exercise_name"], parsed["weight_kg"], parsed["reps"], parsed["sets"]
        )
        if not res:
            await message.reply("❌ Gagal menyimpan PR ke database. Coba lagi ya.")
            return

        builder = InlineKeyboardBuilder()
        builder.button(text="➕ Catat Gerakan Lain", callback_data="gym_pr_input")
        builder.button(text="🏆 Lihat PR Tracker", callback_data="gym_pr_menu")
        builder.adjust(2)
        await message.reply(_format_pr_result(res), parse_mode="HTML", reply_markup=builder.as_markup())
        return

    if mode == 'pro':
        parts = [p.strip().lower() for p in teks.split('|')]
        if len(parts) != 5:
            await message.reply(
                "❌ Format kurang pas bro (harus 5 bagian dipisah tanda <code>|</code>).\n\n"
                "📌 <b>Format:</b>\n<code>target | level | pengalaman | frekuensi | alat</code>\n\n"
                "📌 <b>Contoh:</b>\n<code>bulking | advanced | 3 | 5 | gym_full</code>",
                parse_mode="HTML",
            )
            return

        raw_target, raw_level, raw_exp, raw_freq, raw_alat = parts

        peta_target = {
            'bulking': 'bulking', 'bulk': 'bulking', 'naik': 'bulking', 'massa': 'bulking', 'otot': 'bulking',
            'cutting': 'cutting', 'cut': 'cutting', 'diet': 'cutting', 'turun': 'cutting', 'kurus': 'cutting', 'fatloss': 'cutting', 'fat_loss': 'cutting',
            'recomp': 'recomp', 'rekomposisi': 'recomp', 'maintain': 'recomp', 'maintenance': 'recomp', 'body_recomp': 'recomp',
            'strength': 'strength', 'kuat': 'strength', 'kekuatan': 'strength', 'powerlifting': 'strength', 'power': 'strength',
        }
        peta_level = {
            'beginner': 'beginner', 'pemula': 'beginner', 'noob': 'beginner', 'baru': 'beginner', 'easy': 'beginner', 'mudah': 'beginner', 'dasar': 'beginner',
            'intermediate': 'intermediate', 'menengah': 'intermediate', 'medium': 'intermediate', 'sedang': 'intermediate', 'normal': 'intermediate',
            'advanced': 'advanced', 'advance': 'advanced', 'pro': 'advanced', 'hard': 'advanced', 'sulit': 'advanced', 'berat': 'advanced', 'expert': 'advanced', 'lanjut': 'advanced', 'senior': 'advanced', 'veteran': 'advanced',
        }

        target = peta_target.get(raw_target.replace(' ', '_'))
        level = peta_level.get(raw_level.replace(' ', '_'))

        if not target:
            await message.reply(
                f"❌ Target <code>{raw_target}</code> belum dikenali.\n"
                "Pilih salah satu: <b>bulking</b>, <b>cutting</b>, <b>recomp</b>, atau <b>strength</b>.",
                parse_mode="HTML",
            )
            return

        if not level:
            await message.reply(
                f"❌ Level <code>{raw_level}</code> belum dikenali.\n"
                "Pilih salah satu: <b>beginner</b> (pemula), <b>intermediate</b> (menengah), atau <b>advanced</b> (pro/hard).",
                parse_mode="HTML",
            )
            return

        exp_match = re.search(r'\d+', raw_exp)
        freq_match = re.search(r'\d+', raw_freq)
        if not exp_match or not freq_match:
            await message.reply("❌ Pengalaman (tahun) dan Frekuensi (hari/minggu) harus berupa angka ya bro. Contoh: <code>3 | 5</code>", parse_mode="HTML")
            return

        pengalaman = int(exp_match.group())
        frekuensi = int(freq_match.group())
        if frekuensi < 1 or frekuensi > 7:
            await message.reply("❌ Frekuensi latihan harus antara <b>1 sampai 7</b> hari per minggu ya bro.", parse_mode="HTML")
            return

        alat_lower = (raw_alat or 'gym_full').lower().replace('-', '_').replace(' ', '_')
        peta_alat = {
            'gym_full': 'gym_full', 'gym': 'gym_full', 'full_gym': 'gym_full', 'komersial': 'gym_full', 'lengkap': 'gym_full',
            'dumbbell': 'home_dumbbell', 'dumbell': 'home_dumbbell', 'dumbble': 'home_dumbbell', 'db': 'home_dumbbell',
            'dummbel': 'home_dumbbell', 'dummy': 'home_dumbbell',
            'home_dumbbell': 'home_dumbbell', 'dumbbell_barbell': 'home_dumbbell',
            'barbell': 'home_barbell', 'barbel': 'home_barbell', 'home_barbell': 'home_barbell',
            'bodyweight': 'bodyweight', 'body_weight': 'bodyweight', 'homeworkout': 'bodyweight',
            'home_workout': 'bodyweight', 'home': 'bodyweight', 'rumah': 'bodyweight', 'rumahan': 'bodyweight',
            'calisthenics': 'bodyweight', 'kalistenik': 'bodyweight', 'tanpa_alat': 'bodyweight',
            'resistance_band': 'resistance_band', 'band': 'resistance_band',
        }
        alat = peta_alat.get(alat_lower, raw_alat or 'gym_full')

        data_pro = {'mode': 'pro', 'target': target, 'level': level, 'pengalaman': pengalaman, 'frekuensi': frekuensi, 'alat': alat}
        await save_gym_profile(user_id, data_pro)
        await clear_gym_wizard(user_id)

        profil = await get_gym_profile(user_id)
        if not profil:
            await message.reply("❌ Gagal ambil data profil.")
            return

        await message.reply("✅ Data program Pro disimpan!\n\n⏳ <i>PT AI lagi nyiapin blueprint latihan lengkap buat lu...</i>", parse_mode="HTML")
        await message.bot.send_chat_action(message.chat.id, 'typing')

        data_pro.update({'umur': profil.get('umur'), 'berat': profil.get('berat'), 'tinggi': profil.get('tinggi'), 'jenis_kelamin': profil.get('jenis_kelamin')})
        hasil = await analisis_gym_pro(data_pro)

        if hasil and hasil.strip():
            for chunk in _split_long_text(hasil, max_len=3800):
                try:
                    await message.answer(md_to_tg_html(chunk), parse_mode="HTML")
                except Exception:
                    await message.answer(strip_markdown(chunk))
        else:
            await message.answer("❌ AI-nya lagi error. Coba lagi nanti ya.")

        builder = InlineKeyboardBuilder()
        builder.button(text="🏆 PR Tracker", callback_data="gym_pr_menu")
        builder.button(text="📝 Log Latihan", callback_data="gym_log_info")
        builder.button(text="📊 Profil Saya", callback_data="gym_view_profile")
        builder.button(text="🔙 Menu Gym", callback_data="menu_gym_mode")
        builder.adjust(2, 2)
        await message.answer("👇 Selanjutnya lu bisa:", reply_markup=builder.as_markup())
        return

@router.callback_query(F.data == "menu_gym")
async def callback_menu_gym(callback: CallbackQuery):
    try:
        await callback.answer()
        await clear_gym_wizard(str(callback.from_user.id))
        await tampil_menu_gym(callback.message.chat.id, str(callback.from_user.id), callback.message.message_id, callback.bot)
    except Exception as e: logger.error(f"[menu_gym] error: {e}")

@router.callback_query(F.data == "gym_noob_start")
async def callback_gym_noob_start(callback: CallbackQuery):
    try:
        user_id = str(callback.from_user.id)
        await callback.answer("⏳ Nyiapin panduan...")

        profil = await get_gym_profile(user_id)
        if not profil:
            await callback.message.answer("⚠️ Lu belum isi profil di awal. Ketik /start dulu ya.")
            return

        await save_gym_profile(user_id, {'mode': 'noob', 'target': 'recomp'})

        await callback.message.edit_text("⏳ <i>AI lagi nyiapin panduan buat lu...</i>", parse_mode="HTML")
        await callback.bot.send_chat_action(callback.message.chat.id, 'typing')

        hasil = await analisis_gym_noob(profil.get('umur'), profil.get('berat'), profil.get('tinggi'))

        if hasil and hasil.strip():
            try: await callback.message.answer(md_to_tg_html(hasil), parse_mode="HTML")
            except Exception: await callback.message.answer(strip_markdown(hasil))
        else:
            await callback.message.answer("❌ AI error. Coba lagi.")

        builder = InlineKeyboardBuilder()
        builder.button(text="🏆 PR Tracker", callback_data="gym_pr_menu")
        builder.button(text="📝 Log Latihan", callback_data="gym_log_info")
        builder.button(text="📊 Profil Saya", callback_data="gym_view_profile")
        builder.button(text="🔙 Menu Gym", callback_data="menu_gym_mode")
        builder.adjust(2, 2)
        await callback.message.answer("👇 Selanjutnya lu bisa:", reply_markup=builder.as_markup())

    except Exception as e: logger.error(f"[gym_noob] error: {e}")

@router.callback_query(F.data == "gym_pro_start")
async def callback_gym_pro_start(callback: CallbackQuery):
    try:
        await set_gym_wizard(str(callback.from_user.id), 'pro', 'input_data')
        await callback.answer("💪 Mode Pro Gym!")
        teks = (
            "💪 <b>MODE PRO GYM</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Kirim data program lu dalam 1 baris:\n"
            "<code>target | level | pengalaman | frekuensi | alat</code>\n\n"
            "📋 <b>Pilihan yang bisa dipakai:</b>\n"
            "• <b>target</b>: bulking / cutting / recomp / strength\n"
            "• <b>level</b>: beginner / intermediate / advanced (pro/hard)\n"
            "• <b>pengalaman</b>: angka tahun (misal <code>3</code>)\n"
            "• <b>frekuensi</b>: 1–7 hari/minggu (misal <code>5</code>)\n"
            "• <b>alat</b>: gym_full / dumbbell / barbell / homeworkout / band\n\n"
            "📌 <b>Contoh:</b>\n"
            "<code>bulking | advanced | 3 | 5 | gym_full</code>\n"
            "<code>cutting | hard | 2 | 4 | homeworkout</code>\n\n"
            "Gass kirim datanya! 👇\n"
            "<i>Ketik /cancel kalau mau batal</i>"
        )
        try: await callback.message.edit_text(teks, parse_mode="HTML")
        except Exception: await callback.message.answer(teks, parse_mode="HTML")
    except Exception as e: logger.error(f"[gym_pro] error: {e}")

@router.callback_query(F.data == "gym_view_profile")
async def callback_gym_view_profile(callback: CallbackQuery):
    try:
        await callback.answer()
        await tampil_profil_gym(callback.message.chat.id, str(callback.from_user.id), callback.message.message_id, callback.bot)
    except Exception as e: logger.error(f"[gym_view_profile] error: {e}")

@router.callback_query(F.data == "gym_log_info")
async def callback_gym_log_info(callback: CallbackQuery):
    try:
        await callback.answer()
        teks = (
            "📝 <b>LOG LATIHAN &amp; MAKAN</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Kirim laporan lu dengan ketik:\n\n"
            "<code>/gym [laporan]</code>\n\n"
            "<b>Contoh:</b>\n"
            "<code>/gym hari ini latihan dada, bench 60kg 4x10</code>\n\n"
            "AI bakal evaluasi &amp; kasih saran sesuai profil lu. 🔥"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="🔙 Menu Gym", callback_data="menu_gym_mode")
        try: await callback.message.edit_text(teks, parse_mode="HTML", reply_markup=builder.as_markup())
        except Exception: await callback.message.answer(teks, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e: logger.error(f"[gym_log_info] error: {e}")