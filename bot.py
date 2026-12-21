#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GapCrypto Radar Bot — نسخه نهایی (Railway / GitHub / Telegram)
----------------------------------------------------------------
دیتای واقعی : CoinGecko API (بدون کلید) + Fear&Greed (alternative.me)
تحلیل       : RSI(14), SMA20/SMA50, ATR(14), حمایت/مقاومت واقعی از کندل‌ها
قابلیت‌ها   : تحلیل تکنیکال، اسکنر پامپ، واچ‌لیست، تاریخچه SQLite،
              بنر گرافیکی خودکار (Pillow)، هشدار خودکار پس‌زمینه
نکته اجرا   : روی Railway متغیر BOT_TOKEN و DATA_DIR=/data را ست کن.
"""

import asyncio
import html
import io
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ───────────────────────── تنظیمات ─────────────────────────
TOKEN = os.environ.get("BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")

# مسیر دیتابیس: روی Railway ولوم را روی /data مانت کن و DATA_DIR=/data بگذار
DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DB = os.path.join(DATA_DIR, "crypto_bot.db")

SCAN_INTERVAL = 300      # هر ۵ دقیقه واچ‌لیست‌ها اسکن می‌شن
ALERT_COOLDOWN = 7200    # هر هشدار حداقل ۲ ساعت فاصله
API = "https://api.coingecko.com/api/v3"

FA_NAMES = {
    "بیتکوین": "BTC", "بیت کوین": "BTC", "اتریوم": "ETH", "سولانا": "SOL",
    "ریپل": "XRP", "دوج": "DOGE", "دوجکوین": "DOGE", "کاردانو": "ADA",
    "شیبا": "SHIB", "پولکادات": "DOT", "آوالانچ": "AVAX", "چینلینک": "LINK",
    "تون": "TON", "ترون": "TRX", "لایتکوین": "LTC", "بایننس": "BNB",
}


# ───────────────────────── دیتابیس ─────────────────────────
def db():
    conn = sqlite3.connect(DB, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = db()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS analysis_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT, price REAL, signal TEXT, rsi REAL, ts INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS watchlist(
        user_id INTEGER, symbol TEXT, added_date TEXT,
        PRIMARY KEY(user_id, symbol))""")
    c.execute("""CREATE TABLE IF NOT EXISTS alerts(
        user_id INTEGER, symbol TEXT, kind TEXT, ts INTEGER)""")
    conn.commit()
    conn.close()


def last_analysis(symbol):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT price, signal, rsi, ts FROM analysis_history "
              "WHERE symbol=? ORDER BY id DESC LIMIT 1", (symbol,))
    row = c.fetchone()
    conn.close()
    return row


def save_analysis(symbol, price, signal, rsi):
    conn = db()
    c = conn.cursor()
    c.execute("INSERT INTO analysis_history(symbol, price, signal, rsi, ts) "
              "VALUES(?,?,?,?,?)",
              (symbol, price, signal, rsi or 0, int(time.time())))
    conn.commit()
    conn.close()


def count_analysis(symbol):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM analysis_history WHERE symbol=?", (symbol,))
    n = c.fetchone()[0]
    conn.close()
    return n


def can_alert(user_id, symbol, kind):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT ts FROM alerts WHERE user_id=? AND symbol=? AND kind=? "
              "ORDER BY ts DESC LIMIT 1", (user_id, symbol, kind))
    row = c.fetchone()
    conn.close()
    return (not row) or (time.time() - row[0] > ALERT_COOLDOWN)


def mark_alert(user_id, symbol, kind):
    conn = db()
    c = conn.cursor()
    c.execute("INSERT INTO alerts VALUES(?,?,?,?)",
              (user_id, symbol, kind, int(time.time())))
    conn.commit()
    conn.close()


# ───────────────────────── لایه API ─────────────────────────
_session = None


async def get_session():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            headers={"User-Agent": "GapCryptoBot/1.0", "Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=25),
        )
    return _session


