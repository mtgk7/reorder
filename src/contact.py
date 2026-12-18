"""contact.py — İletişim formu: mesajı kaydet, Telegram'dan bildir.

Kural: müşterinin mesajı ASLA kaybolmaz. Önce veritabanına yazılır; Telegram yalnızca
bildirimdir. Telegram çökse bile müşteri başarı görür (mesaj kayıtlı). Ham hata metni
müşteriye gösterilmez, sunucu log'una yazılır.
"""
from __future__ import annotations

import html
import os

from src.database import mark_contact_telegram_ok, save_contact_message

SUBJECTS = [
    "Plan seçimi ve fiyatlandırma", "Demo talebi", "Teknik entegrasyon",
    "Özel kurumsal teklif", "Fatura ve ödeme", "Diğer",
]
_MAX = {"name": 120, "company": 160, "email": 160, "phone": 40, "message": 3000}


def send_telegram(text: str) -> tuple[bool, str]:
    """Telegram bot üzerinden bildirim gönderir. (ok, hata_mesajı) döner."""
    import requests as _req
    try:
        import streamlit as st
        token = os.getenv("TELEGRAM_BOT_TOKEN") or st.secrets.get("TELEGRAM_BOT_TOKEN", "")
        chat_id = os.getenv("TELEGRAM_CHAT_ID") or st.secrets.get("TELEGRAM_CHAT_ID", "")
    except Exception:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    token = (token or "").strip()
    chat_id = (chat_id or "").strip()
    if not token:
        return False, "TELEGRAM_BOT_TOKEN tanımlı değil"
    if not chat_id:
        return False, "TELEGRAM_CHAT_ID tanımlı değil"
    try:
        r = _req.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=8,
        )
        if r.ok:
            return True, ""
        return False, f"Telegram API hatası: {r.status_code} — {r.text[:200]}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def validate(name: str, email: str, message: str) -> str | None:
    if not name.strip() or not email.strip() or not message.strip():
        return "Ad soyad, e-posta ve mesaj alanları zorunludur."
    if "@" not in email or "." not in email.split("@")[-1]:
        return "Geçerli bir e-posta adresi girin."
    return None


def submit_contact(name, company, email, phone, subject, message, sender=send_telegram) -> tuple[bool, str]:
    """Formu işler. Dönüş: (başarılı_mı, müşteriye_gösterilecek_mesaj)."""
    err = validate(name, email, message)
    if err:
        return False, err

    # Çok uzun girdiler (spam / taşma) kesilir
    name, company, email, phone, message = (
        (name or "").strip()[: _MAX["name"]], (company or "").strip()[: _MAX["company"]],
        (email or "").strip()[: _MAX["email"]], (phone or "").strip()[: _MAX["phone"]],
        (message or "").strip()[: _MAX["message"]],
    )

    # Aynı e-postadan art arda ve toplu gönderimi sınırla
    try:
        from src.auth import _rate_limit_check
        if not _rate_limit_check(f"contact:{email.lower()}", max_attempts=3, window_sec=600) or \
           not _rate_limit_check("contact:global", max_attempts=40, window_sec=3600):
            return False, "Çok fazla mesaj gönderildi. Lütfen birkaç dakika sonra tekrar deneyin."
    except Exception:
        pass

    msg_id = save_contact_message(name, company, email, phone, subject, message)

    e = html.escape  # Telegram HTML modu: '<' ve '&' kaçışlanmazsa mesaj reddediliyordu
    tg_text = (
        "📬 <b>ReOrder — Yeni İletişim Talebi</b>\n\n"
        f"👤 <b>Ad Soyad:</b> {e(name)}\n"
        f"🏪 <b>Mağaza:</b> {e(company) or '—'}\n"
        f"📧 <b>E-posta:</b> {e(email)}\n"
        f"📞 <b>Telefon:</b> {e(phone) or '—'}\n"
        f"📌 <b>Konu:</b> {e(subject)}\n\n"
        f"💬 <b>Mesaj:</b>\n{e(message)}"
    )
    ok, err = sender(tg_text)
    if ok:
        if msg_id:
            mark_contact_telegram_ok(msg_id)
        return True, "✅ Mesajınız alındı! En geç 1 iş günü içinde size dönüş yapacağız."

    print(f"[CONTACT][telegram-error] {err}", flush=True)  # ham hata müşteriye gösterilmez
    if msg_id:
        return True, "✅ Mesajınız alındı! En geç 1 iş günü içinde size dönüş yapacağız."
    return False, "Mesajınız şu anda iletilemedi. Lütfen birkaç dakika sonra tekrar deneyin."
