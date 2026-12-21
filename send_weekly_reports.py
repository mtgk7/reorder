"""
send_weekly_reports.py — Haftalık özet e-postalarını gönderir (GitHub Actions'tan çağrılır).

Haftalık raporu açık olan her kullanıcının her mağazası için, kullanıcının kendi
SMTP ayarlarıyla hesabın kayıtlı e-postasına özet gönderir. Son 6 gün içinde
gönderilmiş kullanıcı atlanır (tekrar çalıştırmaya karşı güvenli).

Gerekli env: DATABASE_URL, CREDENTIALS_KEY (SMTP şifreleri şifreliyse).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

from dotenv import load_dotenv

load_dotenv()

from src.analytics import get_current_month_metrics, get_period_comparison, get_top_customers  # noqa: E402
from src.database import get_connection, get_stores, mark_weekly_report_sent  # noqa: E402
from src.email_service import load_smtp_settings, send_weekly_summary  # noqa: E402


def _recent(ts) -> bool:
    if not ts:
        return False
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return False
    now = datetime.now(ts.tzinfo) if getattr(ts, "tzinfo", None) else datetime.now()
    return now - ts < timedelta(days=6)


def main() -> int:
    conn = get_connection()
    # Boolean (PG) / INTEGER (SQLite) farkı: tümünü çekip Python'da süz.
    rows = conn.execute(
        "SELECT id, email, store_name, weekly_report_enabled, weekly_report_last_sent FROM users"
    ).fetchall()
    conn.close()

    sent = failed = skipped = 0
    for u in rows:
        if not u["weekly_report_enabled"]:
            continue
        if _recent(u["weekly_report_last_sent"]):
            skipped += 1
            continue
        cfg = load_smtp_settings(u["id"])
        if not cfg:
            skipped += 1
            continue
        stores = get_stores(u["id"]) or [{"id": None, "store_name": u["store_name"]}]
        ok_any = False
        for s in stores:
            try:
                metrics = get_current_month_metrics(u["id"], s["id"])
                cmp_ = get_period_comparison(u["id"], s["id"], "month")
                top = get_top_customers(u["id"], n=5, store_id=s["id"])
                top_list = (
                    [{"musteri": r["musteri"], "ltv": r["ltv"]} for _, r in top.iterrows()]
                    if not top.empty else []
                )
                res = send_weekly_summary(cfg, u["email"], s["store_name"], metrics, cmp_, top_list)
                ok_any = ok_any or res["success"]
                if not res["success"]:
                    failed += 1
                    print(f"user {u['id']} store {s['id']}: gönderilemedi")
            except Exception as exc:  # tek kullanıcı hatası diğerlerini durdurmasın
                failed += 1
                print(f"user {u['id']}: {type(exc).__name__}")
        if ok_any:
            mark_weekly_report_sent(u["id"])
            sent += 1

    print(f"Haftalık rapor: gönderilen={sent} atlanan={skipped} hatalı={failed}")
    return 1 if failed and not sent else 0


if __name__ == "__main__":
    sys.exit(main())
