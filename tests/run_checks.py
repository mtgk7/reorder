"""Kritik akış kontrolleri — yayına almadan önce çalıştır:  python tests/run_checks.py

Geçici SQLite veritabanı kullanır, canlı veritabanına DOKUNMAZ.
Kapsam: kayıt -> plan ekranı -> SAYFA YENİLEME -> ödeme linki -> 'Starter ile devam' ->
mevcut kullanıcı, eski veritabanı geçişi, plan süresi, yönetici yetkisi, Shopier linkleri.
"""
import os
import pathlib
import sqlite3
import sys
import tempfile
import traceback
from datetime import datetime, timedelta

os.environ["DATABASE_URL"] = ""          # asla canlı DB'ye bağlanma
os.environ["REORDER_FORCE_SQLITE"] = "1"
os.environ["ADMIN_EMAILS"] = "boss@example.com"
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import src.database as d  # noqa: E402

d._DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "check.db"
d._get_db_url = lambda: None
assert d._get_db_url() is None, "TEST CANLI VERİTABANINA BAĞLANIYOR — durduruldu"
d.init_db()

import src.auth as a  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

PW = "Sifre-12345!xx"
RESULTS = []


def check(name):
    def deco(fn):
        try:
            fn()
            RESULTS.append((name, True, ""))
        except Exception as exc:  # noqa: BLE001
            RESULTS.append((name, False, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"))
        return fn
    return deco


def new_user(email, chosen=False):
    res = a.register_user(email, PW, "Test Magaza")
    assert res["success"], res
    uid = res["user"]["id"]
    if chosen:
        d.mark_plan_chosen(uid)
    return uid, a.create_session_token(uid)


def fresh_session(token, **params):
    """Sayfa yenileme = boş session_state + URL'deki token."""
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.query_params["_rt"] = token
    for k, v in params.items():
        at.query_params[k] = v
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def labels(at):
    return [b.label for b in at.button]


def on_plan_screen(at):
    return any("Planını Seç" in l for l in labels(at))


def on_dashboard(at):
    return any("Veri Yükle" in l for l in labels(at)) or bool(at.sidebar.button)


# ── 1) Yeni üye plan ekranını görür; SAYFA YENİLEYİNCE de görür (bildirilen hata) ──
_uid, _tok = new_user("yeni1@example.com")


@check("yeni üye: giriş sonrası plan ekranı")
def _():
    assert on_plan_screen(fresh_session(_tok))


@check("yeni üye: sayfa yenilenince plan ekranına DÖNER (Starter'a düşmez)")
def _():
    at = fresh_session(_tok)
    at2 = fresh_session(_tok)  # ikinci yenileme
    assert on_plan_screen(at) and on_plan_screen(at2)
    assert not on_dashboard(at2), "panel açıldı"


@check("yeni üye: plan seçilmiş + yenileme = ödeme ekranı ve doğru Shopier linki")
def _():
    from src.ui_helpers import _SHOPIER_LINKS
    for plan in ("Starter", "Pro", "Enterprise"):
        for per in ("m", "q"):
            at = fresh_session(_tok, plan=plan, per=per)
            links = at.get("link_button")
            assert links, f"{plan}/{per}: ödeme düğmesi yok"
            assert links[0].proto.url == _SHOPIER_LINKS[(plan, per)], (plan, per, links[0].proto.url)


@check("'Starter ile devam et' kalıcı kaydedilir, sonra panel açılır")
def _():
    at = fresh_session(_tok, plan="Pro", per="m")
    btn = [b for b in at.button if "Starter ile devam" in b.label]
    assert btn, labels(at)
    btn[0].click()
    at.run()
    c = d.get_connection()
    row = c.execute("SELECT plan, plan_chosen_at FROM users WHERE id = ?", (_uid,)).fetchone()
    c.close()
    assert row["plan_chosen_at"] is not None and row["plan"] == "Starter", dict(row)
    at3 = fresh_session(_tok)
    assert on_dashboard(at3) and not on_plan_screen(at3)


# ── 2) Seçimini tamamlamış / eski kullanıcı doğrudan panele gider ──
_uid2, _tok2 = new_user("eski1@example.com", chosen=True)


@check("mevcut kullanıcı: plan ekranı görmez, panele gider")
def _():
    at = fresh_session(_tok2)
    assert on_dashboard(at) and not on_plan_screen(at)


# ── 3) Eski veritabanı geçişi: mevcut kullanıcılar 'seçti' sayılır, yenisi sayılmaz ──
@check("geçiş: eski DB'deki kullanıcılar plan ekranına zorlanmaz, yeni kayıt zorlanır")
def _():
    old_path = pathlib.Path(tempfile.mkdtemp()) / "old.db"
    con = sqlite3.connect(old_path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, "
                "password_hash TEXT NOT NULL, store_name TEXT NOT NULL, created_at TEXT, plan TEXT, plan_period TEXT)")
    con.execute("INSERT INTO users (email, password_hash, store_name) VALUES ('eskiden@example.com','x','Eski')")
    con.commit()
    con.close()
    keep = d._DB_PATH
    d._DB_PATH = old_path
    try:
        d.init_db()
        d.init_db()  # ikinci çalıştırma yeni kullanıcıyı 'seçti' yapmamalı
        res = a.register_user("sonradan@example.com", PW, "Yeni")
        assert res["success"]
        c = d.get_connection()
        rows = {r["email"]: r["plan_chosen_at"] for r in c.execute("SELECT email, plan_chosen_at FROM users").fetchall()}
        c.close()
        assert rows["eskiden@example.com"] is not None, "eski kullanıcı işaretlenmedi"
        d.init_db()
        c = d.get_connection()
        later = c.execute("SELECT plan_chosen_at FROM users WHERE email='sonradan@example.com'").fetchone()[0]
        c.close()
        assert later is None, "yeni kullanıcı yanlışlıkla 'seçti' sayıldı"
    finally:
        d._DB_PATH = keep


# ── 4) Plan süresi ──
@check("plan süresi: aktivasyon + yenileme + dolunca Starter'a düşme")
def _():
    uid, tok = new_user("sure1@example.com", chosen=True)
    r1 = d.activate_user_plan("sure1@example.com", "Pro", "m")
    r2 = d.activate_user_plan("sure1@example.com", "Pro", "q")
    assert (r2["expires_at"] - r1["expires_at"]).days >= 89
    u = a.login_user("sure1@example.com", PW)["user"]
    assert u["plan"] == "Pro" and u["plan_chosen"]
    c = d.get_connection()
    c.execute("UPDATE users SET plan_expires_at = ? WHERE id = ?",
              ((datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"), uid))
    c.commit()
    c.close()
    assert a.login_user("sure1@example.com", PW)["user"]["plan"] == "Starter"
    assert d.activate_user_plan("yok@example.com", "Pro", "m") is None


# ── 5) Yönetici yetkisi ──
_b_uid, _b_tok = new_user("boss@example.com", chosen=True)


@check("yönetici sayfası: yönetici açabilir, diğer kullanıcı engellenir")
def _():
    at = fresh_session(_b_tok)
    assert any("Yönetici" in l for l in labels(at)), labels(at)
    at2 = fresh_session(_tok2)
    assert not any("Yönetici" in l for l in labels(at2))
    at3 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at3.query_params["_rt"] = _tok2
    at3.session_state["page"] = "admin"
    at3.run()
    assert any("yetkiniz yok" in e.value for e in at3.error), [e.value for e in at3.error]


# ── 6) Fiyat/link tutarlılığı ──
@check("6 Shopier linki tanımlı ve https://www.shopier.com/ ile başlıyor")
def _():
    from src.ui_helpers import _PLAN_PRICES, _SHOPIER_LINKS
    for plan in ("Starter", "Pro", "Enterprise"):
        for per in ("m", "q"):
            assert (plan, per) in _SHOPIER_LINKS, (plan, per)
            assert _SHOPIER_LINKS[(plan, per)].startswith("https://www.shopier.com/")
            assert _PLAN_PRICES[per][plan][0] > 0


if __name__ == "__main__":
    ok = True
    for name, passed, err in RESULTS:
        print(("GEÇTİ  " if passed else "KALDI  ") + name)
        if not passed:
            ok = False
            print("   ", err.replace("\n", "\n    "))
    print(f"\n{sum(p for _, p, _ in RESULTS)}/{len(RESULTS)} kontrol geçti")
    sys.exit(0 if ok else 1)