async def api_get(url, params=None, base=API):
    last_err = None
    for attempt in range(3):
        try:
            s = await get_session()
            async with s.get(base + url, params=params) as r:
                if r.status == 429:
                    await asyncio.sleep(6 * (attempt + 1))
                    continue
                r.raise_for_status()
                return await r.json()
        except Exception as e:
            last_err = e
            await asyncio.sleep(2 * (attempt + 1))
    print("API error:", url, last_err)
    return None


_markets_cache = {"ts": 0.0, "data": []}


async def get_markets(force=False):
    if not force and time.time() - _markets_cache["ts"] < 120:
        return _markets_cache["data"]
    data = await api_get("/coins/markets", {
        "vs_currency": "usd", "order": "market_cap_desc", "per_page": 250,
        "page": 1, "sparkline": "false",
        "price_change_percentage": "24h,7d",
    })
    if data:
        _markets_cache.update(ts=time.time(), data=data)
    return _markets_cache["data"]


async def find_coin(symbol):
    sym = symbol.upper().replace("/USDT", "").replace("USDT", "").strip()
    for c in await get_markets():
        if (c.get("symbol") or "").upper() == sym:
            return c
    res = await api_get("/search", {"query": sym})
    coins = (res or {}).get("coins", [])
    if not coins:
        return None
    cid = coins[0]["id"]
    d = await api_get(f"/coins/{cid}", {
        "localization": "false", "tickers": "false", "market_data": "true",
        "community_data": "false", "developer_data": "false",
        "sparkline": "false",
    })
    if not d:
        return None
    md = d.get("market_data", {})
    return {
        "id": cid,
        "symbol": (d.get("symbol") or sym).upper(),
        "name": d.get("name", cid),
        "current_price": (md.get("current_price") or {}).get("usd"),
        "price_change_percentage_24h": md.get("price_change_percentage_24h"),
        "price_change_percentage_7d_in_currency": md.get("price_change_percentage_7d"),
        "total_volume": (md.get("total_volume") or {}).get("usd"),
        "market_cap": (md.get("market_cap") or {}).get("usd"),
    }


# ───────────────────────── اندیکاتورها ─────────────────────────
def rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
    if al == 0:
        return 100.0
    rs = ag / al
    return 100.0 - 100.0 / (1.0 + rs)


def atr_calc(highs, lows, closes, period=14):
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    a = sum(trs[:period]) / period
    for t in trs[period:]:
        a = (a * (period - 1) + t) / period
    return a


def fmt_price(p):
    if p is None:
        return "—"
    if p >= 100:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:,.4f}"
    return f"{p:.6f}"


async def analyze_symbol(symbol):
    coin = await find_coin(symbol)
    if not coin or not coin.get("current_price"):
        return None

    price = float(coin["current_price"])
    ohlc = await api_get(f"/coins/{coin['id']}/ohlc",
                         {"vs_currency": "usd", "days": "30"}) or []
    closes = [float(x[4]) for x in ohlc]
    highs = [float(x[2]) for x in ohlc]
    lows = [float(x[3]) for x in ohlc]

    r = rsi(closes, 14)
    sma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else None
    sma50 = sum(closes[-50:]) / 50 if len(closes) >= 50 else None
    atr = atr_calc(highs, lows, closes, 14)
    ch24 = float(coin.get("price_change_percentage_24h") or 0.0)
    ch7 = float(coin.get("price_change_percentage_7d_in_currency") or 0.0)

    score, reasons = 0, []
    if r is not None:
        if r < 30:
            score += 2
            reasons.append(f"RSI={r:.1f} → اشباع فروش")
        elif r > 70:
            score -= 2
            reasons.append(f"RSI={r:.1f} → اشباع خرید")
        else:
            reasons.append(f"RSI={r:.1f} → نرمال")
    if sma20:
        if price > sma20:
            score += 1
            reasons.append("قیمت بالای میانگین ۲۰ کندل")
        else:
            score -= 1
            reasons.append("قیمت زیر میانگین ۲۰ کندل")
    if sma20 and sma50:
        if sma20 > sma50:
            score += 1
            reasons.append("کراس صعودی SMA20/SMA50")
        else:
            score -= 1
            reasons.append("کراس نزولی SMA20/SMA50")
    if ch24 > 3:
        score += 1
        reasons.append(f"رشد ۲۴ساعته {ch24:.1f}٪")
    elif ch24 < -3:
        score -= 1
        reasons.append(f"افت ۲۴ساعته {ch24:.1f}٪")

    signal = "LONG" if score >= 2 else ("SHORT" if score <= -2 else "NEUTRAL")
    risk = max(atr * 1.5 if atr else 0.0, price * 0.02)
    if signal == "SHORT":
        tp, sl = price - 2 * risk, price + risk
    else:
        tp, sl = price + 2 * risk, price - risk

    return {
        "symbol": (coin.get("symbol") or symbol).upper(),
        "name": coin.get("name", ""),
        "price": price, "entry": price, "tp": tp, "sl": sl,
        "roi": (2 * risk / price * 100.0) if price else 0.0,
        "rsi": r, "ch24": ch24, "ch7": ch7,
        "support": min(lows[-30:]) if lows else price * 0.95,
        "resistance": max(highs[-30:]) if highs else price * 1.05,
        "signal": signal, "score": score, "reasons": reasons,
        "volume": coin.get("total_volume"), "mcap": coin.get("market_cap"),
    }


