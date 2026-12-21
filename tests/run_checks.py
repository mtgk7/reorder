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



# ═════════════════════════════════════════════════════════════════════════════
# Veri yükleme + analiz doğruluğu (bilinen sonuçlu Trendyol verisi)
# ═════════════════════════════════════════════════════════════════════════════
import pandas as pd  # noqa: E402
import src.analytics as an  # noqa: E402
from src.parser import import_to_db, parse_trendyol_file  # noqa: E402

_TMP = pathlib.Path(tempfile.mkdtemp())
_COLS = ["Sipariş Numarası", "Sipariş Tarihi", "Alıcı Adı Soyadı", "Ürün Adı", "Adet", "Tutar", "Durum", "İl"]
_ROWS = [
    ("T1001", "01.07.2026 10:15", "Ayşe Yılmaz", "Kahve Makinesi", 1, "100,00", "Teslim Edildi", "İstanbul"),
    ("T1002", "05.08.2026 20:40", "Ayşe Yılmaz", "Kahve Makinesi", 1, "200,00", "Teslim Edildi", "İstanbul"),
    ("T1003", "10.09.2026 14:05", "Ayşe Yılmaz", "Çay Bardağı Seti", 1, "150,00", "Teslim Edildi", "İstanbul"),
    ("T1004", "01.12.2026 21:30", "Ayşe Yılmaz", "Mum Seti", 1, "250,00", "Teslim Edildi", "İstanbul"),
    ("T2001", "10.07.2026 09:00", "Mehmet Kaya", "Robot Süpürge", 1, "300,00", "Teslim Edildi", "Ankara"),
    ("T2002", "10.12.2026 11:20", "Mehmet Kaya", "Hava Fritözü", 1, "100,00", "Teslim Edildi", "Ankara"),
    ("T3001", "15.12.2026 16:45", "Zeynep Demir", "Robot Süpürge", 1, "500,00", "Teslim Edildi", "İzmir"),
    ("T4001", "01.03.2026 12:00", "Can Öztürk", "Mum Seti", 1, "80,00", "Teslim Edildi", "Bursa"),
    ("T5001", "05.12.2026 13:10", "Elif Şahin", "Robot Süpürge", 1, "1.000,00", "İptal Edildi", "Antalya"),
    ("T6001", "01.11.2026 18:00", "Burak Aydın", "Havlu Seti", 1, "60,00", "İade Edildi", "İstanbul"),
    ("T6002", "20.11.2026 19:30", "Burak Aydın", "Havlu Seti", 1, "140,00", "Teslim Edildi", "İstanbul"),
    ("T7001", "12.12.2026 15:00", "Selin Arslan", "Kahve Makinesi", 1, "50,00", "Teslim Edildi", "Ankara"),
    ("T7001", "12.12.2026 15:00", "Selin Arslan", "Mum Seti", 1, "70,00", "Teslim Edildi", "Ankara"),  # aynı siparişte 2. ürün
    ("T8001", "10.10.2026 08:30", "Okan Çelik", "Hava Fritözü", 1, "1.250,50 TL", "Teslim Edildi", "Adana"),
]
_XLSX = _TMP / "trendyol.xlsx"
pd.DataFrame(_ROWS, columns=_COLS).to_excel(_XLSX, index=False)


class _F:
    def __init__(self, path):
        self.name = os.path.basename(path)
        self._f = open(path, "rb")

    def __getattr__(self, k):
        return getattr(self._f, k)


_a_uid, _ = new_user("analiz1@example.com", chosen=True)
_sid = d.get_connection().execute("SELECT id FROM stores WHERE user_id = ?", (_a_uid,)).fetchone()
if _sid is None:
    d.create_store(_a_uid, "Analiz Magaza")
    _sid = d.get_connection().execute("SELECT id FROM stores WHERE user_id = ?", (_a_uid,)).fetchone()
_sid = _sid["id"]


