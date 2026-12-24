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
import math
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, InputFile,
                      ReplyKeyboardRemove, Update)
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

SCAN_INTERVAL = 600      # اسکن تحلیل واچ‌لیست (هر ۱۰ دقیقه)
ALERT_COOLDOWN = 7200    # فاصله هشدار سیگنال تکنیکال

# ── رادار لحظه‌ای کندل‌به‌کندل ──
RT_INTERVAL = 20         # هر ۲۰ ثانیه کندل‌های ۱ دقیقه‌ای چک می‌شن
RT_PUMP_PCT = 1.2        # جهش/ریزش یک کندل ۱ دقیقه‌ای (درصد)
RT_VOL_MULT = 4.0        # حجم کندل ≥ ۴ برابر میانگین ۲۰ کندل
RT_BREAK_PCT = 0.8       # شکست سقف/کف ۳۰ کندل اخیر (درصد)
RT_COOLDOWN = 900        # هر هشدار لحظه‌ای برای هر نماد حداقل ۱۵ دقیقه فاصله
RT_DEFAULT = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
RT_BASES = [
    ("https://api.mexc.com/api/v3/klines?symbol={s}USDT&interval=1m&limit=40", "mexc"),
    ("https://api.kucoin.com/api/v1/market/candles?type=1min&symbol={s}-USDT", "kucoin"),
    ("https://api.gateio.ws/api/v4/spot/candlesticks?currency_pair={s}_USDT&interval=1m&limit=40", "gate"),
]
API = "https://api.coingecko.com/api/v3"

# ── رصد جهت بازار روی نمادهای پیشنهادی ربات ──
TRACK_INTERVAL = 180     # هر ۳ دقیقه جهت/مومنتوم نمادهای رصدشده چک می‌شه
TRACK_MAX = 12           # حداکثر نماد رصدشده (کمتر = اسکن سریع‌تر)
TRACK_EXPIRE = 7 * 86400 # نماد بعد از ۷ روز بی‌استفاده از رصد خارج می‌شه
TRACK_MOVE = 0.35        # آستانه تشخیص جهت (درصد)

# ── ردیاب نهنگ (معاملات بزرگ) ──
WHALE_INTERVAL = 45      # هر ۴۵ ثانیه معاملات اخیر چک می‌شن
WHALE_MIN_USD = 250000   # حداقل ارزش معامله برای «نهنگ»
WHALE_MEGA_USD = 1000000 # نهنگ بزرگ
WHALE_COOLDOWN = 600     # هر نماد حداکثر هر ۱۰ دقیقه یک هشدار نهنگ
WHALE_MAX_ALERTS = 3     # حداکثر هشدار در هر دور اسکن
WHALE_BASES = [
    ("https://api.mexc.com/api/v3/trades?symbol={s}USDT&limit=100", "mexc"),
    ("https://api.gateio.ws/api/v4/spot/trades?currency_pair={s}_USDT&limit=100", "gate"),
]

# ── کانال‌های سیگنال تلگرام (جمع‌بندی جهت بازار) ──
CH_FEEDS = [
    ("cryptosignals", "Crypto Signals"),
    ("Crypto_Signals_Free", "Crypto Signals Free"),
    ("binancekillers", "Binance Killers"),
    ("BitcoinBullets", "Bitcoin Bullets"),
    ("CryptoNuke", "CryptoNuke"),
    ("signals", "Signals"),
]
CH_RSS = "https://rsshub.rssforever.com/telegram/channel/{ch}"
CH_INTERVAL = 1200       # هر ۲۰ دقیقه کانال‌ها تازه می‌شن
CH_MAX_AGE = 36 * 3600   # فقط پست‌های ۳۶ ساعت اخیر
CH_WEIGHT = 1            # وزن هر کانال هم‌جهت در امتیاز تحلیل

# ── اخبار و خلاصه روزانه ──
NEWS_FEEDS = [
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("The Block", "https://www.theblock.co/rss.xml"),
    ("CryptoSlate", "https://cryptoslate.com/feed/"),
    ("CryptoPotato", "https://cryptopotato.com/feed/"),
    ("NewsBTC", "https://www.newsbtc.com/feed/"),
]
NEWS_INTERVAL = 900        # هر ۱۵ دقیقه فیدها چک می‌شن (خبر فوری)
NEWS_MAX_AGE = 48 * 3600   # فقط خبرهای ۴۸ ساعت اخیر
DIGEST_HOUR_IR = 9         # ساعت ارسال خلاصه روزانه به وقت تهران
IR_TZ_OFFSET = 3.5 * 3600  # تهران UTC+3:30

FA_NAMES = {
    "بیتکوین": "BTC", "بیت کوین": "BTC", "اتریوم": "ETH", "سولانا": "SOL",
    "ریپل": "XRP", "دوج": "DOGE", "دوجکوین": "DOGE", "کاردانو": "ADA",
    "شیبا": "SHIB", "پولکادات": "DOT", "آوالانچ": "AVAX", "چینلینک": "LINK",
    "تون": "TON", "ترون": "TRX", "لایتکوین": "LTC", "بایننس": "BNB",
}


# ───────────────────────── دیتابیس ─────────────────────────
def db():
    conn = sqlite3.connect(DB, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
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
    c.execute("""CREATE TABLE IF NOT EXISTS rt_users(
        user_id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS rt_alerts(
        symbol TEXT, kind TEXT, candle_ts INTEGER, ts INTEGER,
        PRIMARY KEY(symbol, kind, candle_ts))""")
    c.execute("""CREATE TABLE IF NOT EXISTS news_seen(
        link TEXT PRIMARY KEY, ts INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS digest_users(
        user_id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS predictions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT, kind TEXT, signal TEXT, entry REAL,
        tp1 REAL, tp2 REAL, sl REAL, ts INTEGER,
        status TEXT DEFAULT 'OPEN', result TEXT DEFAULT '',
        exit_price REAL, closed_ts INTEGER, max_up REAL DEFAULT 0,
        max_down REAL DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS regime_snap(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, dom REAL, fng INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS tracked(
        symbol TEXT PRIMARY KEY, ts INTEGER, first_price REAL,
        last_price REAL, last_ts INTEGER, dir TEXT DEFAULT 'FLAT')""")
    c.execute("""CREATE TABLE IF NOT EXISTS track_snap(
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, ts INTEGER,
        price REAL, chg15 REAL, chg60 REAL, dir TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS whale_alerts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, side TEXT,
        ts INTEGER, usd REAL, price REAL, qty REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS alert_subs(
        user_id INTEGER, kind TEXT, enabled INTEGER DEFAULT 1,
        PRIMARY KEY(user_id, kind))""")
    c.execute("""CREATE TABLE IF NOT EXISTS ch_signals(
        id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, symbol TEXT,
        bias TEXT, ts INTEGER, link TEXT, txt TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS ch_seen(
        link TEXT PRIMARY KEY, ts INTEGER)""")
    for col, typ in (("entry", "REAL"), ("t1", "REAL"), ("t2", "REAL"),
                     ("t3", "REAL"), ("invalid", "REAL")):
        try:
            c.execute(f"ALTER TABLE ch_signals ADD COLUMN {col} {typ}")
        except Exception:
            pass
    c.execute("""CREATE TABLE IF NOT EXISTS pick_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, ts INTEGER,
        signal TEXT, q REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS eval_stats(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER,
        total INTEGER, correct INTEGER, tp1_hit INTEGER, tp2_hit INTEGER,
        sl_hit INTEGER, open_n INTEGER, accuracy REAL, tp_rate REAL)""")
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
            trust_env=True,
            headers={"User-Agent": "GapCryptoBot/1.0", "Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=25),
        )
    return _session


_api_last = {"ts": 0.0}
API_MIN_GAP = 0.35          # فاصله حداقلی بین دو درخواست (ضد 429)
_ohlc_cache = {}            # (coin_id, days) -> (ts, data)
_cg_down = {"until": 0.0, "fails": 0}   # فیوز CoinGecko: بعد از چند خطا موقتاً کنار می‌رود
_id_sym = {                             # coin_id -> symbol (برای فالبک MEXC)
    "bitcoin": "BTC", "ethereum": "ETH", "ripple": "XRP", "solana": "SOL",
    "binancecoin": "BNB", "dogecoin": "DOGE", "cardano": "ADA",
    "tron": "TRX", "avalanche-2": "AVAX", "chainlink": "LINK",
    "polkadot": "DOT", "litecoin": "LTC", "bitcoin-cash": "BCH",
    "shiba-inu": "SHIB", "toncoin": "TON", "stellar": "XLM",
    "uniswap": "UNI", "matic-network": "MATIC", "polygon-ecosystem-token": "POL",
    "near": "NEAR", "aptos": "APT", "arbitrum": "ARB", "optimism": "OP",
    "sui": "SUI", "pepe": "PEPE", "filecoin": "FIL", "cosmos": "ATOM",
    "hedera-hashgraph": "HBAR", "internet-computer": "ICP", "ethereum-classic": "ETC",
    "monero": "XMR", "aave": "AAVE", "maker": "MKR", "injective-protocol": "INJ",
    "render-token": "RENDER", "fetch-ai": "FET", "algorand": "ALGO",
    "vechain": "VET", "fantom": "FTM", "sei-network": "SEI", "celestia": "TIA",
    "starknet": "STRK", "worldcoin-wld": "WLD", "bonk": "BONK", "dogwifcoin": "WIF",
    "the-open-network": "TON", "kaspa": "KAS", "bittensor": "TAO",
    "immutable-x": "IMX", "mantle": "MNT", "jupiter-exchange-solana": "JUP",
    "ondo-finance": "ONDO", "ethena": "ENA", "dydx-chain": "DYDX",
    "gala": "GALA", "sandbox": "SAND", "decentraland": "MANA",
    "axie-infinity": "AXS", "chiliz": "CHZ", "curve-dao-token": "CRV",
    "lido-dao": "LDO", "thorchain": "RUNE", "zcash": "ZEC", "dash": "DASH",
    "eos": "EOS", "neo": "NEO", "iota": "IOTA", "qtum": "QTUM",
    "theta-token": "THETA", "flow": "FLOW", "mina-protocol": "MINA",
    "pyth-network": "PYTH", "stacks": "STX", "ordinals": "ORDI",
    "blockstack": "STX", "kucoin-shares": "KCS", "okb": "OKB",
    "crypto-com-chain": "CRO", "leo-token": "LEO", "bitget-token": "BGB",
    "hyperliquid": "HYPE", "berachain-bera": "BERA", "movement": "MOVE",
}


async def api_get(url, params=None, base=API, raw=False):
    last_err = None
    if base == API and time.time() < _cg_down["until"]:
        return None                          # CoinGecko در حالت استراحت
    for attempt in range(2):
        try:
            if base == API:                      # گیت ضد 429 فقط برای CoinGecko
                gap = time.time() - _api_last["ts"]
                if gap < API_MIN_GAP:
                    await asyncio.sleep(API_MIN_GAP - gap)
                _api_last["ts"] = time.time()
            s = await get_session()
            async with s.get(base + url, params=params) as r:
                if r.status == 429:
                    await asyncio.sleep(2 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = await r.json()
                if base == API:
                    _cg_down["fails"] = 0
                return data
        except Exception as e:
            last_err = e
            await asyncio.sleep(0.8 * (attempt + 1))
    print("API error:", url, last_err)
    if base == API:
        _cg_down["fails"] += 1
        if _cg_down["fails"] >= 3:
            _cg_down["until"] = time.time() + 300
            _cg_down["fails"] = 0
            print("⏸ CoinGecko موقتاً کنار گذاشته شد (۵ دقیقه)؛ فالبک‌ها فعال شدند.")
    return None


async def global_data():
    """دامیننس/مارکت‌کپ؛ CoinGecko و اگر خطا داد CoinPaprika."""
    g = await api_get("/global")
    if g and g.get("data"):
        return g
    try:
        s = await get_session()
        async with s.get("https://api.coinpaprika.com/v1/global",
                         timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status != 200:
                return None
            d = await r.json()
        dom = float(d.get("bitcoin_dominance_percentage") or 0)
        mc = float(d.get("market_cap_usd") or 0)
        vol = float(d.get("volume_24h_usd") or 0)
        return {"data": {
            "total_market_cap": {"usd": mc},
            "total_volume": {"usd": vol},
            "market_cap_percentage": {"btc": dom, "eth": 0},
            "market_cap_change_percentage_24h_usd": 0,
        }}
    except Exception as e:
        print("global fallback error:", e)
        return None


async def mexc_ohlc(symbol, days):
    """کندل از MEXC به‌عنوان فالبک OHLC (فرمت CoinGecko: [ts,o,h,l,c])."""
    iv, lim = ("60m", 200) if int(days) <= 1 else ("4h", 200)
    url = ("https://api.mexc.com/api/v3/klines?symbol="
           f"{symbol.upper()}USDT&interval={iv}&limit={lim}")
    try:
        s = await get_session()
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
            if r.status != 200:
                return []
            rows = await r.json()
        return [[int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4])]
                for k in rows]
    except Exception as e:
        print("mexc ohlc error:", e)
        return []


async def get_ohlc(coin_id, days, ttl=90):
    """OHLC با کش کوتاه‌مدت؛ جلوی درخواست تکراری و خطای 429 را می‌گیرد."""
    key = (coin_id, str(days))
    hit = _ohlc_cache.get(key)
    if hit and time.time() - hit[0] < ttl and hit[1]:
        return hit[1]
    data = await api_get(f"/coins/{coin_id}/ohlc",
                         {"vs_currency": "usd", "days": str(days)}) or []
    if not data:
        await asyncio.sleep(0.6)
        data = await api_get(f"/coins/{coin_id}/ohlc",
                             {"vs_currency": "usd", "days": str(days)}) or []
    if not data:
        sym = _id_sym.get(coin_id)
        if sym:
            data = await mexc_ohlc(sym, days)
    if data:
        if len(_ohlc_cache) > 400:
            _ohlc_cache.clear()
        _ohlc_cache[key] = (time.time(), data)
    return data


async def paprika_markets():
    """فالبک بازار (CoinGecko down): CoinPaprika → فرمت سازگار با get_markets."""
    try:
        s = await get_session()
        async with s.get("https://api.coinpaprika.com/v1/tickers?quotes=USD",
                         timeout=aiohttp.ClientTimeout(total=40)) as r:
            if r.status != 200:
                return []
            rows = await r.json()
    except Exception as e:
        print("paprika markets error:", e)
        return []
    out = []
    for d in rows or []:
        q = ((d.get("quotes") or {}).get("USD") or {})
        sym = (d.get("symbol") or "").upper()
        price = q.get("price")
        if not sym or not price:
            continue
        cid = d.get("id") or sym.lower()
        _id_sym[cid] = sym
        out.append({
            "id": cid,
            "symbol": sym,
            "name": d.get("name") or sym,
            "current_price": price,
            "price_change_percentage_24h": q.get("percent_change_24h"),
            "price_change_percentage_7d_in_currency": q.get("percent_change_7d"),
            "total_volume": q.get("volume_24h"),
            "market_cap": q.get("market_cap"),
        })
    out.sort(key=lambda x: x.get("market_cap") or 0, reverse=True)
    return out[:250]


_markets_cache = {"ts": 0.0, "data": []}


async def get_markets(force=False):
    if not force and time.time() - _markets_cache["ts"] < 120:
        return _markets_cache["data"]
    data = await api_get("/coins/markets", {
        "vs_currency": "usd", "order": "market_cap_desc", "per_page": 250,
        "page": 1, "sparkline": "false",
        "price_change_percentage": "24h,7d",
    })
    if not data:
        data = await paprika_markets()
    if data:
        for c in data:
            cid, sym = c.get("id"), (c.get("symbol") or "").upper()
            if cid and sym:
                _id_sym[cid] = sym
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


def ema(vals, period):
    """میانگین متحرک نمایی؛ آخرین مقدار را برمی‌گرداند."""
    if not vals or len(vals) < period:
        return None
    k = 2.0 / (period + 1)
    e = sum(vals[:period]) / period
    for v in vals[period:]:
        e = v * k + e * (1 - k)
    return e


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


def fmt_big(v):
    """نمایش خوانای اعداد بزرگ: ۹۰۰ میلیارد، ۳۰ میلیارد ..."""
    try:
        v = float(v or 0)
    except Exception:
        return "—"
    if v >= 1e12:
        return f"{v / 1e12:.2f} تریلیون $"
    if v >= 1e9:
        return f"{v / 1e9:.2f} میلیارد $"
    if v >= 1e6:
        return f"{v / 1e6:.1f} میلیون $"
    return f"{v:,.0f} $"


def fmt_price(p):
    if p is None:
        return "—"
    if p >= 100:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:,.4f}"
    return f"{p:.6f}"



STABLES = {"USDT", "USDC", "DAI", "BUSD", "TUSD", "FDUSD", "USDE", "USDS", "PYUSD",
           "USD1", "USDG", "RLUSD", "USDD", "GUSD", "USDP", "FIGR_HELOC", "U",
           "EURC", "EURT", "USTC", "USDT0", "USDX", "XAUT", "PAXG"}


def is_stable(coin):
    sym = (coin.get("symbol") or "").upper()
    if sym in STABLES:
        return True
    price = float(coin.get("current_price") or 0)
    ch = abs(float(coin.get("price_change_percentage_24h") or 0))
    return 0.97 <= price <= 1.03 and ch < 0.5