# ───────────────────────── بنر گرافیکی ─────────────────────────
def _font(size, bold=False):
    names = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/system/fonts/Roboto-Bold.ttf" if bold else "/system/fonts/Roboto-Regular.ttf",
        "/system/fonts/DroidSans-Bold.ttf" if bold else "/system/fonts/DroidSans.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except Exception:
            pass
    return ImageFont.load_default()


def make_banner(a):
    W, H = 1000, 560
    img = Image.new("RGB", (W, H), (11, 15, 22))
    d = ImageDraw.Draw(img)

    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)],
               fill=(int(11 + 18 * t), int(15 + 22 * t), int(22 + 30 * t)))

    accent = (0, 220, 130) if a["signal"] == "LONG" else (
        (255, 70, 90) if a["signal"] == "SHORT" else (255, 190, 60))

    d.rounded_rectangle([28, 28, W - 28, H - 28], radius=26,
                        fill=(20, 26, 36), outline=(46, 58, 78), width=2)
    d.rounded_rectangle([28, 28, W - 28, 44], radius=10, fill=accent)

    f_big, f_med, f_sm, f_xs = _font(52, True), _font(30, True), _font(22), _font(18)

    d.text((64, 74), f"{a['symbol']}/USDT", font=f_big, fill=(240, 244, 250))
    d.text((64, 140), a["name"][:32], font=f_sm, fill=(140, 152, 172))

    label = {"LONG": "LONG  ▲", "SHORT": "SHORT  ▼", "NEUTRAL": "NEUTRAL  •"}[a["signal"]]
    tw = d.textlength(label, font=f_med)
    d.rounded_rectangle([W - 64 - tw - 40, 78, W - 64, 132], radius=14, fill=accent)
    d.text((W - 64 - tw - 20, 88), label, font=f_med, fill=(10, 14, 20))

    d.line([(64, 190), (W - 64, 190)], fill=(46, 58, 78), width=2)

    boxes = [("ENTRY", a["entry"], (235, 240, 248)),
             ("TAKE PROFIT", a["tp"], (0, 220, 130)),
             ("STOP LOSS", a["sl"], (255, 70, 90))]
    bw = (W - 128 - 40) // 3
    for i, (t, v, col) in enumerate(boxes):
        x = 64 + i * (bw + 20)
        d.rounded_rectangle([x, 215, x + bw, 340], radius=16,
                            fill=(28, 36, 50), outline=(46, 58, 78), width=2)
        d.text((x + 20, 232), t, font=f_xs, fill=(140, 152, 172))
        d.text((x + 20, 268), f"${fmt_price(v)}", font=f_med, fill=col)

    rsi_txt = f"{a['rsi']:.1f}" if a["rsi"] is not None else "n/a"
    d.text((64, 370), f"RSI(14): {rsi_txt}", font=f_sm, fill=(200, 208, 220))
    d.text((64, 404),
           f"24h: {a['ch24']:+.2f}%   7d: {a['ch7']:+.2f}%   ROI target: {a['roi']:+.1f}%",
           font=f_sm, fill=(200, 208, 220))
    d.text((64, 438),
           f"Support: ${fmt_price(a['support'])}   Resistance: ${fmt_price(a['resistance'])}",
           font=f_sm, fill=(140, 152, 172))

    d.line([(64, 478), (W - 64, 478)], fill=(46, 58, 78), width=2)
    d.text((64, 496),
           f"GapCrypto Radar  •  {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  •  data: CoinGecko",
           font=f_xs, fill=(110, 122, 142))

    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


