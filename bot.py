"""
Biznes Himoyachi: AI yurist + soliq maslahatchi Telegram boti.

1) Shartnomani tekshirish: PDF, Word yoki shartnoma rasmi (kamera bilan olingan surat) yuboriladi.
   Rasmdagi matn OCR orqali o'qiladi. Bot xavfli bandlarni shartnoma matnidan iqtibos bilan,
   oddiy tilda tushuntiradi va o'zgartirish takliflarini beradi.
   Yuborilgan fayl tahlildan keyin chatdan o'chiriladi, diskka hech qachon saqlanmaydi.
2) Soliq va jarimalar: savollarga rules/soliq.json dagi qoidalarga tayanib javob beradi.

Buyruqlar: /start, /help, /limit
Kunlik limit: har bir foydalanuvchi kuniga DAILY_LIMIT ta so'rov yubora oladi.

Eslatma: OCR uchun OPENAI_MODEL rasmni qabul qiladigan model bo'lishi kerak (masalan openai/gpt-4o-mini).
"""

import asyncio
import base64
import html
import io
import json
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from docx import Document
from dotenv import load_dotenv
from openai import AsyncOpenAI
from pypdf import PdfReader
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT", "5"))

MAX_FILE_MB = 10
MAX_TEXT_CHARS = 30000
TELEGRAM_MSG_LIMIT = 4000

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(BASE_DIR, "rules", "soliq.json")
USAGE_PATH = os.path.join(BASE_DIR, "data", "usage.json")
TZ = ZoneInfo("Asia/Tashkent")

IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

RISK_ICON = {"yuqori": "🔴", "o'rta": "🟡", "past": "🟢"}
RISK_LABEL = {"yuqori": "YUQORI", "o'rta": "O'RTA", "past": "PAST"}

DISCLAIMER = (
    "⚠️ Bu AI tahlili yuridik yoki moliyaviy maslahat emas. "
    "Muhim qarorlar va rasmiy hujjatlar uchun mutaxassisga murojaat qiling."
)

PRIVACY_NOTE = (
    "🔒 Yuborilgan fayl chatdan o'chirildi. Bot faylni diskka saqlamaydi, "
    "tahlil uchun faqat xotirada ishlatadi."
)

OCR_PROMPT = (
    "Bu rasm shartnoma hujjatining fotosurati. Undagi barcha matnni so'zma-so'z, "
    "o'zgartirmasdan ko'chir. Band raqamlarini ham saqla. Hech narsa qo'shma va izoh yozma. "
    "Matn o'qilmasa, faqat O'QIB_BO'LMADI deb yoz."
)

HELP_TEXT = (
    "ℹ️ <b>Biznes Himoyachi</b> bilan qanday ishlash:\n\n"
    "📄 <b>Shartnomani tekshirish</b>: PDF yoki Word faylni yuboring, yoki shartnomaning "
    "kamera bilan olingan suratini yuboring. Bot xavfli bandlarni shartnoma matnidan iqtibos "
    "bilan, oddiy tilda tushuntiradi.\n\n"
    "🧾 <b>Soliq va jarimalar</b>: menyudan tanlab, savolingizni yozing. Masalan: "
    "\"Yakka tadbirkor uchun QQS hisoboti qachon topshiriladi?\"\n\n"
    "Buyruqlar:\n"
    "/start: menyuni ochish\n"
    "/help: shu yordam matni\n"
    "/limit: bugun qolgan limit\n\n"
    f"Kuniga {DAILY_LIMIT} ta so'rov bepul. Xatolik bo'lsa, so'rov limitdan ayrilmaydi.\n\n"
    f"🔒 {html.escape(PRIVACY_NOTE, quote=False)}\n\n"
    f"<i>{html.escape(DISCLAIMER, quote=False)}</i>"
)

ai = AsyncOpenAI(api_key=OPENAI_API_KEY)

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger("yurist-bot")


# ---------- Kunlik limit ----------

