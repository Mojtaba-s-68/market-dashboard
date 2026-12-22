import json
import math
import os
import smtplib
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

GLOBAL_SYMBOLS = {
    "S&P 500": "^GSPC",
    "Gold Futures": "GC=F",
    "EUR/USD": "EURUSD=X",
}

IRAN_DEFAULTS = {
    "دلار آزاد (تومان)": {"base": 72000.0, "group": "ارز", "note": "نرخ مرجع/آزاد بازار تهران (قابل اتصال به وب‌سرویس داخلی)"},
    "طلای ۱۸ عیار (تومان)": {"base": 4650000.0, "group": "طلا", "note": "وابسته به انس جهانی + نرخ دلار"},
    "شاخص کل بورس": {"base": 2380000.0, "group": "سهام ایران", "note": "نمای کلی بازار سرمایه ایران"},
    "صندوق طلا (عیار/مثقال)": {"base": 28500.0, "group": "سهام ایران", "note": "کم‌دردسرتر از فیزیکی برای نوسان/پوشش تورم"},
    "صندوق درآمد ثابت": {"base": 1025000.0, "group": "سهام ایران", "note": "گزینه دفاعی برای روزهای ریزشی بورس"},
}


def fallback_series(base: float, days: int = 120, seed_shift: float = 0.0) -> list[dict]:
    start = datetime.now(timezone.utc) - timedelta(days=days)
    rows = []
    price = base
    for i in range(days):
        wave = math.sin((i + seed_shift) / 8.5) * (base * 0.014) + math.cos((i + seed_shift) / 21.0) * (base * 0.01)
        drift = -0.0011 * base if i > days * 0.68 else 0.0006 * base
        open_p = round(price, 2)
        close_p = round(max(1.0, price + wave * 0.25 + drift), 2)
        high_p = round(max(open_p, close_p) * 1.007, 2)
        low_p = round(min(open_p, close_p) * 0.993, 2)
        vol = int(1200 + abs(math.sin((i + seed_shift) / 4.5)) * 4500)
        rows.append(
            {
                "date": (start + timedelta(days=i)).strftime("%Y-%m-%d"),
                "open": open_p,
                "close": close_p,
                "low": low_p,
                "high": high_p,
                "volume": vol,
            }
        )
        price = close_p
    return rows


def load_rows(ticker: str | None, fallback_base: float, shift: float = 0.0) -> tuple[list[dict], str]:
    if ticker and yf is not None and pd is not None:
        try:
            df = yf.download(ticker, period="6mo", interval="1d", progress=False, auto_adjust=True)
            if df is not None and not df.empty:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                rows = []
                for idx, r in df.iterrows():
                    c = r.get("Close")
                    if c is None or pd.isna(c):
                        continue
                    o = r.get("Open", c)
                    h = r.get("High", c)
                    l = r.get("Low", c)
                    v = r.get("Volume", 0)
                    rows.append(
                        {
                            "date": idx.strftime("%Y-%m-%d"),
                            "open": round(float(o if pd.notna(o) else c), 2),
                            "close": round(float(c), 2),
                            "low": round(float(l if pd.notna(l) else c), 2),
                            "high": round(float(h if pd.notna(h) else c), 2),
                            "volume": int(float(v) if pd.notna(v) else 0),
                        }
                    )
                if len(rows) >= 50:
                    return rows, "live"
        except Exception:
            pass
    return fallback_series(fallback_base, seed_shift=shift), "sample"


def moving_avg(values: list[float], window: int) -> list[float | None]:
    out = []
    for i in range(len(values)):
        if i + 1 < window:
            out.append(None)
        else:
            out.append(round(sum(values[i + 1 - window : i + 1]) / window, 2))
    return out


def compute_rsi(values: list[float], period: int = 14) -> list[float]:
    if len(values) < 2:
        return [50.0] * len(values)
    gains, losses = [], []
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    rsi = [50.0]
    for i in range(len(gains)):
        start = max(0, i + 1 - period)
        g = sum(gains[start : i + 1]) / period
        l = sum(losses[start : i + 1]) / period
        if l == 0:
            val = 100.0 if g > 0 else 50.0
        else:
            val = 100.0 - (100.0 / (1.0 + g / l))
        rsi.append(round(val, 1))
    return rsi