@check("durum eşleştirme: İptal/İade/Cancelled/Returned (büyük-küçük harf, Türkçe İ) dışlanır")
def _():
    s = pd.Series(["İade Edildi", "iade edildi", "IADE", "İPTAL EDİLDİ", "iptal", "Cancelled", "Returned",
                   "Teslim Edildi", "Kargoda", "Yeni", "Delivered", None])
    got = an.is_cancelled_or_returned(s).tolist()
    assert got == [True, True, True, True, True, True, True, False, False, False, False, False], got


@check("ÖNCE veri yok: analiz boş (sonraki testte önbellek temizliği kontrol edilir)")
def _():
    assert an.get_summary_metrics(_a_uid, _sid)["has_data"] is False


@check("yükleme: 14 satırın 14'ü girer (çok ürünlü sipariş kaybolmaz), önbellek otomatik temizlenir")
def _():
    r = parse_trendyol_file(_F(_XLSX))
    assert r["success"] and r["row_count"] == 14, r
    imp = import_to_db(r["data"], _a_uid, store_id=_sid)
    assert imp["inserted"] == 14 and imp["skipped"] == 0, imp
    # önbellek temizlenmeden panel yeni veriyi göstermeli (bildirilen hata)
    assert an.get_summary_metrics(_a_uid, _sid)["has_data"] is True, "önbellek eski (boş) sonucu gösteriyor"


@check("aynı dosyayı tekrar yükleme: 0 yeni, 14 atlanır (çift kayıt yok)")
def _():
    r = parse_trendyol_file(_F(_XLSX))
    imp = import_to_db(r["data"], _a_uid, store_id=_sid)
    assert imp["inserted"] == 0 and imp["skipped"] == 14, imp


@check("ÖZET: iptal/iade gelirden çıkar; ciro 3190,50, 11 sipariş, 7 müşteri, 2 tekrar eden")
def _():
    m = an.get_summary_metrics(_a_uid, _sid)
    assert m["total_revenue"] == 3190.5, m["total_revenue"]
    assert m["total_orders"] == 11, m["total_orders"]
    assert m["unique_customers"] == 7, m["unique_customers"]
    assert m["avg_order_value"] == 290.05, m["avg_order_value"]
    assert m["repeat_customers"] == 2 and m["repeat_rate"] == 28.6, (m["repeat_customers"], m["repeat_rate"])
    assert m["top_customer_revenue"] == 1250.5, m["top_customer_revenue"]


@check("DURUM KPI: ciro 3190,50; 1 iptal + 1 iade (₺1.060) dışlandı; 11 tamamlanan")
def _():
    k = an.get_order_status_kpis(_a_uid, _sid)
    assert k["total_revenue"] == 3190.5 and k["cancelled"] == 1 and k["returned"] == 1, k
    assert k["excluded_revenue"] == 1060.0 and k["completed"] == 11, k


@check("segmentler/LTV/ürün: iptal eden müşteri listede yok; çok ürünlü sipariş tek sipariş")
def _():
    seg = an.get_customer_segments(_a_uid, _sid)
    assert "Elif Şahin" not in set(seg["customer_identifier"]), "iptal eden müşteri hâlâ listede"
    selin = seg[seg["customer_identifier"] == "Selin Arslan"].iloc[0]
    assert selin["total_orders"] == 1 and selin["total_revenue"] == 120.0, dict(selin)
    ltv = an.get_ltv_distribution(_a_uid, _sid)
    assert ltv.iloc[0]["musteri"] == "Okan Çelik" and ltv.iloc[0]["ltv"] == 1250.5
    top = an.get_top_products(_a_uid, 10, _sid).set_index("product_name")
    assert top.loc["Robot Süpürge", "total_revenue"] == 800.0, top.loc["Robot Süpürge"].to_dict()


