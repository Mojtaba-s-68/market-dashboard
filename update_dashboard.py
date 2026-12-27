import json
import math
import os
import smtplib
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    import pandas as pd
except ImportError:
    pd = None

try:
    import yfinance as yf
except ImportError:
    yf = None


# =========================================================
# تنظیمات اصلی
# =========================================================

API_BASE = (
    "https://raw.githubusercontent.com/"
    "iran-market/iran-market.github.io/main/data/"
)

API_BACKUP = (
    "https://cdn.jsdelivr.net/gh/"
    "iran-market/iran-market.github.io@main/data/"
)

GLOBAL_SYMBOLS = {
    "S&P 500": "^GSPC",
    "Gold Futures": "GC=F",
    "EUR/USD": "EURUSD=X",
}

IRAN_DEFAULTS = {
    "دلار آزاد": {
        "symbol": "USD_IRR_FREE",
        "group": "ارز",
        "note": "قیمت دلار آمریکا در بازار آزاد ایران",
        "unit": "تومان",
    },
    "طلای ۱۸ عیار": {
        "symbol": "GOLD_18K_IRR",
        "group": "طلا",
        "note": "قیمت هر گرم طلای ۱۸ عیار",
        "unit": "تومان / گرم",
    },
    "شاخص کل بورس": {
        "symbol": "TEDPIX",
        "group": "بورس",
        "note": "شاخص کل بورس اوراق بهادار تهران",
        "unit": "واحد شاخص",
    },
    "سکه امامی": {
        "symbol": "COIN_EMAMI_IRR",
        "group": "طلا",
        "note": "قیمت سکه تمام بهار آزادی طرح جدید",
        "unit": "تومان",
    },
    "تتر": {
        "symbol": "USDT_IRR",
        "group": "ارز دیجیتال",
        "note": "قیمت تتر در بازار ایران",
        "unit": "تومان",
    },
}

GLOBAL_BASES = {
    "S&P 500": (5800.0, "سهام خارجی", "شاخص بزرگ بازار آمریکا"),
    "Gold Futures": (2650.0, "طلا", "قرارداد آتی انس جهانی طلا"),
    "EUR/USD": (1.08, "ارز", "نرخ برابری یورو به دلار"),
}


# =========================================================
# ابزارهای عمومی
# =========================================================