async def analyze_symbol(symbol):
    coin = await find_coin(symbol)
    if not coin or not coin.get("current_price"):
        return None
    if is_stable(coin):
        return None

    price = float(coin["current_price"])
    ohlc = await get_ohlc(coin["id"], 30)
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

    # ── مومنتوم EMA9/EMA21 (تأیید روند کوتاه‌مدت)
    ema_fast = ema(closes, 9)
    ema_slow = ema(closes, 21)
    if ema_fast and ema_slow:
        if ema_fast > ema_slow:
            score += 1
            reasons.append("مومنتوم کوتاه‌مدت صعودی (EMA9 بالای EMA21)")
        else:
            score -= 1
            reasons.append("مومنتوم کوتاه‌مدت نزولی (EMA9 زیر EMA21)")

    # ── تأیید حجم: حجم ۲۴ساعته نسبت به میانگین ۷روزه بازار
    vol24 = float(coin.get("total_volume") or 0)
    mcap = float(coin.get("market_cap") or 0)
    vol_ratio = (vol24 / mcap) if mcap else 0.0
    if vol_ratio >= 0.25:
        reasons.append(f"حجم ۲۴ساعته بالا ({vol_ratio * 100:.0f}٪ ارزش بازار) → نقدشوندگی خوب")
    elif vol_ratio and vol_ratio < 0.02:
        reasons.append("⚠️ حجم کم نسبت به ارزش بازار → ریسک نقدشوندگی")

    # ── هم‌جهتی با کانال‌های سیگنال تلگرام
    ch = channel_consensus((coin.get("symbol") or symbol).upper())
    if ch["n"] >= 1 and ch["bias"] == "BULL" and ch["bull"] > ch["bear"]:
        score += CH_WEIGHT
        reasons.append(f"📡 کانال‌های سیگنال صعودی ({ch['bull']} در برابر {ch['bear']})")
    elif ch["n"] >= 1 and ch["bias"] == "BEAR" and ch["bear"] > ch["bull"]:
        score -= CH_WEIGHT
        reasons.append(f"📡 کانال‌های سیگنال نزولی ({ch['bear']} در برابر {ch['bull']})")

    signal = "LONG" if score >= 2 else ("SHORT" if score <= -2 else "NEUTRAL")
    downgraded = False

    # ── فیلتر رژیم بازار + هم‌گرایی چند تایم‌فریم
    regime = await market_regime()
    rf = regime_filter(signal, regime)
    mtf = await mtf_confluence(coin["id"], signal)
    if signal in ("LONG", "SHORT") and mtf["against"] >= 1:
        # مخالفت تایم‌فریم بالاتر → سیگنال به خنثی تنزل می‌کند
        reasons.append("⚠️ تایم‌فریم بالاتر مخالف بود → سیگنال تنزل یافت")
        signal = "NEUTRAL"
        downgraded = True
    elif signal in ("LONG", "SHORT") and mtf["agree"] == 2:
        reasons.append("✅ تأیید هم‌زمان تایم‌فریم کوتاه‌مدت و میان‌مدت")
    if rf["lev_mult"] < 1.0 and signal in ("LONG", "SHORT"):
        reasons.append("🛡 فیلتر رژیم بازار → اهرم نصف شد")

    # ── ریسک بر پایه ATR: حد ضرر ۱.۵×ATR با سقف ۳٪ قیمت، تارگت ۱.۲×ریسک
    if atr:
        risk = min(atr * 1.5, price * 0.03)
    else:
        risk = price * 0.02
    risk = max(risk, price * 0.008)
    tp1_d, tp2_d = risk * 1.2, risk * 2.0
    if signal == "SHORT":
        tp, tp2, sl = price - tp1_d, price - tp2_d, price + risk
    else:
        tp, tp2, sl = price + tp1_d, price + tp2_d, price - risk

    sym_u = (coin.get("symbol") or symbol).upper()
    tv = {}
    try:
        tv = (await tv_scan([sym_u])).get(sym_u, {})
    except Exception as e:
        print("tv attach error:", sym_u, e)
    if tv:
        # تأیید یا تضعیف سیگنال با نمودار TradingView
        if signal == "LONG" and tv["score"] <= -1.2:
            reasons.append("⚠️ نمودار TradingView مخالف سیگنال بود")
        elif signal == "SHORT" and tv["score"] >= 1.2:
            reasons.append("⚠️ نمودار TradingView مخالف سیگنال بود")
        elif signal == "LONG" and tv["score"] >= 1.2:
            reasons.append("✅ تأیید نمودار TradingView (صعودی)")
        elif signal == "SHORT" and tv["score"] <= -1.2:
            reasons.append("✅ تأیید نمودار TradingView (نزولی)")

    return {
        "symbol": sym_u,
        "name": coin.get("name", ""),
        "price": price, "entry": price, "tp": tp, "tp2": tp2, "sl": sl,
        "atr": atr, "risk_pct": (risk / price * 100.0) if price else 0.0,
        "roi": (tp1_d / price * 100.0) if price else 0.0,
        "rsi": r, "ch24": ch24, "ch7": ch7,
        "support": min(lows[-30:]) if lows else price * 0.95,
        "resistance": max(highs[-30:]) if highs else price * 1.05,
        "signal": signal, "score": score, "score_raw": score,
        "downgraded": downgraded, "reasons": reasons,
        "regime": regime,
        "lev_mult": rf["lev_mult"] if signal in ("LONG", "SHORT") else 1.0,
        "regime_notes": rf["notes"],
        "mtf": mtf, "coin_id": coin["id"], "ch": ch,
        "closes": closes[-40:],
        "volume": coin.get("total_volume"), "mcap": coin.get("market_cap"),
        "tv": tv,
    }


# ─────────────────── رژیم بازار و هم‌گرایی چند تایم‌فریم ───────────────────
_regime_cache = {"ts": 0, "data": None}


async def market_regime(force=False):
    """رژیم کلی بازار: ترس‌وطمع + دامیننس BTC و روند ۲۴ساعته‌اش."""
    now = time.time()
    if not force and _regime_cache["data"] and now - _regime_cache["ts"] < 600:
        return _regime_cache["data"]
    fng_v, fng_txt = None, ""
    try:
        f = await api_get("/fng/?limit=1", base="https://api.alternative.me")
        if f and f.get("data"):
            fng_v = int(f["data"][0].get("value") or 0)
            fng_txt = f["data"][0].get("value_classification", "")
    except Exception as e:
        print("regime fng error:", e)
    dom, dom_chg = None, 0.0
    try:
        g = await global_data()
        if g and g.get("data"):
            dom = float((g["data"].get("market_cap_percentage") or {}).get("btc") or 0)
    except Exception as e:
        print("regime global error:", e)
    if dom:
        conn = db()
        c = conn.cursor()
        c.execute("SELECT ts, dom FROM regime_snap ORDER BY ts DESC LIMIT 1")
        row = c.fetchone()
        if row and now - row[0] > 3600:
            dom_chg = dom - float(row[1] or dom)
        if not row or now - row[0] > 1800:
            c.execute("INSERT INTO regime_snap(ts, dom, fng) VALUES(?,?,?)",
                      (int(now), dom, fng_v or 0))
            conn.commit()
        conn.close()
    regime = {"fng": fng_v, "fng_txt": fng_txt, "dom": dom, "dom_chg": dom_chg}
    _regime_cache.update({"ts": now, "data": regime})
    return regime


FNG_FA = {"Extreme Fear": "ترس شدید", "Fear": "ترس", "Neutral": "خنثی",
          "Greed": "طمع", "Extreme Greed": "طمع شدید"}


def fng_fa(txt):
    return FNG_FA.get((txt or "").strip(), txt or "")


def regime_filter(signal, regime):
    """فیلتر رژیم: در ترس شدید LONG و در طمع شدید SHORT مسدود/محدود می‌شود."""
    fng = regime.get("fng") or 50
    dom_chg = regime.get("dom_chg") or 0.0
    notes, lev_mult, blocked = [], 1.0, False
    if fng <= 20:
        notes.append(f"ترس شدید (F&G={fng}) → ورودهای LONG پرریسک‌اند")
        if signal == "LONG":
            lev_mult = 0.5
    elif fng <= 35:
        notes.append(f"ترس بازار (F&G={fng}) → اهرم نصف")
        lev_mult = 0.5
    elif fng >= 80:
        notes.append(f"طمع شدید (F&G={fng}) → ریسک ریزش ناگهانی")
        if signal == "SHORT":
            lev_mult = 0.5
    elif fng >= 65:
        notes.append(f"طمع بازار (F&G={fng}) → اهرم نصف")
        lev_mult = 0.5
    if dom_chg >= 1.0:
        notes.append(f"دامیننس BTC {dom_chg:+.1f}٪ بالا رفته → فشار روی آلت‌کوین‌ها")
        if signal == "LONG":
            lev_mult = min(lev_mult, 0.5)
    elif dom_chg <= -1.0:
        notes.append(f"دامیننس BTC {dom_chg:+.1f}٪ پایین آمده → چرخش سرمایه به آلت‌ها")
    return {"lev_mult": lev_mult, "notes": notes, "blocked": blocked}


async def tf_trend(coin_id, days, label):
    """روند یک تایم‌فریم با RSI و شیب میانگین متحرک."""
    try:
        ohlc = await get_ohlc(coin_id, days)
        if len(ohlc) < 20:
            await asyncio.sleep(0.5)
            ohlc = await get_ohlc(coin_id, days, ttl=0)
        closes = [float(x[4]) for x in ohlc]
        if len(closes) < 20:
            return {"label": label, "trend": "?", "rsi": None}
        r = rsi(closes, 14)
        sma = sum(closes[-20:]) / 20
        prev = sum(closes[-25:-5]) / 20 if len(closes) >= 25 else sma
        if closes[-1] > sma and sma >= prev:
            t = "UP"
        elif closes[-1] < sma and sma <= prev:
            t = "DOWN"
        else:
            t = "FLAT"
        return {"label": label, "trend": t, "rsi": r}
    except Exception as e:
        print("tf error:", e)
        return {"label": label, "trend": "?", "rsi": None}


async def mtf_confluence(coin_id, signal):
    """هم‌گرایی ۱ساعته و ۴ساعته با سیگنال؛ اگر مخالف باشند سیگنال تضعیف می‌شود."""
    tfs = [await tf_trend(coin_id, 1, "کوتاه‌مدت"), await tf_trend(coin_id, 7, "میان‌مدت")]
    agree, against = 0, 0
    for t in tfs:
        if signal == "LONG":
            if t["trend"] == "UP":
                agree += 1
            elif t["trend"] == "DOWN":
                against += 1
        elif signal == "SHORT":
            if t["trend"] == "DOWN":
                agree += 1
            elif t["trend"] == "UP":
                against += 1
    return {"tfs": tfs, "agree": agree, "against": against, "signal": signal,
            "ok": against == 0 and agree >= 1}


def mtf_text(mtf):
    icons = {"UP": "📈 صعودی", "DOWN": "📉 نزولی", "FLAT": "➖ خنثی", "?": "❔ نامشخص"}
    parts = [f"{t['label']}: {icons.get(t['trend'], '❔')}" for t in mtf["tfs"]]
    if mtf.get("signal") == "NEUTRAL":
        verdict = "🟡 سیگنال خنثی است"
    else:
        verdict = "✅ هم‌جهت با سیگنال" if mtf["ok"] else (
            "⚠️ مخالف سیگنال" if mtf["against"] else "🟡 تأیید کامل نشد")
    return " | ".join(parts) + f" → {verdict}"


# ─────────────────── پیشنهاد ترید: اسپات / فیوچرز ───────────────────
def trade_plan(a):
    """از تحلیل تکنیکال، دو پلن جدا می‌سازد: اسپات (بدون اهرم) و فیوچرز (با اهرم)."""
    price = a["price"]
    r = a["rsi"]
    sig = a["signal"]
    ch24 = a["ch24"]
    sup, res = a["support"], a["resistance"]
    atr = abs(a.get("atr") or 0) or price * 0.02

    # ── اسپات: فقط خرید، افق میان‌مدت، ورود پله‌ای روی اصلاح
    spot_score = 0
    spot_notes = []
    if sig == "LONG":
        spot_score += 2
        spot_notes.append("سیگنال تکنیکال صعودی است")
    elif sig == "SHORT":
        spot_score -= 2
        spot_notes.append("سیگنال نزولی؛ اسپات فعلاً صبر کند")
    if r is not None and r < 35:
        spot_score += 1
        spot_notes.append("RSI در ناحیه اشباع فروش (مناسب خرید پله‌ای)")
    elif r is not None and r > 65:
        spot_score -= 1
        spot_notes.append("RSI بالا؛ ورود اسپات ریسک دارد")
    if price <= sup * 1.05:
        spot_score += 1
        spot_notes.append("قیمت نزدیک حمایت")
    if price >= res * 0.97:
        spot_score -= 1
        spot_notes.append("قیمت زیر مقاومت؛ شکست تأیید نشده")

    if spot_score >= 2:
        spot_view = "خرید پله‌ای ✅"
        spot_entry = min(price, sup + (price - sup) * 0.4)
        spot_sl = sup * 0.97
        spot_tp1 = res if res > price * 1.02 else price + 2 * atr
        spot_tp2 = spot_tp1 + (spot_tp1 - spot_entry) * 0.6
        spot_horizon = "چند روز تا چند هفته"
    elif spot_score <= -1:
        spot_view = "صبر / عدم ورود ⛔"
        spot_entry = sup
        spot_sl = sup * 0.94
        spot_tp1 = price
        spot_tp2 = res
        spot_horizon = "تا برگشت به حمایت"
    else:
        spot_view = "نظاره‌گر 🟡"
        spot_entry = sup + (price - sup) * 0.3
        spot_sl = sup * 0.96
        spot_tp1 = res
        spot_tp2 = res * 1.05
        spot_horizon = "منتظر تثبیت"

    # ── فیوچرز: دو طرفه، اهرم پیشنهادی بر اساس ATR
    atr_pct = atr / price * 100.0 if price else 2.0
    lev = 3 if atr_pct < 2 else (5 if atr_pct < 4 else 10)
    lev = max(1, int(round(lev * (a.get("lev_mult") or 1.0))))
    rk = max(min(atr * 1.5, price * 0.03), price * 0.008)
    if sig == "LONG":
        fut_side = "LONG 🟢"
        fut_entry = price
        fut_sl = price - rk
        fut_tp1 = price + rk * 1.2
        fut_tp2 = price + rk * 2.0
    elif sig == "SHORT":
        fut_side = "SHORT 🔴"
        fut_entry = price
        fut_sl = price + rk
        fut_tp1 = price - rk * 1.2
        fut_tp2 = price - rk * 2.0
    else:
        fut_side = "بدون پوزیشن 🟡"
        fut_entry = price
        fut_sl = price - rk
        fut_tp1 = price + rk * 1.2
        fut_tp2 = price + rk * 2.0

    rr = abs(fut_tp1 - fut_entry) / abs(fut_entry - fut_sl) if fut_entry != fut_sl else 0
    liq = price * (1 - 1.0 / lev * 0.9) if sig != "SHORT" else price * (1 + 1.0 / lev * 0.9)

    return {
        "spot": {"view": spot_view, "score": spot_score, "entry": spot_entry,
                 "sl": spot_sl, "tp1": spot_tp1, "tp2": spot_tp2,
                 "horizon": spot_horizon, "notes": spot_notes},
        "fut": {"side": fut_side, "lev": lev, "entry": fut_entry, "sl": fut_sl,
                "tp1": fut_tp1, "tp2": fut_tp2, "rr": rr, "liq": liq,
                "atr_pct": atr_pct},
    }


def plan_text(a):
    p = trade_plan(a)
    sp, ft = p["spot"], p["fut"]
    notes = "\n".join(f"├ {html.escape(n)}" for n in sp["notes"]) or "├ دیتای کافی نبود"
    return (
        "\n\n🅰️ <b>پیشنهاد اسپات (بدون اهرم)</b>\n"
        f"├ نظر: <b>{sp['view']}</b>\n"
        f"├ ورود پله‌ای: <code>${fmt_price(sp['entry'])}</code>\n"
        f"├ هدف ۱: <code>${fmt_price(sp['tp1'])}</code>\n"
        f"├ هدف ۲: <code>${fmt_price(sp['tp2'])}</code>\n"
        f"├ حد ضرر: <code>${fmt_price(sp['sl'])}</code>\n"
        f"└ افق نگهداری: {sp['horizon']}\n"
        f"{notes}\n\n"
        "🅱️ <b>پیشنهاد فیوچرز (اهرم‌دار)</b>\n"
        f"├ جهت: <b>{ft['side']}</b>\n"
        f"├ اهرم پیشنهادی: <b>{ft['lev']}x</b> (ایزوله)\n"
        f"├ ورود: <code>${fmt_price(ft['entry'])}</code>\n"
        f"├ هدف ۱: <code>${fmt_price(ft['tp1'])}</code>\n"
        f"├ هدف ۲: <code>${fmt_price(ft['tp2'])}</code>\n"
        f"├ حد ضرر: <code>${fmt_price(ft['sl'])}</code>\n"
        f"├ R/R هدف ۱: <b>{ft['rr']:.2f}</b>\n"
        f"└ ⚠️ لیکویید تقریبی: <code>${fmt_price(ft['liq'])}</code>\n"
        f"<i>نوسان ATR: {ft['atr_pct']:.2f}% — اهرم بالاتر از این، ریسک لیکویید دارد.</i>"
        + _context_block(a)
    )