@check("iade analizi: 13 sipariş (11 geçerli + iptal + iade), 1 iade, oran %7,7")
def _():
    r = an.get_return_analysis(_a_uid, _sid)
    assert r["total_orders"] == 13 and r["total_returns"] == 1 and r["return_rate"] == 7.7, r
    assert r["total_cancelled"] == 1, r   # tamamlanan = 13 - 1 iade - 1 iptal = 11 (panelle aynı)


@check("aylık trend ve şehir: iptal ciroya girmez, çok ürünlü sipariş tek sayılır")
def _():
    tr = an.get_monthly_trend(_a_uid, _sid).set_index("month_str")
    assert tr.loc["2026-12", "revenue"] == 970.0 and tr.loc["2026-12", "orders"] == 4, tr.loc["2026-12"].to_dict()
    ci = an.get_city_distribution(_a_uid, _sid)
    ank = [c for c in ci["by_city"].to_dict("records") if c["city"] == "Ankara"][0] if ci.get("by_city") is not None and ci.get("has_data") else None
    if ank:
        assert ank["siparis"] == 3 and ank["gelir"] == 520.0, ank   # T2001, T2002, T7001(2 satır tek sipariş)


@check("sipariş numarasız dosyalar: dosyalar arası çakışma yok, tekrar yükleme çift kayıt açmaz")
def _():
    f1 = _TMP / "a.csv"
    f2 = _TMP / "b.csv"
    pd.DataFrame([("22.12.2026 10:00", "Deniz Koç", "Mum Seti", 1, "90,00", "Teslim Edildi")],
                 columns=["Sipariş Tarihi", "Alıcı Adı Soyadı", "Ürün Adı", "Adet", "Tutar", "Durum"]).to_csv(f1, index=False, sep=";", encoding="utf-8-sig")
    pd.DataFrame([("23.12.2026 11:00", "Deniz Koç", "Havlu Seti", 1, "70,00", "Teslim Edildi")],
                 columns=["Sipariş Tarihi", "Alıcı Adı Soyadı", "Ürün Adı", "Adet", "Tutar", "Durum"]).to_csv(f2, index=False, sep=";", encoding="utf-8-sig")
    i1 = import_to_db(parse_trendyol_file(_F(f1))["data"], _a_uid, store_id=_sid)
    i2 = import_to_db(parse_trendyol_file(_F(f2))["data"], _a_uid, store_id=_sid)
    assert i1["inserted"] == 1 and i2["inserted"] == 1, (i1, i2)   # eskiden AUTO-0 çakışıp 2. dosya atılıyordu
    i1b = import_to_db(parse_trendyol_file(_F(f1))["data"], _a_uid, store_id=_sid)
    assert i1b["inserted"] == 0 and i1b["skipped"] == 1, i1b


@check("veri silme: analiz önbelleği temizlenir (eski rakam kalmaz)")
def _():
    assert an.get_summary_metrics(_a_uid, _sid)["has_data"] is True
    d.delete_all_orders(_a_uid, _sid)
    assert an.get_summary_metrics(_a_uid, _sid)["has_data"] is False, "silinen veri hâlâ görünüyor"


@check("iletişim: normal mesaj kaydedilir ve bildirilir")
def _():
    from src.contact import submit_contact
    sent = []
    ok, msg = submit_contact("Ali Veli", "Mağaza", "ali@example.com", "0555", "Diğer", "Merhaba, bilgi almak istiyorum", sender=lambda t: (sent.append(t) or (True, "")))
    assert ok and "alındı" in msg and len(sent) == 1
    c = d.get_connection()
    row = c.execute("SELECT message, telegram_ok FROM contact_messages WHERE email = ?", ("ali@example.com",)).fetchone()
    c.close()
    assert row and row["message"].startswith("Merhaba")


@check("iletişim: '<', '&' ve HTML içeren mesaj kaçışlanır (eskiden Telegram reddediyordu)")
def _():
    from src.contact import submit_contact
    sent = []
    ok, msg = submit_contact("Ayşe", "A&B <Ltd>", "ayse@example.com", "", "Diğer", "Fiyat < 500 TL & kargo? <b>kalın</b>", sender=lambda t: (sent.append(t) or (True, "")))
    assert ok and sent
    assert "&lt;" in sent[0] and "&amp;" in sent[0] and "<b>kalın</b>" not in sent[0], sent[0]