def _load_usage() -> dict:
    try:
        with open(USAGE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_usage(data: dict) -> None:
    os.makedirs(os.path.dirname(USAGE_PATH), exist_ok=True)
    with open(USAGE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def remaining(user_id: int) -> int:
    used = _load_usage().get(str(user_id), {}).get(_today(), 0)
    return max(0, DAILY_LIMIT - used)


def consume(user_id: int) -> bool:
    """Limitdan bitta so'rov ayiradi. Limit tugagan bo'lsa False qaytaradi."""
    data = _load_usage()
    today = _today()
    used = data.get(str(user_id), {}).get(today, 0)
    if used >= DAILY_LIMIT:
        return False
    data[str(user_id)] = {today: used + 1}
    _save_usage(data)
    return True


def refund(user_id: int) -> None:
    """Xatolik bo'lsa, ishlatilmagan so'rovni qaytaradi."""
    data = _load_usage()
    today = _today()
    used = data.get(str(user_id), {}).get(today, 0)
    if used > 0:
        data[str(user_id)] = {today: used - 1}
        _save_usage(data)


def limit_text(user_id: int) -> str:
    return f"📊 Bugun qolgan limit: {remaining(user_id)}/{DAILY_LIMIT}"


# ---------- Yordamchi funksiyalar ----------

def menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📄 Shartnomani tekshirish", callback_data="mode_contract")],
            [InlineKeyboardButton("🧾 Soliq va jarimalar", callback_data="mode_tax")],
        ]
    )


def load_rules() -> dict:
    with open(RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


def esc(value) -> str:
    return html.escape(str(value or ""), quote=False)


def trim(value, n: int = 600) -> str:
    s = str(value or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def as_text(value) -> str:
    if isinstance(value, list):
        return "\n".join(str(x) for x in value)
    return str(value or "")


def norm_level(value) -> str:
    """Model yozgan darajani (o'rta / o’rta / O'RTA) bir xil ko'rinishga keltiradi."""
    s = str(value or "").strip().lower()
    s = s.replace("’", "'").replace("‘", "'").replace("ʻ", "'").replace("`", "'")
    return s


def split_text(text: str, limit: int = TELEGRAM_MSG_LIMIT) -> list[str]:
    """Oddiy matnni Telegram chegarasiga moslab bo'lish."""
    parts, current = [], ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > limit:
            parts.append(current)
            current = ""
        current += line
    if current:
        parts.append(current)
    return parts


async def send_plain(update: Update, text: str) -> None:
    for part in split_text(text):
        await update.message.reply_text(part)


async def send_html_parts(update: Update, parts: list[str]) -> None:
    """HTML qismlarini Telegram limitiga sig'adigan xabarlarga yig'ib yuboradi."""
    buf = ""
    for part in parts:
        if buf and len(buf) + len(part) + 2 > TELEGRAM_MSG_LIMIT:
            await update.message.reply_text(buf, parse_mode=ParseMode.HTML)
            buf = ""
        buf = f"{buf}\n\n{part}" if buf else part
    if buf:
        await update.message.reply_text(buf, parse_mode=ParseMode.HTML)


async def delete_upload(update: Update) -> None:
    """Foydalanuvchi yuborgan fayl xabarini chatdan o'chiradi (tahlildan keyin)."""
    try:
        await update.message.delete()
    except Exception:
        log.info("Yuborilgan xabarni o'chirib bo'lmadi (ruxsat yo'q yoki muddat o'tgan)")


def extract_text(data: bytes, filename: str) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if name.endswith(".docx"):
        doc = Document(io.BytesIO(data))
        return "\n".join(p.text for p in doc.paragraphs)
    raise ValueError("Faqat PDF yoki DOCX fayl qabul qilinadi.")


async def ask_ai(system: str, user: str, max_tokens: int = 1500) -> str:
    response = await ai.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=0.2,
    )
    return response.choices[0].message.content or ""


async def ocr_image(raw: bytes, mime: str) -> str:
    """Shartnoma rasmidan matnni ko'chiradi (vision model orqali)."""
    b64 = base64.b64encode(raw).decode("ascii")
    response = await ai.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": OCR_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"},
                    },
                ],
            }
        ],
        max_tokens=3000,
        temperature=0,
    )
    del b64
    content = response.choices[0].message.content or ""
    log.info("OCR javob uzunligi: %d belgi", len(content))  # matnning o'zi log'ga yozilmaydi
    return content


def parse_json(raw: str) -> dict:
    """Model javobidan JSON ob'ektini ajratib oladi (ba'zi modellar qo'shimcha matn qo'shadi)."""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("Model JSON qaytarmadi")
    return json.loads(match.group(0))