# ───────────────────────── متن‌ها و منو ─────────────────────────
def analysis_text(a, count):
    sig_fa = {"LONG": "خرید / صعودی 🟢",
              "SHORT": "فروش / نزولی 🔴",
              "NEUTRAL": "خنثی / انتظار 🟡"}[a["signal"]]
    reasons = "\n".join(f"├ {html.escape(r)}" for r in a["reasons"]) or "├ دیتای کافی نبود"
    rsi_txt = f"{a['rsi']:.1f}" if a["rsi"] is not None else "n/a"
    return (
        f"╭─── 📊 <b>گزارش تکنیکال {a['symbol']}/USDT</b> ───╮\n"
        f"│ 💰 قیمت لحظه‌ای: <code>${fmt_price(a['price'])}</code>\n"
        f"│ 📈 سیگنال: <b>{sig_fa}</b>\n"
        f"│ 💾 سابقه تحلیل: <b>{count}</b> بار\n"
        f"│ 🕒 {datetime.now().strftime('%H:%M:%S')}\n"
        f"╰───────────────────────────╯\n\n"
        f"🎯 <b>نقاط کلیدی</b>\n"
        f"├ 🟢 ورود: <code>${fmt_price(a['entry'])}</code>\n"
        f"├ 🎯 تارگت: <code>${fmt_price(a['tp'])}</code>\n"
        f"├ 🛑 حد ضرر: <code>${fmt_price(a['sl'])}</code>\n"
        f"├ 🛡 حمایت: <code>${fmt_price(a['support'])}</code>\n"
        f"└ 🚧 مقاومت: <code>${fmt_price(a['resistance'])}</code>\n\n"
        f"🧠 <b>دلایل</b>\n{reasons}\n\n"
        f"📊 RSI: <b>{rsi_txt}</b> | 24h: <b>{a['ch24']:+.2f}%</b> | 7d: <b>{a['ch7']:+.2f}%</b>\n"
        f"⚖️ <i>تحلیل خودکار است و توصیه سرمایه‌گذاری نیست.</i>"
    )


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 تحلیل ارز", callback_data="btn_analyze"),
         InlineKeyboardButton("🚀 پامپ و داغ‌ها", callback_data="btn_pumps")],
        [InlineKeyboardButton("⭐ واچ‌لیست من", callback_data="btn_watchlist"),
         InlineKeyboardButton("📰 اخبار و سنتیمنت", callback_data="btn_news")],
        [InlineKeyboardButton("⚙️ وضعیت ربات", callback_data="btn_status")],
    ])


def back_btn():
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")]])