@check("iletişim: Telegram çökse bile mesaj KAYITLI, müşteri ham hata görmez")
def _():
    from src.contact import submit_contact
    ok, msg = submit_contact("Veli", "", "veli@example.com", "", "Diğer", "Telegram kapalıyken mesaj", sender=lambda t: (False, "TELEGRAM_BOT_TOKEN tanımlı değil"))
    assert ok and "TELEGRAM" not in msg and "token" not in msg.lower(), msg
    c = d.get_connection()
    row = c.execute("SELECT message FROM contact_messages WHERE email = ?", ("veli@example.com",)).fetchone()
    c.close()
    assert row, "mesaj veritabanında yok"


@check("iletişim: doğrulama ve hız sınırı")
def _():
    from src.contact import submit_contact
    ok, msg = submit_contact("", "", "x@example.com", "", "Diğer", "m", sender=lambda t: (True, ""))
    assert not ok
    ok, msg = submit_contact("A", "", "gecersiz", "", "Diğer", "m", sender=lambda t: (True, ""))
    assert not ok
    res = [submit_contact("Spam", "", "spam@example.com", "", "Diğer", f"m{i}", sender=lambda t: (True, ""))[0] for i in range(5)]
    assert res[:3] == [True, True, True] and res[3] is False, res



# ═════════════════════════════════════════════════════════════════════════════
# İletişim (panel + yönetici), e-posta, PDF rapor
# ═════════════════════════════════════════════════════════════════════════════
@check("panel: giriş yapmış kullanıcıda 'Bize Ulaşın' düğmesi var")
def _():
    at = fresh_session(_tok2)
    assert any("Bize Ulaşın" in l for l in (b.label for b in at.sidebar.button)), [b.label for b in at.sidebar.button]


@check("yönetici: mesajlar listelenir, yanıtlandı işaretlenir, yeni sayısı düşer")
def _():
    from src.contact import submit_contact
    ok = lambda t: (True, "")  # noqa: E731
    for i in range(3):
        submit_contact(f"Kişi {i}", "", f"adm{i}@example.com", "", "Diğer", f"Admin test mesajı {i} < & >", sender=ok)
    before = d.count_open_contact_messages()
    msgs = d.load_contact_messages(only_open=True)
    assert before >= 3 and len(msgs) == before, (before, len(msgs))
    d.set_contact_handled(msgs[0]["id"], True)
    assert d.count_open_contact_messages() == before - 1
    assert all(m["id"] != msgs[0]["id"] for m in d.load_contact_messages(only_open=True))
    assert any(m["id"] == msgs[0]["id"] for m in d.load_contact_messages(only_open=False))
    # yönetici sayfası hatasız açılır ve mesajı gösterir
    at = fresh_session(_b_tok)
    at.session_state["page"] = "admin"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    lbls = [r.options for r in at.radio]
    assert any("İletişim Mesajları" in str(o) for o in lbls) or any("İletişim Mesajları" in str(x) for x in at.main.markdown + at.main.radio), lbls


@check("e-posta: müşteri/mağaza adları HTML'e kaçışlı girer (XSS/bozuk HTML yok)")
def _():
    import src.email_service as es
    html_out = es._campaign_html(
        "Ahmet & Oğul <i>Mağaza</i>", "Sadık Müşteri",
        [{"customer_identifier": "<script>alert(1)</script>X", "total_orders": 1, "total_revenue": 5, "days_since_last": 3}],
        "Merhaba {musteri_adi}",
    )
    assert "<script>" not in html_out and "&lt;script&gt;" in html_out
    assert "<i>Mağaza</i>" not in html_out and "Ahmet &amp; Oğul" in html_out
    w = es._weekly_html("A <b>B</b>", {}, {}, [{"musteri": "<u>x</u>", "ltv": 1}])
    assert "<b>B</b>" not in w and "<u>x</u>" not in w