def as_bool(value):
    """تبدیل امن مقادیر بولی API؛ رشته 'false' نباید True شود."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def fetch_json(path, timeout=30):
    """ابتدا GitHub و در صورت خطا jsDelivr را امتحان می‌کند."""
    errors = []

    for base in (API_BASE, API_BACKUP):
        url = base + path
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "IranMarketDashboard/3.0",
                    "Accept": "application/json",
                    "Cache-Control": "no-cache",
                },
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                result = json.loads(response.read().decode("utf-8"))
                if not isinstance(result, dict):
                    raise ValueError("ساختار JSON نامعتبر است")
                return result
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    raise RuntimeError(
        f"دریافت {path} ناموفق بود: " + " | ".join(errors)
    )


# =========================================================
# دریافت اطلاعات بازار ایران
# =========================================================

def get_iran_prices():
    payload = fetch_json("latest-toman.json")
    categories = payload.get("data", {}).get("categories", {})

    if not isinstance(categories, dict):
        raise RuntimeError("ساختار دسته‌بندی قیمت‌ها معتبر نیست")

    prices = {}
    for rows in categories.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = row.get("symbol")
            if symbol:
                prices[symbol] = row

    if not prices:
        raise RuntimeError("هیچ قیمتی از سرویس دریافت نشد")

    return prices


def get_iran_history(symbol):
    payload = fetch_json(f"history/{symbol}.json")
    source_rows = payload.get("data", [])

    if not isinstance(source_rows, list):
        raise RuntimeError(f"تاریخچه {symbol} معتبر نیست")

    rows = []
    for item in source_rows:
        if not isinstance(item, dict):
            continue
        try:
            close = float(item["close"])
            if not math.isfinite(close) or close <= 0:
                continue

            open_price = float(item.get("open") or close)
            high = float(item.get("high") or close)
            low = float(item.get("low") or close)
            if not all(math.isfinite(x) and x > 0 for x in (open_price, high, low)):
                continue

            date = (
                item.get("date_jalali")
                or item.get("t_tehran")
                or item.get("date")
                or ""
            )

            rows.append({
                "date": str(date),
                "open": open_price,
                "close": close,
                "high": max(high, open_price, close),
                "low": min(low, open_price, close),
                "volume": max(0, int(float(item.get("volume") or 0))),
            })
        except (ValueError, TypeError, KeyError, OverflowError):
            continue

    if len(rows) < 2:
        raise RuntimeError(f"تاریخچه کافی برای {symbol} موجود نیست")

    return rows


def load_iran_asset(symbol, prices):
    quote = prices.get(symbol)
    if quote is None:
        raise RuntimeError(f"نماد {symbol} در فایل قیمت وجود ندارد")

    try:
        price = float(quote.get("price") or 0)
    except (TypeError, ValueError):
        price = 0

    if not math.isfinite(price) or price <= 0:
        raise RuntimeError(f"قیمت دریافتی {symbol} معتبر نیست")

    rows = get_iran_history(symbol)

    # قیمت آخرین دریافت را روی آخرین کندل اعمال می‌کنیم.
    last = rows[-1]
    last["close"] = price
    last["high"] = max(last["high"], price)
    last["low"] = min(last["low"], price)

    return rows, {
        "price": price,
        "currency": quote.get("currency", "IRT"),
        "timestamp": quote.get("timestamp_tehran"),
        "timestamp_jalali": quote.get("timestamp_jalali"),
        "source": quote.get("source", "نامشخص"),
        "stale": as_bool(quote.get("stale", False)),
        "change_pct": quote.get("change_pct"),
        "symbol": symbol,
    }


# =========================================================
# داده نمونه فقط برای بازارهای جهانی در صورت قطع API
# =========================================================

def fallback_series(base, days=120, seed_shift=0.0):
    start = datetime.now(timezone.utc) - timedelta(days=days)
    rows = []
    price = base

    for i in range(days):
        wave = (
            math.sin((i + seed_shift) / 8.5) * base * 0.014
            + math.cos((i + seed_shift) / 21.0) * base * 0.01
        )
        drift = -0.0011 * base if i > days * 0.68 else 0.0006 * base
        open_p = round(price, 2)
        close_p = round(max(1.0, price + wave * 0.25 + drift), 2)

        rows.append({
            "date": (start + timedelta(days=i)).strftime("%Y-%m-%d"),
            "open": open_p,
            "close": close_p,
            "high": round(max(open_p, close_p) * 1.007, 2),
            "low": round(min(open_p, close_p) * 0.993, 2),
            "volume": int(1200 + abs(math.sin((i + seed_shift) / 4.5)) * 4500),
        })
        price = close_p

    return rows


def load_global_rows(ticker, fallback_base, shift=0):
    if yf is not None and pd is not None:
        try:
            df = yf.download(
                ticker,
                period="6mo",
                interval="1d",
                progress=False,
                auto_adjust=True,
                threads=False,
            )

            if df is not None and not df.empty:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)

                rows = []
                for idx, row in df.iterrows():
                    close_value = row.get("Close")
                    if close_value is None or pd.isna(close_value):
                        continue

                    open_value = row.get("Open", close_value)
                    high_value = row.get("High", close_value)
                    low_value = row.get("Low", close_value)
                    volume_value = row.get("Volume", 0)

                    try:
                        open_price = float(open_value)
                        close_price = float(close_value)
                        high_price = float(high_value)
                        low_price = float(low_value)
                        volume = int(float(volume_value)) if pd.notna(volume_value) else 0
                    except (TypeError, ValueError, OverflowError):
                        continue

                    if not all(math.isfinite(x) and x > 0 for x in (
                        open_price, close_price, high_price, low_price
                    )):
                        continue

                    rows.append({
                        "date": idx.strftime("%Y-%m-%d"),
                        "open": round(open_price, 2),
                        "close": round(close_price, 2),
                        "high": round(max(high_price, open_price, close_price), 2),
                        "low": round(min(low_price, open_price, close_price), 2),
                        "volume": max(0, volume),
                    })

                if len(rows) >= 50:
                    return rows, "live"

        except Exception as exc:
            print(f"Global market warning: {ticker}: {exc}")

    return fallback_series(fallback_base, seed_shift=shift), "sample"


# =========================================================
# محاسبات تحلیل تکنیکال
# =========================================================

def moving_avg(values, window):
    result = []
    for i in range(len(values)):
        if i + 1 < window:
            result.append(None)
        else:
            result.append(round(sum(values[i + 1 - window:i + 1]) / window, 2))
    return result


def compute_rsi(values, period=14):
    if len(values) < 2:
        return [50.0] * len(values)

    gains = []
    losses = []
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    result = [50.0]
    for i in range(len(gains)):
        start = max(0, i + 1 - period)
        g_values = gains[start:i + 1]
        l_values = losses[start:i + 1]
        gain = sum(g_values) / len(g_values)
        loss = sum(l_values) / len(l_values)

        if loss == 0:
            value = 100.0 if gain > 0 else 50.0
        else:
            value = 100 - (100 / (1 + gain / loss))
        result.append(round(value, 1))

    return result


def analyze_asset(label, rows, group, note, source, unit, price_info=None):
    dates = [r["date"] for r in rows]
    closes = [float(r["close"]) for r in rows]
    candles = [[r["open"], r["close"], r["low"], r["high"]] for r in rows]
    volumes = [r["volume"] for r in rows]

    sma20 = moving_avg(closes, 20)
    sma50 = moving_avg(closes, 50)
    rsi = compute_rsi(closes, 14)

    last_price = price_info["price"] if price_info else closes[-1]
    prev_price = closes[-2] if len(closes) >= 2 else last_price

    change_pct = (
        round(((last_price - prev_price) / prev_price) * 100, 2)
        if prev_price else 0.0
    )

    if price_info:
        api_change = price_info.get("change_pct")
        if api_change is not None:
            try:
                api_change_float = float(api_change)
                if math.isfinite(api_change_float):
                    change_pct = round(api_change_float, 2)
            except (TypeError, ValueError):
                pass

    last_rsi = rsi[-1]
    sma20_now = sma20[-1] if sma20[-1] is not None else last_price
    sma20_prev = (
        sma20[-2]
        if len(sma20) > 1 and sma20[-2] is not None
        else sma20_now
    )
    sma50_now = sma50[-1] if sma50[-1] is not None else last_price

    if last_price < sma50_now and sma20_now < sma20_prev and last_rsi < 40:
        action = "فروش / پرهیز"
        signal = "ریسک نزولی"
        guide = "قیمت زیر میانگین ۵۰ روزه است. از ورود سنگین خودداری و ریسک را مدیریت کن."
        color = "#fb7185"
    elif last_rsi < 35 and last_price > prev_price:
        action = "خرید پله‌ای"
        signal = "احتمال برگشت"
        guide = "RSI پایین است و قیمت برگشت کرده؛ ورود پله‌ای فقط با مدیریت ریسک بررسی شود."
        color = "#34d399"
    elif last_rsi > 70 and last_price < prev_price:
        action = "سیو سود"
        signal = "احتمال اصلاح"
        guide = "RSI در محدوده اشباع خرید است؛ ریسک اصلاح را در نظر بگیر."
        color = "#fb923c"
    elif last_price > sma20_now > sma50_now:
        action = "نگهداری"
        signal = "روند صعودی"
        guide = "روند میان‌مدت مثبت است؛ از خرید هیجانی در سقف قیمت پرهیز کن."
        color = "#38bdf8"
    else:
        action = "انتظار"
        signal = "خنثی / نوسانی"
        guide = "روند قطعی نیست؛ منتظر تأیید شکست محدوده بمان."
        color = "#facc15"

    result = {
        "label": label,
        "group": group,
        "note": note,
        "source": source,
        "unit": unit,
        "dates": dates,
        "candles": candles,
        "closes": closes,
        "volumes": volumes,
        "sma20": sma20,
        "sma50": sma50,
        "rsi": rsi,
        "last_price": last_price,
        "change_pct": change_pct,
        "last_rsi": last_rsi,
        "action": action,
        "signal": signal,
        "guide": guide,
        "color": color,
        "support": round(min(closes[-20:]), 2),
        "resistance": round(max(closes[-20:]), 2),
    }

    if price_info:
        result.update({
            "symbol": price_info["symbol"],
            "currency": price_info["currency"],
            "price_timestamp": price_info["timestamp"],
            "price_timestamp_jalali": price_info["timestamp_jalali"],
            "provider": price_info["source"],
            "stale": price_info["stale"],
        })
    else:
        result.update({
            "currency": unit,
            "price_timestamp": None,
            "price_timestamp_jalali": None,
            "provider": None,
            "stale": False,
        })

    return result


# =========================================================
# ساخت اطلاعات داشبورد
# =========================================================

def build_payload():
    assets = {}
    errors = []

    for i, (label, ticker) in enumerate(GLOBAL_SYMBOLS.items()):
        base, group, note = GLOBAL_BASES[label]
        rows, source = load_global_rows(ticker, base, shift=i * 7.0)
        assets[label] = analyze_asset(
            label, rows, group, note, source, "واحد بازار جهانی"
        )

    try:
        iran_prices = get_iran_prices()
    except Exception as exc:
        iran_prices = {}
        errors.append("دریافت قیمت‌های بازار ایران ناموفق بود: " + str(exc))

    for label, cfg in IRAN_DEFAULTS.items():
        symbol = cfg["symbol"]
        try:
            rows, info = load_iran_asset(symbol, iran_prices)
            assets[label] = analyze_asset(
                label=label,
                rows=rows,
                group=cfg["group"],
                note=cfg["note"],
                source="live",
                unit=cfg["unit"],
                price_info=info,
            )
        except Exception as exc:
            errors.append(f"{label}: {str(exc)}")
            print(f"IRAN DATA ERROR: {label}: {exc}")

    return {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "assets": assets,
        "errors": errors,
    }


# =========================================================
# تولید HTML داشبورد
# =========================================================

def render_html(payload):
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html = r'''<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>داشبورد هوشمند بازار ایران</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;600;700;800&display=swap" rel="stylesheet">
<script src="https://cdn.tailwindcss.com"></script>
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<style>
body { font-family: "Vazirmatn", sans-serif; }
.glass { background: rgba(15,23,42,.78); backdrop-filter: blur(14px); }
button { cursor: pointer; }
.chart { width: 100%; min-height: 300px; }
</style>
</head>
<body class="min-h-screen bg-[radial-gradient(ellipse_at_top,#1e293b_0%,#090d16_65%)] text-slate-100">
<div class="mx-auto max-w-7xl px-4 py-6 sm:px-6">
<header class="glass mb-6 flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-white/10 px-6 py-5 shadow-2xl">
<div>
<div class="flex items-center gap-2"><span class="h-2.5 w-2.5 rounded-full bg-emerald-400"></span><span class="text-xs font-semibold text-emerald-300">دستیار نموداری اختصاصی</span></div>
<h1 class="mt-2 text-2xl font-extrabold sm:text-3xl">تحلیل روزانه بورس، طلا، دلار و بازار ایران</h1>
</div>
<div class="text-left text-xs text-slate-300"><div id="updated" class="rounded-full border border-white/10 bg-white/5 px-4 py-2"></div></div>
</header>
<div id="errors" class="mb-5 space-y-2"></div>
<nav class="mb-6 flex flex-wrap gap-2">
<button data-tab="overview" class="tab-btn rounded-2xl border border-sky-400/50 bg-sky-500/20 px-5 py-2.5 text-sm font-bold text-sky-200">نمای کلی و چارت‌ها</button>
<button data-tab="iran" class="tab-btn rounded-2xl border border-white/10 bg-white/5 px-5 py-2.5 text-sm font-bold text-slate-300">بازار ایران</button>
</nav>
<section id="tab-overview" class="space-y-6">
<div id="cards" class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"></div>
<div id="guideBox" class="glass rounded-3xl border border-white/10 p-5 shadow-xl"></div>
<div class="glass rounded-3xl border border-white/10 p-4 shadow-xl"><div id="candleChart" class="chart" style="height:430px"></div><p class="mt-2 border-t border-white/10 pt-3 text-xs leading-7 text-slate-300">حمایت و مقاومت ۲۰ روزه و میانگین‌های متحرک SMA20 و SMA50.</p></div>
<div class="grid grid-cols-1 gap-6 lg:grid-cols-2">
<div class="glass rounded-3xl border border-white/10 p-4 shadow-xl"><div id="volChart" class="chart" style="height:250px"></div><p class="mt-2 text-xs text-slate-300">حجم معاملات</p></div>
<div class="glass rounded-3xl border border-white/10 p-4 shadow-xl"><div id="rsiChart" class="chart" style="height:250px"></div><p class="mt-2 text-xs text-slate-300">شاخص قدرت نسبی RSI (14)</p></div>
</div>
</section>
<section id="tab-iran" class="hidden space-y-6">
<div class="glass rounded-3xl border border-amber-400/20 bg-amber-500/5 p-5">
<h2 class="text-lg font-extrabold text-amber-200">وضعیت بازار ایران</h2>
<p class="mt-2 text-sm leading-7 text-slate-300">قیمت‌ها از سرویس اطلاعات بازار دریافت می‌شوند. اطلاعات قدیمی با برچسب مشخص نمایش داده می‌شوند. قیمت صندوق‌های بورسی تا زمان اتصال منبع معتبر در این نسخه درج نشده‌اند.</p>
</div>
<div id="decisionGrid" class="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"></div>
<div class="glass rounded-3xl border border-white/10 p-4 shadow-xl"><div id="compareChart" class="chart" style="height:380px"></div><p class="mt-2 border-t border-white/10 pt-3 text-xs text-slate-300">مقایسه تغییرات نسبی دارایی‌ها با مبنای ۱۰۰.</p></div>
</section>
<footer class="mt-8 border-t border-white/10 py-5 text-center text-xs leading-7 text-slate-400">
قیمت‌ها صرفاً جهت اطلاع‌رسانی و تحلیل هستند. سیگنال‌های تکنیکال توصیه قطعی خرید یا فروش نیستند.<br>
منبع داده بازار ایران: <a class="text-sky-300" target="_blank" rel="noopener" href="https://iran-market.github.io/">Iran Market Data</a>
</footer>
</div>
<script>
const DATA = __DATA_JSON__;
document.getElementById("updated").textContent = "زمان تولید داشبورد: " + DATA.updated_at;
const assets = DATA.assets || {};
const names = Object.keys(assets);
let currentAsset = names[0] || null;
const candleChart = echarts.init(document.getElementById("candleChart"));
const volChart = echarts.init(document.getElementById("volChart"));
const rsiChart = echarts.init(document.getElementById("rsiChart"));
const compareChart = echarts.init(document.getElementById("compareChart"));
function formatPrice(value) {
    return Number(value).toLocaleString("fa-IR", { maximumFractionDigits: 2 });
}
function showErrors() {
    const box = document.getElementById("errors");
    box.innerHTML = "";
    (DATA.errors || []).forEach(error => {
        const div = document.createElement("div");
        div.className = "rounded-2xl border border-amber-400/30 bg-amber-500/10 p-3 text-xs leading-7 text-amber-200";
        div.textContent = error;
        box.appendChild(div);
    });
}
function renderCards() {
    const cardsEl = document.getElementById("cards");
    cardsEl.innerHTML = "";
    names.forEach(name => {
        const d = assets[name];
        const active = name === currentAsset;
        const sign = d.change_pct >= 0 ? "+" : "";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "glass text-right rounded-3xl border p-4 transition " + (active ? "border-sky-400 ring-2 ring-sky-400/30" : "border-white/10 hover:border-white/25");
        const staleText = d.stale ? "قیمت قدیمی" : d.source === "live" ? "داده واقعی" : "نمونه / آزمایشی";
        btn.innerHTML = `
            <div class="flex items-center justify-between gap-2"><span class="text-xs text-slate-400">${d.group}</span><span class="rounded-full px-2 py-1 text-[10px]" style="background:${d.color}22;color:${d.color}">${d.action}</span></div>
            <div class="mt-2 text-base font-extrabold text-white">${name}</div>
            <div class="mt-2 text-lg font-bold text-slate-100">${formatPrice(d.last_price)}</div>
            <div class="mt-1 text-xs text-slate-400">${d.unit}</div>
            <div class="mt-2 flex justify-between text-xs"><span class="${d.change_pct >= 0 ? "text-emerald-400" : "text-rose-400"}">${sign}${d.change_pct}%</span><span class="${d.stale ? "text-amber-400" : "text-slate-400"}">${staleText}</span></div>`;
        btn.onclick = () => { currentAsset = name; renderCards(); renderOverviewCharts(); };
        cardsEl.appendChild(btn);
    });
}
function renderOverviewCharts() {
    const item = assets[currentAsset];
    if (!item) return;
    const timestamp = item.price_timestamp || "ثبت نشده";
    document.getElementById("guideBox").innerHTML = `
        <div class="flex flex-wrap items-center justify-between gap-3"><div><span class="text-lg font-extrabold" style="color:${item.color}">${currentAsset} — ${item.signal}</span><div class="mt-2 text-xs text-slate-400">${item.source === "live" ? "داده دریافت‌شده از API" : "داده نمونه بازار جهانی"}</div></div>
        <div class="text-xs leading-8 text-slate-300">حمایت: <strong class="text-emerald-300">${formatPrice(item.support)}</strong> | مقاومت: <strong class="text-rose-300">${formatPrice(item.resistance)}</strong> | RSI: <strong class="text-sky-300">${item.last_rsi}</strong></div></div>
        <p class="mt-3 text-sm leading-8 text-slate-200">${item.guide}</p>
        <div class="mt-3 border-t border-white/10 pt-3 text-xs text-slate-400">آخرین زمان قیمت: ${timestamp} | منبع: ${item.provider || "Yahoo Finance / نمونه"} ${item.stale ? "| هشدار: قیمت قدیمی است" : ""}</div>`;

    candleChart.setOption({
        backgroundColor: "transparent",
        tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
        legend: { data: ["شمعی", "SMA 20", "SMA 50"], textStyle: { color: "#cbd5e1", fontFamily: "Vazirmatn" } },
        dataZoom: [{ type: "inside" }, { type: "slider" }],
        xAxis: { type: "category", data: item.dates, axisLabel: { color: "#94a3b8" } },
        yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } }, axisLabel: { color: "#94a3b8" } },
        series: [
            { name: "شمعی", type: "candlestick", data: item.candles,
              itemStyle: { color: "#34d399", color0: "#fb7185", borderColor: "#34d399", borderColor0: "#fb7185" },
              markLine: { symbol: "none", data: [
                  { yAxis: item.support, lineStyle: { color: "#34d399", type: "dashed" }, label: { formatter: "حمایت" } },
                  { yAxis: item.resistance, lineStyle: { color: "#fb7185", type: "dashed" }, label: { formatter: "مقاومت" } }
              ] }
            },
            { name: "SMA 20", type: "line", data: item.sma20, smooth: true, showSymbol: false, lineStyle: { width: 2, color: "#38bdf8" } },
            { name: "SMA 50", type: "line", data: item.sma50, smooth: true, showSymbol: false, lineStyle: { width: 2, color: "#c084fc" } }
        ]
    }, true);

    volChart.setOption({
        backgroundColor: "transparent", tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: item.dates, axisLabel: { color: "#94a3b8" } },
        yAxis: { type: "value", axisLabel: { color: "#94a3b8" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } } },
        series: [{ name: "حجم", type: "bar", data: item.volumes, itemStyle: { borderRadius: [6, 6, 0, 0], color: "#38bdf8" } }]
    }, true);

    rsiChart.setOption({
        backgroundColor: "transparent", tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: item.dates, axisLabel: { color: "#94a3b8" } },
        yAxis: { type: "value", min: 0, max: 100, axisLabel: { color: "#94a3b8" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } } },
        series: [{ name: "RSI (14)", type: "line", data: item.rsi, smooth: true, showSymbol: false,
            lineStyle: { width: 2.5, color: "#fbbf24" }, areaStyle: { color: "rgba(251,191,36,0.14)" },
            markLine: { silent: true, data: [{ yAxis: 30 }, { yAxis: 70 }] } }]
    }, true);
}
const IRAN_DEFAULTS_JS = ["USD_IRR_FREE", "GOLD_18K_IRR", "TEDPIX", "COIN_EMAMI_IRR", "USDT_IRR"];
function renderIranTab() {
    const grid = document.getElementById("decisionGrid");
    grid.innerHTML = "";
    const focusNames = names.filter(name => IRAN_DEFAULTS_JS.includes(assets[name].symbol));
    focusNames.forEach(name => {
        const d = assets[name];
        const card = document.createElement("div");
        card.className = "glass rounded-3xl border border-white/10 p-5 shadow-xl";
        card.innerHTML = `
            <div class="flex items-center justify-between gap-2"><h3 class="text-base font-extrabold text-white">${name}</h3><span class="rounded-full px-3 py-1 text-xs font-bold" style="background:${d.color}22;color:${d.color}">${d.action}</span></div>
            <p class="mt-2 text-xs text-slate-400">${d.note}</p>
            <div class="mt-3 text-2xl font-extrabold text-white">${formatPrice(d.last_price)}</div>
            <div class="mt-1 text-xs text-slate-400">${d.unit}</div>
            <div class="mt-3 text-sm leading-7 text-slate-200">${d.guide}</div>
            <div class="mt-4 flex justify-between border-t border-white/10 pt-3 text-xs text-slate-400"><span>تغییر: <strong class="text-white">${d.change_pct}%</strong></span><span>RSI: <strong class="text-white">${d.last_rsi}</strong></span></div>
            <div class="mt-3 text-xs text-slate-400">زمان قیمت: ${d.price_timestamp || "نامشخص"}</div>
            <div class="mt-2 text-xs ${d.stale ? "text-amber-400" : "text-emerald-400"}">${d.stale ? "قیمت قدیمی است" : "اطلاعات دریافت شده"}</div>`;
        grid.appendChild(card);
    });

    if (!focusNames.length) {
        grid.innerHTML = `<div class="col-span-full rounded-2xl border border-amber-400/20 bg-amber-500/10 p-5 text-sm text-amber-200">در حال حاضر اطلاعات بازار ایران در دسترس نیست. بعداً دوباره تلاش کنید.</div>`;
        compareChart.clear();
        return;
    }

    const series = focusNames.map(name => {
        const item = assets[name];
        const base = item.closes[0] || 1;
        return { name, type: "line", smooth: true, showSymbol: false,
            data: item.closes.map(value => Number(((value / base) * 100).toFixed(2))) };
    });

    compareChart.setOption({
        backgroundColor: "transparent", tooltip: { trigger: "axis" },
        legend: { textStyle: { color: "#cbd5e1", fontFamily: "Vazirmatn" } },
        xAxis: { type: "category", data: assets[focusNames[0]].dates, axisLabel: { color: "#94a3b8" } },
        yAxis: { type: "value", scale: true, axisLabel: { color: "#94a3b8" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } } },
        series
    }, true);
}

document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.onclick = () => {
        const tab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach(button => {
            const active = button.dataset.tab === tab;
            button.className = "tab-btn rounded-2xl border px-5 py-2.5 text-sm font-bold transition " +
                (active ? "border-sky-400/50 bg-sky-500/20 text-sky-200" : "border-white/10 bg-white/5 text-slate-300");
        });
        document.getElementById("tab-overview").classList.toggle("hidden", tab !== "overview");
        document.getElementById("tab-iran").classList.toggle("hidden", tab !== "iran");
        setTimeout(() => {
            candleChart.resize(); volChart.resize(); rsiChart.resize(); compareChart.resize();
            if (tab === "iran") renderIranTab();
        }, 100);
    };
});
showErrors();
renderCards();
renderOverviewCharts();
renderIranTab();
window.addEventListener("resize", () => {
    candleChart.resize(); volChart.resize(); rsiChart.resize(); compareChart.resize();
});
</script>
</body>
</html>'''

    return html.replace("__DATA_JSON__", data_json)


# =========================================================
# هشدار ایمیلی تغییر جهت قیمت بدون ایمیل تکراری
# =========================================================

def load_alert_state(path):
    if not path.exists():
        return {"assets": {}}

    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("assets"), dict):
            raise ValueError("ساختار وضعیت هشدار نامعتبر است")
        return state
    except Exception as exc:
        # در صورت خرابی فایل وضعیت، شروع امن با ثبت قیمت مرجع انجام می‌شود.
        print(f"WARNING: Alert state could not be read; reinitializing: {exc}")
        return {"assets": {}}


def save_alert_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(path)


def get_valid_alert_assets(payload):
    valid = {}

    for name, item in payload.get("assets", {}).items():
        try:
            price = float(item.get("last_price", 0))
            if not math.isfinite(price) or price <= 0:
                continue

            # داده نمونه و قیمت علامت‌خورده به‌عنوان قدیمی هشدار نمی‌سازند.
            if item.get("source") == "sample" or as_bool(item.get("stale")):
                continue

            # فقط دارایی‌های تعریف‌شده بازار ایران و بازارهای جهانی شناخته‌شده.
            if name in IRAN_DEFAULTS and not item.get("symbol"):
                continue
            if name in GLOBAL_SYMBOLS and item.get("source") != "live":
                continue

            valid[name] = price
        except (TypeError, ValueError, OverflowError):
            continue

    return valid


def prepare_price_alerts(payload, state):
    previous_assets = state.setdefault("assets", {})
    valid_assets = get_valid_alert_assets(payload)
    alerts = []

    for name, price in valid_assets.items():
        previous = previous_assets.get(name)

        # اولین مشاهده این دارایی فقط قیمت پایه را ثبت می‌کند.
        if not isinstance(previous, dict):
            previous_assets[name] = {"price": price, "direction": None}
            continue

        try:
            old_price = float(previous.get("price", 0))
        except (TypeError, ValueError, OverflowError):
            old_price = 0

        if not math.isfinite(old_price) or old_price <= 0:
            previous_assets[name] = {"price": price, "direction": None}
            continue

        if price > old_price:
            direction = "up"
        elif price < old_price:
            direction = "down"
        else:
            direction = None

        last_direction = previous.get("direction")

        # فقط تغییر جهت نسبت به آخرین هشدار موفق ایمیل می‌شود.
        if direction is not None and direction != last_direction:
            change_pct = ((price - old_price) / old_price) * 100
            alerts.append({
                "name": name,
                "old_price": old_price,
                "new_price": price,
                "direction": direction,
                "change_pct": change_pct,
                "unit": payload["assets"][name].get("unit", ""),
            })

        # آخرین قیمت معتبر ثبت می‌شود، اما جهت فقط پس از ارسال موفق ایمیل تغییر می‌کند.
        previous_assets[name] = {
            "price": price,
            "direction": last_direction,
        }

    return alerts


def send_price_alert_email(alerts):
    if not alerts:
        print("No new price direction changes.")
        return False

    if os.environ.get("SEND_EMAIL") != "1":
        print("Email sending is disabled; alert state will not be advanced.")
        return False

    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASS")
    to_addr = os.environ.get("ALERT_EMAIL", "m.skhamanesh@googlemail.com")

    if not all([host, user, password, to_addr]):
        raise RuntimeError(
            "تنظیمات SMTP ناقص است. Secrets با نام‌های SMTP_USER و SMTP_PASS را بررسی کن."
        )

    has_up = any(item["direction"] == "up" for item in alerts)
    has_down = any(item["direction"] == "down" for item in alerts)
    if has_up and has_down:
        subject = "هشدار تغییر جهت قیمت بازار ایران و جهان"
    elif has_up:
        subject = "هشدار افزایش قیمت بازار"
    else:
        subject = "هشدار کاهش قیمت بازار"

    lines = [
        "هشدار تغییر جهت قیمت دارایی‌های بازار",
        "زمان بررسی: " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "",
    ]

    for item in alerts:
        direction_text = "افزایش قیمت" if item["direction"] == "up" else "کاهش قیمت"
        lines.extend([
            f"دارایی: {item['name']}",
            f"وضعیت: {direction_text}",
            f"قیمت قبلی: {item['old_price']:,.4f}",
            f"قیمت جدید: {item['new_price']:,.4f}",
            f"تغییر از بررسی قبل: {item['change_pct']:+.2f}%",
            f"واحد: {item['unit']}",
            "",
        ])

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = user
    message["To"] = to_addr
    message.set_content("\n".join(lines))

    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
        smtp.login(user, password)
        smtp.send_message(message)

    print(f"Price alert email sent successfully: {len(alerts)} asset(s).")
    return True


def update_alerts(payload, out_dir):
    state_path = out_dir / "alert_state.json"
    state = load_alert_state(state_path)
    alerts = prepare_price_alerts(payload, state)

    if not alerts:
        save_alert_state(state_path, state)
        print("No new direction-change alerts. Alert state saved.")
        return

    # اگر ارسال شکست بخورد، state روی دیسک به‌روز نمی‌شود تا اعلان دوباره تلاش شود.
    if send_price_alert_email(alerts):
        for alert in alerts:
            state["assets"][alert["name"]]["direction"] = alert["direction"]
        save_alert_state(state_path, state)
        print("Alert state saved after successful email delivery.")
    else:
        print("Alert state was not advanced because email was not sent.")


# =========================================================
# اجرای سرور محلی
# =========================================================

def serve_dir(directory: Path, port=8000):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def translate_path(self, path):
            clean = urlparse(path).path
            if clean == "/":
                clean = "/index.html"
            return super().translate_path(clean)

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Serving at http://localhost:{port}")
    server.serve_forever()


# =========================================================
# تابع اصلی
# =========================================================

def main():
    out_dir = Path(os.environ.get("OUT_DIR", "docs"))
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 55)
    print("Iran Market Dashboard")
    print("Getting market data...")
    print("=" * 55)

    payload = build_payload()
    json_path = out_dir / "data.json"
    html_path = out_dir / "index.html"

    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    html_path.write_text(render_html(payload), encoding="utf-8")

    print("\nAssets:")
    for name, item in payload["assets"].items():
        print(
            f"{name}: {item['last_price']:,.2f} {item['unit']} "
            f"| source={item['source']} | stale={item.get('stale', False)}"
        )

    if payload["errors"]:
        print("\nWarnings:")
        for error in payload["errors"]:
            print(" -", error)

    print("\nFiles created:")
    print(html_path.resolve())
    print(json_path.resolve())

    update_alerts(payload, out_dir)

    print("\nDashboard generation completed.")

    if os.environ.get("SERVE") == "1":
        serve_dir(out_dir, int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