def _context_block(a):
    out = []
    mtf = a.get("mtf")
    if mtf:
        out.append(f"\n\n🧭 <b>هم‌گرایی تایم‌فریم</b>\n└ {mtf_text(mtf)}")
    rg = a.get("regime") or {}
    if rg.get("fng") is not None:
        dom = f"{rg['dom']:.1f}%" if rg.get("dom") else "—"
        blk = [f"\n\n🌡 <b>رژیم بازار</b>",
               f"├ ترس و طمع: <b>{rg['fng']}</b> ({html.escape(fng_fa(rg.get('fng_txt')) )})",
               f"├ دامیننس BTC: <b>{dom}</b> ({rg.get('dom_chg') or 0:+.2f}٪)"]
        for n in (a.get("regime_notes") or []):
            blk.append(f"├ {html.escape(n)}")
        blk.append(f"└ اثر روی پیشنهاد: <b>{'اهرم نصف شد 🛡' if (a.get('lev_mult') or 1) < 1 else 'بدون محدودیت ✅'}</b>")
        out.append("\n".join(blk))
    return "".join(out)


# ─────────────────── ثبت و ارزیابی پیشنهادها ───────────────────
def save_prediction(a):
    """هر سیگنال غیرخنثی را ثبت می‌کند: یک ردیف فیوچرز و (در صورت خرید پله‌ای) یک ردیف اسپات."""
    if a["signal"] not in ("LONG", "SHORT"):
        return None
    p = trade_plan(a)
    ft, sp = p["fut"], p["spot"]
    rows = [("fut", ft["tp1"], ft["tp2"], ft["sl"])]
    if sp.get("score", 0) >= 2:          # فقط وقتی پلن اسپات واقعاً «خرید پله‌ای» است
        rows.append(("spot", sp["tp1"], sp["tp2"], sp["sl"]))
    conn = db()
    c = conn.cursor()
    pid = None
    for kind, tp1, tp2, sl in rows:
        c.execute("SELECT id FROM predictions WHERE symbol=? AND signal=? "
                  "AND kind=? AND status='OPEN'", (a["symbol"], a["signal"], kind))
        if c.fetchone():
            continue
        c.execute("INSERT INTO predictions(symbol, kind, signal, entry, tp1, tp2, sl, ts) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (a["symbol"], kind, a["signal"], a["price"],
                   tp1, tp2, sl, int(time.time())))
        if pid is None:
            pid = c.lastrowid
    conn.commit()
    conn.close()
    return pid


def open_predictions(limit=10):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT id, symbol, signal, entry, tp1, tp2, sl, ts FROM predictions "
              "WHERE status='OPEN' ORDER BY id DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return rows


def last_predictions(limit=10):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT id, symbol, signal, entry, tp1, tp2, sl, ts, status, "
              "result, exit_price, closed_ts FROM predictions "
              "ORDER BY id DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return rows


def close_prediction(pid, status, result, exit_price, max_up, max_down):
    conn = db()
    conn.execute("UPDATE predictions SET status=?, result=?, exit_price=?, "
                 "closed_ts=?, max_up=MAX(COALESCE(max_up,0), ?), "
                 "max_down=MIN(COALESCE(max_down,0), ?) WHERE id=?",
                 (status, result, exit_price, int(time.time()),
                  max_up, max_down, pid))
    conn.commit()
    conn.close()


def eval_summary():
    conn = db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM predictions")
    total = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM predictions WHERE status='OPEN'")
    open_n = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM predictions WHERE result='CORRECT'")
    correct = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM predictions WHERE result='TP1'")
    tp1 = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM predictions WHERE result='TP2'")
    tp2 = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM predictions WHERE result='SL'")
    sl = c.fetchone()[0]
    conn.close()
    closed = total - open_n
    correct = correct + tp1 + tp2
    acc = (correct / closed * 100.0) if closed else 0.0
    tpr = ((tp1 + tp2) / closed * 100.0) if closed else 0.0
    return {"total": total, "open": open_n, "closed": closed,
            "correct": correct, "tp1": tp1, "tp2": tp2, "sl": sl,
            "acc": acc, "tp_rate": tpr}


async def eval_predictions():
    """پیشنهادهای باز را با قیمت واقعی چک می‌کند: هدف خورد؟ حدضرر خورد؟"""
    rows = open_predictions(20)
    if not rows:
        return 0
    markets = await get_markets(force=True)
    price_map = {}
    for c in markets or []:
        price_map[(c.get("symbol") or "").upper()] = float(c.get("current_price") or 0)
    closed_n = 0
    conn = db()
    for pid, sym, sig, entry, tp1, tp2, sl, ts in rows:
        price = price_map.get(sym)
        if not price:
            continue
        up = (price - entry) / entry * 100.0 if entry else 0
        if sig == "SHORT":
            up = -up
        dn = up
        # ثبت بیشترین سود و ضرر شناور در طول عمر پیشنهاد
        try:
            conn.execute("UPDATE predictions SET max_up=MAX(COALESCE(max_up,0), ?), "
                         "max_down=MIN(COALESCE(max_down,0), ?) WHERE id=?",
                         (up, up, pid))
        except Exception:
            pass
        if sig == "LONG":
            if price >= tp2:
                close_prediction(pid, "CLOSED", "TP2", price, up, dn); closed_n += 1
            elif price >= tp1:
                close_prediction(pid, "CLOSED", "TP1", price, up, dn); closed_n += 1
            elif price <= sl:
                close_prediction(pid, "CLOSED", "SL", price, up, dn); closed_n += 1
            elif time.time() - ts > 7 * 86400:
                res = "CORRECT" if price > entry else "WRONG"
                close_prediction(pid, "CLOSED", res, price, up, dn); closed_n += 1
        else:
            if price <= tp2:
                close_prediction(pid, "CLOSED", "TP2", price, up, dn); closed_n += 1
            elif price <= tp1:
                close_prediction(pid, "CLOSED", "TP1", price, up, dn); closed_n += 1
            elif price >= sl:
                close_prediction(pid, "CLOSED", "SL", price, up, dn); closed_n += 1
            elif time.time() - ts > 7 * 86400:
                res = "CORRECT" if price < entry else "WRONG"
                close_prediction(pid, "CLOSED", res, price, up, dn); closed_n += 1
    try:
        conn.commit()
    except Exception:
        pass
    conn.close()
    return closed_n


def eval_text():
    s = eval_summary()
    rows = last_predictions(10)
    lines = ["╭── 🧪 <b>عملکرد ربات (۱۰ پیشنهاد آخر)</b> ──╮",
             f"│ 📌 کل پیشنهادها: <b>{s['total']}</b>",
             f"│ 🔓 باز: <b>{s['open']}</b> | 🔒 بسته: <b>{s['closed']}</b>",
             f"│ ✅ درست: <b>{s['correct']}</b> | ❌ غلط: <b>{s['closed'] - s['correct']}</b>",
             f"│ 🎯 هدف ۱: <b>{s['tp1']}</b> | 🎯 هدف ۲: <b>{s['tp2']}</b>",
             f"│ 🛑 حدضرر: <b>{s['sl']}</b>",
             f"│ 📊 دقت پیش‌بینی: <b>{s['acc']:.1f}%</b>",
             f"│ 🏁 تحقق اهداف: <b>{s['tp_rate']:.1f}%</b>",
             "╰──────────────────────────────╯", ""]
    if not rows:
        lines.append("هنوز پیشنهادی ثبت نشده. کافیست یک نماد را تحلیل کنی تا سیگنال‌ها ثبت شوند.")
        return "\n".join(lines)
    icons = {"TP2": "🎯🎯", "TP1": "🎯", "SL": "🛑", "CORRECT": "✅",
             "WRONG": "❌", "": "⏳"}
    for pid, sym, sig, entry, tp1, tp2, sl, ts, status, result, exit_p, cts in rows:
        ic = icons.get(result, "⏳")
        side = "LONG 🟢" if sig == "LONG" else "SHORT 🔴"
        if status == "OPEN":
            lines.append(f"{ic} <b>{sym}</b> {side} — ورود <code>${fmt_price(entry)}</code> "
                         f"| هدف <code>${fmt_price(tp1)}</code> | در حال پیگیری")
        else:
            chg = (exit_p - entry) / entry * 100.0 if entry else 0
            if sig == "SHORT":
                chg = -chg
            lines.append(f"{ic} <b>{sym}</b> {side} — ورود <code>${fmt_price(entry)}</code> "
                         f"→ خروج <code>${fmt_price(exit_p)}</code> ({chg:+.2f}%)")
    lines.append("\n<i>هر پیشنهاد حداکثر ۷ روز پیگیری می‌شود؛ سپس درست/غلط ثبت می‌شود.</i>")
    return "\n".join(lines)


async def eval_loop(app):
    await asyncio.sleep(60)
    while True:
        try:
            await eval_predictions()
        except Exception as e:
            print("eval loop error:", e)
        await asyncio.sleep(600)


# ─────────────────── جمع‌بندی کانال‌های سیگنال تلگرام ───────────────────
BULL_WORDS = ("bullish", "long", "buy", "target", "targets", "tp1", "tp2", "accumulate",
              "breakout", "pump", "upward", "higher", "support holds", "بخر", "صعودی", "خرید")
BEAR_WORDS = ("bearish", "short", "sell", "dump", "invalid", "invalidation", "breakdown",
              "lower", "rejected", "drop", "downside", "فروش", "نزولی")
SYM_RE = re.compile(r"[\$#]([A-Za-z][A-Za-z0-9]{1,5})\b")
SKIP_SYM = {"USD", "USDT", "USDC", "BUSD", "DAI", "LONG", "SHORT", "TP", "SL", "VIP",
            "BTC", "ETH", "TOTAL", "ALTCOINS", "MARKET", "UPDATE", "PLAN", "NEWS"}


def ch_bias(txt):
    low = txt.lower()
    b = sum(1 for w in BULL_WORDS if re.search(r"\b" + re.escape(w), low))
    r = sum(1 for w in BEAR_WORDS if re.search(r"\b" + re.escape(w), low))
    # پست‌های ستاپ‌محور: «Entry / Targets / Invalid» بدون کلمه صریح
    if re.search(r"\b(entry|targets?|tp1|tp2)\b", low) and not re.search(r"\b(short|sell)\b", low):
        b += 1
    if re.search(r"\b(invalid|invalidation|stop)\b", low) and re.search(r"\b(short|sell)\b", low):
        r += 1
    if b > r:
        return "BULL"
    if r > b:
        return "BEAR"
    return "FLAT"


NUM_RE = re.compile(r"(\d+(?:[.,]\d+)?)")


def _nums(seg, limit=4):
    out = []
    for m in NUM_RE.findall(seg):
        try:
            v = float(m.replace(",", ""))
        except Exception:
            continue
        if v > 0:
            out.append(v)
        if len(out) >= limit:
            break
    return out


def ch_levels(body):
    """استخراج ورود / تارگت‌ها / حد ابطال از متن پست کانال."""
    low = body.lower()
    lv = {"entry": None, "t1": None, "t2": None, "t3": None, "invalid": None}

    def seg(start_kw, end_kws):
        i = low.find(start_kw)
        if i < 0:
            return ""
        j = len(low)
        for e in end_kws:
            k = low.find(e, i + len(start_kw))
            if k > 0:
                j = min(j, k)
        return body[i:j]

    ent = _nums(seg("entry", ["target", "tp", "invalid", "stop", "take"]), 2)
    if ent:
        lv["entry"] = sum(ent) / len(ent)
    tg = _nums(seg("target", ["invalid", "stop", "entry"]), 3)
    for i, v in enumerate(tg):
        lv[f"t{i+1}"] = v
    inv = _nums(seg("invalid", ["entry", "target"]), 1)
    if inv:
        lv["invalid"] = inv[0]

    # اعتبارسنجی: بدون ورود معتبر، تارگت‌ها بی‌معنا هستند
    e = lv["entry"]
    if e:
        for k in ("t1", "t2", "t3"):
            v = lv[k]
            if v and not (0.2 * e <= v <= 10 * e):
                lv[k] = None
        if lv["invalid"] and not (0.2 * e <= lv["invalid"] <= 2 * e):
            lv["invalid"] = None
        # ترتیب صعودی/نزولی تارگت‌ها باید با جهت ستاپ بخواند
        tps = [lv[k] for k in ("t1", "t2", "t3") if lv[k]]
        if len(tps) >= 2 and not (tps == sorted(tps) or tps == sorted(tps, reverse=True)):
            lv["t1"] = lv["t2"] = lv["t3"] = None
    else:
        lv["t1"] = lv["t2"] = lv["t3"] = None
        lv["invalid"] = None
    return lv


def ch_parse(xml_bytes, source):
    """استخراج نماد + جهت از پست‌های یک کانال."""
    try:
        txt = xml_bytes.decode("utf-8", "ignore")
    except Exception:
        return []
    out = []
    for it in re.findall(r"<item>(.*?)</item>", txt, re.S):
        link = re.search(r"<link>(.*?)</link>", it, re.S)
        desc = re.search(r"<description>(.*?)</description>", it, re.S)
        date = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        if not desc:
            continue
        body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(desc.group(1)))).strip()
        if not body:
            continue
        ts = int(time.time())
        if date:
            try:
                from email.utils import parsedate_to_datetime
                ts = int(parsedate_to_datetime(date.group(1)).timestamp())
            except Exception:
                pass
        if time.time() - ts > CH_MAX_AGE:
            continue
        syms = {m.upper() for m in SYM_RE.findall(body)} - SKIP_SYM
        if not syms:
            continue
        bias = ch_bias(body)
        lv = ch_levels(body)
        for sym in list(syms)[:4]:
            out.append({"source": source, "symbol": sym, "bias": bias,
                        "ts": ts, "link": (link.group(1).strip() if link else ""),
                        "txt": body[:400], **lv})
    return out


async def fetch_channels(force=False):
    """خواندن کانال‌های سیگنال و ذخیره جهت هر نماد."""
    if not force and time.time() - _ch_cache["ts"] < CH_INTERVAL:
        return
    conn = db()
    c = conn.cursor()
    for ch, name in CH_FEEDS:
        try:
            raw = b""
            for attempt in range(2):
                s = await get_session()
                async with s.get(CH_RSS.format(ch=ch),
                                timeout=aiohttp.ClientTimeout(total=20)) as r:
                    if r.status == 200:
                        raw = await r.read()
                        break
                await asyncio.sleep(2.0 + attempt * 2)
            if not raw:
                continue
            posts = ch_parse(raw, name)
            for p in posts:
                c.execute("SELECT 1 FROM ch_seen WHERE link=?", (p["link"],))
                if c.fetchone():
                    continue
                c.execute("INSERT OR IGNORE INTO ch_seen(link, ts) VALUES(?,?)",
                          (p["link"], int(time.time())))
                c.execute("INSERT INTO ch_signals(source, symbol, bias, ts, link, txt,"
                          " entry, t1, t2, t3, invalid) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (p["source"], p["symbol"], p["bias"], p["ts"], p["link"],
                           p["txt"], p.get("entry"), p.get("t1"), p.get("t2"),
                           p.get("t3"), p.get("invalid")))
            await asyncio.sleep(1.2)
        except Exception as e:
            print("channel fetch error", ch, e)
    c.execute("DELETE FROM ch_signals WHERE ts < ?", (int(time.time()) - 7 * 86400,))
    conn.commit()
    conn.close()
    _ch_cache["ts"] = time.time()


_ch_cache = {"ts": 0}


def channel_consensus(symbol):
    """جهت‌گیری کانال‌های سیگنال درباره یک نماد."""
    sym = symbol.upper()
    conn = db()
    c = conn.cursor()
    cutoff = int(time.time()) - 48 * 3600
    c.execute("SELECT source, bias, ts, link, txt, entry, t1, t2, t3, invalid "
              "FROM ch_signals WHERE symbol=? AND ts>=? ORDER BY ts DESC LIMIT 12",
              (sym, cutoff))
    rows = c.fetchall()
    conn.close()
    bull = sum(1 for r in rows if r[1] == "BULL")
    bear = sum(1 for r in rows if r[1] == "BEAR")
    srcs = sorted({r[0] for r in rows})
    if bull > bear:
        bias = "BULL"
    elif bear > bull:
        bias = "BEAR"
    else:
        bias = "FLAT"
    lv = {"entry": None, "t1": None, "t2": None, "t3": None, "invalid": None}
    for r in rows:
        for i, k in enumerate(("entry", "t1", "t2", "t3", "invalid")):
            if lv[k] is None and len(r) > 5 + i and r[5 + i]:
                lv[k] = r[5 + i]
    return {"bias": bias, "bull": bull, "bear": bear, "n": len(rows),
            "sources": srcs, "last": rows[0] if rows else None, **lv}