async def animate(status_msg, stage: dict, stop: asyncio.Event) -> None:
    """Xabarni har 3 soniyada yangilab, bot ishlayotganini ko'rsatadi."""
    tick = 0
    while True:
        try:
            await asyncio.wait_for(stop.wait(), timeout=3)
            return
        except asyncio.TimeoutError:
            pass
        tick += 1
        try:
            await status_msg.edit_text(f"{stage['text']}{'.' * (tick % 3 + 1)}")
        except Exception:
            pass


# ---------- Shartnoma tahlili ----------

CONTRACT_SYSTEM = """Sen tajribali yuridik tahlilchisan. Foydalanuvchi kichik biznes shartnomasini yuboradi.
Shartnomani o'zbek tilida tahlil qil va javobni FAQAT quyidagi JSON ko'rinishida qaytar, boshqa matn yozma:

{
  "shartnoma_turi": "ijara, xizmat ko'rsatish, yetkazib berish, mehnat yoki boshqa",
  "umumiy_xulosa": "shartnoma nimaga qaratilgani va kimga foydaliroq ekani, 2-3 gap",
  "xavflar": [
    {
      "band": "band raqami va qisqa nomi, masalan: 3. To'lov tartibi",
      "daraja": "yuqori yoki o'rta yoki past",
      "band_matni": "shartnomadagi shu bandning aynan o'zidan 1-2 gap iqtibos",
      "nima_deyilgan": "shu bandda aytilganini oddiy o'zbek tilida, 2-3 gapda, yuridik atamasiz",
      "nega_xavfli": "tadbirkor uchun aniq oqibat, imkon bo'lsa summa yoki foiz bilan",
      "tavsiya": "aniq o'zgartirish taklifi, masalan: penya 0.1% dan oshmasin"
    }
  ],
  "jarima_xavfi": "penya, kechikish jarimasi, zarar va yashirin xarajatlar, summa yoki foiz bilan",
  "umumiy_tavsiya": "shartnomani imzolashdan oldin qilish kerak bo'lgan 1-3 ish"
}

Qoidalar:
- daraja faqat "yuqori", "o'rta" yoki "past" bo'lsin.
- band_matni shartnoma matnidan aynan olingan bo'lsin. Matnda yo'q narsani yozma.
- nima_deyilgan va nega_xavfli oddiy tilda bo'lsin, tadbirkor tushunsin.
- Ma'lumot yetarli bo'lmasa, buni umumiy_xulosa da ayt.
- Xavf topilmasa, "xavflar" bo'sh ro'yxat bo'lsin."""


async def analyze_contract(text: str) -> dict:
    snippet = text[:MAX_TEXT_CHARS]
    raw = await ask_ai(CONTRACT_SYSTEM, f"Shartnoma matni:\n\n{snippet}", max_tokens=2500)
    return parse_json(raw)


def render_contract(data: dict) -> list[str]:
    """Tahlil natijasini Telegram HTML qismlariga aylantiradi."""
    parts = [f"<b>📄 Shartnoma turi:</b> {esc(data.get('shartnoma_turi', 'Aniqlanmadi'))}"]

    xulosa = as_text(data.get("umumiy_xulosa"))
    if xulosa:
        parts.append(f"<b>📝 Qisqacha:</b>\n{esc(trim(xulosa, 800))}")

    risks = data.get("xavflar") or []
    if risks:
        rows = []
        for i, r in enumerate(risks, 1):
            key = norm_level(r.get("daraja"))
            icon = RISK_ICON.get(key, "⚪")
            label = RISK_LABEL.get(key, "?")
            rows.append(f"{i}. {icon} <b>{label}</b> — {esc(trim(r.get('band', ''), 60))}")
        parts.append("<b>📊 Xavflar jadvali</b>\n" + "\n".join(rows))

        for r in risks:
            key = norm_level(r.get("daraja"))
            icon = RISK_ICON.get(key, "⚪")
            block = [f"{icon} <b>{esc(trim(r.get('band', ''), 150))}</b>"]
            if r.get("band_matni"):
                block.append(f"📖 <b>Shartnomada:</b> <i>{esc(trim(r['band_matni'], 400))}</i>")
            if r.get("nima_deyilgan"):
                block.append(f"🔎 <b>Oddiy tilda:</b> {esc(trim(r['nima_deyilgan'], 500))}")
            nega = r.get("nega_xavfli") or r.get("sabab")
            if nega:
                block.append(f"⚠️ <b>Nega xavfli:</b> {esc(trim(nega, 500))}")
            if r.get("tavsiya"):
                block.append(f"✏️ <b>Tavsiya:</b> {esc(trim(r['tavsiya'], 400))}")
            parts.append("\n".join(block))
    else:
        parts.append("✅ Aniq xavfli band topilmadi.")

    jarima = as_text(data.get("jarima_xavfi"))
    if jarima:
        parts.append(f"<b>💰 Jarima xavfi:</b>\n{esc(trim(jarima, 1000))}")

    tavsiya = as_text(data.get("umumiy_tavsiya"))
    if tavsiya:
        parts.append(f"<b>✅ Imzolashdan oldin:</b>\n{esc(trim(tavsiya, 800))}")

    parts.append(f"<i>{esc(DISCLAIMER)}</i>")
    return parts


