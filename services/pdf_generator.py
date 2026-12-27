import os
import datetime
import logging
from zoneinfo import ZoneInfo
from fpdf import FPDF
from database.queries import get_all_data_for_export, get_user_profile
from services.timezone import get_user_timezone, now_in_tz

logger = logging.getLogger(__name__)


def _safe_text(val, max_len: int = None) -> str:
    """Bersihkan karakter non-latin1 (misal emoji) agar FPDF tidak crash."""
    txt = str(val if val is not None else "-")
    if max_len is not None and len(txt) > max_len:
        txt = txt[: max_len - 3] + "..."
    return txt.encode("latin-1", "ignore").decode("latin-1").strip() or "-"


def _fmt_num(val, decimals: int = 1) -> str:
    """Format angka rapi (bulatkan desimal, hilangkan .0 jika bulat)."""
    if val is None or val == "":
        return "0"
    try:
        num = round(float(val), decimals)
        if decimals == 0 or num.is_integer():
            return str(int(round(num)))
        return f"{num:.{decimals}f}"
    except (TypeError, ValueError):
        return _safe_text(val)


class PDFLaporan(FPDF):
    def __init__(self, printed_at: str = ""):
        super().__init__()
        self.printed_at = printed_at or datetime.datetime.now(
            ZoneInfo("Asia/Jakarta")
        ).strftime("%d-%m-%Y %H:%M WIB")

    def header(self):
        self.set_font("Arial", "B", 15)
        self.cell(0, 10, "Laporan GymMate", 0, 1, "C")
        self.set_font("Arial", "I", 10)
        self.cell(0, 8, f"Dicetak pada: {self.printed_at}", 0, 1, "C")
        self.ln(5)

    def footer(self):
        self.set_y(-15)
        self.set_font("Arial", "I", 8)
        self.cell(0, 10, f"Halaman {self.page_no()}", 0, 0, "C")


async def buat_laporan_pdf(user_id: str) -> str:
    try:
        # 1. Ambil Data dari Database & Timezone User
        user = await get_user_profile(user_id)
        food_data, water_data, weight_data = await get_all_data_for_export(user_id)

        try:
            tz_info = await get_user_timezone(str(user_id))
            tz_name = tz_info.get("tz_name", "Asia/Jakarta")
            tz_label = tz_info.get("tz_label", "WIB")
            printed_at = f"{now_in_tz(tz_name).strftime('%d-%m-%Y %H:%M')} {tz_label}"
        except Exception:
            printed_at = datetime.datetime.now(ZoneInfo("Asia/Jakarta")).strftime(
                "%d-%m-%Y %H:%M WIB"
            )

        # 2. Setup PDF
        pdf = PDFLaporan(printed_at=printed_at)
        pdf.add_page()
        pdf.set_font("Arial", "", 11)

        # Info User
        nama = _safe_text(user["nama"] if user else "User", 50)
        berat = _fmt_num(user["berat"], 1) if (user and user.get("berat") is not None) else "-"
        tinggi = _fmt_num(user["tinggi"], 1) if (user and user.get("tinggi") is not None) else "-"

        pdf.set_font("Arial", "B", 12)
        pdf.cell(0, 10, f"Profil: {nama}", 0, 1)
        pdf.set_font("Arial", "", 11)
        pdf.cell(0, 8, f"Berat Badan: {berat} kg | Tinggi Badan: {tinggi} cm", 0, 1)
        pdf.ln(5)

        # --- TABEL MAKANAN (Total lebar 190mm = full lebar A4) ---
        pdf.set_font("Arial", "B", 12)
        pdf.cell(0, 10, "1. Riwayat Makanan", 0, 1)
        pdf.set_font("Arial", "B", 9)

        pdf.cell(25, 8, "Tanggal", 1, 0, "C")
        pdf.cell(75, 8, "Nama Makanan", 1, 0, "C")
        pdf.cell(30, 8, "Porsi", 1, 0, "C")
        pdf.cell(30, 8, "Kalori", 1, 0, "C")
        pdf.cell(30, 8, "Gula (g)", 1, 1, "C")

        pdf.set_font("Arial", "", 8)
        if not food_data:
            pdf.cell(190, 8, "Belum ada data makanan.", 1, 1, "C")
        else:
            for row in food_data[:20]:  # Batasi 20 data terakhir biar gak kepanjangan
                pdf.cell(25, 8, _safe_text(row["tanggal"], 12), 1, 0, "C")
                pdf.cell(75, 8, _safe_text(row["nama_makanan"], 42), 1, 0, "L")
                pdf.cell(30, 8, _safe_text(row["estimasi_porsi"], 16), 1, 0, "C")
                pdf.cell(30, 8, f"{_fmt_num(row['kalori'], 0)} kkal", 1, 0, "C")
                pdf.cell(30, 8, f"{_fmt_num(row['gula'], 1)} g", 1, 1, "C")
        pdf.ln(5)

        # --- TABEL AIR ---
        pdf.set_font("Arial", "B", 12)
        pdf.cell(0, 10, "2. Riwayat Air Minum", 0, 1)
        pdf.set_font("Arial", "B", 9)

        pdf.cell(45, 8, "Tanggal", 1, 0, "C")
        pdf.cell(45, 8, "Jumlah (ml)", 1, 1, "C")

        pdf.set_font("Arial", "", 9)
        if not water_data:
            pdf.cell(90, 8, "Belum ada data air minum.", 1, 1, "C")
        else:
            for row in water_data[:20]:
                pdf.cell(45, 8, _safe_text(row["tanggal"], 12), 1, 0, "C")
                pdf.cell(45, 8, f"{_fmt_num(row['ml'], 0)} ml", 1, 1, "C")
        pdf.ln(5)

        # --- TABEL BERAT BADAN ---
        pdf.set_font("Arial", "B", 12)
        pdf.cell(0, 10, "3. Riwayat Berat Badan", 0, 1)
        pdf.set_font("Arial", "B", 9)

        pdf.cell(45, 8, "Tanggal", 1, 0, "C")
        pdf.cell(45, 8, "Berat (kg)", 1, 1, "C")

        pdf.set_font("Arial", "", 9)
        if not weight_data:
            pdf.cell(90, 8, "Belum ada data berat badan.", 1, 1, "C")
        else:
            for row in weight_data[:20]:
                pdf.cell(45, 8, _safe_text(row["tanggal"], 12), 1, 0, "C")
                pdf.cell(45, 8, f"{_fmt_num(row['berat'], 1)} kg", 1, 1, "C")

        # 3. Simpan File
        filename = f"laporan_gymmate_{user_id}.pdf"
        filepath = os.path.join(os.getcwd(), filename)
        pdf.output(filepath)

        return filepath

    except Exception as e:
        logger.error(f"Error buat laporan PDF: {e}")
        raise e