def compute_asset(label: str, ticker: str | None, fallback_base: float, group: str, note: str, shift: float) -> dict:
    rows, source = load_rows(ticker, fallback_base, shift=shift)
    dates = [r["date"] for r in rows]
    closes = [r["close"] for r in rows]
    candles = [[r["open"], r["close"], r["low"], r["high"]] for r in rows]
    volumes = [r["volume"] for r in rows]

    sma20 = moving_avg(closes, 20)
    sma50 = moving_avg(closes, 50)
    rsi = compute_rsi(closes, 14)

    last_price = closes[-1]
    prev_price = closes[-2]
    change_pct = round(((last_price - prev_price) / prev_price) * 100, 2) if prev_price else 0.0
    last_rsi = rsi[-1]
    sma20_now = sma20[-1] if sma20[-1] is not None else last_price
    sma20_prev = sma20[-2] if sma20[-2] is not None else sma20_now
    sma50_now = sma50[-1] if sma50[-1] is not None else last_price

    if last_price < sma50_now and sma20_now < sma20_prev and last_rsi < 40:
        action = "فروش / پرهیز"
        signal = "ریزشی (ریسک خرید بالا)"
        guide = "زیر SMA50 با شیب نزولی؛ ورود سنگین ممنوع. فقط حد ضرر و مدیریت سرمایه."
        color = "#fb7185"
    elif last_rsi < 35 and last_price > prev_price:
        action = "خرید پله‌ای"
        signal = "خرید احتمالی (برگشت از اشباع فروش)"
        guide = "RSI پایین و برگشت کندل؛ ورود پله‌ای با حد ضرر زیر کف ۲۰ روزه."
        color = "#34d399"
    elif last_rsi > 70 and last_price < prev_price:
        action = "سیو سود / فروش"
        signal = "فروش احتمالی (اشباع خرید)"
        guide = "اشباع خرید؛ فروش پله‌ای و انتقال بخشی از سود به نقد یا درآمد ثابت."
        color = "#fb923c"
    elif last_price > sma20_now > sma50_now:
        action = "نگهداری / خرید اصلاحی"
        signal = "صعودی / نگهداری"
        guide = "روند غالب صعودی است؛ در اصلاح به سمت SMA20 می‌توان پله اضافه کرد."
        color = "#38bdf8"
    else:
        action = "انتظار"
        signal = "خنثی / نوسانی"
        guide = "تایید قطعی نیست؛ منتظر شکست سقف/کف محدوده بمان."
        color = "#facc15"

    return {
        "label": label,
        "group": group,
        "note": note,
        "source": source,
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


def build_payload() -> dict:
    global_bases = {
        "S&P 500": (5800.0, "سهام خارجی", "شاخص بزرگ بازار آمریکا"),
        "Gold Futures": (2650.0, "طلا", "قرارداد آتی انس جهانی طلا"),
        "EUR/USD": (1.08, "ارز", "نرخ برابری یورو به دلار"),
    }
    assets = {}
    for i, (label, ticker) in enumerate(GLOBAL_SYMBOLS.items()):
        base, group, note = global_bases[label]
        assets[label] = compute_asset(label, ticker, base, group, note, shift=i * 7.0)

    for i, (label, cfg) in enumerate(IRAN_DEFAULTS.items()):
        assets[label] = compute_asset(label, None, cfg["base"], cfg["group"], cfg["note"], shift=30.0 + i * 11.0)

    return {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "assets": assets,
    }


def render_html(payload: dict) -> str:
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>داشبورد هوشمند بازار و ایران | مجتبی</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;600;700;800&display=swap" rel="stylesheet" />
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
  <style>
    body {{ font-family: "Vazirmatn", system-ui, sans-serif; }}
    .glass {{ background: rgba(15, 23, 42, 0.72); backdrop-filter: blur(14px); }}
  </style>
</head>
<body class="min-h-screen bg-[radial-gradient(ellipse_at_top,_#1e293b_0%,_#090d16_65%)] text-slate-100">
  <div class="mx-auto max-w-7xl px-4 py-6 sm:px-6">
    <!-- هدر -->
    <header class="glass mb-6 flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-white/10 px-6 py-5 shadow-2xl">
      <div>
        <div class="flex items-center gap-2">
          <span class="inline-block h-2.5 w-2.5 rounded-full bg-emerald-400"></span>
          <span class="text-xs font-semibold text-emerald-300">دستیار نموداری اختصاصی مجتبی</span>
        </div>
        <h1 class="mt-1 text-2xl font-extrabold tracking-tight text-white sm:text-3xl">
          تحلیل روزانه بورس، طلا، دلار و بازار ایران
        </h1>
      </div>
      <div class="text-left text-xs text-slate-300">
        <div id="updated" class="rounded-full border border-white/10 bg-white/5 px-4 py-2"></div>
      </div>
    </header>

    <!-- تب‌ها -->
    <nav class="mb-6 flex flex-wrap gap-2">
      <button data-tab="overview" class="tab-btn rounded-2xl border border-sky-400/50 bg-sky-500/20 px-5 py-2.5 text-sm font-bold text-sky-200 transition">
        نمای کلی و چارت‌ها
      </button>
      <button data-tab="iran" class="tab-btn rounded-2xl border border-white/10 bg-white/5 px-5 py-2.5 text-sm font-bold text-slate-300 transition hover:bg-white/10">
        بخرم یا بفروشم؟ (ایران، طلا، دلار)
      </button>
    </nav>

    <!-- تب ۱: نمای کلی -->
    <section id="tab-overview" class="space-y-6">
      <div id="cards" class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"></div>

      <div id="guideBox" class="glass rounded-3xl border border-white/10 p-5 shadow-xl"></div>

      <div class="glass rounded-3xl border border-white/10 p-4 shadow-xl">
        <div id="candleChart" class="h-[430px] w-full"></div>
        <p class="mt-2 border-t border-white/10 pt-3 text-xs leading-7 text-slate-300">
          <strong class="text-white">راهنمای چارت شمعی:</strong> خطوط خط‌چین سبز/قرمز حمایت و مقاومت ۲۰ روزه هستند. میانگین‌های SMA20 و SMA50 جهت روند را نشان می‌دهند؛ بزرگ‌نمایی با اسکرول یا نوار پایین فعال است.
        </p>
      </div>

      <div class="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div class="glass rounded-3xl border border-white/10 p-4 shadow-xl">
          <div id="volChart" class="h-[250px] w-full"></div>
          <p class="mt-2 border-t border-white/10 pt-2 text-xs text-slate-300">
            <strong class="text-white">حجم معاملات:</strong> تاییدکننده قدرت شکست یا ریزش.
          </p>
        </div>
        <div class="glass rounded-3xl border border-white/10 p-4 shadow-xl">
          <div id="rsiChart" class="h-[250px] w-full"></div>
          <p class="mt-2 border-t border-white/10 pt-2 text-xs text-slate-300">
            <strong class="text-white">RSI (14):</strong> زیر ۳۰ اشباع فروش، بالای ۷۰ اشباع خرید.
          </p>
        </div>
      </div>
    </section>

    <!-- تب ۲: بخرم یا بفروشم / بازار ایران -->
    <section id="tab-iran" class="hidden space-y-6">
      <div class="glass rounded-3xl border border-amber-400/20 bg-amber-500/5 p-5">
        <h2 class="text-lg font-extrabold text-amber-200">خلاصه تصمیم‌گیری سریع (دلار، طلا، سهام ایران)</h2>
        <p class="mt-1 text-sm leading-7 text-slate-300">
          در بازار ایران، برای کنترل ریسک معمولاً ترکیب <strong class="text-white">صندوق طلا</strong> (پوشش تورم)، <strong class="text-white">درآمد ثابت</strong> (لنگر نقدینگی در ریزش) و <strong class="text-white">سهام بنیادی/صادراتی</strong> در زمان تایید روند بررسی می‌شود.
        </p>
      </div>

      <div id="decisionGrid" class="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"></div>

      <div class="glass rounded-3xl border border-white/10 p-4 shadow-xl">
        <div id="compareChart" class="h-[380px] w-full"></div>
        <p class="mt-2 border-t border-white/10 pt-3 text-xs text-slate-300">
          <strong class="text-white">مقایسه نرمال‌شده (مبنا ۱۰۰):</strong> رشد نسبی دارایی‌های کلیدی ایران و طلا را در یک نگاه مقایسه کنید.
        </p>
      </div>
    </section>
  </div>

  <script>
    const DATA = {data_json};
    document.getElementById("updated").textContent = "آخرین بروزرسانی: " + DATA.updated_at;

    const candleChart = echarts.init(document.getElementById("candleChart"));
    const volChart = echarts.init(document.getElementById("volChart"));
    const rsiChart = echarts.init(document.getElementById("rsiChart"));
    const compareChart = echarts.init(document.getElementById("compareChart"));

    const names = Object.keys(DATA.assets);
    let currentAsset = names[0];

    function renderCards() {{
      const cardsEl = document.getElementById("cards");
      cardsEl.innerHTML = "";
      names.forEach(name => {{
        const d = DATA.assets[name];
        const active = name === currentAsset;
        const sign = d.change_pct >= 0 ? "+" : "";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `glass text-right rounded-3xl border p-4 transition ${{active ? "border-sky-400 ring-2 ring-sky-400/30" : "border-white/10 hover:border-white/25"}}`;
        btn.innerHTML = `
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs text-slate-400">${{d.group}}</span>
            <span class="rounded-full px-2.5 py-0.5 text-[11px] font-bold" style="background:${{d.color}}22;color:${{d.color}};border:1px solid ${{d.color}}66;">${{d.action}}</span>
          </div>
          <div class="mt-2 text-base font-extrabold text-white">${{name}}</div>
          <div class="mt-2 flex items-baseline justify-between">
            <span class="text-lg font-bold text-slate-100">${{d.last_price.toLocaleString("fa-IR")}}</span>
            <span class="text-xs font-semibold ${{d.change_pct >= 0 ? "text-emerald-400" : "text-rose-400"}}">${{sign}}${{d.change_pct}}%</span>
          </div>
        `;
        btn.onclick = () => {{ currentAsset = name; renderCards(); renderOverviewCharts(); }};
        cardsEl.appendChild(btn);
      }});
    }}

    function renderOverviewCharts() {{
      const item = DATA.assets[currentAsset];
      if (!item) return;

      document.getElementById("guideBox").innerHTML = `
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span class="text-lg font-extrabold" style="color:${{item.color}}">${{currentAsset}} — ${{item.signal}}</span>
            <span class="mr-2 rounded-lg bg-white/10 px-2 py-0.5 text-xs text-slate-300">${{item.source === "live" ? "داده زنده" : "داده نمونه/قابل اتصال"}}</span>
          </div>
          <div class="text-xs text-slate-300">
            حمایت: <strong class="text-emerald-300">${{item.support.toLocaleString("fa-IR")}}</strong> |
            مقاومت: <strong class="text-rose-300">${{item.resistance.toLocaleString("fa-IR")}}</strong> |
            RSI: <strong class="text-sky-300">${{item.last_rsi}}</strong>
          </div>
        </div>
        <p class="mt-2 text-sm leading-7 text-slate-200">${{item.guide}}</p>
      `;

      candleChart.setOption({{
        backgroundColor: "transparent",
        tooltip: {{ trigger: "axis", axisPointer: {{ type: "cross" }} }},
        legend: {{ data: ["شمعی", "SMA 20", "SMA 50"], textStyle: {{ color: "#cbd5e1", fontFamily: "Vazirmatn" }} }},
        dataZoom: [{{ type: "inside" }}, {{ type: "slider", textStyle: {{ color: "#94a3b8" }} }}],
        xAxis: {{ type: "category", data: item.dates, axisLabel: {{ color: "#94a3b8" }} }},
        yAxis: {{ type: "value", scale: true, splitLine: {{ lineStyle: {{ color: "rgba(255,255,255,0.06)" }} }}, axisLabel: {{ color: "#94a3b8" }} }},
        series: [
          {{
            name: "شمعی",
            type: "candlestick",
            data: item.candles,
            itemStyle: {{ color: "#34d399", color0: "#fb7185", borderColor: "#34d399", borderColor0: "#fb7185" }},
            markLine: {{
              symbol: "none",
              data: [
                {{ yAxis: item.support, lineStyle: {{ color: "#34d399", type: "dashed" }}, label: {{ formatter: "حمایت {{c}}" }} }},
                {{ yAxis: item.resistance, lineStyle: {{ color: "#fb7185", type: "dashed" }}, label: {{ formatter: "مقاومت {{c}}" }} }}
              ]
            }}
          }},
          {{ name: "SMA 20", type: "line", data: item.sma20, smooth: true, showSymbol: false, lineStyle: {{ width: 2, color: "#38bdf8" }} }},
          {{ name: "SMA 50", type: "line", data: item.sma50, smooth: true, showSymbol: false, lineStyle: {{ width: 2, color: "#c084fc" }} }}
        ]
      }}, true);

      volChart.setOption({{
        backgroundColor: "transparent",
        tooltip: {{ trigger: "axis" }},
        xAxis: {{ type: "category", data: item.dates, axisLabel: {{ color: "#94a3b8" }} }},
        yAxis: {{ type: "value", splitLine: {{ lineStyle: {{ color: "rgba(255,255,255,0.06)" }} }}, axisLabel: {{ color: "#94a3b8" }} }},
        series: [{{
          name: "حجم",
          type: "bar",
          data: item.volumes,
          itemStyle: {{
            borderRadius: [6, 6, 0, 0],
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              {{ offset: 0, color: "#38bdf8" }},
              {{ offset: 1, color: "rgba(56,189,248,0.12)" }}
            ])
          }}
        }}]
      }}, true);

      rsiChart.setOption({{
        backgroundColor: "transparent",
        tooltip: {{ trigger: "axis" }},
        xAxis: {{ type: "category", data: item.dates, axisLabel: {{ color: "#94a3b8" }} }},
        yAxis: {{ type: "value", min: 0, max: 100, splitLine: {{ lineStyle: {{ color: "rgba(255,255,255,0.06)" }} }}, axisLabel: {{ color: "#94a3b8" }} }},
        series: [{{
          name: "RSI (14)",
          type: "line",
          data: item.rsi,
          smooth: true,
          lineStyle: {{ width: 2.5, color: "#fbbf24" }},
          areaStyle: {{ color: "rgba(251,191,36,0.14)" }},
          markArea: {{
            silent: true,
            data: [
              [{{ yAxis: 0, itemStyle: {{ color: "rgba(52,211,153,0.10)" }} }}, {{ yAxis: 30 }}],
              [{{ yAxis: 70, itemStyle: {{ color: "rgba(251,113,133,0.10)" }} }}, {{ yAxis: 100 }}]
            ]
          }},
          markLine: {{ silent: true, data: [{{ yAxis: 30 }}, {{ yAxis: 70 }}] }}
        }}]
      }}, true);
    }}

    function renderIranTab() {{
      const grid = document.getElementById("decisionGrid");
      const focusNames = names.filter(n => ["دلار آزاد (تومان)", "طلای ۱۸ عیار (تومان)", "شاخص کل بورس", "صندوق طلا (عیار/مثقال)", "صندوق درآمد ثابت", "Gold Futures"].includes(n));
      grid.innerHTML = "";
      focusNames.forEach(n => {{
        const d = DATA.assets[n];
        const card = document.createElement("div");
        card.className = "glass rounded-3xl border border-white/10 p-5 shadow-xl";
        card.innerHTML = `
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-base font-extrabold text-white">${{n}}</h3>
            <span class="rounded-full px-3 py-1 text-xs font-bold" style="background:${{d.color}}22;color:${{d.color}};border:1px solid ${{d.color}}66;">${{d.action}}</span>
          </div>
          <p class="mt-2 text-xs text-slate-400">${{d.note}}</p>
          <div class="mt-3 text-sm text-slate-200">${{d.guide}}</div>
          <div class="mt-4 flex justify-between border-t border-white/10 pt-3 text-xs text-slate-400">
            <span>قیمت: <strong class="text-white">${{d.last_price.toLocaleString("fa-IR")}}</strong></span>
            <span>RSI: <strong class="text-white">${{d.last_rsi}}</strong></span>
          </div>
        `;
        grid.appendChild(card);
      }});

      const series = focusNames.map(n => {{
        const closes = DATA.assets[n].closes;
        const base = closes[0] || 1;
        return {{
          name: n,
          type: "line",
          smooth: true,
          showSymbol: false,
          data: closes.map(v => Number(((v / base) * 100).toFixed(2)))
        }};
      }});

      compareChart.setOption({{
        backgroundColor: "transparent",
        tooltip: {{ trigger: "axis" }},
        legend: {{ textStyle: {{ color: "#cbd5e1", fontFamily: "Vazirmatn" }} }},
        xAxis: {{ type: "category", data: DATA.assets[focusNames[0]].dates, axisLabel: {{ color: "#94a3b8" }} }},
        yAxis: {{ type: "value", scale: true, splitLine: {{ lineStyle: {{ color: "rgba(255,255,255,0.06)" }} }}, axisLabel: {{ color: "#94a3b8" }} }},
        series
      }}, true);
    }}

    document.querySelectorAll(".tab-btn").forEach(btn => {{
      btn.onclick = () => {{
        const tab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach(b => {{
          const active = b.dataset.tab === tab;
          b.className = `tab-btn rounded-2xl border px-5 py-2.5 text-sm font-bold transition ${{active ? "border-sky-400/50 bg-sky-500/20 text-sky-200" : "border-white/10 bg-white/5 text-slate-300 hover:bg-white/10"}}`;
        }});
        document.getElementById("tab-overview").classList.toggle("hidden", tab !== "overview");
        document.getElementById("tab-iran").classList.toggle("hidden", tab !== "iran");
        setTimeout(() => {{
          candleChart.resize(); volChart.resize(); rsiChart.resize(); compareChart.resize();
          if (tab === "iran") renderIranTab();
        }}, 50);
      }};
    }});

    renderCards();
    renderOverviewCharts();
    renderIranTab();

    window.addEventListener("resize", () => {{
      candleChart.resize(); volChart.resize(); rsiChart.resize(); compareChart.resize();
    }});
  </script>