# ---------- Soliq maslahati ----------

def tax_system_prompt() -> str:
    rules = load_rules()
    return (
        "Sen O'zbekiston soliq va hisobot masalalari bo'yicha maslahatchisan. "
        "Javobni o'zbek tilida, qisqa va aniq yoz.\n\n"
        "Quyidagi qoidalar bazasidan FAQAT foydalan. Bazada yo'q yoki 'MA'LUMOT YO'Q' deb "
        "belgilangan ma'lumotni o'zing to'qib chiqarma, buni ochiq ayt.\n"
        "Foydalanuvchi biznesi haqida savol bersa, qaysi soliq yoki hisobot muddati "
        "yaqinlashayotganini, kechiktirishning moliyaviy oqibatini va tegishli choralarni ayt.\n\n"
        f"Qoidalar bazasi (oxirgi yangilanish: {rules.get('last_updated', 'noma' + chr(39) + 'lum')}):\n"
        f"{json.dumps(rules.get('items', []), ensure_ascii=False, indent=2)}"
    )


async def answer_tax(question: str) -> str:
    return await ask_ai(tax_system_prompt(), question, max_tokens=1200)


# ---------- Buyruqlar ----------

async def set_commands(app: Application) -> None:
    """Telegram'dagi buyruqlar menyusini yangilaydi."""
    await app.bot.set_my_commands(
        [
            BotCommand("start", "Botni boshlash va menyu"),
            BotCommand("help", "Botdan qanday foydalanish"),
            BotCommand("limit", "Bugun qolgan limit"),
        ]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    name = esc(update.effective_user.first_name or "do'st")
    context.user_data.pop("mode", None)
    await update.message.reply_text(
        f"👋 Xush kelibsiz, {name}!\n\n"
        "Men <b>Biznes Himoyachi</b>man: AI yurist va soliq maslahatchisi.\n\n"
        "📄 Shartnoma yuboring: PDF, Word yoki kamera bilan olingan surat. Shartnoma turini "
        "aniqlayman, xavfli bandlarni shartnoma matnidan iqtibos bilan oddiy tilda tushuntiraman.\n"
        "🧾 Soliq va jarimalar bo'yicha savol bering.\n\n"
        f"📊 Kuniga {DAILY_LIMIT} ta so'rov bepul. Bugun qolgan limit: "
        f"{remaining(uid)}/{DAILY_LIMIT}\n\n"
        f"🔒 {esc(PRIVACY_NOTE)}\n\n"
        f"<i>{esc(DISCLAIMER)}</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=menu_keyboard(),
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


async def limit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(limit_text(update.effective_user.id))


async def on_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    if query.data == "mode_contract":
        context.user_data["mode"] = "contract"
        await query.message.reply_text(
            "Shartnoma faylini (PDF, DOCX) yoki suratini yuboring.\n" + limit_text(uid)
        )
    elif query.data == "mode_tax":
        context.user_data["mode"] = "tax"
        await query.message.reply_text(
            "Savolingizni yozing. Masalan: \"Yakka tadbirkor uchun QQS hisoboti qachon topshiriladi?\"\n"
            + limit_text(uid)
        )


async def process_contract_input(update: Update, tg_obj, kind: str, filename: str, mime: str, size) -> None:
    """Shartnoma fayli yoki rasmini qabul qiladi, tahlil qiladi, natijani yuboradi va faylni o'chiradi."""
    uid = update.effective_user.id
    if size and size > MAX_FILE_MB * 1024 * 1024:
        await update.message.reply_text(f"Fayl juda katta. Maksimal hajm: {MAX_FILE_MB} MB.")
        return
    if not consume(uid):
        await update.message.reply_text(
            f"⛔ Bugungi limit tugadi ({DAILY_LIMIT}/{DAILY_LIMIT}). Ertaga qayta urinib ko'ring."
        )
        return

    first = "👁 Rasm o'qilmoqda" if kind == "image" else "📖 Fayl o'qilmoqda"
    status = await update.message.reply_text(first)
    stage = {"text": first}
    stop = asyncio.Event()
    ticker = asyncio.create_task(animate(status, stage, stop))

    error, parts = None, None
    text = None
    try:
        tg_file = await tg_obj.get_file()
        raw = bytes(await tg_file.download_as_bytearray())
        if kind == "image":
            text = await ocr_image(raw, mime)
        else:
            text = extract_text(raw, filename)
        del raw

        normalized = (
            text.upper()
            .replace("’", "'")
            .replace("‘", "'")
            .replace("ʻ", "'")
            .replace(" ", "_")
        )
        if not text.strip() or "O'QIB_BO'LMADI" in normalized:
            error = (
                "Matnni o'qib bo'lmadi. Rasmni yorug' joyda, to'g'ri burchakdan qayta oling "
                "yoki PDF/Word yuboring."
            )
            refund(uid)
        else:
            stage["text"] = "🧠 Shartnoma tahlil qilinmoqda"
            result = await analyze_contract(text)
            stage["text"] = "📝 Natija tayyorlanmoqda"
            parts = render_contract(result)
    except Exception:
        log.exception("Shartnoma tahlilida xato")
        refund(uid)
        error = "Tahlil paytida xatolik yuz berdi. Keyinroq qayta urinib ko'ring."
    finally:
        text = None  # shartnoma matnini xotiradan olib tashlaymiz
        stop.set()
        await ticker

    if error:
        await status.edit_text(error)
        await delete_upload(update)
        return

    await status.delete()
    await send_html_parts(update, parts)
    await update.message.reply_text(f"{limit_text(uid)}\n🔒 {PRIVACY_NOTE}")
    await delete_upload(update)


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    doc = update.message.document
    name = (doc.file_name or "").lower()
    ext = os.path.splitext(name)[1]

    if ext in (".pdf", ".docx"):
        kind, mime = "text", ""
    elif ext in IMAGE_MIME:
        kind, mime = "image", doc.mime_type or IMAGE_MIME[ext]
    else:
        await update.message.reply_text("Faqat PDF, DOCX yoki shartnoma surati (JPG, PNG) yuboring.")
        return

    await process_contract_input(update, doc, kind, name, mime, doc.file_size)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Kamera bilan olingan surat (Telegram photo) uchun."""
    photo = update.message.photo[-1]
    await process_contract_input(update, photo, "image", "photo.jpg", "image/jpeg", photo.file_size)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if context.user_data.get("mode") != "tax":
        await update.message.reply_text("Avval rejimni tanlang:", reply_markup=menu_keyboard())
        return
    if not consume(uid):
        await update.message.reply_text(
            f"⛔ Bugungi limit tugadi ({DAILY_LIMIT}/{DAILY_LIMIT}). Ertaga qayta urinib ko'ring."
        )
        return

    status = await update.message.reply_text("🧠 Savol tahlil qilinmoqda")
    stage = {"text": "🧠 Savol tahlil qilinmoqda"}
    stop = asyncio.Event()
    ticker = asyncio.create_task(animate(status, stage, stop))

    answer, error = None, None
    try:
        answer = await answer_tax(update.message.text)
    except Exception:
        log.exception("Soliq javobida xato")
        refund(uid)
        error = "Javob olishda xatolik yuz berdi. Keyinroq qayta urinib ko'ring."
    finally:
        stop.set()
        await ticker

    if error:
        await status.edit_text(error)
        return

    await status.delete()
    await send_plain(update, answer + "\n\n" + DISCLAIMER)
    await update.message.reply_text(limit_text(uid))


def main() -> None:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(set_commands)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("limit", limit_cmd))
    app.add_handler(CallbackQueryHandler(on_menu, pattern="^mode_"))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot ishga tushdi")
    app.run_polling()


if __name__ == "__main__":
    main()