def ch_text(ch):
    if not ch["n"]:
        return "📡 کانال‌های سیگنال: چیزی درباره این نماد نبود"
    fa = {"BULL": "صعودی 🟢", "BEAR": "نزولی 🔴", "FLAT": "خنثی 🟡"}[ch["bias"]]
    out = [f"📡 <b>جمع‌بندی کانال‌های سیگنال</b>: <b>{fa}</b> "
           f"({ch['bull']} صعودی / {ch['bear']} نزولی از {ch['n']} پست)",
           f"├ منابع: {html.escape(' ، '.join(ch['sources']))}"]
    lv = []
    if ch.get("entry"):
        lv.append(f"ورود ${fmt_price(ch['entry'])}")
    tps = [ch.get(k) for k in ("t1", "t2", "t3") if ch.get(k)]
    if tps:
        lv.append("تارگت " + " → ".join(f"${fmt_price(v)}" for v in tps))
    if ch.get("invalid"):
        lv.append(f"ابطال زیر ${fmt_price(ch['invalid'])}")
    if lv:
        out.append("├ سطوح کانال‌ها: " + " | ".join(lv))
    last = ch.get("last")
    if last and len(last) > 3 and last[3]:
        out.append(f"└ <a href=\"{html.escape(last[3])}\">آخرین پست کانال</a>")
    return "\n".join(out)


async def channels_loop(app):
    await asyncio.sleep(45)
    while True:
        try:
            await fetch_channels()
        except Exception as e:
            print("channels loop error:", e)
        await asyncio.sleep(CH_INTERVAL)


# ───────────────────────── اخبار ─────────────────────────
import xml.etree.ElementTree as ET
import urllib.parse

_news_cache = {"ts": 0.0, "items": []}
_tr_cache = {}


async def translate_fa(text):
    text = (text or "").strip()
    if not text:
        return ""
    if text in _tr_cache:
        return _tr_cache[text]
    try:
        s = await get_session()
        url = ("https://translate.googleapis.com/translate_a/single"
               "?client=gtx&sl=en&tl=fa&dt=t&q=" + urllib.parse.quote(text[:900]))
        async with s.get(url) as r:
            if r.status != 200:
                return text
            data = await r.json(content_type=None)
        out = "".join(seg[0] for seg in data[0] if seg and seg[0])
        out = (out or text).strip()
        if len(_tr_cache) > 800:
            _tr_cache.clear()
        _tr_cache[text] = out
        return out
    except Exception:
        return text


def _parse_feed(xml_bytes, source):
    items = []
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return items
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = (it.findtext("pubDate") or "").strip()
        if not title or not link:
            continue
        ts = 0
        try:
            from email.utils import parsedate_to_datetime
            ts = int(parsedate_to_datetime(pub).timestamp())
        except Exception:
            ts = int(time.time())
        items.append({"title": title, "link": link, "ts": ts,
                      "source": source})
    return items


async def fetch_news(force=False, limit=12):
    if not force and _news_cache["items"] and \
            time.time() - _news_cache["ts"] < 300:
        return _news_cache["items"]
    s = await get_session()
    all_items = []
    for source, url in NEWS_FEEDS:
        try:
            async with s.get(url, headers={"User-Agent": "Mozilla/5.0"}) as r:
                if r.status != 200:
                    continue
                raw = await r.read()
            all_items.extend(_parse_feed(raw, source))
        except Exception as e:
            print("news feed error", source, e)
    now = int(time.time())
    seen, uniq = set(), []
    for it in sorted(all_items, key=lambda x: -x["ts"]):
        if it["ts"] and now - it["ts"] > NEWS_MAX_AGE:
            continue
        key = it["title"].lower()[:80]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)
    _news_cache.update(ts=time.time(), items=uniq[:40])
    return _news_cache["items"]


BREAK_WORDS = ("etf", "sec ", "hack", "exploit", "lawsuit", "ban", "fed ",
               "rate cut", "rate hike", "bankrupt", "listing", "delist",
               "halts", "approval", "approve", "record high", "all-time high",
               "crash", "plunge", "surge", "partnership", "acquisition")


def is_breaking(title):
    t = " " + (title or "").lower() + " "
    return any(w in t for w in BREAK_WORDS)


async def news_text(limit=10):
    items = await fetch_news(force=True)
    if not items:
        return None
    lines = ["╭── 📰 <b>آخرین اخبار کریپتو</b> ──╮"]
    for i, it in enumerate(items[:limit], 1):
        fa = await translate_fa(it["title"])
        t = time.strftime("%H:%M", time.gmtime(it["ts"] + IR_TZ_OFFSET))
        flag = "🚨 " if is_breaking(it["title"]) else ""
        lines.append(
            f"│ {i}. {flag}<a href=\"{html.escape(it['link'])}\">"
            f"{html.escape(fa[:150])}</a>\n"
            f"│    <i>{html.escape(it['source'])} • {t} تهران</i>")
    lines.append("╰──────────────────────────╯")
    lines.append("\n⏱ هر ۱۵ دقیقه فیدها چک می‌شن و خبر فوری همین‌جا اعلام می‌شه.")
    return "\n".join(lines)


async def news_loop(app):
    """هر ۱۵ دقیقه خبرهای جدید را برای کاربران رادار می‌فرستد."""
    await asyncio.sleep(30)
    while True:
        try:
            items = await fetch_news(force=True)
            conn = db()
            c = conn.cursor()
            c.execute("SELECT link FROM news_seen")
            known = {r[0] for r in c.fetchall()}
            conn.close()
            fresh = [it for it in items if it["link"] not in known]
            # اولین اجرا: همه را seen کن تا اسپم نشود
            if not known:
                conn = db()
                conn.executemany(
                    "INSERT OR IGNORE INTO news_seen(link, ts) VALUES(?,?)",
                    [(it["link"], it["ts"]) for it in items])
                conn.commit()
                conn.close()
                fresh = []
            else:
                fresh = [it for it in fresh if is_breaking(it["title"])]
                if fresh:
                    conn = db()
                    conn.executemany(
                        "INSERT OR IGNORE INTO news_seen(link, ts) VALUES(?,?)",
                        [(it["link"], it["ts"]) for it in fresh])
                    conn.commit()
                    conn.close()
                    for uid in rt_users():
                        for it in fresh[:5]:
                            fa = await translate_fa(it["title"])
                            await app.bot.send_message(
                                uid,
                                f"🚨 <b>خبر فوری</b>\n"
                                f"<a href=\"{html.escape(it['link'])}\">"
                                f"{html.escape(fa[:200])}</a>\n"
                                f"<i>{html.escape(it['source'])}</i>",
                                parse_mode="HTML", disable_web_page_preview=True)
                            await asyncio.sleep(0.4)
        except Exception as e:
            print("news loop error:", e)
        await asyncio.sleep(NEWS_INTERVAL)


# ───────────────────────── خلاصه روزانه ─────────────────────────
async def build_digest():
    fng = await api_get("/fng/?limit=1", base="https://api.alternative.me")
    glob = await global_data()
    markets = await get_markets(force=True)
    lines = ["╭── 🗓 <b>خلاصه روزانه بازار</b> ──╮"]

    if glob and glob.get("data"):
        g = glob["data"]
        mc = (g.get("total_market_cap") or {}).get("usd") or 0
        vol = (g.get("total_volume") or {}).get("usd") or 0
        btc_d = (g.get("market_cap_percentage") or {}).get("btc") or 0
        eth_d = (g.get("market_cap_percentage") or {}).get("eth") or 0
        chg = g.get("market_cap_change_percentage_24h_usd") or 0
        lines.append(f"│ 🌍 مارکت‌کپ: <b>${mc/1e12:.2f}T</b> ({chg:+.2f}%)")
        lines.append(f"│ 💦 حجم ۲۴ساعته: <b>${vol/1e9:.1f}B</b>")
        lines.append(f"│ 🟠 دامیننس BTC: <b>{btc_d:.1f}%</b> | ETH: <b>{eth_d:.1f}%</b>")
    if fng and fng.get("data"):
        d0 = fng["data"][0]
        lines.append(f"│ 😨 ترس و طمع: <b>{d0.get('value')}</b> "
                     f"({html.escape(d0.get('value_classification',''))})")
    lines.append("╰──────────────────────────╯")

    if markets:
        key = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE"]
        by_sym = {(c0.get("symbol") or "").upper(): c0 for c0 in markets}
        lines.append("\n💎 <b>قیمت‌های کلیدی</b>")
        for k in key:
            c0 = by_sym.get(k)
            if not c0:
                continue
            lines.append(f"├ <b>{k}</b> <code>${fmt_price(c0.get('current_price'))}</code> "
                         f"({(c0.get('price_change_percentage_24h') or 0):+.2f}%)")
        gain = sorted(markets, key=lambda x: -(x.get("price_change_percentage_24h") or 0))[:5]
        lose = sorted(markets, key=lambda x: (x.get("price_change_percentage_24h") or 0))[:5]
        lines.append("\n🚀 <b>بیشترین رشد ۲۴ساعته</b>")
        for c0 in gain:
            lines.append(f"├ <b>{(c0.get('symbol') or '').upper()}</b> "
                         f"{(c0.get('price_change_percentage_24h') or 0):+.2f}% — "
                         f"<code>${fmt_price(c0.get('current_price'))}</code>")
        lines.append("\n🔻 <b>بیشترین ریزش ۲۴ساعته</b>")
        for c0 in lose:
            lines.append(f"├ <b>{(c0.get('symbol') or '').upper()}</b> "
                         f"{(c0.get('price_change_percentage_24h') or 0):+.2f}% — "
                         f"<code>${fmt_price(c0.get('current_price'))}</code>")

    items = await fetch_news(force=True)
    if items:
        lines.append("\n📰 <b>مهم‌ترین اخبار</b>")
        for it in items[:6]:
            fa = await translate_fa(it["title"])
            lines.append(f"├ <a href=\"{html.escape(it['link'])}\">"
                         f"{html.escape(fa[:120])}</a>")
    return "\n".join(lines)


async def digest_loop(app):
    await asyncio.sleep(45)
    last_day = None
    while True:
        try:
            now = time.time() + IR_TZ_OFFSET
            tm = time.gmtime(now)
            day = (tm.tm_year, tm.tm_yday)
            if tm.tm_hour == DIGEST_HOUR_IR and day != last_day:
                last_day = day
                text = await build_digest()
                conn = db()
                c = conn.cursor()
                c.execute("SELECT user_id FROM digest_users WHERE enabled=1")
                users = [r[0] for r in c.fetchall()]
                conn.close()
                for uid in users:
                    try:
                        await app.bot.send_message(uid, text, parse_mode="HTML",
                                                   disable_web_page_preview=True)
                    except Exception as e:
                        print("digest send error", uid, e)
        except Exception as e:
            print("digest loop error:", e)
        await asyncio.sleep(120)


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


def _spark(d, box, vals, color):
    """خط روند کوچک داخل کادر."""
    x0, y0, x1, y1 = box
    if not vals or len(vals) < 2:
        return
    vmin, vmax = min(vals), max(vals)
    rng = (vmax - vmin) or 1
    n = len(vals)
    pts = []
    for i, v in enumerate(vals):
        x = x0 + (x1 - x0) * i / (n - 1)
        y = y1 - (y1 - y0) * (v - vmin) / rng
        pts.append((x, y))
    d.line(pts, fill=color, width=3, joint="curve")
    d.ellipse([pts[-1][0] - 4, pts[-1][1] - 4, pts[-1][0] + 4, pts[-1][1] + 4],
              fill=color)


def make_banner(a):
    """بنر فشرده و تمیز ستاپ (۹۰۰×۴۰۰) — بدون فضای خالی."""
    W, H = 900, 400
    img = Image.new("RGB", (W, H), (12, 16, 24))
    d = ImageDraw.Draw(img)

    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)],
               fill=(int(12 + 14 * t), int(16 + 18 * t), int(24 + 26 * t)))

    accent = (0, 214, 128) if a["signal"] == "LONG" else (
        (255, 78, 96) if a["signal"] == "SHORT" else (255, 190, 60))
    soft = (0, 60, 40) if a["signal"] == "LONG" else (
        (66, 20, 28) if a["signal"] == "SHORT" else (62, 46, 14))

    d.rounded_rectangle([16, 16, W - 16, H - 16], radius=20,
                        fill=(19, 24, 34), outline=(40, 50, 68), width=2)
    d.rounded_rectangle([16, 16, 22, H - 16], radius=3, fill=accent)

    f_sym, f_px, f_med, f_sm, f_xs = (_font(38, True), _font(30, True),
                                      _font(24, True), _font(18), _font(15))

    # ── ردیف بالا: نماد + پیل سیگنال
    d.text((46, 34), f"{a['symbol']}/USDT", font=f_sym, fill=(238, 243, 250))
    nw = d.textlength(f"{a['symbol']}/USDT", font=f_sym)
    d.text((46 + nw + 14, 52), (a.get("name") or "")[:22], font=f_sm,
           fill=(126, 138, 158))

    label = {"LONG": "LONG ▲", "SHORT": "SHORT ▼", "NEUTRAL": "NEUTRAL •"}[a["signal"]]
    tw = d.textlength(label, font=f_med)
    d.rounded_rectangle([W - 46 - tw - 34, 34, W - 46, 82], radius=12, fill=accent)
    d.text((W - 46 - tw - 17, 44), label, font=f_med, fill=(9, 13, 19))

    # ── قیمت + تغییر ۲۴ ساعته
    d.text((46, 96), f"${fmt_price(a['price'])}", font=f_px, fill=(240, 245, 252))
    pw = d.textlength(f"${fmt_price(a['price'])}", font=f_px)
    ch_col = (0, 214, 128) if a["ch24"] >= 0 else (255, 78, 96)
    d.text((46 + pw + 14, 106), f"{a['ch24']:+.2f}% 24h", font=f_sm, fill=ch_col)

    # ── اسپارک‌لاین سمت راست
    closes = a.get("closes") or []
    if len(closes) >= 2:
        _spark(d, (W - 250, 96, W - 46, 140), closes, accent)

    d.line([(46, 156), (W - 46, 156)], fill=(40, 50, 68), width=1)

    # ── سه کادر ورود / تارگت / حد ضرر
    boxes = [("ENTRY", a["entry"], (232, 238, 246)),
             ("TAKE PROFIT", a["tp"], (0, 214, 128)),
             ("STOP LOSS", a["sl"], (255, 78, 96))]
    bw = (W - 92 - 24) // 3
    for i, (t, v, col) in enumerate(boxes):
        x = 46 + i * (bw + 12)
        d.rounded_rectangle([x, 174, x + bw, 250], radius=14,
                            fill=(26, 33, 46), outline=(40, 50, 68), width=1)
        d.text((x + 16, 188), t, font=f_xs, fill=(126, 138, 158))
        d.text((x + 16, 210), f"${fmt_price(v)}", font=f_med, fill=col)

    # ── نوار آمار پایین
    rsi_txt = f"{a['rsi']:.1f}" if a["rsi"] is not None else "n/a"
    stats = [("RSI", rsi_txt), ("7d", f"{a['ch7']:+.2f}%"),
             ("ROI", f"{a['roi']:+.1f}%"),
             ("SUP", f"${fmt_price(a['support'])}"),
             ("RES", f"${fmt_price(a['resistance'])}")]
    sw = (W - 92) // len(stats)
    for i, (k, v) in enumerate(stats):
        x = 46 + i * sw
        d.text((x, 272), k, font=f_xs, fill=(110, 122, 142))
        d.text((x, 292), v, font=f_sm, fill=(206, 214, 226))

    d.line([(46, 336), (W - 46, 336)], fill=(40, 50, 68), width=1)
    d.text((46, 350),
           f"GapCrypto Radar  •  {time.strftime('%H:%M', time.gmtime(time.time() + IR_TZ_OFFSET))} Tehran  •  CoinGecko",
           font=f_xs, fill=(104, 116, 136))
    lev = a.get("lev_mult") or 1.0
    if a["signal"] in ("LONG", "SHORT"):
        d.text((W - 46 - d.textlength(f"lev x{lev:g}", font=f_xs), 350),
               f"lev x{lev:g}", font=f_xs, fill=(104, 116, 136))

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
        f"│ 🕒 {time.strftime('%H:%M:%S', time.gmtime(time.time() + IR_TZ_OFFSET))} تهران\n"
        f"╰───────────────────────────╯\n\n"
        f"🎯 <b>نقاط کلیدی</b>\n"
        f"├ 🟢 ورود: <code>${fmt_price(a['entry'])}</code>\n"
        f"├ 🎯 تارگت: <code>${fmt_price(a['tp'])}</code>\n"
        f"├ 🛑 حد ضرر: <code>${fmt_price(a['sl'])}</code>\n"
        f"├ 🛡 حمایت: <code>${fmt_price(a['support'])}</code>\n"
        f"└ 🚧 مقاومت: <code>${fmt_price(a['resistance'])}</code>\n\n"
        f"🧠 <b>دلایل</b>\n{reasons}\n\n"
        f"📊 RSI: <b>{rsi_txt}</b> | 24h: <b>{a['ch24']:+.2f}%</b> | 7d: <b>{a['ch7']:+.2f}%</b>\n"
        + (f"💎 ارزش بازار: <b>{fmt_big(a['mcap'])}</b> | حجم ۲۴ساعته: <b>{fmt_big(a.get('volume') or 0)}</b>\n"
           if a.get("mcap") else "")
        + tv_text(a)
        + (ch_text(a["ch"]) if a.get("ch") else "")
        + plan_text(a) +
        "\n\n⚖️ <i>تحلیل خودکار است و توصیه سرمایه‌گذاری نیست.</i>"
    )


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 تحلیل ارز", callback_data="btn_analyze"),
         InlineKeyboardButton("🚀 پامپ و داغ‌ها", callback_data="btn_pumps")],
        [InlineKeyboardButton("⭐ واچ‌لیست من", callback_data="btn_watchlist"),
         InlineKeyboardButton("🧮 ماشین‌حساب ریسک", callback_data="btn_calc")],
        [InlineKeyboardButton("📰 اخبار لحظه‌ای", callback_data="btn_news"),
         InlineKeyboardButton("🗓 خلاصه روزانه", callback_data="btn_digest")],
        [InlineKeyboardButton("🔔 سرویس‌های هشدار", callback_data="btn_svc"),
         InlineKeyboardButton("🧪 عملکرد ربات", callback_data="btn_eval")],
        [InlineKeyboardButton("🏆 برترین‌های بازار", callback_data="btn_top"),
         InlineKeyboardButton("🎯 ارز پیشنهادی امروز", callback_data="btn_pick")],
        [InlineKeyboardButton("⚙️ وضعیت ربات", callback_data="btn_status")],
    ])


