# Biznes Himoyachi

Kichik biznes uchun AI yurist va soliq maslahatchisi Telegram boti.

## Imkoniyatlar

- **Shartnomani tekshirish.** PDF, Word yoki shartnomaning suratini yuboring. Bot:
  - shartnoma turini aniqlaydi;
  - xavfli bandlarni rang darajasi bilan ko'rsatadi (🔴 yuqori, 🟡 o'rta, 🟢 past);
  - har bir bandni shartnoma matnidan iqtibos bilan va oddiy tilda tushuntiradi;
  - jarima xavfi va imzolashdan oldingi tavsiyalarni beradi.
- **Rasmdan OCR.** Kamera bilan olingan shartnoma suratidagi matnni vision model orqali o'qiydi.
- **Soliq va jarimalar.** Savollarga `rules/soliq.json` dagi qoidalarga tayanib javob beradi.
- **Kunlik limit.** Har bir foydalanuvchi kuniga belgilangan miqdorda so'rov yuboradi.

## Buyruqlar

| Buyruq   | Vazifasi                       |
|----------|--------------------------------|
| `/start` | Menyuni ochish                 |
| `/help`  | Foydalanish yo'riqnomasi       |
| `/limit` | Bugun qolgan limit             |

## Maxfiylik

- Yuborilgan fayl diskka saqlanmaydi, faqat tahlil vaqtida xotirada bo'ladi.
- Tahlildan keyin fayl xabari chatdan o'chiriladi.
- Shartnoma matni log faylga yozilmaydi.
- Matn va rasm tahlil uchun tanlangan AI provayderga (OpenAI yoki OpenRouter) yuboriladi. Ularning ma'lumotni saqlash siyosati o'ziga xos, shuning uchun haqiqiy shartnomalar bilan ishlashdan oldin ularni o'qing.

## Talablar

- Python 3.10 yoki yuqori
- Telegram bot tokeni (@BotFather orqali)
- OpenAI yoki OpenRouter API kaliti. OCR uchun model rasmni qabul qilishi kerak (masalan `openai/gpt-4o-mini`).

## O'rnatish

```bash
git clone <repo-url> yurist-soliq-bot
cd yurist-soliq-bot
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # ichiga kalitlarni yozing
python bot.py
```

### `.env` sozlamalari

| Kalit              | Izoh                                                              |
|--------------------|-------------------------------------------------------------------|
| `BOT_TOKEN`        | Telegram bot tokeni                                               |
| `OPENAI_API_KEY`   | API kalit (OpenAI yoki OpenRouter)                                |
| `OPENAI_BASE_URL`  | Faqat OpenRouter uchun: `https://openrouter.ai/api/v1`            |
| `OPENAI_MODEL`     | Model nomi, masalan `openai/gpt-4o-mini`                          |
| `DAILY_LIMIT`      | Kunlik so'rovlar soni (standart: 5)                               |

`.env` fayli `.gitignore` ga kiritilgan. Kalitlarni hech qachon repoga yubormang.

## Soliq qoidalarini yangilash

Soliq muddatlari va jarimalari `rules/soliq.json` faylida saqlanadi. Kodga tegmasdan shu faylni tahrirlang. Qiymat noma'lum bo'lsa, `MA'LUMOT YO'Q` deb yozing, bot uni o'zi to'qib chiqarmaydi. Har bir qiymatni rasmiy manbadan (soliq.uz) tekshiring.

## Muhim

Bot yurist yoki buxgalter o'rnini bosmaydi. Har bir tahlil oxirida shu ogohlantirish chiqadi. Muhim shartnomalar va soliq qarorlari uchun mutaxassisga murojaat qiling.

## Keyingi qadamlar

- Serverga joylash va `systemd` xizmati sifatida sozlash
- Soliq eslatmalari (muddat yaqinlashganda avtomatik xabar)
- Zaxira modellar va xatolarga chidamlilik
- Namunaviy shartnomalar bilan sinov to'plami