</body>
</html>
"""


def send_email_if_configured(payload: dict) -> None:
    if os.environ.get("SEND_EMAIL") != "1":
        return
    host = os.environ.get("SMTP_HOST")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASS")
    to_addr = os.environ.get("ALERT_EMAIL")
    if not all([host, user, password, to_addr]):
        return

    lines = [f"بروزرسانی: {payload['updated_at']}", ""]
    for name, d in payload["assets"].items():
        lines.append(f"- {name}: {d['action']} | قیمت={d['last_price']} | {d['signal']}")

    msg = EmailMessage()
    msg["Subject"] = "گزارش روزانه بازار و ایران"
    msg["From"] = user
    msg["To"] = to_addr
    msg.set_content("\n".join(lines))

    with smtplib.SMTP(host, port) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)


def serve_dir(directory: Path, port: int = 8000) -> None:
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def translate_path(self, path: str) -> str:
            clean = urlparse(path).path
            if clean == "/":
                clean = "/index.html"
            return super().translate_path(clean)

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Serving at http://localhost:{port}")
    server.serve_forever()


def main() -> None:
    out_dir = Path(os.environ.get("OUT_DIR", "docs"))
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = build_payload()
    (out_dir / "data.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "index.html").write_text(render_html(payload), encoding="utf-8")
    send_email_if_configured(payload)
    if os.environ.get("SERVE") == "1":
        serve_dir(out_dir, int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
