"""Shopier ödemesi onaylanan kullanıcının planını açar (manuel aktivasyon).

Kullanım:
    python admin_activate_plan.py <eposta> <Starter|Pro|Enterprise> <m|q>
Örnek:
    python admin_activate_plan.py musteri@ornek.com Pro m      # 30 gün
    python admin_activate_plan.py musteri@ornek.com Pro q      # 90 gün

Aynı plan hâlâ aktifse süre mevcut bitişin üstüne eklenir (yenileme).
Bağlantı .env içindeki DATABASE_URL'den gelir (şifre koda yazılmaz).
DATABASE_URL yoksa yerel SQLite kullanılır — canlı için .env şart.
"""
import sys

from dotenv import load_dotenv

load_dotenv()

from src.database import activate_user_plan  # noqa: E402


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    email, plan, period = sys.argv[1], sys.argv[2], sys.argv[3]
    try:
        res = activate_user_plan(email, plan, period)
    except ValueError as exc:
        print("Hata:", exc)
        return 2
    if res is None:
        print(f"Kullanıcı bulunamadı: {email}")
        return 1
    print(f"OK: {email} -> {res['plan']} ({res['period']}), bitiş: {res['expires_at']:%d.%m.%Y %H:%M} UTC")
    return 0


if __name__ == "__main__":
    sys.exit(main())
