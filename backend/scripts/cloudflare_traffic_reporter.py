#!/usr/bin/env python3
"""
=============================================================================
🦉 INVESTOWL CLOUDFLARE TRAFFIC STATS REPORTER
=============================================================================
Automated script to fetch visitor analytics from Cloudflare GraphQL API
and deliver structured reports (Weekly / Monthly) via Telegram.

Author: Antigravity Assistant for Investowl
=============================================================================
"""

import os
import sys
import json
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import urllib.request
import urllib.parse
import urllib.error

# ── Load Environment Variables ──
def load_env(env_path: Path):
    if not env_path.exists():
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

# Default config paths
BASE_DIR = Path(__file__).resolve().parent.parent
load_env(BASE_DIR / ".env")
load_env(Path("/root/.cloudflare_credentials"))

CF_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
CF_ZONE_ID = os.getenv("CLOUDFLARE_ZONE_ID", "").strip()
CF_HOST = os.getenv("CLOUDFLARE_HOST", "investowl.avenia.my.id").strip()
TELEGRAM_BOT_TOKEN = (os.getenv("TELEGRAM_STATS_BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
TELEGRAM_CHAT_ID = (os.getenv("TELEGRAM_STATS_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID") or "").strip()
TELEGRAM_THREAD_ID = (os.getenv("TELEGRAM_THREAD_STATS_AUDIT") or "").strip()

# ── Helpers ──
def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    elif num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.2f} KB"
    elif num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    else:
        return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"

def country_flag(code: str) -> str:
    if not code or len(code) != 2:
        return "🌐"
    code = code.upper()
    flags = {
        "ID": "🇮🇩", "SG": "🇸🇬", "US": "🇺🇸", "MY": "🇲🇾", "JP": "🇯🇵",
        "GB": "🇬🇧", "DE": "🇩🇪", "AU": "🇦🇺", "NL": "🇳🇱", "CA": "🇨🇦",
        "FR": "🇫🇷", "IN": "🇮🇳", "VN": "🇻🇳", "TH": "🇹🇭", "PH": "🇵🇭",
        "CN": "🇨🇳", "HK": "🇭🇰", "KR": "🇰🇷", "BR": "🇧🇷", "RU": "🇷🇺",
        "XX": "🛡️", "T1": "🧅"
    }
    if code in flags:
        return flags[code]
    try:
        # Unicode regional indicator symbols
        return chr(ord(code[0]) + 127397) + chr(ord(code[1]) + 127397)
    except Exception:
        return "🌐"

# ── Cloudflare GraphQL Query ──
def query_cloudflare(zone_id: str, token: str, date_start: str, date_end: str, dt_start: str, dt_end: str, host: str):
    url = "https://api.cloudflare.com/client/v4/graphql"
    query = """
    query($zoneTag: String!, $dateGeq: String!, $dateLeq: String!, $datetimeGeq: String!, $datetimeLeq: String!, $host: String!) {
      viewer {
        zones(filter: { zoneTag: $zoneTag }) {
          daily: httpRequests1dGroups(limit: 35, filter: { date_geq: $dateGeq, date_leq: $dateLeq }) {
            dimensions { date }
            sum { requests bytes cachedBytes threats pageViews }
            uniq { uniques }
          }
          countries: httpRequestsAdaptiveGroups(limit: 5, filter: { datetime_geq: $datetimeGeq, datetime_leq: $datetimeLeq, clientRequestHTTPHost: $host }, orderBy: [count_DESC]) {
            count
            dimensions { clientCountryName }
          }
          statusCodes: httpRequestsAdaptiveGroups(limit: 15, filter: { datetime_geq: $datetimeGeq, datetime_leq: $datetimeLeq, clientRequestHTTPHost: $host }, orderBy: [count_DESC]) {
            count
            dimensions { edgeResponseStatus }
          }
          topPaths: httpRequestsAdaptiveGroups(limit: 5, filter: { datetime_geq: $datetimeGeq, datetime_leq: $datetimeLeq, clientRequestHTTPHost: $host }, orderBy: [count_DESC]) {
            count
            dimensions { clientRequestPath }
          }
        }
      }
    }
    """
    payload = {
        "query": query,
        "variables": {
            "zoneTag": zone_id,
            "dateGeq": date_start,
            "dateLeq": date_end,
            "datetimeGeq": dt_start,
            "datetimeLeq": dt_end,
            "host": host
        }
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Investowl-Traffic-Reporter/1.0"
        },
        method="POST"
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if res.get("errors"):
            raise RuntimeError(f"GraphQL Errors: {res['errors']}")
        zones = res.get("data", {}).get("viewer", {}).get("zones", [])
        if not zones:
            raise RuntimeError("Zona Cloudflare tidak ditemukan atau tidak memiliki data.")
        return zones[0]

# ── Message Builder ──
def build_report_message(data: dict, period_name: str, start_dt: datetime, end_dt: datetime, host: str) -> str:
    daily = data.get("daily", [])
    countries = data.get("countries", [])
    status_codes = data.get("statusCodes", [])
    top_paths = data.get("topPaths", [])

    total_requests = sum(d.get("sum", {}).get("requests", 0) for d in daily)
    total_bytes = sum(d.get("sum", {}).get("bytes", 0) for d in daily)
    cached_bytes = sum(d.get("sum", {}).get("cachedBytes", 0) for d in daily)
    page_views = sum(d.get("sum", {}).get("pageViews", 0) for d in daily)
    threats = sum(d.get("sum", {}).get("threats", 0) for d in daily)
    unique_visitors = sum(d.get("uniq", {}).get("uniques", 0) for d in daily)

    # Days count
    days_count = max(1, len(daily))
    avg_req_per_day = total_requests // days_count

    # Cache hit ratio
    cache_ratio = (cached_bytes / total_bytes * 100) if total_bytes > 0 else 0.0
    origin_bytes = max(0, total_bytes - cached_bytes)

    # Status codes grouping
    status_2xx = 0
    status_3xx = 0
    status_4xx = 0
    status_5xx = 0
    total_status_count = 0

    for sc in status_codes:
        cnt = sc.get("count", 0)
        code = sc.get("dimensions", {}).get("edgeResponseStatus", 0)
        total_status_count += cnt
        if 200 <= code < 300:
            status_2xx += cnt
        elif 300 <= code < 400:
            status_3xx += cnt
        elif 400 <= code < 500:
            status_4xx += cnt
        elif 500 <= code < 600:
            status_5xx += cnt

    p_2xx = (status_2xx / total_status_count * 100) if total_status_count > 0 else 0.0
    p_3xx = (status_3xx / total_status_count * 100) if total_status_count > 0 else 0.0
    p_4xx = (status_4xx / total_status_count * 100) if total_status_count > 0 else 0.0
    p_5xx = (status_5xx / total_status_count * 100) if total_status_count > 0 else 0.0

    # Date range string
    date_str = f"{start_dt.strftime('%d %b %Y')} – {end_dt.strftime('%d %b %Y')}"

    # Construct HTML Message
    msg = [
        f"📊 <b>LAPORAN TRAFIK {period_name.upper()} INVESTOWL</b>",
        f"🌐 <i>Host: {host}</i>",
        f"🗓️ <i>Periode: {date_str}</i>",
        "",
        "👥 <b>Ringkasan Pengunjung & Request:</b>",
        f" • <b>Total Requests:</b> {total_requests:,} req",
        f" • <b>Unique Visitors:</b> ±{unique_visitors:,} IP",
        f" • <b>Page Views:</b> {page_views:,} views",
        f" • <b>Rata-rata Harian:</b> {avg_req_per_day:,} req/hari",
        "",
        "⚡ <b>Bandwidth & Cache Performance:</b>",
        f" • <b>Total Bandwidth:</b> {format_bytes(total_bytes)}",
        f" • <b>Bandwidth Ter-cache:</b> {format_bytes(cached_bytes)} (<b>{cache_ratio:.1f}%</b>)",
        f" • <b>Origin Server Load:</b> {format_bytes(origin_bytes)}",
        "",
        "🌍 <b>Top 5 Negara Pengunjung:</b>"
    ]

    total_country_req = sum(c.get("count", 0) for c in countries)
    if countries:
        for idx, c in enumerate(countries, 1):
            c_name = c.get("dimensions", {}).get("clientCountryName", "Unknown")
            c_count = c.get("count", 0)
            c_pct = (c_count / total_country_req * 100) if total_country_req > 0 else 0
            flag = country_flag(c_name)
            msg.append(f" {idx}. {flag} <b>{c_name}</b>: {c_count:,} req ({c_pct:.1f}%)")
    else:
        msg.append(" <i>Data negara tidak tersedia</i>")

    msg.append("")
    msg.append("🚀 <b>Top 5 Endpoint Terpopuler:</b>")
    if top_paths:
        for idx, p in enumerate(top_paths, 1):
            path_name = p.get("dimensions", {}).get("clientRequestPath", "/")
            p_count = p.get("count", 0)
            msg.append(f" {idx}. <code>{path_name}</code> : {p_count:,} hit")
    else:
        msg.append(" <i>Data path tidak tersedia</i>")

    msg.append("")
    msg.append("🛡️ <b>Kesehatan Web & Keamanan:</b>")
    msg.append(f" • <b>Status 2xx (Sukses):</b> {p_2xx:.1f}% ({status_2xx:,})")
    msg.append(f" • <b>Status 3xx (Redirect):</b> {p_3xx:.1f}% ({status_3xx:,})")
    msg.append(f" • <b>Status 4xx (Client Error):</b> {p_4xx:.1f}% ({status_4xx:,})")
    msg.append(f" • <b>Status 5xx (Server Error):</b> {p_5xx:.1f}% ({status_5xx:,})")
    if threats > 0:
        msg.append(f" • 🚨 <b>Ancaman Diblokir Cloudflare:</b> {threats:,}")
    else:
        msg.append(" • 🛡️ <b>Ancaman Diblokir:</b> 0 (Aman)")

    msg.append("")
    msg.append("<i>Laporan otomatis oleh Cloudflare Traffic Monitor</i>")

    return "\n".join(msg)

# ── Send to Telegram ──
def send_telegram(token: str, chat_id: str, html_text: str, thread_id: int | str | None = None):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": html_text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if thread_id is not None and str(thread_id).strip():
        try:
            payload["message_thread_id"] = int(str(thread_id).strip())
        except (ValueError, TypeError):
            pass

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not data.get("ok"):
                raise RuntimeError(f"Telegram API Error: {data}")
            return data
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        raise RuntimeError(f"HTTP Error {e.code}: {err_msg}")

# ── Main ──
def main():
    parser = argparse.ArgumentParser(description="Investowl Cloudflare Traffic Stats Reporter")
    parser.add_argument("--period", choices=["weekly", "monthly", "daily"], default="weekly", help="Report period")
    parser.add_argument("--host", default=CF_HOST, help="Cloudflare Host to filter")
    parser.add_argument("--chat-id", default=TELEGRAM_CHAT_ID, help="Destination Telegram Chat ID")
    parser.add_argument("--thread-id", default=TELEGRAM_THREAD_ID, help="Destination Telegram Topic/Thread ID")
    parser.add_argument("--dry-run", action="store_true", help="Print report without sending to Telegram")
    parser.add_argument("--test", action="store_true", help="Send a quick test message to verify Telegram bot")
    args = parser.parse_args()

    if not TELEGRAM_BOT_TOKEN:
        print("❌ Error: TELEGRAM_STATS_BOT_TOKEN / TELEGRAM_BOT_TOKEN belum diset di .env")
        sys.exit(1)

    if not args.chat_id:
        print("❌ Error: TELEGRAM_STATS_CHAT_ID / TELEGRAM_CHAT_ID belum diset di .env")
        sys.exit(1)

    if args.test:
        test_text = (
            "🤖 <b>Investowl Stats Bot Terhubung!</b>\n"
            f"Bot siap mengirimkan laporan mingguan & bulanan untuk <code>{args.host}</code>.\n"
            f"Waktu server: <code>{datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d %H:%M:%S WIB')}</code>"
        )
        print(f"Mengirim pesan uji coba ke chat {args.chat_id} (topic: {args.thread_id or 'General'})...")
        send_telegram(TELEGRAM_BOT_TOKEN, args.chat_id, test_text, args.thread_id)
        print("✅ Pesan uji coba berhasil dikirim!")
        return

    if not CF_API_TOKEN:
        print("❌ Error: CLOUDFLARE_API_TOKEN belum diset di .env")
        sys.exit(1)

    if not CF_ZONE_ID:
        print("❌ Error: CLOUDFLARE_ZONE_ID belum diset di .env")
        sys.exit(1)

    # Time calculations (WIB UTC+7)
    now_utc = datetime.now(timezone.utc)
    if args.period == "weekly":
        delta = timedelta(days=7)
        period_label = "Mingguan"
    elif args.period == "monthly":
        delta = timedelta(days=30)
        period_label = "Bulanan"
    else:
        delta = timedelta(days=1)
        period_label = "Harian"

    start_utc = now_utc - delta
    date_start = start_utc.strftime("%Y-%m-%d")
    date_end = now_utc.strftime("%Y-%m-%d")
    dt_start = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    dt_end = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"📊 Mengambil statistik Cloudflare ({period_label}): {date_start} s/d {date_end}...")
    cf_data = query_cloudflare(CF_ZONE_ID, CF_API_TOKEN, date_start, date_end, dt_start, dt_end, args.host)

    # Convert to local WIB for display
    wib_offset = timedelta(hours=7)
    start_wib = start_utc.astimezone(timezone(wib_offset))
    end_wib = now_utc.astimezone(timezone(wib_offset))

    report = build_report_message(cf_data, period_label, start_wib, end_wib, args.host)

    if args.dry_run:
        print("\n" + "=" * 50)
        print(report)
        print("=" * 50 + "\n")
        print("✅ Dry run sukses (tidak dikirim ke Telegram).")
    else:
        print(f"📤 Mengirim laporan ke Telegram ({args.chat_id}, topic: {args.thread_id or 'General'})...")
        send_telegram(TELEGRAM_BOT_TOKEN, args.chat_id, report, args.thread_id)
        print("✅ Laporan berhasil dikirim ke Telegram!")

if __name__ == "__main__":
    main()
