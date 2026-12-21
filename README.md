# GapCrypto Radar Bot — نسخه کامل

ربات تلگرامی پایتون با دیتای واقعی CoinGecko + Fear&Greed (alternative.me):
تحلیل تکنیکال واقعی (RSI / SMA20 / SMA50 / ATR / حمایت-مقاومت)، اسکنر پامپ،
واچ‌لیست، تاریخچه SQLite، بنر گرافیکی با Pillow، هشدار خودکار پس‌زمینه،
رادار لحظه‌ای کندل‌به‌کندل (MEXC/KuCoin/Gate)، اخبار فوری ترجمه‌شده و خلاصه روزانه.

## فایل‌ها
- `bot.py` — کل ربات
- `requirements.txt` — `python-telegram-bot==21.6`, `pillow`, `aiohttp`
- `nixpacks.toml` — نصب فونت DejaVu و اجرای `python bot.py`

## دستورها
| دستور | کار |
|---|---|
| `/start` | منوی اصلی |
| `/add BTC` | افزودن به واچ‌لیست |
| `/remove BTC` | حذف از واچ‌لیست |
| `/list` | نمایش واچ‌لیست |
| `/rt on` / `/rt off` | رادار لحظه‌ای: هر ۲۰ ثانیه کندل ۱ دقیقه‌ای، هشدار جهش/ریزش/حجم/شکست |
| `/news` | آخرین اخبار کریپتو با ترجمه فارسی (۶ فید RSS) |
| `/digest` | خلاصه روزانه بازار (مارکت‌کپ، دامیننس، ترس‌وطمع، برترین رشد/ریزش، اخبار) |
| `/digest on` / `/digest off` | ارسال خودکار خلاصه روزانه ساعت ۹ صبح تهران |
| `/calc ورود حدضرر سرمایه ریسک٪` | ماشین‌حساب حجم پوزیشن، اهرم و اهداف |
| `/help` | راهنمای کامل دستورها |
| فرستادن نماد (مثل `ETH` یا «بیت کوین») | تحلیل کامل + بنر گرافیکی |

## متغیرهای محیطی (Railway)
- `BOT_TOKEN` — توکن ربات از BotFather (فقط در Variables، نه در کد)
- `DATA_DIR` — مسیر دیتابیس؛ روی Railway: `/data` همراه با Volume

## اجرا روی Railway
1. New Project → Deploy from GitHub repo → برنچ `main`
2. Variables: `BOT_TOKEN` و `DATA_DIR=/data`
3. Volumes: Mount Path = `/data`
4. Settings: Replicas = 1، Restart Policy = On Failure
5. Deploy → در Logs باید `Bot is running...` دیده شود

## اجرای محلی
```bash
pip install -r requirements.txt
export BOT_TOKEN="توکن BotFather"
python3 bot.py
```

> تحلیل‌ها خودکار و آماری هستند و توصیه سرمایه‌گذاری نیستند.
