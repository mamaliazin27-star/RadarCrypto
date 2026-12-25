#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تست آفلاین ربات GapCrypto Radar
────────────────────────────────
بدون تلگرام و بدون توکن اجرا می‌شود؛ فقط bot.py را import می‌کند،
همه‌ی اکشن‌های منو را صدا می‌زند و خروجی‌ها را در گزارش می‌نویسد.

اجرا:
    python3 test_offline.py

خروجی:
    test_report.txt  → متن کامل همه‌ی پاسخ‌های ربات
    و در پایان: تحلیل‌های ثبت‌شده، همه‌ی ارزهای بررسی‌شده،
    و درصد پیش‌بینی‌های درست/غلط.
"""
import asyncio
import importlib.util
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BOT_PATH = os.path.join(HERE, "bot.py")
TEST_DB = os.path.join(tempfile.gettempdir(), "gapcrypto_test.db")
REPORT = os.path.join(HERE, "test_report.txt")
SIMPLE = os.path.join(HERE, "test_report_simple.txt")
# اگر نسخه‌ای از دیتابیس ربات آنلاین (crypto_bot.db) کنار این فایل باشد،
# عملکرد تحلیل‌های واقعی ربات هم خوانده و گزارش می‌شود.
PROD_DB = os.path.join(HERE, "crypto_bot.db")

os.environ.setdefault("BOT_TOKEN", "test-token-offline")
for f in (TEST_DB,):
    if os.path.exists(f):
        os.remove(f)

spec = importlib.util.spec_from_file_location("gapbot", BOT_PATH)
b = importlib.util.module_from_spec(spec)
sys.modules["gapbot"] = b
spec.loader.exec_module(b)

b.DATA_DIR = tempfile.gettempdir()
b.DB = TEST_DB
b.init_db()

ACTIONS = [
    "btn_back", "btn_analyze", "btn_pumps", "btn_watchlist", "btn_calc",
    "btn_news", "btn_digest", "btn_svc", "btn_eval", "btn_top", "btn_pick",
    "btn_status", "btn_rt", "btn_rt_toggle", "btn_track", "btn_track_toggle",
    "btn_whale", "btn_whale_toggle", "btn_svc_all",
]

LOG = []
SIMPLE_LOG = []


def sl(line=""):
    """خطی برای گزارش ساده و کوتاه."""
    SIMPLE_LOG.append(str(line))


def w(line=""):
    print(line)
    LOG.append(str(line))


class FakeMsg:
    """جایگزین Message تلگرام: هر متنی که ربات می‌فرستد را جمع می‌کند."""

    def __init__(self, sink):
        self.sink = sink
        self.text = ""

    async def edit_text(self, text, **kw):
        self.sink.append(("edit", text, kw))
        return self

    async def reply_text(self, text, **kw):
        self.sink.append(("reply", text, kw))
        return self

    async def reply_photo(self, **kw):
        self.sink.append(("photo", kw.get("caption", ""), {}))
        return self


class FakeCtx:
    def __init__(self):
        self.user_data = {}


async def run_action(name, uid=12345):
    sink = []
    msg = FakeMsg(sink)
    ctx = FakeCtx()
    t0 = time.time()
    err = None
    try:
        await asyncio.wait_for(b.action(name, msg, uid, ctx, edit=True), timeout=240)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    dt = time.time() - t0
    w("")
    w("=" * 78)
    w(f"▶ اکشن: {name}   ({dt:.1f} ثانیه)" + (f"   ❌ خطا: {err}" if err else "   ✅"))
    w("=" * 78)
    if not sink:
        w("(هیچ پیامی ارسال نشد)")
    for kind, text, kw in sink:
        tag = {"edit": "ویرایش", "reply": "پاسخ", "photo": "عکس"}[kind]
        w(f"— [{tag}] —")
        w(text)
        kb = kw.get("reply_markup")
        if kb is not None and hasattr(kb, "inline_keyboard"):
            rows = [" | ".join(btn.text for btn in row) for row in kb.inline_keyboard]
            w("  دکمه‌ها: " + " // ".join(rows))
    return err


def prod_performance():
    """عملکرد تحلیل‌های ربات آنلاین را از دیتابیس واقعی می‌خواند (فقط خواندن)."""
    out = {"simple": []}
    if not os.path.exists(PROD_DB):
        out["simple"] = [
            "   دیتابیس ربات آنلاین (crypto_bot.db) کنار این فایل نبود.",
            "   برای دیدن این بخش یکی از این دو کار را بکن:",
            "   • در تلگرام دستور /eval را بزن (همان آمار را نشان می‌دهد)،",
            "   • یا فایل crypto_bot.db را از Railway دانلود کن و کنار test_offline.py بگذار.",
        ]
        return out
    try:
        import sqlite3
        conn = sqlite3.connect("file:%s?mode=ro" % PROD_DB, uri=True)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM predictions")
        total = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM predictions WHERE status='OPEN'")
        open_n = c.fetchone()[0]
        c.execute("SELECT result, COUNT(*) FROM predictions WHERE status!='OPEN' "
                  "GROUP BY result")
        res = dict(c.fetchall())
        closed = total - open_n
        good = res.get("CORRECT", 0) + res.get("TP1", 0) + res.get("TP2", 0)
        bad = res.get("SL", 0) + res.get("WRONG", 0)
        acc = (good / closed * 100.0) if closed else 0.0
        tpr = ((res.get("TP1", 0) + res.get("TP2", 0)) / closed * 100.0) if closed else 0.0
        c.execute("SELECT symbol, signal, result, entry, exit_price, ts FROM predictions "
                  "WHERE status!='OPEN' ORDER BY closed_ts DESC LIMIT 15")
        closed_rows = c.fetchall()
        c.execute("SELECT COUNT(*), COUNT(DISTINCT symbol) FROM analysis_history")
        an_n, an_sym = c.fetchone()
        c.execute("SELECT symbol, COUNT(*) FROM analysis_history GROUP BY symbol "
                  "ORDER BY COUNT(*) DESC LIMIT 8")
        top_syms = c.fetchall()
        conn.close()
        out["simple"] = [
            f"   کل پیش‌بینی‌های ثبت‌شده ربات: {total} | باز: {open_n} | بسته: {closed}",
            f"   درست: {good} | غلط: {bad}",
            f"   درصد درست: {acc:.1f}٪ | نرخ رسیدن به تارگت: {tpr:.1f}٪",
            f"   تحلیل‌های ثبت‌شده: {an_n} عدد روی {an_sym} نماد",
            "   بیشترین تحلیل روی: " + ", ".join(f"{a} ({b_})" for a, b_ in top_syms),
        ]
        if closed_rows:
            out["simple"].append("   آخرین نتایج بسته‌شده:")
            for sym, sig, r, ent, ex, ts in closed_rows:
                out["simple"].append(
                    f"     • {sym} {sig}: {r} | ورود {ent} → خروج {ex}")
        else:
            out["simple"].append("   هنوز هیچ پیش‌بینی‌ای بسته نشده است.")
    except Exception as e:
        out["simple"] = [f"   خواندن دیتابیس آنلاین ممکن نشد: {type(e).__name__}: {e}"]
    return out


async def main():
    w("گزارش تست آفلاین — GapCrypto Radar Bot")
    w("زمان: " + time.strftime("%Y-%m-%d %H:%M:%S"))
    w(f"دیتابیس تست: {TEST_DB}")
    w("")

    # ── ۱) همه‌ی اکشن‌های منو
    w("## بخش ۱ — خروجی همه‌ی دکمه‌های منو")
    fails = []
    for name in ACTIONS:
        e = await run_action(name)
        if e:
            fails.append((name, e))

    # ── ۲) تحلیل چند نماد واقعی
    w("")
    w("## بخش ۲ — تحلیل نمادها")
    symbols = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "LINK"]
    ok_syms = []
    for sym in symbols:
        w("")
        w("-" * 78)
        w(f"🔎 تحلیل {sym}")
        w("-" * 78)
        try:
            a = await asyncio.wait_for(b.analyze_symbol(sym), timeout=60)
        except Exception as e:
            w(f"❌ خطا: {type(e).__name__}: {e}")
            continue
        if not a:
            w("❌ دیتا پیدا نشد / استیبل‌کوین")
            continue
        ok_syms.append(a["symbol"])
        b.save_analysis(a["symbol"], a["price"], a["signal"], a["rsi"])
        b.save_prediction(a)
        w(b.analysis_text(a, b.count_analysis(a["symbol"])))
        w("")
        w(f"امتیاز خام: {a['score']} | سیگنال: {a['signal']} | "
          f"TV: {(a.get('tv') or {}).get('score')} | ارزش بازار: {a.get('mcap')}")

    # ── ۳) گزارش نهایی
    w("")
    w("=" * 78)
    w("## بخش ۳ — جمع‌بندی")
    w("=" * 78)

    conn = b.db()
    c = conn.cursor()

    c.execute("SELECT symbol, COUNT(*), MAX(ts) FROM analysis_history GROUP BY symbol "
              "ORDER BY COUNT(*) DESC")
    rows = c.fetchall()
    w("")
    w(f"📚 تحلیل‌های ثبت‌شده: {sum(r[1] for r in rows)} عدد روی {len(rows)} نماد")
    for sym, n, ts in rows:
        w(f"   • {sym}: {n} بار — آخرین بار "
          f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(ts + b.IR_TZ_OFFSET))} تهران")

    c.execute("SELECT DISTINCT symbol FROM predictions ORDER BY symbol")
    pred_syms = [r[0] for r in c.fetchall()]
    w("")
    w(f"🎯 همه‌ی ارزهایی که ربات بررسی/پیش‌بینی کرده ({len(pred_syms)} نماد):")
    w("   " + ", ".join(pred_syms) if pred_syms else "   (خالی)")

    c.execute("SELECT symbol, signal, status, result, entry, exit_price, ts "
              "FROM predictions ORDER BY ts DESC LIMIT 25")
    pr = c.fetchall()
    w("")
    w("📋 آخرین پیش‌بینی‌ها:")
    if not pr:
        w("   (خالی)")
    for sym, sig, st, res, ent, ex, ts in pr:
        w(f"   • {sym} {sig} | وضعیت {st} | نتیجه {res or '—'} | "
          f"ورود {ent} | خروج {ex or '—'} | "
          f"{time.strftime('%m-%d %H:%M', time.gmtime(ts + b.IR_TZ_OFFSET))}")

    s_sum = b.eval_summary()
    s = s_sum
    w("")
    w("📈 درصد دقت پیش‌بینی‌ها:")
    w(f"   کل: {s['total']} | باز: {s['open']} | بسته‌شده: {s['closed']}")
    w(f"   درست (TP1/TP2/Correct): {s['correct']} | TP1: {s['tp1']} | "
      f"TP2: {s['tp2']} | حد ضرر: {s['sl']}")
    w(f"   ✅ درصد درست: {s['acc']:.1f}٪")
    w(f"   ❌ درصد غلط: {(100 - s['acc']) if s['closed'] else 0:.1f}٪")
    w(f"   🎯 نرخ رسیدن به تارگت: {s['tp_rate']:.1f}٪")

    c.execute("SELECT result, COUNT(*) FROM predictions WHERE status!='OPEN' "
              "GROUP BY result")
    w("")
    w("   تفکیک نتایج بسته‌شده:")
    for res, n in c.fetchall():
        w(f"     - {res}: {n}")

    c.execute("SELECT symbol, signal, q FROM pick_log ORDER BY ts DESC LIMIT 10")
    pl = c.fetchall()
    w("")
    w("🎲 آخرین پیشنهادهای /pick:")
    if not pl:
        w("   (خالی)")
    for sym, sig, q in pl:
        w(f"   • {sym} {sig} — امتیاز انتخاب {q:.2f}")

    conn.close()

    w("")
    w("❌ اکشن‌های خطادار: " + (", ".join(f"{n} ({e})" for n, e in fails) if fails else "هیچ ✅"))

    # ── ۴) عملکرد تحلیل‌های ربات آنلاین (دیتابیس واقعی)
    prod = prod_performance()
    w("")
    w("=" * 78)
    w("## بخش ۴ — عملکرد تحلیل‌های ربات آنلاین (دیتابیس واقعی)")
    w("=" * 78)
    for line in prod["simple"]:
        w(line)

    # ── گزارش ساده و کوتاه
    sl("گزارش ساده تست ربات GapCrypto Radar")
    sl("زمان اجرا: " + time.strftime("%Y-%m-%d %H:%M:%S"))
    sl("")
    sl("۱) سلامت دکمه‌های ربات")
    sl(f"   {len(ACTIONS)} دکمه تست شد؛ "
      + ("همه سالم بودند ✅" if not fails else f"{len(fails)} دکمه خطا داشت ❌"))
    for n, e in fails:
        sl(f"   - {n}: {e}")
    sl("")
    sl("۲) تحلیل نمادها در این تست")
    sl(f"   {len(ok_syms)} نماد تحلیل شد: " + (", ".join(ok_syms) if ok_syms else "—"))
    sl("")
    sl("۳) دقت پیش‌بینی‌های همین تست (تازه ثبت شده‌اند)")
    sl(f"   کل {s_sum['total']} پیش‌بینی | باز {s_sum['open']} | بسته {s_sum['closed']}")
    sl(f"   درست {s_sum['correct']} | غلط {s_sum['closed'] - s_sum['correct']}")
    sl(f"   درصد درست: {s_sum['acc']:.1f}٪ | رسیدن به تارگت: {s_sum['tp_rate']:.1f}٪")
    if not s_sum["closed"]:
        sl("   (هنوز هیچ پیش‌بینی بسته نشده، پس درصد معنا ندارد — طبیعی است)")
    sl("")
    sl("۴) عملکرد تحلیل‌های ربات آنلاین")
    for line in prod["simple"]:
        sl(line)
    sl("")
    sl("فایل کامل با متن همه‌ی پاسخ‌ها: test_report.txt")

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    with open(SIMPLE, "w", encoding="utf-8") as f:
        f.write("\n".join(SIMPLE_LOG))
    print(f"\n📄 گزارش کامل ذخیره شد: {REPORT}")
    print(f"📄 گزارش ساده ذخیره شد: {SIMPLE}")

    try:
        b.get_session().close()
    except Exception:
        pass


if __name__ == "__main__":
    asyncio.run(main())
