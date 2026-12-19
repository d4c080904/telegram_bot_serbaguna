import io
import logging
import cv2
import numpy as np
import httpx
from PIL import Image

logger = logging.getLogger(__name__)

# --- Decoder utama: zxing-cpp ---
try:
    import zxingcpp
    _HAS_ZXING = True
except Exception as e:
    _HAS_ZXING = False
    logger.warning(f"zxingcpp tidak tersedia: {e}")

# --- Decoder cadangan: pyzbar ---
try:
    from pyzbar.pyzbar import decode as pyzbar_decode
    _HAS_PYZBAR = True
except Exception as e:
    _HAS_PYZBAR = False
    logger.warning(f"pyzbar tidak tersedia: {e}")


def _decode_zxing(pil_img: Image.Image) -> str:
    if not _HAS_ZXING:
        return ""
    try:
        results = zxingcpp.read_barcodes(pil_img)
        for r in results:
            text = getattr(r, "text", None)
            if text and str(text).strip():
                return str(text).strip()
    except Exception as e:
        logger.debug(f"zxingcpp decode error: {e}")
    return ""


def _decode_pyzbar(pil_img: Image.Image) -> str:
    if not _HAS_PYZBAR:
        return ""
    try:
        results = pyzbar_decode(pil_img)
        for r in results:
            data = getattr(r, "data", None)
            if data:
                text = data.decode("utf-8", errors="ignore").strip()
                if text:
                    return text
    except Exception as e:
        logger.debug(f"pyzbar decode error: {e}")
    return ""


def _decode_opencv_multi(image_bytes: bytes) -> str:
    """Fallback OpenCV BarcodeDetector dengan beberapa preprocessing."""
    try:
        np_arr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None:
            return ""

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        variants = [gray]

        for scale in (1.5, 2.0, 3.0):
            resized = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            variants.append(resized)

            _, thresh = cv2.threshold(resized, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            variants.append(thresh)

            adapt = cv2.adaptiveThreshold(
                resized, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 5
            )
            variants.append(adapt)

        # Tambahin quiet zone putih di tiap varian
        final_variants = []
        for v in variants:
            bordered = cv2.copyMakeBorder(v, 50, 50, 50, 50, cv2.BORDER_CONSTANT, value=255)
            final_variants.append(bordered)

        detector = cv2.barcode.BarcodeDetector()
        for v in final_variants:
            try:
                retval, decoded_info, decoded_type, points = detector.detectAndDecode(v)
                if retval and decoded_info:
                    for item in decoded_info:
                        if item and str(item).strip():
                            return str(item).strip()
            except Exception as e:
                logger.debug(f"OpenCV variant decode error: {e}")
                continue
    except Exception as e:
        logger.debug(f"OpenCV preprocessing error: {e}")
    return ""


def decode_barcode(image_bytes: bytes) -> str:
    """
    Decode barcode dari bytes gambar.
    Return string barcode kalau berhasil, None kalau gagal.
    """
    if not image_bytes:
        return None

    try:
        pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        w, h = pil_img.size

        # Siapkan beberapa varian: asli, grayscale, upscale kalau kecil, border putih
        variants = [pil_img, pil_img.convert("L")]

        if max(w, h) < 1200:
            up = pil_img.resize((w * 2, h * 2), Image.LANCZOS)
            variants.append(up)
            variants.append(up.convert("L"))

        bordered_variants = []
        for v in variants:
            vw, vh = v.size
            mode = v.mode
            bg_color = (255, 255, 255) if mode == "RGB" else 255
            bordered = Image.new(mode, (vw + 80, vh + 80), bg_color)
            bordered.paste(v, (40, 40))
            bordered_variants.append(bordered)

        all_variants = variants + bordered_variants

        # 1. zxing-cpp
        for v in all_variants:
            hasil = _decode_zxing(v)
            if hasil:
                logger.info(f"Barcode terdeteksi (zxingcpp): {hasil}")
                return hasil

        # 2. pyzbar
        for v in all_variants:
            hasil = _decode_pyzbar(v)
            if hasil:
                logger.info(f"Barcode terdeteksi (pyzbar): {hasil}")
                return hasil

    except Exception as e:
        logger.debug(f"PIL decode pipeline error: {e}")

    # 3. OpenCV fallback
    hasil_cv = _decode_opencv_multi(image_bytes)
    if hasil_cv:
        logger.info(f"Barcode terdeteksi (OpenCV): {hasil_cv}")
        return hasil_cv

    return None


async def get_product_from_openfoodfacts(barcode: str) -> dict:
    """
    Ambil data produk dari OpenFoodFacts API v2.
    Return dict dengan key: nama, kategori, kalori, protein, karbo, lemak, gula.
    Return None kalau produk gak ditemukan.
    """
    url = f"https://world.openfoodfacts.org/api/v2/product/{barcode}.json"
    headers = {
        "User-Agent": "GymBotAI/1.0 (https://github.com/d4c080904/telegram_bot_serbaguna)"
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            response = await client.get(url, headers=headers)
            if response.status_code != 200:
                logger.warning(f"OpenFoodFacts HTTP {response.status_code} untuk {barcode}")
                return None

            data = response.json()
            if data.get("status") != 1 or "product" not in data:
                logger.info(f"Produk {barcode} gak ditemukan di OpenFoodFacts")
                return None

            product = data.get("product", {}) or {}
            nutriments = product.get("nutriments", {}) or {}

            nama = (
                product.get("product_name_id")
                or product.get("product_name")
                or product.get("generic_name_id")
                or product.get("generic_name")
                or f"Produk {barcode}"
            )

            raw_cat = product.get("categories", "Makanan/Minuman Olahan")
            kategori = (
                raw_cat.split(",")[0].strip().capitalize()
                if raw_cat
                else "Makanan/Minuman Olahan"
            )

            def _float(val, default=0.0):
                try:
                    if val is None:
                        return default
                    return float(val)
                except Exception:
                    return default

            # Kalori: prioritas energy-kcal_100g, fallback energy_100g (kJ) / 4.184
            kalori = 0.0
            if nutriments.get("energy-kcal_100g") is not None:
                kalori = _float(nutriments.get("energy-kcal_100g"))
            elif nutriments.get("energy_100g") is not None:
                kalori = _float(nutriments.get("energy_100g")) / 4.184

            protein = _float(nutriments.get("proteins_100g"))
            karbo = _float(nutriments.get("carbohydrates_100g"))
            lemak = _float(nutriments.get("fat_100g"))
            gula = _float(nutriments.get("sugars_100g"))

            return {
                "nama": nama,
                "kategori": kategori,
                "kalori": round(kalori, 1),
                "protein": round(protein, 1),
                "karbo": round(karbo, 1),
                "lemak": round(lemak, 1),
                "gula": round(gula, 1),
            }

        except Exception as e:
            logger.error(f"OpenFoodFacts API error ({barcode}): {e}")
            return None