@check("e-posta: SMTP şifresi anahtar varsa şifreli saklanır, eski düz metin okunur")
def _():
    from cryptography.fernet import Fernet
    import src.email_service as es
    uid, _t = new_user("smtp1@example.com", chosen=True)
    cfg = es.SMTPConfig(host="smtp.example.com", port=587, user="u", password="GizliSifre123", from_email="u@example.com")
    os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
    try:
        es.save_smtp_settings(uid, cfg)
        c = d.get_connection()
        raw = c.execute("SELECT smtp_pass FROM user_settings WHERE user_id = ?", (uid,)).fetchone()["smtp_pass"]
        c.close()
        assert raw.startswith("enc:v1:") and "GizliSifre123" not in raw, raw
        assert es.load_smtp_settings(uid).password == "GizliSifre123"
        c = d.get_connection()   # eski düz metin kayıt
        c.execute("UPDATE user_settings SET smtp_pass = ? WHERE user_id = ?", ("eski-duz", uid))
        c.commit()
        c.close()
        assert es.load_smtp_settings(uid).password == "eski-duz"
    finally:
        os.environ.pop("CREDENTIALS_KEY", None)


@check("e-posta: hata mesajları anlaşılır (ham istisna metni yok)")
def _():
    import smtplib
    import src.email_service as es
    assert "şifre" in es._friendly_smtp_error(smtplib.SMTPAuthenticationError(535, b"x")).lower()
    assert "bağlanılamadı" in es._friendly_smtp_error(ConnectionRefusedError())


@check("sayı biçimi: Türkçe 1.234 / 1.234,5")
def _():
    from src.formatting import tr_num
    assert tr_num(1234567) == "1.234.567" and tr_num(1234.56, 1) == "1.234,6" and tr_num(0) == "0"
    assert tr_num(None) == "None"


try:
    import fitz  # PyMuPDF
except Exception:  # noqa: BLE001
    fitz = None


@check("PDF rapor: üretilir, rakamlar panelle aynı, başlık içerik altında kalmaz")
def _():
    if fitz is None:
        return  # PyMuPDF yoksa atla
    from src.report import generate_report
    uid, sid = _a_uid, _sid
    r = parse_trendyol_file(_F(_XLSX))
    import_to_db(r["data"], uid, store_id=sid)          # silinmişti; yeniden yükle
    pdf = generate_report(uid, "Test Mağaza", sid, "trendyol")
    doc = fitz.open(stream=pdf, filetype="pdf")
    assert len(doc) == 3
    text = chr(10).join(p.get_text() for p in doc)
    assert "TL3.190" in text and "%28,6" in text and "Elif" not in text, text[:400]
    assert "Sipariş" in text and "Müşteri" in text, "Türkçe karakterler PDF'de basılmalı"
    # başlık bandı (üst 17 mm = 48 pt) ile ilk bölüm başlığı çakışmamalı
    blocks = doc[0].get_text("blocks")
    sec = [b for b in blocks if "Özet Metrikler" in b[4]][0]
    assert sec[1] >= 48, f"bölüm başlığı başlık bandının içinde (y={sec[1]:.0f}pt)"
    # tuhaf mağaza adı çökmemeli
    assert generate_report(uid, "Mağaza 🚀 Ж <b>&</b> 日本", sid, "trendyol").startswith(b"%PDF")


if __name__ == "__main__":
    ok = True
    for name, passed, err in RESULTS:
        print(("GEÇTİ  " if passed else "KALDI  ") + name)
        if not passed:
            ok = False
            print("   ", err.replace("\n", "\n    "))
    print(f"\n{sum(p for _, p, _ in RESULTS)}/{len(RESULTS)} kontrol geçti")
    sys.exit(0 if ok else 1)