# ───────────────────────── هندلرها ─────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "╭───────────────────────╮\n"
        "   💎 <b>رادار کریپتو گپ</b> 💎\n"
        "╰───────────────────────╯\n\n"
        "سلام رفیق! خوش اومدی.\n"
        "دیتای من زنده از CoinGecko میاد و تحلیل‌ها واقعی‌ان.\n\n"
        "🔹 <b>امکانات</b>\n"
        "├ 📊 تحلیل تکنیکال واقعی (RSI، SMA، ATR)\n"
        "├ 🚀 اسکنر پامپ و ارزهای داغ\n"
        "├ 💾 حافظه تاریخچه تحلیل‌ها\n"
        "├ 🎨 بنر گرافیکی خودکار\n"
        "└ ⭐ واچ‌لیست + هشدار خودکار پس‌زمینه\n\n"
        "دستورها: <code>/add BTC</code> ، <code>/remove BTC</code> ، <code>/list</code>\n"
        "یا فقط نماد رو بفرست (مثل <code>ETH</code> یا «بیت کوین»)."
    )
    if update.message:
        await update.message.reply_text(text, reply_markup=main_menu(), parse_mode="HTML")
    else:
        await update.callback_query.message.edit_text(
            text, reply_markup=main_menu(), parse_mode="HTML")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "btn_back":
        return await start(update, context)

    if data == "btn_analyze":
        context.user_data["waiting"] = True
        await q.message.edit_text(
            "╭── 📊 <b>تحلیل زنده</b> ──╮\n"
            "│ نماد رو بفرست:\n"
            "│ مثلاً <code>BTC</code> یا <code>SOL</code>\n"
            "╰──────────────────╯",
            parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_pumps":
        await q.message.edit_text("⏳ دارم بازار رو اسکن می‌کنم...")
        markets = await get_markets(force=True)
        if not markets:
            return await q.message.edit_text(
                "❌ دریافت دیتای بازار ناموفق بود. کمی بعد دوباره امتحان کن.",
                reply_markup=back_btn())

        hot = []
        for c in markets:
            ch = float(c.get("price_change_percentage_24h") or 0)
            vol = float(c.get("total_volume") or 0)
            mc = float(c.get("market_cap") or 0) or 1
            ratio = vol / mc
            if ch >= 8 and ratio >= 0.05:
                hot.append((ch, ratio, c))
        hot.sort(key=lambda x: x[0], reverse=True)

        if not hot:
            hot = sorted(
                [(float(c.get("price_change_percentage_24h") or 0),
                  float(c.get("total_volume") or 0) / (float(c.get("market_cap") or 0) or 1),
                  c) for c in markets],
                key=lambda x: x[0], reverse=True)[:8]

        lines = ["╭── 🚀 <b>ارزهای داغ و مستعد پامپ</b> ──╮",
                 "│ فیلتر: رشد ۲۴ساعته ≥ ۸٪ + حجم/مارکت‌کپ ≥ ۵٪",
                 "╰──────────────────────────────╯", ""]
        for i, (ch, ratio, c) in enumerate(hot[:8], 1):
            sym = (c.get("symbol") or "").upper()
            lines.append(
                f"🔥 <b>{i}. {sym}</b> — {html.escape(c.get('name', ''))}\n"
                f"├ 📈 ۲۴ساعته: <b>{ch:+.2f}%</b>\n"
                f"├ 💰 قیمت: <code>${fmt_price(c.get('current_price'))}</code>\n"
                f"└ 💦 حجم/مارکت‌کپ: <b>{ratio * 100:.1f}%</b>")
        lines.append("\n⚠️ <i>ارزهای پرنوسان نیاز به مدیریت سرمایه دقیق دارن.</i>")
        await q.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_watchlist":
        uid = q.from_user.id
        conn = db()
        c = conn.cursor()
        c.execute("SELECT symbol FROM watchlist WHERE user_id=?", (uid,))
        rows = c.fetchall()
        conn.close()
        items = "\n".join(f"├ ⭐ <code>{r[0]}</code>" for r in rows) if rows \
            else "│ هنوز چیزی اضافه نکردی!"
        await q.message.edit_text(
            f"╭── ⭐ <b>واچ‌لیست تو</b> ──╮\n{items}\n╰──────────────────╯\n\n"
            "افزودن: <code>/add SOL</code>\nحذف: <code>/remove SOL</code>\n"
            "هشدارها هر ۵ دقیقه خودکار چک می‌شن.",
            parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_news":
        await q.message.edit_text("⏳ در حال گرفتن خبرها...")
        fng = await api_get("/fng/?limit=1", base="https://api.alternative.me")
        glob = await api_get("/global")
        trend = await api_get("/search/trending")

        lines = ["╭── 📰 <b>سنتیمنت و بازار</b> ──╮"]
        if fng and fng.get("data"):
            d0 = fng["data"][0]
            lines.append(
                f"│ 😨 ترس و طمع: <b>{d0.get('value')}</b> "
                f"({html.escape(d0.get('value_classification', ''))})")
        if glob and glob.get("data"):
            g = glob["data"]
            mc = (g.get("total_market_cap") or {}).get("usd")
            vol = (g.get("total_volume") or {}).get("usd")
            btc_d = (g.get("market_cap_percentage") or {}).get("btc")
            lines.append(f"│ 🌍 مارکت‌کپ کل: <b>${mc / 1e12:.2f}T</b>" if mc
                         else "│ 🌍 مارکت‌کپ: n/a")
            lines.append(f"│ 💦 حجم ۲۴ساعته: <b>${vol / 1e9:.1f}B</b>" if vol
                         else "│ 💦 حجم: n/a")
            lines.append(f"│ 🟠 دامیننس بیت‌کوین: <b>{btc_d:.1f}%</b>" if btc_d
                         else "│ 🟠 دامیننس: n/a")
        lines.append("╰──────────────────────────╯")

        if trend and trend.get("coins"):
            lines.append("\n🔥 <b>ترندهای الان کوین‌گکو</b>")
            for i, item in enumerate(trend["coins"][:7], 1):
                it = item.get("item", {})
                lines.append(
                    f"├ {i}. <b>{(it.get('symbol') or '').upper()}</b> — "
                    f"{html.escape(it.get('name', ''))}")

        await q.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_status":
        conn = db()
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM analysis_history")
        n_hist = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM watchlist")
        n_wl = c.fetchone()[0]
        conn.close()
        await q.message.edit_text(
            "╭── ⚙️ <b>وضعیت ربات</b> ──╮\n"
            f"│ 💾 کل تحلیل‌های ذخیره‌شده: <b>{n_hist}</b>\n"
            f"│ ⭐ کل واچ‌لیست‌ها: <b>{n_wl}</b>\n"
            f"│ ⏱ فاصله اسکن: <b>{SCAN_INTERVAL // 60} دقیقه</b>\n"
            "│ 🟢 وضعیت: فعال\n"
            "╰──────────────────────╯",
            parse_mode="HTML", reply_markup=back_btn())
        return


async def add_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        return await update.message.reply_text("مثال: <code>/add BTC</code>", parse_mode="HTML")
    sym = context.args[0].upper().replace("/USDT", "")
    uid = update.effective_user.id
    conn = db()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO watchlist VALUES(?,?,?)",
                  (uid, sym, datetime.now().strftime("%Y-%m-%d")))
        conn.commit()
        await update.message.reply_text(
            f"✅ <b>{sym}</b> به واچ‌لیست اضافه شد. از این به بعد خودکار چکش می‌کنم.",
            parse_mode="HTML")
    except sqlite3.IntegrityError:
        await update.message.reply_text(f"⚠️ <b>{sym}</b> از قبل توی واچ‌لیستته.")
    finally:
        conn.close()


async def remove_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        return await update.message.reply_text("مثال: <code>/remove BTC</code>", parse_mode="HTML")
    sym = context.args[0].upper().replace("/USDT", "")
    uid = update.effective_user.id
    conn = db()
    c = conn.cursor()
    c.execute("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (uid, sym))
    conn.commit()
    conn.close()
    await update.message.reply_text(f"🗑 <b>{sym}</b> از واچ‌لیست حذف شد.", parse_mode="HTML")


async def list_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol FROM watchlist WHERE user_id=?", (uid,))
    rows = c.fetchall()
    conn.close()
    if not rows:
        return await update.message.reply_text(
            "واچ‌لیستت خالیه. با <code>/add BTC</code> شروع کن.", parse_mode="HTML")
    await update.message.reply_text(
        "⭐ <b>واچ‌لیست تو:</b>\n" + "\n".join(f"├ <code>{r[0]}</code>" for r in rows),
        parse_mode="HTML")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    if raw in FA_NAMES:
        raw = FA_NAMES[raw]
    if not re.fullmatch(r"[A-Za-z0-9]{2,12}(/USDT)?", raw):
        return await update.message.reply_text(
            "نماد معتبر بفرست، مثلاً <code>BTC</code> یا <code>ETH</code>.", parse_mode="HTML")

    context.user_data["waiting"] = False
    sym = raw.upper().replace("/USDT", "")
    msg = await update.message.reply_text(
        f"⏳ دارم <b>{sym}</b> رو تحلیل می‌کنم...", parse_mode="HTML")

    a = await analyze_symbol(sym)
    if not a:
        return await msg.edit_text(
            f"❌ نماد <b>{sym}</b> پیدا نشد یا دیتاش در دسترس نیست.", parse_mode="HTML")

    prev = last_analysis(a["symbol"])
    if prev is None or prev[1] != a["signal"]:
        save_analysis(a["symbol"], a["price"], a["signal"], a["rsi"])
    cnt = count_analysis(a["symbol"])

    await msg.edit_text(analysis_text(a, cnt), parse_mode="HTML")
    try:
        await update.message.reply_photo(
            photo=make_banner(a), caption=f"🎨 بنر ستاپ {a['symbol']}/USDT")
    except Exception as e:
        print("banner error:", e)
    await update.message.reply_text("ادامه؟", reply_markup=main_menu())


# ───────────────────────── اسکنر پس‌زمینه ─────────────────────────
async def scan_watchlists(app):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT symbol FROM watchlist")
    symbols = [r[0] for r in c.fetchall()]
    conn.close()

    for sym in symbols:
        try:
            a = await analyze_symbol(sym)
            if not a:
                continue

            prev = last_analysis(a["symbol"])
            changed = (prev is None) or (prev[1] != a["signal"])
            if changed:
                save_analysis(a["symbol"], a["price"], a["signal"], a["rsi"])

            conn = db()
            c = conn.cursor()
            c.execute("SELECT user_id FROM watchlist WHERE symbol=?", (sym,))
            users = [r[0] for r in c.fetchall()]
            conn.close()

            for uid in users:
                if changed and prev is not None and a["signal"] != "NEUTRAL" \
                        and can_alert(uid, sym, "signal"):
                    mark_alert(uid, sym, "signal")
                    await app.bot.send_message(
                        uid,
                        f"🔔 <b>سیگنال جدید برای {sym}</b>\n\n"
                        + analysis_text(a, count_analysis(sym)),
                        parse_mode="HTML")

                if a["ch24"] >= 10 and can_alert(uid, sym, "pump"):
                    mark_alert(uid, sym, "pump")
                    rsi_txt = f"{a['rsi']:.1f}" if a["rsi"] is not None else "n/a"
                    await app.bot.send_message(
                        uid,
                        f"🚀 <b>پامپ شناسایی شد: {sym}</b>\n"
                        f"├ 📈 رشد ۲۴ساعته: <b>{a['ch24']:+.2f}%</b>\n"
                        f"├ 💰 قیمت: <code>${fmt_price(a['price'])}</code>\n"
                        f"└ 📊 RSI: <b>{rsi_txt}</b>",
                        parse_mode="HTML")

            await asyncio.sleep(1.5)
        except Exception as e:
            print("scan error", sym, e)


async def scanner_loop(app):
    await asyncio.sleep(15)
    while True:
        try:
            await scan_watchlists(app)
        except Exception as e:
            print("scanner loop error:", e)
        await asyncio.sleep(SCAN_INTERVAL)


async def post_init(app):
    asyncio.create_task(scanner_loop(app))


# ───────────────────────── اجرا ─────────────────────────
def main():
    if TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        print("❌ توکن ربات رو تنظیم کن (متغیر BOT_TOKEN یا داخل کد).")
        return
    init_db()
    app = ApplicationBuilder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("add", add_watchlist))
    app.add_handler(CommandHandler("remove", remove_watchlist))
    app.add_handler(CommandHandler("list", list_watchlist))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