def back_btn():
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")]])


def rt_btn(on):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔕 خاموش کردن" if on else "✅ روشن کردن",
                              callback_data="btn_rt_toggle")],
        [InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")],
    ])


def sub_on(uid, kind):
    conn = db()
    c = conn.cursor()
    if kind == "rt":
        c.execute("SELECT enabled FROM rt_users WHERE user_id=?", (uid,))
        row = c.fetchone()
        conn.close()
        return bool(row[0]) if row else False
    c.execute("SELECT enabled FROM alert_subs WHERE user_id=? AND kind=?", (uid, kind))
    row = c.fetchone()
    conn.close()
    return bool(row[0]) if row else False


def sub_toggle(uid, kind):
    val = 0 if sub_on(uid, kind) else 1
    conn = db()
    conn.execute("INSERT INTO alert_subs(user_id, kind, enabled) VALUES(?,?,?) "
                 "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
                 (uid, kind, val))
    if kind == "rt":
        conn.execute("INSERT INTO rt_users(user_id, enabled) VALUES(?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled",
                     (uid, val))
    conn.commit()
    conn.close()
    return val


def track_btn(uid):
    on = sub_on(uid, "track")
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔕 خاموش کردن هشدار جهت" if on else "✅ روشن کردن هشدار جهت",
                              callback_data="btn_track_toggle")],
        [InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")],
    ])


def whale_btn(uid):
    on = sub_on(uid, "whale")
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔕 خاموش کردن هشدار نهنگ" if on else "✅ روشن کردن هشدار نهنگ",
                              callback_data="btn_whale_toggle")],
        [InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")],
    ])


def svc_panel(uid):
    rt_on = sub_on(uid, "rt")
    tr_on = sub_on(uid, "track")
    wh_on = sub_on(uid, "whale")
    n_on = sum([rt_on, tr_on, wh_on])
    mark = lambda v: "🟢 روشن" if v else "⚪ خاموش"
    text = (
        "╭── 🔔 <b>سرویس‌های هشدار</b> ──╮\n"
        f"│ ⚡ رادار لحظه‌ای: <b>{mark(rt_on)}</b>\n"
        "│   └ جهش/ریزش/انفجار حجم، کندل ۱ دقیقه‌ای\n"
        f"│ 🧭 رصد جهت بازار: <b>{mark(tr_on)}</b>\n"
        "│   └ تغییر جهت نمادهای رصدشده\n"
        f"│ 🐋 ردیاب نهنگ: <b>{mark(wh_on)}</b>\n"
        "│   └ معاملات بزرگ‌تر از حد آستانه\n"
        "├──────────────\n"
        f"│ وضعیت کل: <b>{n_on} از ۳ روشن</b>\n"
        "╰──────────────────────╯\n\n"
        "با یک لمس هر کدوم رو روشن/خاموش کن؛ نیازی به دستور نیست."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(("🔕 خاموش کردن رادار" if rt_on else "✅ روشن کردن رادار"),
                              callback_data="btn_rt_toggle")],
        [InlineKeyboardButton(("🔕 خاموش کردن رصد جهت" if tr_on else "✅ روشن کردن رصد جهت"),
                              callback_data="btn_track_toggle")],
        [InlineKeyboardButton(("🔕 خاموش کردن ردیاب نهنگ" if wh_on else "✅ روشن کردن ردیاب نهنگ"),
                              callback_data="btn_whale_toggle")],
        [InlineKeyboardButton("✅ روشن کردن همه" if n_on < 3 else "🔕 خاموش کردن همه",
                              callback_data="btn_svc_all")],
        [InlineKeyboardButton("🔙 بازگشت به منو", callback_data="btn_back")],
    ])
    return text, kb


def whale_text(uid):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol, side, ts, usd, price FROM whale_alerts "
              "ORDER BY ts DESC LIMIT 8")
    rows = c.fetchall()
    conn.close()
    on = sub_on(uid, "whale")
    head = ("╭── 🐋 <b>ردیاب نهنگ</b> ──╮\n"
            f"│ وضعیت تو: <b>{'روشن ✅' if on else 'خاموش 🔕'}</b>\n"
            f"│ آستانه: <b>${WHALE_MIN_USD:,.0f}</b> (نهنگ بزرگ ${WHALE_MEGA_USD:,.0f})\n"
            "│ منبع: معاملات واقعی MEXC / Gate\n"
            "╰──────────────────────╯\n")
    if not rows:
        return head + ("\nهنوز معامله بزرگی ثبت نشده.\n"
                       "با دکمه پایین روشنش کن تا اولین حرکت نهنگ رو بگیری.")
    lines = []
    for sym, side, ts, usd, price in rows:
        icon = "🐋" if usd >= WHALE_MEGA_USD else "🐳"
        side_fa = "خرید 🟢" if side == "buy" else "فروش 🔴"
        t = time.strftime("%H:%M", time.gmtime(ts + IR_TZ_OFFSET))
        lines.append(f"├ {icon} <b>{sym}</b> — {side_fa} — <b>${usd:,.0f}</b>\n"
                     f"│   💰 <code>${fmt_price(price)}</code> | 🕒 {t} تهران")
    return head + "\n" + "\n".join(lines)


