import re
import html as html_lib

def strip_markdown(text):
    if not text: return text
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'__(.+?)__', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'\*(.+?)\*', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'(?<!\w)_(.+?)_(?!\w)', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'`(.+?)`', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'```(.+?)```', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
    return text

# ==========================================
# --- BARU: Convert Markdown → Telegram HTML ---
# ==========================================
def md_to_tg_html(text):
    """
    Konversi Markdown (yang AI suka output) ke Telegram-safe HTML.
    
    Handles:
    - **bold** / __bold__ → <b>bold</b>
    - *italic* / _italic_ → <i>italic</i>
    - `code` → <code>code</code>
    - ```block``` → <pre>block</pre>
    - ### Heading → <b>Heading</b>
    - ~~strike~~ → <s>strike</s>
    - [text](url) → <a href="url">text</a>
    - List items (- item, * item, + item) → • item
    
    Aman dari XSS karena HTML entities di-escape dulu.
    """
    if not text:
        return text
    
    # 1. Escape HTML entities dulu (so <script> jadi &lt;script&gt;)
    text = html_lib.escape(str(text), quote=False)
    
    # 2. Code blocks (multiline) — sebelum bold/italic biar gak nested aneh
    text = re.sub(r'```(?:\w+)?\n?(.+?)```', r'<pre>\1</pre>', text, flags=re.DOTALL)
    
    # 3. Inline code
    text = re.sub(r'`([^`]+?)`', r'<code>\1</code>', text)
    
    # 4. List items di awal baris → bullet •
    #    Match: - item, * item, + item (di awal baris)
    text = re.sub(r'^[\*\-+]\s+', '• ', text, flags=re.MULTILINE)
    
    # 5. Headings (###, ##, #) → bold (Telegram gak punya tag heading)
    text = re.sub(r'^#{1,6}\s+(.+)$', r'<b>\1</b>', text, flags=re.MULTILINE)
    
    # 6. Bold: **text** dan __text__
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text, flags=re.DOTALL)
    text = re.sub(r'__(.+?)__', r'<b>\1</b>', text, flags=re.DOTALL)
    
    # 7. Italic: *text* dan _text_ (negative lookbehind biar gak bentrok dgn bold yg udah diganti)
    text = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', text, flags=re.DOTALL)
    text = re.sub(r'(?<!_)_(?!_)(.+?)(?<!_)_(?!_)', r'<i>\1</i>', text, flags=re.DOTALL)
    
    # 8. Strikethrough: ~~text~~
    text = re.sub(r'~~(.+?)~~', r'<s>\1</s>', text, flags=re.DOTALL)
    
    # 9. Links: [text](url) — URL safe karena udah di-escape
    text = re.sub(r'\[([^\]]+)\]\((https?://[^\s\)]+)\)', r'<a href="\2">\1</a>', text)
    
    return text


def buat_caption(judul, ikon="🎥", status="Sukses didownload!"):
    judul = html_lib.escape((judul or "Tanpa judul").strip()[:200])
    return f"{ikon} <b>{judul}</b>\n\n✅ <i>{html_lib.escape(status)}</i>"

def ambil_url_pertama(teks):
    hasil = re.findall(r'https?://[^\s]+', teks)
    return hasil[0] if hasil else None

def ambil_shortcode(url):
    m = re.search(r'instagram\.com/(?:[^/?#]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)', url)
    return m.group(1) if m else None

def hitung_bmi(berat, tinggi):
    try:
        tinggi_m = float(tinggi) / 100
        return round(float(berat) / (tinggi_m ** 2), 1)
    except Exception: return None

def kategori_bmi(bmi):
    if bmi is None: return "N/A"
    if bmi < 18.5: return "Kurus"
    elif bmi < 25: return "Normal"
    elif bmi < 30: return "Overweight"
    else: return "Obesitas"

def hitung_bmr_tdee(umur, berat, tinggi, jenis_kelamin, target, frekuensi_latihan):
    try:
        if jenis_kelamin == 'L':
            bmr = (10 * float(berat)) + (6.25 * float(tinggi)) - (5 * int(umur)) + 5
        else:
            bmr = (10 * float(berat)) + (6.25 * float(tinggi)) - (5 * int(umur)) - 161
        
        if frekuensi_latihan <= 1: multiplier = 1.2
        elif frekuensi_latihan <= 3: multiplier = 1.375
        elif frekuensi_latihan <= 5: multiplier = 1.55
        else: multiplier = 1.725
        
        tdee = bmr * multiplier
        
        if target == 'cutting': batas_kalori = tdee - 500
        elif target == 'bulking': batas_kalori = tdee + 500
        else: batas_kalori = tdee
            
        return int(batas_kalori)
    except Exception: return 2000