# ───────────────────────── هندلرها ─────────────────────────
START_TEXT = (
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
        "├ ⚡ رادار لحظه‌ای کندل ۱ دقیقه‌ای\n"
        "├ 📰 اخبار ترجمه‌شده + خلاصه روزانه\n"
        "├ 🧮 ماشین‌حساب ریسک و حجم پوزیشن\n"
        "├ 🅰️🅱️ پلن جدا اسپات و فیوچرز هر پیشنهاد\n"
        "├ 🧪 ارزیابی خودکار دقت پیش‌بینی‌ها\n"
        "├ 🧭 رصد جهت و مومنتوم نمادهای پیشنهادی\n"
        "├ 🐋 ردیاب معاملات بزرگ نهنگ‌ها\n"
        "└ ⭐ واچ‌لیست + هشدار خودکار پس‌زمینه\n\n"
        "دستورها: <code>/add BTC</code> ، <code>/list</code> ، <code>/rt on</code> ، <code>/news</code> ، <code>/digest</code> ، <code>/calc</code> ، <code>/eval</code> ، <code>/pick</code> ، <code>/track</code> ، <code>/whale</code> ، <code>/help</code>\n"
        "یا فقط نماد رو بفرست (مثل <code>ETH</code> یا «بیت کوین»)."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        # کیبورد قدیمی (ReplyKeyboard) نسخه‌های قبلی رو پاک می‌کنیم
        tmp = await update.message.reply_text(
            "🧹 کیبورد قدیمی حذف شد...", reply_markup=ReplyKeyboardRemove())
        try:
            await tmp.delete()
        except Exception:
            pass
        await update.message.reply_text(
            START_TEXT, reply_markup=main_menu(), parse_mode="HTML")
    else:
        await update.callback_query.message.edit_text(
            START_TEXT, reply_markup=main_menu(), parse_mode="HTML")


async def action(data, msg, uid, context, edit=True):
    """اجرای یک اکشن منو؛ هم برای دکمه شیشه‌ای هم برای دکمه/دستور متنی."""
    send = msg.edit_text if edit else msg.reply_text

    if data == "btn_back":
        return await send(START_TEXT, reply_markup=main_menu(), parse_mode="HTML")

    if data == "btn_analyze":
        context.user_data["waiting"] = True
        await send(
            "╭── 📊 <b>تحلیل زنده</b> ──╮\n"
            "│ نماد رو بفرست:\n"
            "│ مثلاً <code>BTC</code> یا <code>SOL</code>\n"
            "╰──────────────────╯",
            parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_pumps":
        await send("⏳ دارم بازار رو اسکن می‌کنم...")
        markets = await get_markets(force=True)
        if not markets:
            return await send(
                "❌ دریافت دیتای بازار ناموفق بود. کمی بعد دوباره امتحان کن.",
                reply_markup=back_btn())

        hot = []
        for c in markets:
            ch = float(c.get("price_change_percentage_24h") or 0)
            vol = float(c.get("total_volume") or 0)
            mc = float(c.get("market_cap") or 0) or 1
            ratio = vol / mc
            if is_stable(c):
                continue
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
        await send("\n".join(lines), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_watchlist":
        uid = uid
        conn = db()
        c = conn.cursor()
        c.execute("SELECT symbol FROM watchlist WHERE user_id=?", (uid,))
        rows = c.fetchall()
        conn.close()
        items = "\n".join(f"├ ⭐ <code>{r[0]}</code>" for r in rows) if rows \
            else "│ هنوز چیزی اضافه نکردی!"
        await send(
            f"╭── ⭐ <b>واچ‌لیست تو</b> ──╮\n{items}\n╰──────────────────╯\n\n"
            "افزودن: <code>/add SOL</code>\nحذف: <code>/remove SOL</code>\n"
            "هشدارها هر ۵ دقیقه خودکار چک می‌شن.",
            parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_digest":
        await send("⏳ در حال ساخت خلاصه روزانه...")
        txt = await build_digest()
        await send(txt, parse_mode="HTML", reply_markup=back_btn(),
                   disable_web_page_preview=True)
        return

    if data == "btn_news":
        await send("⏳ در حال گرفتن خبرها...")
        nt = await news_text(limit=10)
        if nt:
            await send(nt, parse_mode="HTML", reply_markup=back_btn(),
                       disable_web_page_preview=True)
            return
        fng = await api_get("/fng/?limit=1", base="https://api.alternative.me")
        glob = await global_data()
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

        await send("\n".join(lines), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_rt_toggle":
        conn = db()
        c = conn.cursor()
        c.execute("SELECT enabled FROM rt_users WHERE user_id=?", (uid,))
        row = c.fetchone()
        newv = 0 if (row and row[0]) else 1
        c.execute("INSERT INTO rt_users(user_id, enabled) VALUES(?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled",
                  (uid, newv))
        c.execute("INSERT INTO alert_subs(user_id, kind, enabled) VALUES(?,?,?) "
                  "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
                  (uid, "rt", newv))
        conn.commit()
        conn.close()
        return await action("btn_svc", msg, uid, context, edit=edit)

    if data == "btn_rt":
        conn = db()
        c = conn.cursor()
        c.execute("SELECT enabled FROM rt_users WHERE user_id=?", (uid,))
        row = c.fetchone()
        conn.close()
        on = bool(row[0]) if row else False
        syms = " ، ".join(rt_symbols())
        await send(
            "╭── ⚡ <b>رادار لحظه‌ای</b> ──╮\n"
            f"│ وضعیت تو: <b>{'روشن ✅' if on else 'خاموش 🔕'}</b>\n"
            "│ ⏱ هر ۲۰ ثانیه، کندل ۱ دقیقه‌ای\n"
            f"│ 🎯 نمادها: <code>{syms}</code>\n"
            "╰──────────────────────╯\n\n"
            "روشن/خاموش با دکمه پایین 👇\n"
            "افزودن نماد: <code>/add SOL</code> (به رادار هم اضافه می‌شود)",
            parse_mode="HTML", reply_markup=rt_btn(on))
        return

    if data == "btn_calc":
        await send(
            "╭── 🧮 <b>ماشین‌حساب ریسک</b> ──╮\n"
            "│ حجم پوزیشن رو دقیق حساب کن:\n"
            "│ <code>/calc ورود حدضرر سرمایه ریسک٪</code>\n"
            "│ مثال: <code>/calc 60000 58000 1000 2</code>\n"
            "│ یعنی ورود ۶۰٬۰۰۰، حدضرر ۵۸٬۰۰۰،\n"
            "│ سرمایه ۱۰۰۰ دلار، ریسک ۲٪\n"
            "╰──────────────────────────╯",
            parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_eval":
        await send("⏳ دارم پیشنهادهای قبلی رو با قیمت واقعی چک می‌کنم...")
        try:
            await eval_predictions()
        except Exception as e:
            print("eval error:", e)
        await send(eval_text(), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_top":
        await send("⏳ دارم برترین‌های بازار رو می‌چینم...")
        markets = await get_markets(force=True)
        if not markets:
            return await send(
                "❌ دریافت دیتای بازار ناموفق بود. کمی بعد دوباره امتحان کن.",
                reply_markup=back_btn())
        rows = [c for c in markets if not is_stable(c)]
        rows.sort(key=lambda c: float(c.get("market_cap") or 0), reverse=True)
        lines = ["╭── 🏆 <b>برترین‌های بازار</b> ──╮",
                 "│ مرتب‌شده بر اساس ارزش بازار (مارکت‌کپ)",
                 "╰──────────────────────────────╯", ""]
        for i, c in enumerate(rows[:15], 1):
            sym = (c.get("symbol") or "").upper()
            ch = float(c.get("price_change_percentage_24h") or 0)
            ch7 = float(c.get("price_change_percentage_7d_in_currency") or 0)
            mc = float(c.get("market_cap") or 0)
            vol = float(c.get("total_volume") or 0)
            arrow = "🟢" if ch >= 0 else "🔴"
            lines.append(
                f"{arrow} <b>{i}. {sym}</b> — {html.escape(c.get('name', ''))}\n"
                f"├ 💰 قیمت: <code>${fmt_price(c.get('current_price'))}</code>\n"
                f"├ 📈 ۲۴ساعته: <b>{ch:+.2f}%</b> | ۷روزه: <b>{ch7:+.2f}%</b>\n"
                f"├ 🏦 مارکت‌کپ: <b>{fmt_big(mc)}</b>\n"
                f"└ 💦 حجم ۲۴ساعته: <b>{fmt_big(vol)}</b>\n")
        lines.append("\n🎯 برای «بهترین ستاپ قابل معامله» دکمه ارز پیشنهادی امروز رو بزن.")
        await send("\n".join(lines), parse_mode="HTML", reply_markup=back_btn())
        return

    if data == "btn_pick":
        await send("🎯 دارم بازار رو غربال می‌کنم و بهترین ستاپ فعلی رو انتخاب می‌کنم...")
        res = await pick_best()
        if not res:
            return await send(
                "❌ الان ستاپ باکیفیتی پیدا نشد. بازار خنثی است؛ بهتره دست نگه داری.",
                parse_mode="HTML", reply_markup=back_btn())
        a, why = res[0]
        await send(pick_multi_text(res), parse_mode="HTML", reply_markup=back_btn())
        try:
            await msg.reply_photo(
                photo=InputFile(make_banner(a), filename="banner.png"),
                caption=f"🎯 ارز پیشنهادی: {a['symbol']}/USDT")
        except Exception as e:
            print("pick banner error:", e)
        return

    if data == "btn_track":
        await send(track_text(), parse_mode="HTML", reply_markup=track_btn(uid))
        return

    if data == "btn_track_toggle":
        sub_toggle(uid, "track")
        return await action("btn_svc", msg, uid, context, edit=edit)

    if data == "btn_whale":
        await send(whale_text(uid), parse_mode="HTML", reply_markup=whale_btn(uid))
        return

    if data == "btn_whale_toggle":
        sub_toggle(uid, "whale")
        return await action("btn_svc", msg, uid, context, edit=edit)

    if data == "btn_svc_all":
        on = [sub_on(uid, k) for k in ("rt", "track", "whale")]
        target = 0 if all(on) else 1
        conn = db()
        for k in ("rt", "track", "whale"):
            conn.execute("INSERT INTO alert_subs(user_id, kind, enabled) VALUES(?,?,?) "
                         "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
                         (uid, k, target))
        conn.execute("INSERT INTO rt_users(user_id, enabled) VALUES(?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled",
                     (uid, target))
        conn.commit()
        conn.close()
        return await action("btn_svc", msg, uid, context, edit=edit)

    if data == "btn_svc":
        text, kb = svc_panel(uid)
        await send(text, parse_mode="HTML", reply_markup=kb)
        return

    if data == "btn_status":
        n_hist = n_wl = n_ch = n_open = 0
        ch_ts = None
        try:
            conn = db()
            c = conn.cursor()
            for q in ("SELECT COUNT(*) FROM analysis_history",
                      "SELECT COUNT(*) FROM watchlist"):
                try:
                    c.execute(q)
                    v = c.fetchone()[0]
                except Exception:
                    v = 0
                if "analysis_history" in q:
                    n_hist = v
                else:
                    n_wl = v
            try:
                c.execute("SELECT COUNT(*), MAX(ts) FROM ch_signals")
                n_ch, ch_ts = c.fetchone()
            except Exception:
                pass
            try:
                c.execute("SELECT COUNT(*) FROM predictions WHERE status='OPEN'")
                n_open = c.fetchone()[0]
            except Exception:
                pass
            conn.close()
        except Exception as e:
            print("status error:", repr(e))
        ch_when = (datetime.fromtimestamp(ch_ts + IR_TZ_OFFSET * 3600,
                                          timezone.utc).strftime("%H:%M")
                   if ch_ts else "—")
        on = lambda b: "روشن ✅" if b else "خاموش 🔕"
        await send(
            "╭── ⚙️ <b>وضعیت ربات</b> ──╮\n"
            f"│ 💾 کل تحلیل‌های ذخیره‌شده: <b>{n_hist}</b>\n"
            f"│ ⭐ کل واچ‌لیست‌ها: <b>{n_wl}</b>\n"
            f"│ 🧪 پیش‌بینی‌های باز (در حال پیگیری): <b>{n_open}</b>\n"
            f"│ 📡 سیگنال کانال‌ها: <b>{n_ch}</b> پست"
            f" (آخرین به‌روزرسانی {ch_when} تهران)\n"
            "├──────────────\n"
            f"│ ⚡ رادار لحظه‌ای تو: {on(sub_on(uid, 'rt'))}\n"
            f"│ 🧭 رصد جهت بازار تو: {on(sub_on(uid, 'track'))}\n"
            f"│ 🐋 ردیاب نهنگ تو: {on(sub_on(uid, 'whale'))}\n"
            "├──────────────\n"
            "│ ⏱ اسکن تحلیل: <b>۵ دقیقه</b>\n"
            "│ ⚡ رادار لحظه‌ای: <b>هر ۲۰ ثانیه</b>\n"
            "│ 📡 کانال‌ها: <b>هر ۲۰ دقیقه</b>\n"
            "│ 🐋 نهنگ‌ها: <b>هر ۴۵ ثانیه</b>\n"
            "│ 🟢 وضعیت: فعال\n"
            "╰──────────────────────╯",
            parse_mode="HTML", reply_markup=back_btn())
        return


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    return await action(q.data, q.message, q.from_user.id, context, edit=True)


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


# دکمه‌های کیبورد نسخه قدیمی (Radar) → اکشن معادل در این نسخه
OLD_BUTTONS = {
    "📊 برترین‌ها": "btn_top",
    "🌍 وضعیت بازار": "btn_news",
    "📰 خبرها": "btn_news",
    "🗓 خلاصه روزانه": "btn_digest",
    "⚙️ وضعیت رصد": "btn_status",
    "🔕 قطع هشدارها": "btn_status",
    "✅ فعال‌سازی هشدارها": "btn_status",
}
OLD_BUTTONS.update({
    "⚡ رادار لحظه‌ای": "btn_svc",
    "🧭 رصد جهت بازار": "btn_svc",
    "🐋 ردیاب نهنگ": "btn_svc",
})

OLD_COMMANDS = {
    "top": "btn_top", "market": "btn_news", "news": "btn_news",
    "digest": "btn_digest", "status": "btn_status", "stop": "btn_status",
    "min": "btn_status",
}


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    norm = raw.replace("\u200c", "").replace("  ", " ")
    for k, v in OLD_BUTTONS.items():
        if norm == k.replace("\u200c", ""):
            return await action(v, update.message, update.effective_user.id,
                                context, edit=False)
    if raw in OLD_BUTTONS:
        return await action(OLD_BUTTONS[raw], update.message,
                            update.effective_user.id, context, edit=False)
    if raw.startswith("📈 تحلیل"):
        raw = raw.replace("📈 تحلیل", "").strip()
    if raw in FA_NAMES:
        raw = FA_NAMES[raw]
    if not re.fullmatch(r"[A-Za-z0-9]{2,12}(/USDT)?", raw):
        return await update.message.reply_text(
            "نماد معتبر بفرست، مثلاً <code>BTC</code> یا <code>ETH</code>.", parse_mode="HTML")

    context.user_data["waiting"] = False
    sym = raw.upper().replace("/USDT", "")
    msg = await update.message.reply_text(
        f"⏳ دارم <b>{sym}</b> رو تحلیل می‌کنم...", parse_mode="HTML")

    try:
        a = await asyncio.wait_for(analyze_symbol(sym), timeout=45)
    except asyncio.TimeoutError:
        print("analyze timeout:", sym)
        return await msg.edit_text(
            f"⏳ دیتای بازار برای <b>{sym}</b> کند جواب داد و تحلیل نصفه موند.\n"
            "چند لحظه بعد دوباره بفرستش؛ معمولاً بار دوم سریع جواب می‌ده.", parse_mode="HTML")
    except Exception as e:
        print("analyze error:", sym, repr(e))
        return await msg.edit_text(
            f"⚠️ تحلیل <b>{sym}</b> با خطا روبه‌رو شد. دوباره امتحان کن.", parse_mode="HTML")
    if not a:
        if sym in STABLES:
            return await msg.edit_text(
                f"🪙 <b>{sym}</b> یک استیبل‌کوین است؛ تحلیل تکنیکال و سیگنال برای آن معنا ندارد.",
                parse_mode="HTML")
        return await msg.edit_text(
            f"❌ نماد <b>{sym}</b> پیدا نشد یا دیتاش در دسترس نیست.", parse_mode="HTML")

    track_add(a["symbol"], a["price"])
    prev = last_analysis(a["symbol"])
    if prev is None or prev[1] != a["signal"]:
        save_analysis(a["symbol"], a["price"], a["signal"], a["rsi"])
        save_prediction(a)
    cnt = count_analysis(a["symbol"])

    await msg.edit_text(analysis_text(a, cnt), parse_mode="HTML")
    try:
        await update.message.reply_photo(
            photo=InputFile(make_banner(a), filename="banner.png"),
            caption=f"🎨 بنر ستاپ {a['symbol']}/USDT")
    except Exception as e:
        print("banner error:", e)
    await update.message.reply_text(
        "📊 نماد دیگه‌ای می‌خوای؟ فقط بفرستش. یا از منوی زیر انتخاب کن.",
        reply_markup=main_menu())


# ─────────────────── اسکنر نمودار TradingView ───────────────────
TV_URL = "https://scanner.tradingview.com/crypto/scan"
TV_COLS = ["close", "change", "volume",
           "RSI|60", "RSI|240",
           "Recommend.All|60", "Recommend.All|240",
           "EMA20|60", "EMA50|60", "SMA200|240",
           "ADX|60", "ATR|60", "relative_volume_10d_calc"]
_tv_cache = {"ts": 0.0, "data": {}}


def _tv_num(v):
    try:
        return float(v)
    except Exception:
        return None


async def tv_scan(symbols, ttl=180):
    """خواندن هم‌زمان چند نماد از اسکنر TradingView (یک درخواست برای همه).

    خروجی: {SYMBOL: {"price","chg","rsi60","rsi240","rec60","rec240",
                     "ema20","ema50","sma200","adx","atr","rvol","score","note"}}
    """
    syms = [s.upper() for s in symbols if s]
    if not syms:
        return {}
    now = time.time()
    if now - _tv_cache["ts"] < ttl and _tv_cache["data"]:
        hit = {s: _tv_cache["data"][s] for s in syms if s in _tv_cache["data"]}
        if len(hit) == len(syms):
            return hit
    body = {"symbols": {"tickers": [f"MEXC:{s}USDT" for s in syms],
                        "query": {"types": []}},
            "columns": TV_COLS}
    out = {}
    try:
        s = await get_session()
        async with s.post(TV_URL, json=body,
                          timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status != 200:
                print("tv scan status:", r.status)
                return {}
            d = await r.json()
    except Exception as e:
        print("tv scan error:", e)
        return {}
    for row in (d or {}).get("data", []):
        tick = (row.get("s") or "").split(":")[-1]
        sym = tick.replace("USDT", "")
        v = row.get("d") or []
        if len(v) < len(TV_COLS):
            continue
        (price, chg, vol, r60, r240, rec60, rec240,
         e20, e50, s200, adx, atr, rvol) = v[:13]
        price = _tv_num(price)
        if not price:
            continue
        r60, r240 = _tv_num(r60), _tv_num(r240)
        rec60, rec240 = _tv_num(rec60), _tv_num(rec240)
        e20, e50, s200 = _tv_num(e20), _tv_num(e50), _tv_num(s200)
        adx, atr, rvol = _tv_num(adx), _tv_num(atr), _tv_num(rvol)

        # ── امتیاز جهت‌دار نمودار: منفی = نزولی، مثبت = صعودی
        sc, note = 0.0, []
        if rec60 is not None:
            sc += rec60 * 2.0
        if rec240 is not None:
            sc += rec240 * 2.0
        if r60 is not None:
            if r60 < 30:
                sc += 0.8; note.append("RSI۱ساعته اشباع فروش")
            elif r60 > 70:
                sc -= 0.8; note.append("RSI۱ساعته اشباع خرید")
        if r240 is not None:
            if r240 < 32:
                sc += 0.6; note.append("RSI۴ساعته اشباع فروش")
            elif r240 > 68:
                sc -= 0.6; note.append("RSI۴ساعته اشباع خرید")
        if e20 and e50:
            sc += 0.5 if e20 > e50 else -0.5
        if s200:
            sc += 0.5 if price > s200 else -0.5
        if adx is not None:
            if adx >= 25:
                note.append(f"روند قوی (ADX {adx:.0f})")
            elif adx < 18:
                sc *= 0.7
                note.append("بازار بی‌روند (ADX پایین)")
        if rvol is not None and rvol >= 1.5:
            note.append(f"حجم نسبی {rvol:.1f}×")
        out[sym] = {"price": price, "chg": _tv_num(chg), "vol": _tv_num(vol),
                    "rsi60": r60, "rsi240": r240, "rec60": rec60, "rec240": rec240,
                    "ema20": e20, "ema50": e50, "sma200": s200,
                    "adx": adx, "atr": atr, "rvol": rvol,
                    "score": sc, "note": note}
    if out:
        _tv_cache.update(ts=time.time(), data=out)
    return out


def tv_text(a):
    """خط خلاصه نمودار TradingView برای کارت تحلیل/پیشنهاد."""
    tv = a.get("tv")
    if not tv:
        return ""
    def f(x, d=1):
        return "—" if x is None else f"{x:.{d}f}"
    bias = "صعودی 🟢" if tv["score"] >= 1.2 else (
        "نزولی 🔴" if tv["score"] <= -1.2 else "خنثی 🟡")
    lines = ["\n\n📡 <b>نمودار TradingView</b>",
             f"├ نظر کلی: <b>{bias}</b> (امتیاز {tv['score']:+.1f})",
             f"├ RSI ۱ساعته/۴ساعته: <b>{f(tv['rsi60'])}</b> / <b>{f(tv['rsi240'])}</b>",
             f"├ Recommend.All: <b>{f(tv['rec60'], 2)}</b> / <b>{f(tv['rec240'], 2)}</b>",
             f"├ EMA20/50 (۱ساعته): <b>{fmt_price(tv['ema20']) if tv['ema20'] else '—'}</b> / "
             f"<b>{fmt_price(tv['ema50']) if tv['ema50'] else '—'}</b>",
             f"├ SMA200 (۴ساعته): <b>{fmt_price(tv['sma200']) if tv['sma200'] else '—'}</b>",
             f"├ ADX: <b>{f(tv['adx'])}</b> | حجم نسبی: <b>{f(tv['rvol'], 2)}×</b>"]
    if not tv["note"]:
        lines[-1] = lines[-1].replace("├ ADX", "└ ADX", 1)
    if tv["note"]:
        lines.append("└ " + " | ".join(html.escape(n) for n in tv["note"]))
    return "\n".join(lines) + "\n"


# ─────────────────── ارز پیشنهادی (بهترین ستاپ فعلی) ───────────────────
PICK_POOL = 24          # چند نماد از بازار غربال می‌شود
PICK_MIN_SCORE = 2      # حداقل قدرت سیگنال
PICK_ROTATE_H = 6       # هر نماد تا ۶ ساعت دوباره پیشنهاد نمی‌شود


def pick_recent():
    """نمادهایی که در بازه چرخش اخیر پیشنهاد شده‌اند."""
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol FROM pick_log WHERE ts>=?",
              (int(time.time()) - PICK_ROTATE_H * 3600,))
    rows = {r[0] for r in c.fetchall()}
    conn.close()
    return rows


def pick_log_add(symbol, signal, q):
    conn = db()
    conn.execute("INSERT INTO pick_log(symbol, ts, signal, q) VALUES(?,?,?,?)",
                 (symbol, int(time.time()), signal, q))
    conn.execute("DELETE FROM pick_log WHERE ts<?",
                 (int(time.time()) - 7 * 86400,))
    conn.commit()
    conn.close()


async def pick_best():
    """غربال پله‌ای بازار: بهترین ستاپ‌ها را برمی‌گرداند (لیست تا ۳ پیشنهاد).

    آستانه‌ها پله‌ای شل می‌شوند تا در بازار خنثی هم ربات چند گزینه واقعی داشته باشد:
      پله ۱: |score|>=2 و بدون مخالفت تایم‌فریم
      پله ۲: |score|>=1 و بدون مخالفت تایم‌فریم
      پله ۳: |score|>=1 با جریمه به‌ازای هر تایم‌فریم مخالف
    """
    markets = await get_markets(force=True)
    if not markets:
        return []
    pool = []
    for c in markets:
        try:
            vol = float(c.get("total_volume") or 0)
        except Exception:
            continue
        try:
            mc = float(c.get("market_cap") or 0)
        except Exception:
            mc = 0.0
        if vol < 20_000_000 or is_stable(c):
            continue
        if mc and mc < 50_000_000:      # ارزش بازار ناچیز = ریسک نقدشوندگی
            continue
        pool.append((vol, c))
    pool.sort(key=lambda x: -x[0])
    cands = [c for _, c in pool[:PICK_POOL * 2]]
    # اولویت به نمادهایی که کانال‌های سیگنال هم درباره‌شان حرف زده‌اند
    scored = []
    for c in cands:
        sym = (c.get("symbol") or "").upper()
        if not sym:
            continue
        ch = channel_consensus(sym)
        scored.append((abs(ch["bull"] - ch["bear"]) if ch["n"] else 0, c))
    scored.sort(key=lambda x: -x[0])
    cands = [c for _, c in scored][:PICK_POOL]

    recent = pick_recent()
    fresh = [c for c in cands if (c.get("symbol") or "").upper() not in recent]
    if len(fresh) >= 3:
        cands = fresh          # چرخش: نمادهای تازه‌تر اولویت دارند

    analyzed = []
    for c in cands:
        sym = (c.get("symbol") or "").upper()
        try:
            a = await analyze_symbol(sym)
        except Exception as e:
            print("pick analyze error", sym, e)
            continue
        if not a:
            continue
        analyzed.append(a)
        await asyncio.sleep(0.25)

    def _rank(a, tier):
        """امتیاز نهایی: قدرت سیگنال + هم‌جهتی تایم‌فریم + کانال + جهت ۲۴ساعته."""
        mtf = a.get("mtf") or {}
        ch = a.get("ch") or {}
        q = abs(a["score"]) * 2 + mtf.get("agree", 0) * 2
        if ch.get("n") and ((a["signal"] == "LONG" and ch.get("bias") == "BULL") or
                            (a["signal"] == "SHORT" and ch.get("bias") == "BEAR")):
            q += 2
        if a["signal"] == "LONG" and a["ch24"] > 0:
            q += 1
        if a["signal"] == "SHORT" and a["ch24"] < 0:
            q += 1
        q -= mtf.get("against", 0) * 1.5      # مخالفت تایم‌فریم = جریمه، نه رد کامل
        # ── تأیید نمودار TradingView
        tv = a.get("tv") or {}
        tvs = tv.get("score")
        if tvs is not None:
            if a["signal"] == "LONG":
                q += 2.0 if tvs >= 1.2 else (-3.0 if tvs <= -1.2 else 0.0)
            else:
                q += 2.0 if tvs <= -1.2 else (-3.0 if tvs >= 1.2 else 0.0)
        # ── وزن ارزش بازار (پروژه‌های بزرگ‌تر = اعتبار و نقدشوندگی بیشتر)
        try:
            mc = float(a.get("mcap") or 0)
        except Exception:
            mc = 0.0
        if mc > 0:
            q += max(0.0, min(2.5, math.log10(mc / 1e9) + 0.5))
        q -= (tier - 1) * 1.0                 # پله‌های شل‌تر امتیاز کمتری دارند
        if a["symbol"] in recent:
            q -= 1.5                          # نماد تکراری فقط اگر بهتر باشد
        return q

    tiers = [
        lambda a: abs(a["score"]) >= 2 and (a.get("mtf") or {}).get("against", 0) == 0,
        lambda a: abs(a["score"]) >= 1 and (a.get("mtf") or {}).get("against", 0) == 0,
        lambda a: abs(a["score"]) >= 1,
    ]
    chosen = []
    for tier, cond in enumerate(tiers, start=1):
        for a in analyzed:
            if a["signal"] == "NEUTRAL" or a.get("downgraded"):
                continue
            if not cond(a):
                continue
            a["_q"] = _rank(a, tier)
            a["_tier"] = tier
            chosen.append(a)
        if len(chosen) >= 3:
            break
    if not chosen:
        return []
    chosen.sort(key=lambda x: -x["_q"])
    out = []
    for a in chosen[:3]:
        mtf = a.get("mtf") or {}
        ch = a.get("ch") or {}
        why = (f"قدرت سیگنال {abs(a['score'])} | هم‌جهتی تایم‌فریم {mtf.get('agree', 0)} از ۲"
               + (" | تأیید کانال‌های سیگنال" if ch.get("n") else ""))
        tv = a.get("tv") or {}
        if tv.get("score") is not None:
            why += f" | نمودار TV {tv['score']:+.1f}"
        if a.get("mcap"):
            why += f" | ارزش بازار {fmt_big(a['mcap'])}"
        if mtf.get("against", 0):
            why += f" | ⚠️ {mtf['against']} تایم‌فریم مخالف"
        out.append((a, why))
    # ثبت خودکار پیشنهاد برای ارزیابی آینده + ثبت چرخش
    try:
        save_prediction(out[0][0])
        for a, _ in out:
            pick_log_add(a["symbol"], a["signal"], a["_q"])
    except Exception as e:
        print("pick save error:", e)
    return out


def _ch_levels(a):
    """سطوح اعلامی کانال‌های سیگنال (اگر وجود داشته باشد) برای کارت پیشنهاد."""
    ch = a.get("ch") or {}
    lv = []
    if ch.get("entry"):
        lv.append(f"ورود ${fmt_price(ch['entry'])}")
    tps = [ch.get(k) for k in ("t1", "t2", "t3") if ch.get(k)]
    if tps:
        lv.append("تارگت " + " → ".join(f"${fmt_price(v)}" for v in tps))
    if ch.get("invalid"):
        lv.append(f"ابطال زیر ${fmt_price(ch['invalid'])}")
    return ("│ 📡 سطوح کانال‌ها: " + " | ".join(lv) + "\n") if lv else ""


def pick_text(a, why):
    head = ("🟢 <b>پیشنهاد خرید (LONG)</b>" if a["signal"] == "LONG"
            else "🔴 <b>پیشنهاد فروش (SHORT)</b>")
    return (
        "╭── 🎯 <b>ارز پیشنهادی ربات</b> ──╮\n"
        f"│ {head}\n"
        f"│ نماد: <b>{a['symbol']}/USDT</b> ({html.escape(a.get('name') or '')})\n"
        f"│ قیمت: <b>${fmt_price(a['price'])}</b>\n"
        f"│ ۲۴ساعته: <b>{a['ch24']:+.2f}%</b> | ۷روزه: <b>{a['ch7']:+.2f}%</b>\n"
        f"│ RSI: <b>{a['rsi']:.1f}</b>\n"
        + (f"│ 💎 ارزش بازار: <b>{fmt_big(a['mcap'])}</b>\n" if a.get("mcap") else "")
        + f"│ دلیل انتخاب: {html.escape(why)}\n"
        + _ch_levels(a)
        + "╰──────────────────────╯\n\n"
        + analysis_text(a, count_analysis(a["symbol"]))
        + "\n\n⚠️ این پیشنهاد تحلیل خودکار ربات است، نه توصیه سرمایه‌گذاری. "
          "حجم پوزیشن و حدضرر را رعایت کن."
    )


def pick_alt_text(a, why, idx):
    """کارت خلاصه برای پیشنهادهای دوم و سوم."""
    head = "🟢 LONG" if a["signal"] == "LONG" else "🔴 SHORT"
    return (
        f"├ <b>{idx}.</b> <b>{a['symbol']}/USDT</b> — {head}\n"
        f"│ قیمت <b>${fmt_price(a['price'])}</b> | ورود <b>${fmt_price(a['entry'])}</b>\n"
        f"│ تارگت <b>${fmt_price(a['tp'])}</b> → <b>${fmt_price(a['tp2'])}</b> | "
        f"حدضرر <b>${fmt_price(a['sl'])}</b>\n"
        f"│ RSI <b>{a['rsi']:.1f}</b> | ۲۴ساعته <b>{a['ch24']:+.2f}%</b>\n"
        + (f"│ 💎 ارزش بازار <b>{fmt_big(a['mcap'])}</b>\n" if a.get("mcap") else "")
        + f"│ {html.escape(why)}"
    )


def pick_multi_text(res):
    """متن کامل: پیشنهاد اول با تحلیل کامل + دو گزینه جایگزین."""
    a, why = res[0]
    body = pick_text(a, why)
    if len(res) > 1:
        alts = "\n\n╭── 🔁 <b>گزینه‌های جایگزین</b> ──╮\n"
        alts += "\n".join(pick_alt_text(x, w, i)
                           for i, (x, w) in enumerate(res[1:], start=2))
        alts += "\n╰──────────────────────╯"
        body += alts
    return body


async def top_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await action("btn_top", update.message, update.effective_user.id,
                        context, edit=False)


async def pick_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("🎯 دارم بازار رو غربال می‌کنم...")
    try:
        res = await asyncio.wait_for(pick_best(), timeout=180)
    except asyncio.TimeoutError:
        return await msg.edit_text(
            "⏳ غربال بازار طول کشید؛ دوباره /pick بزن.", parse_mode="HTML")
    if not res:
        return await msg.edit_text(
            "❌ الان ستاپ باکیفیتی پیدا نشد. بازار خنثی است؛ بهتره دست نگه داری.",
            parse_mode="HTML")
    a, why = res[0]
    await msg.edit_text(pick_multi_text(res), parse_mode="HTML")
    try:
        await update.message.reply_photo(
            photo=InputFile(make_banner(a), filename="banner.png"),
            caption=f"🎯 ارز پیشنهادی: {a['symbol']}/USDT")
    except Exception as e:
        print("pick banner error:", e)


# ───────────────────────── رادار لحظه‌ای ─────────────────────────
async def rt_klines(sym):
    """کندل‌های ۱ دقیقه‌ای؛ خروجی: لیست (ts, open, high, low, close, vol) قدیمی→جدید."""
    s = await get_session()
    for url, src in RT_BASES:
        try:
            async with s.get(url.format(s=sym), timeout=aiohttp.ClientTimeout(total=4)) as r:
                if r.status != 200:
                    continue
                j = await r.json(content_type=None)
        except Exception:
            continue
        rows = []
        try:
            if src == "mexc":
                rows = [(int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]),
                         float(k[4]), float(k[5])) for k in j]
            elif src == "kucoin":
                rows = [(int(k[0]), float(k[1]), float(k[3]), float(k[4]),
                         float(k[2]), float(k[5])) for k in j][::-1]
            else:
                rows = [(int(k[0]), float(k[5]), float(k[3]), float(k[4]),
                         float(k[2]), float(k[6])) for k in j][::-1]
        except Exception:
            continue
        if len(rows) >= 25:
            return rows
    return []


def rt_detect(sym, rows):
    """روی آخرین کندل بسته‌شده تحلیل می‌کنه و لیست رویدادها را برمی‌گردونه."""
    if len(rows) < 25:
        return []
    cur = rows[-2]                     # آخرین کندل بسته‌شده
    ts, o, h, l, cl, v = cur
    prev_close = rows[-3][4]
    chg = (cl - prev_close) / prev_close * 100 if prev_close else 0.0
    avg_v = sum(r[5] for r in rows[-22:-2]) / 20 or 1e-9
    vmult = v / avg_v
    hi30 = max(r[2] for r in rows[-32:-2])
    lo30 = min(r[3] for r in rows[-32:-2])
    ev = []
    if abs(chg) >= RT_PUMP_PCT:
        ev.append(("pump" if chg > 0 else "dump", chg, vmult, cl, ts))
    if vmult >= RT_VOL_MULT:
        ev.append(("vol", chg, vmult, cl, ts))
    if cl >= hi30 * (1 + RT_BREAK_PCT / 100):
        ev.append(("break_up", chg, vmult, cl, ts))
    if cl <= lo30 * (1 - RT_BREAK_PCT / 100):
        ev.append(("break_down", chg, vmult, cl, ts))
    return ev


def rt_seen(sym, kind, candle_ts):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT 1 FROM rt_alerts WHERE symbol=? AND kind=? AND candle_ts=?",
              (sym, kind, candle_ts))
    ok = c.fetchone() is None
    conn.close()
    return ok


def rt_mark(sym, kind, candle_ts):
    conn = db()
    conn.execute("INSERT OR IGNORE INTO rt_alerts VALUES(?,?,?,?)",
                 (sym, kind, candle_ts, int(time.time())))
    conn.commit()
    conn.close()


def rt_users():
    conn = db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM rt_users WHERE enabled=1")
    rows = [r[0] for r in c.fetchall()]
    conn.close()
    return rows


def rt_symbols():
    syms = list(RT_DEFAULT)
    conn = db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT symbol FROM watchlist")
    for (x,) in c.fetchall():
        if x and x not in syms:
            syms.append(x)
    conn.close()
    return syms[:25]


RT_TITLES = {
    "pump": ("🚀", "جهش لحظه‌ای"),
    "dump": ("🔻", "ریزش لحظه‌ای"),
    "vol": ("💦", "انفجار حجم"),
    "break_up": ("⛰", "شکست سقف"),
    "break_down": ("🕳", "شکست کف"),
}


async def rt_alert_text(sym, kind, chg, vmult, price):
    icon, title = RT_TITLES[kind]
    return (
        f"{icon} <b>{title}: {sym}/USDT</b>\n"
        f"├ 💰 قیمت: <code>${fmt_price(price)}</code>\n"
        f"├ 📊 تغییر کندل ۱ دقیقه: <b>{chg:+.2f}%</b>\n"
        f"├ 💦 حجم: <b>{vmult:.1f}×</b> میانگین ۲۰ کندل\n"
        f"└ 🕒 {time.strftime('%H:%M:%S', time.gmtime(time.time() + IR_TZ_OFFSET))} تهران — کندل ۱ دقیقه‌ای"
    )


async def rt_scan(app):
    users = rt_users()
    if not users:
        return
    for sym in rt_symbols():
        try:
            rows = await rt_klines(sym)
            if not rows:
                continue
            for kind, chg, vmult, price, cts in rt_detect(sym, rows):
                if not rt_seen(sym, kind, cts):
                    continue
                rt_mark(sym, kind, cts)
                txt = await rt_alert_text(sym, kind, chg, vmult, price)
                for uid in users:
                    try:
                        await app.bot.send_message(uid, txt, parse_mode="HTML")
                    except Exception as e:
                        print("rt send error", uid, e)
                await asyncio.sleep(0.4)
            await asyncio.sleep(0.05)
        except Exception as e:
            print("rt scan error", sym, e)


async def rt_loop(app):
    await asyncio.sleep(10)
    while True:
        try:
            await rt_scan(app)
        except Exception as e:
            print("rt loop error:", e)
        await asyncio.sleep(RT_INTERVAL)


# ───────────────────────── رصد جهت و مومنتوم ─────────────────────────
def track_add(sym, price):
    """ثبت نماد در لیست رصد (هر نمادی که ربات تحلیل/پیشنهاد می‌دهد)."""
    if not sym or not price:
        return
    now = int(time.time())
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol FROM tracked WHERE symbol=?", (sym,))
    if c.fetchone():
        c.execute("UPDATE tracked SET last_price=?, last_ts=? WHERE symbol=?",
                  (float(price), now, sym))
    else:
        c.execute("INSERT INTO tracked(symbol, ts, first_price, last_price, last_ts, dir) "
                  "VALUES(?,?,?,?,?,?)", (sym, now, float(price), float(price), now, "FLAT"))
    c.execute("DELETE FROM tracked WHERE last_ts < ?", (now - TRACK_EXPIRE,))
    conn.commit()
    conn.close()


def tracked_symbols(limit=TRACK_MAX):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol FROM tracked ORDER BY last_ts DESC LIMIT ?", (limit,))
    rows = [r[0] for r in c.fetchall()]
    conn.close()
    return rows


def track_dir(chg15, chg60):
    if chg15 >= TRACK_MOVE and chg60 >= TRACK_MOVE:
        return "UP"
    if chg15 <= -TRACK_MOVE and chg60 <= -TRACK_MOVE:
        return "DOWN"
    return "FLAT"


TRACK_FA = {"UP": ("🟢", "صعودی"), "DOWN": ("🔴", "نزولی"), "FLAT": ("🟡", "خنثی")}


def track_save(sym, price, chg15, chg60, d):
    now = int(time.time())
    conn = db()
    c = conn.cursor()
    c.execute("INSERT INTO track_snap(symbol, ts, price, chg15, chg60, dir) "
              "VALUES(?,?,?,?,?,?)", (sym, now, price, chg15, chg60, d))
    c.execute("UPDATE tracked SET last_price=?, last_ts=?, dir=? WHERE symbol=?",
              (price, now, d, sym))
    c.execute("DELETE FROM track_snap WHERE ts < ?", (now - 3 * 86400,))
    conn.commit()
    conn.close()


def track_prev_dir(sym):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT dir FROM tracked WHERE symbol=?", (sym,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else "FLAT"


async def track_scan(app):
    """جهت و مومنتوم نمادهای رصدشده را از کندل‌های ۱ دقیقه‌ای حساب می‌کند."""
    syms = tracked_symbols()
    if not syms:
        return
    conn = db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM alert_subs WHERE kind='track' AND enabled=1")
    subs = [r[0] for r in c.fetchall()]
    conn.close()

    for sym in syms:
        try:
            rows = await rt_klines(sym)
            if not rows or len(rows) < 16:
                continue
            closes = [r[4] for r in rows]
            price = closes[-1]
            p15 = closes[-16] if len(closes) >= 16 else closes[0]
            p60 = closes[-61] if len(closes) >= 61 else closes[0]
            chg15 = (price / p15 - 1) * 100 if p15 else 0.0
            chg60 = (price / p60 - 1) * 100 if p60 else 0.0
            d = track_dir(chg15, chg60)
            prev = track_prev_dir(sym)
            track_save(sym, price, chg15, chg60, d)

            if d != prev and d != "FLAT" and subs:
                icon, fa = TRACK_FA[d]
                txt = (
                    f"{icon} <b>تغییر جهت بازار: {sym}/USDT</b>\n"
                    f"├ 💰 قیمت: <code>${fmt_price(price)}</code>\n"
                    f"├ ⏱ ۱۵ دقیقه: <b>{chg15:+.2f}%</b>\n"
                    f"├ 🕐 ۱ ساعت: <b>{chg60:+.2f}%</b>\n"
                    f"├ 🧭 جهت جدید: <b>{fa}</b> (قبلاً: {TRACK_FA.get(prev, ('', 'خنثی'))[1]})\n"
                    f"└ 🕒 {time.strftime('%H:%M:%S', time.gmtime(time.time() + IR_TZ_OFFSET))} تهران"
                )
                for uid in subs:
                    try:
                        await app.bot.send_message(uid, txt, parse_mode="HTML")
                    except Exception as e:
                        print("track send error", uid, e)
            await asyncio.sleep(0.05)
        except Exception as e:
            print("track scan error", sym, e)


_track_last = {"ts": 0.0}


async def track_loop(app):
    await asyncio.sleep(60)
    while True:
        try:
            await track_scan(app)
            _track_last["ts"] = time.time()
        except Exception as e:
            print("track loop error:", e)
        wait = TRACK_INTERVAL - (time.time() - _track_last["ts"])
        await asyncio.sleep(max(5.0, wait))


def track_text():
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol, last_price, dir, last_ts FROM tracked "
              "ORDER BY last_ts DESC LIMIT 15")
    rows = c.fetchall()
    lines = []
    for sym, price, d, ts in rows:
        c.execute("SELECT chg15, chg60 FROM track_snap WHERE symbol=? "
                  "ORDER BY ts DESC LIMIT 1", (sym,))
        sn = c.fetchone()
        ch15, ch60 = (sn[0], sn[1]) if sn else (0.0, 0.0)
        icon, fa = TRACK_FA.get(d or "FLAT", ("🟡", "خنثی"))
        lines.append(
            f"├ {icon} <b>{sym}</b> — {fa}\n"
            f"│   💰 <code>${fmt_price(price)}</code> | ۱۵m: <b>{ch15:+.2f}%</b> | ۱h: <b>{ch60:+.2f}%</b>")
    conn.close()
    if not lines:
        return ("╭── 🧭 <b>رصد جهت بازار</b> ──╮\n"
                "│ هنوز نمادی رصد نشده.\n"
                "│ کافیه یک نماد رو تحلیل کنی تا خودکار اضافه بشه.\n"
                "╰──────────────────────╯")
    return ("╭── 🧭 <b>رصد جهت بازار</b> ──╮\n"
            "│ نمادهایی که ربات تحلیل/پیشنهاد داده\n"
            "╰──────────────────────╯\n" + "\n".join(lines) +
            "\n\n🔔 هشدار تغییر جهت: <code>/track on</code>")


# ───────────────────────── ردیاب نهنگ ─────────────────────────
async def whale_trades(sym):
    """معاملات اخیر (قیمت، حجم، سمت) از MEXC یا Gate."""
    for url, src in WHALE_BASES:
        try:
            data = await api_get(url.format(s=sym), base="", raw=True)
            out = []
            if src == "mexc" and isinstance(data, list):
                for t in data:
                    out.append((float(t["price"]), float(t["qty"]),
                                "buy" if t.get("isBuyerMaker") is False else "sell",
                                int(t.get("time", 0)) // 1000))
            elif src == "gate" and isinstance(data, list):
                for t in data:
                    out.append((float(t["price"]), float(t["amount"]),
                                "buy" if str(t.get("side", "")).lower() == "buy" else "sell",
                                int(t.get("create_time", 0))))
            if out:
                return out
        except Exception as e:
            print("whale trades error", src, sym, e)
    return []


def whale_seen(sym, side, ts, usd):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT ts FROM whale_alerts WHERE symbol=? AND side=? ORDER BY ts DESC LIMIT 1",
              (sym, side))
    row = c.fetchone()
    conn.close()
    if row and time.time() - row[0] < WHALE_COOLDOWN:
        return True
    return False


def whale_mark(sym, side, usd, price, qty):
    conn = db()
    conn.execute("INSERT INTO whale_alerts(symbol, side, ts, usd, price, qty) VALUES(?,?,?,?,?,?)",
                 (sym, side, int(time.time()), usd, price, qty))
    conn.execute("DELETE FROM whale_alerts WHERE ts < ?", (int(time.time()) - 7 * 86400,))
    conn.commit()
    conn.close()


async def whale_scan(app):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM alert_subs WHERE kind='whale' AND enabled=1")
    subs = [r[0] for r in c.fetchall()]
    conn.close()
    if not subs:
        return
    sent = 0
    for sym in rt_symbols():
        if sent >= WHALE_MAX_ALERTS:
            break
        try:
            trades = await whale_trades(sym)
            if not trades:
                continue
            big = [(p, q, sd, ts) for (p, q, sd, ts) in trades if p * q >= WHALE_MIN_USD]
            if not big:
                continue
            big.sort(key=lambda x: x[0] * x[1], reverse=True)
            p, q, sd, ts = big[0]
            usd = p * q
            if whale_seen(sym, sd, ts, usd):
                continue
            whale_mark(sym, sd, usd, p, q)
            icon = "🐋" if usd >= WHALE_MEGA_USD else "🐳"
            side_fa = "خرید" if sd == "buy" else "فروش"
            arrow = "🟢" if sd == "buy" else "🔴"
            txt = (
                f"{icon} <b>حرکت نهنگ: {sym}/USDT</b>\n"
                f"├ {arrow} سمت: <b>{side_fa}</b>\n"
                f"├ 💵 ارزش: <b>${usd:,.0f}</b>\n"
                f"├ 📦 حجم: <b>{q:,.4f}</b> واحد\n"
                f"├ 💰 قیمت: <code>${fmt_price(p)}</code>\n"
                f"└ 🕒 {time.strftime('%H:%M:%S', time.gmtime(time.time() + IR_TZ_OFFSET))} تهران"
            )
            for uid in subs:
                try:
                    await app.bot.send_message(uid, txt, parse_mode="HTML")
                except Exception as e:
                    print("whale send error", uid, e)
            sent += 1
            await asyncio.sleep(0.4)
        except Exception as e:
            print("whale scan error", sym, e)


async def whale_loop(app):
    await asyncio.sleep(90)
    while True:
        try:
            await whale_scan(app)
        except Exception as e:
            print("whale loop error:", e)
        await asyncio.sleep(WHALE_INTERVAL)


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

            track_add(a["symbol"], a["price"])
            prev = last_analysis(a["symbol"])
            changed = (prev is None) or (prev[1] != a["signal"])
            if changed:
                save_analysis(a["symbol"], a["price"], a["signal"], a["rsi"])
                save_prediction(a)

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


_conflict_last = [0.0]


async def on_error(update, context):
    """هر خطای مدیریت‌نشده را لاگ می‌کند تا ربات از کار نیفتد."""
    err = context.error
    if "Conflict" in str(err) or "terminated by other getUpdates" in str(err):
        now = time.time()
        if now - _conflict_last[0] > 60:
            _conflict_last[0] = now
            print("⚠️ Conflict: نمونه دیگری از ربات با همین توکن در حال "
                  "getUpdates است. Replicas=1 و سرویس/اجرای تکراری را ببند.")
        return
    print("⚠️ handler error:", repr(err))
    if isinstance(err, Exception) and "message is not modified" in str(err):
        return
    try:
        if isinstance(update, Update) and update.effective_chat:
            await context.bot.send_message(
                update.effective_chat.id,
                "⚠️ یه خطای موقت پیش اومد. دوباره امتحان کن.",
                parse_mode="HTML")
    except Exception:
        pass


async def post_shutdown(app):
    global _session
    if _session and not _session.closed:
        await _session.close()


async def post_init(app):
    print("✅ GapCrypto Radar Bot started — ۸ حلقه پس‌زمینه روشن شد.")
    asyncio.create_task(scanner_loop(app))
    asyncio.create_task(rt_loop(app))
    asyncio.create_task(news_loop(app))
    asyncio.create_task(digest_loop(app))
    asyncio.create_task(eval_loop(app))
    asyncio.create_task(track_loop(app))
    asyncio.create_task(whale_loop(app))
    asyncio.create_task(channels_loop(app))


async def rt_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    arg = (context.args[0].lower() if context.args else "on")
    if arg in ("off", "خاموش"):
        val = 0
    elif arg in ("on", "روشن"):
        val = 1
    else:
        val = 1
    conn = db()
    conn.execute("INSERT INTO rt_users(user_id, enabled) VALUES(?,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled",
                 (uid, val))
    conn.commit()
    conn.close()
    if val:
        await update.message.reply_text(
            "⚡ <b>رادار لحظه‌ای روشن شد.</b>\n"
            "هر ۲۰ ثانیه کندل‌های ۱ دقیقه‌ای چک می‌شن و هر جهش، ریزش، "
            "انفجار حجم یا شکست سقف/کف رو در لحظه خبر می‌دم.\n"
            "نمادهای تحت پوشش: " + " ، ".join(f"<code>{x}</code>" for x in rt_symbols()),
            parse_mode="HTML")
    else:
        await update.message.reply_text("🔕 رادار لحظه‌ای خاموش شد. با /rt on روشنش کن.")


async def calc_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """محاسبه حجم پوزیشن: /calc ورود حدضرر سرمایه درصد_ریسک"""
    try:
        entry = float(context.args[0].replace(",", ""))
        sl = float(context.args[1].replace(",", ""))
        cap = float(context.args[2].replace(",", ""))
        risk_pct = float(context.args[3].replace(",", "")) if len(context.args) > 3 else 1.0
    except Exception:
        await update.message.reply_text(
            "فرمت درست:\n<code>/calc ورود حدضرر سرمایه درصد_ریسک</code>\n"
            "مثال: <code>/calc 60000 58000 1000 2</code>\n"
            "یعنی ورود ۶۰٬۰۰۰، حدضرر ۵۸٬۰۰۰، سرمایه ۱۰۰۰ دلار، ریسک ۲٪",
            parse_mode="HTML")
        return
    if entry <= 0 or sl <= 0 or cap <= 0 or entry == sl:
        await update.message.reply_text("اعداد را درست وارد کن (ورود و حدضرر نباید برابر باشند).")
        return
    risk_amt = cap * risk_pct / 100.0
    per_unit = abs(entry - sl)
    qty = risk_amt / per_unit
    notional = qty * entry
    lev = notional / cap
    long = entry > sl
    tp1 = entry + (entry - sl) * 1.5 if long else entry - (sl - entry) * 1.5
    tp2 = entry + (entry - sl) * 2.0 if long else entry - (sl - entry) * 2.0
    await update.message.reply_text(
        "╭── 🧮 <b>ماشین‌حساب ریسک</b> ──╮\n"
        f"│ جهت: <b>{'خرید (LONG) 🟢' if long else 'فروش (SHORT) 🔴'}</b>\n"
        f"│ ورود: <code>${fmt_price(entry)}</code>\n"
        f"│ حدضرر: <code>${fmt_price(sl)}</code> ({abs(entry-sl)/entry*100:.2f}%)\n"
        f"│ ریسک: <b>${risk_amt:,.2f}</b> ({risk_pct:.2f}% از سرمایه)\n"
        "╰──────────────────────────╯\n"
        f"📦 حجم پوزیشن: <b>{qty:,.6f}</b> واحد\n"
        f"💵 ارزش پوزیشن: <b>${notional:,.2f}</b>\n"
        f"⚙️ اهرم لازم: <b>{lev:.2f}x</b>\n"
        f"🎯 هدف ۱ (۱.۵R): <code>${fmt_price(tp1)}</code> → سود ${risk_amt*1.5:,.2f}\n"
        f"🎯 هدف ۲ (۲R): <code>${fmt_price(tp2)}</code> → سود ${risk_amt*2:,.2f}\n\n"
        "<i>قبل از ورود، تحلیل نماد را هم بگیر تا سیگنال با جهت معامله هم‌جهت باشد.</i>",
        parse_mode="HTML")


async def eval_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ دارم پیشنهادها رو ارزیابی می‌کنم...")
    try:
        await eval_predictions()
    except Exception as e:
        print("eval error:", e)
    await msg.edit_text(eval_text(), parse_mode="HTML")


async def track_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "روشن", "off", "خاموش"):
        val = 0 if arg in ("off", "خاموش") else 1
        conn = db()
        conn.execute("INSERT INTO alert_subs(user_id, kind, enabled) VALUES(?,?,?) "
                     "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
                     (uid, "track", val))
        conn.commit()
        conn.close()
        return await update.message.reply_text(
            f"🧭 هشدار تغییر جهت {'روشن ✅' if val else 'خاموش 🔕'} شد.", parse_mode="HTML")
    await update.message.reply_text(track_text(), parse_mode="HTML",
                                    reply_markup=track_btn(uid))


async def whale_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "روشن", "off", "خاموش"):
        val = 0 if arg in ("off", "خاموش") else 1
        conn = db()
        conn.execute("INSERT INTO alert_subs(user_id, kind, enabled) VALUES(?,?,?) "
                     "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
                     (uid, "whale", val))
        conn.commit()
        conn.close()
        return await update.message.reply_text(
            f"🐋 هشدار نهنگ {'روشن ✅' if val else 'خاموش 🔕'} شد.", parse_mode="HTML")
    await update.message.reply_text(whale_text(uid), parse_mode="HTML",
                                    reply_markup=whale_btn(uid))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "╭── 📖 <b>راهنمای ربات</b> ──╮\n"
        "│ <code>/start</code> منوی اصلی\n"
        "│ <code>/add SOL</code> افزودن به واچ‌لیست و رادار\n"
        "│ <code>/remove SOL</code> حذف از واچ‌لیست\n"
        "│ <code>/list</code> واچ‌لیست من\n"
        "│ <code>/rt on | off</code> رادار لحظه‌ای کندل ۱ دقیقه‌ای\n"
        "│ <code>/news</code> آخرین اخبار (ترجمه فارسی)\n"
        "│ <code>/digest</code> خلاصه روزانه بازار\n"
        "│ <code>/digest on | off</code> ارسال خودکار ۹ صبح تهران\n"
        "│ <code>/calc ورود حدضرر سرمایه ریسک٪</code> حجم پوزیشن\n"
        "│ <code>/eval</code> عملکرد ربات و دقت پیش‌بینی‌ها\n"
        "│ <code>/top</code> برترین‌های بازار (مارکت‌کپ)\n"
        "│ <code>/pick</code> ارز پیشنهادی ربات در همین لحظه\n"
        "│ <code>/channels</code> سیگنال کانال‌های تلگرام\n"
        "│ <code>/track on | off</code> رصد جهت بازار نمادهای پیشنهادی\n"
        "│ <code>/whale on | off</code> هشدار معاملات بزرگ نهنگ‌ها\n"
        "│ <code>/status</code> وضعیت ربات\n"
        "╰──────────────────────╯\n\n"
        "کافیست نماد را بفرستی (مثل <code>BTC</code>) تا تحلیل کامل بگیری.",
        parse_mode="HTML")


async def channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ دارم سیگنال کانال‌ها را می‌خوانم...")
    try:
        await fetch_channels(force=True)
    except Exception as e:
        print("channels fetch error:", e)
    conn = db()
    c = conn.cursor()
    c.execute("SELECT symbol, bias, COUNT(*), MAX(ts) FROM ch_signals "
              "WHERE ts > ? GROUP BY symbol, bias ORDER BY MAX(ts) DESC LIMIT 40",
              (int(time.time()) - CH_MAX_AGE,))
    rows = c.fetchall()
    conn.close()
    if not rows:
        return await update.message.reply_text(
            "📡 فعلاً سیگنالی از کانال‌ها ثبت نشده. کمی بعد دوباره امتحان کن.",
            parse_mode="HTML")
    agg = {}
    for sym, bias, n, ts in rows:
        d = agg.setdefault(sym, {"BULL": 0, "BEAR": 0, "ts": 0})
        d[bias] = d.get(bias, 0) + n
        d["ts"] = max(d["ts"], ts)
    lines = ["╭── 📡 <b>سیگنال کانال‌های تلگرام</b> ──╮"]
    for sym, d in sorted(agg.items(), key=lambda kv: -kv[1]["ts"])[:15]:
        b, s = d["BULL"], d["BEAR"]
        tag = "🟢 صعودی" if b > s else ("🔴 نزولی" if s > b else "🟡 خنثی")
        lines.append(f"│ <b>{sym}</b> — {tag} ({b} / {s})")
    lines.append("╰──────────────────────╯")
    lines.append("برای دیدن جزئیات هر نماد، همان نماد را بفرست.")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML",
                                    disable_web_page_preview=True)


async def news_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ در حال گرفتن خبرها...")
    nt = await news_text(limit=10)
    await update.message.reply_text(
        nt or "فعلاً خبری پیدا نشد، کمی بعد دوباره امتحان کن.",
        parse_mode="HTML", disable_web_page_preview=True)


async def digest_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "روشن", "off", "خاموش"):
        val = 0 if arg in ("off", "خاموش") else 1
        conn = db()
        conn.execute("INSERT INTO digest_users(user_id, enabled) VALUES(?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled",
                     (uid, val))
        conn.commit()
        conn.close()
        await update.message.reply_text(
            f"🗓 خلاصه روزانه {'روشن ✅' if val else 'خاموش 🔕'} شد. "
            "ساعت ۹:۰۰ صبح به وقت تهران ارسال می‌شه."
            if val else "🗓 خلاصه روزانه خاموش شد.")
        return
    txt = await build_digest()
    await update.message.reply_text(txt, parse_mode="HTML",
                                    disable_web_page_preview=True)


async def old_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cmd = update.message.text.lstrip("/").split()[0].split("@")[0].lower()
    data = OLD_COMMANDS.get(cmd)
    if not data:
        return
    return await action(data, update.message, update.effective_user.id,
                        context, edit=False)


# ───────────────────────── اجرا ─────────────────────────
def build_app():
    app = (ApplicationBuilder().token(TOKEN)
           .concurrent_updates(True)
           .post_init(post_init).post_shutdown(post_shutdown).build())
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("add", add_watchlist))
    app.add_handler(CommandHandler("remove", remove_watchlist))
    app.add_handler(CommandHandler("list", list_watchlist))
    app.add_handler(CommandHandler("rt", rt_command))
    app.add_handler(CommandHandler("news", news_command))
    app.add_handler(CommandHandler(["help", "commands"], help_command))
    app.add_handler(CommandHandler("calc", calc_command))
    app.add_handler(CommandHandler("digest", digest_command))
    app.add_handler(CommandHandler("eval", eval_command))
    app.add_handler(CommandHandler("top", top_command))
    app.add_handler(CommandHandler("pick", pick_command))
    app.add_handler(CommandHandler("channels", channels_command))
    app.add_handler(CommandHandler("track", track_command))
    app.add_handler(CommandHandler("whale", whale_command))
    app.add_handler(CommandHandler(list(OLD_COMMANDS), old_command))
    app.add_error_handler(on_error)
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    return app


def main():
    if TOKEN == "YOUR_TELEGRAM_BOT_TOKEN":
        print("❌ توکن ربات رو تنظیم کن (متغیر BOT_TOKEN یا داخل کد).")
        return
    init_db()
    for attempt in range(1, 6):
        try:
            app = build_app()
            print(f"Bot is running... (تلاش {attempt})")
            app.run_polling(allowed_updates=Update.ALL_TYPES,
                            drop_pending_updates=False)
            return
        except Exception as e:
            msg = str(e)
            print("polling error:", repr(e))
            if "Conflict" in msg or "terminated by other getUpdates" in msg:
                wait = 10 * attempt
                print("⚠️ نمونه دیگری از ربات با همین توکن در حال getUpdates است "
                      f"(Replicas را ۱ کن و اجرای محلی/سرویس تکراری را ببند). "
                      f"تلاش دوباره بعد از {wait} ثانیه...")
                time.sleep(wait)
                continue
            print("❌ اجرای ربات متوقف شد؛ پروسه بسته می‌شود تا Railway دوباره "
                  "راه‌اندازی کند.")
            return
    print("❌ بعد از چند تلاش هنوز Conflict داریم؛ نمونه تکراری را ببند و "
          "سرویس را ری‌استارت کن.")


if __name__ == "__main__":
    main()
