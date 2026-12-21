"""page_views/admin.py — Yönetici sayfası (yalnızca ADMIN_EMAILS'te tanımlı hesaplar).

Shopier'de ödeme görülünce müşterinin planını tek ekrandan aktifleştirir.
Erişim sunucu tarafında kontrol edilir; ADMIN_EMAILS tanımlı değilse sayfa kimseye açılmaz.
"""
from __future__ import annotations

import html
import os
from datetime import datetime

import pandas as pd
import streamlit as st

from src.database import (
    activate_user_plan, count_open_contact_messages, get_connection, load_contact_messages,
    parse_expiry, set_contact_handled,
)
from src.ui_helpers import _PLAN_PRICES, _header, _section
from src.formatting import tr_num

_PLAN_LABEL = {"Starter": "Starter", "Pro": "Pro", "Enterprise": "Enterprise"}
_PERIOD_LABEL = {"m": "Aylık (30 gün)", "q": "3 Aylık (90 gün)"}


def admin_emails() -> set[str]:
    raw = os.environ.get("ADMIN_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_admin(user: dict | None) -> bool:
    """Oturumdaki kullanıcı yönetici mi? (ADMIN_EMAILS boşsa herkes için False)"""
    if not user:
        return False
    return str(user.get("email", "")).strip().lower() in admin_emails()


def _load_users(search: str) -> pd.DataFrame:
    conn = get_connection()
    try:
        if search.strip():
            rows = conn.execute(
                "SELECT id, email, store_name, plan, plan_period, plan_expires_at "
                "FROM users WHERE LOWER(email) LIKE ? OR LOWER(store_name) LIKE ? "
                "ORDER BY id DESC LIMIT 50",
                (f"%{search.strip().lower()}%", f"%{search.strip().lower()}%"),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, email, store_name, plan, plan_period, plan_expires_at "
                "FROM users ORDER BY id DESC LIMIT 15"
            ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        exp = parse_expiry(r["plan_expires_at"])
        out.append({
            "E-posta": r["email"],
            "Mağaza": r["store_name"] or "",
            "Plan": r["plan"] or "Starter",
            "Bitiş": exp.strftime("%d.%m.%Y") if exp else "—",
        })
    return pd.DataFrame(out)


def run() -> None:
    user = st.session_state.get("user")
    if not is_admin(user):  # sayfaya doğrudan gelinse bile sunucuda engelle
        st.error("Bu sayfaya erişim yetkiniz yok.")
        return

    _header("🛠️", "Yönetici", "Plan aktifleştirme ve iletişim mesajları")
    try:
        open_n = count_open_contact_messages()
    except Exception:
        open_n = 0
    # st.tabs yerine radio: butona basıp sayfa yenilenince seçili bölüm kaybolmasın
    labels = {"plan": "✅ Plan Aktifleştir", "msg": f"✉️ İletişim Mesajları ({open_n} yeni)"}
    view = st.radio("Bölüm", list(labels), format_func=labels.get, horizontal=True,
                    label_visibility="collapsed", key="adm_view")
    st.markdown("---")
    if view == "plan":
        _tab_plan(user)
    else:
        _tab_messages()


def _tab_messages() -> None:
    from urllib.parse import quote
    only_open = st.toggle("Yalnızca yanıtlanmamışlar", value=True, key="adm_only_open")
    try:
        msgs = load_contact_messages(only_open=only_open, limit=100)
    except Exception as exc:  # noqa: BLE001
        st.error("Mesajlar yüklenemedi.")
        print(f"[ADMIN][contact-load-error] {exc}", flush=True)
        return
    if not msgs:
        st.info("Gösterilecek mesaj yok. 🎉" if only_open else "Henüz mesaj yok.")
        return
    for m in msgs:
        done = bool(m.get("handled"))
        when = str(m.get("created_at") or "")[:16]
        title = f"{'✅' if done else '🔴'} {when} · {m.get('name') or '—'} · {m.get('subject') or '—'}"
        with st.expander(title, expanded=not done and len(msgs) <= 3):
            st.text(f"E-posta : {m.get('email') or '—'}")
            st.text(f"Telefon : {m.get('phone') or '—'}")
            st.text(f"Mağaza  : {m.get('company') or '—'}")
            st.text_area("Mesaj", value=m.get("message") or "", height=140, disabled=True, key=f"adm_msg_{m['id']}")
            c1, c2 = st.columns(2)
            with c1:
                subj = quote("Re: " + str(m.get("subject") or "ReOrder"))
                st.link_button("✉️ E-postayla yanıtla", f"mailto:{quote(str(m.get('email') or ''), safe='@')}?subject={subj}",
                               use_container_width=True)
            with c2:
                if done:
                    if st.button("↩️ Yanıtlanmadı olarak işaretle", key=f"adm_re_{m['id']}", use_container_width=True):
                        set_contact_handled(m["id"], False)
                        st.rerun()
                elif st.button("✅ Yanıtlandı", key=f"adm_ok_{m['id']}", use_container_width=True, type="primary"):
                    set_contact_handled(m["id"], True)
                    st.rerun()


def _tab_plan(user) -> None:
    st.markdown(
        "**1.** Shopier'de ödemenin tamamlandığını görün → **2.** Müşteriyi bulun → "
        "**3.** Aldığı planı seçip düğmeye basın."
    )

    _section("1 · Müşteriyi bul")
    search = st.text_input(
        "E-posta veya mağaza adı ara",
        placeholder="Shopier siparişindeki e-postayı yapıştırın (boş bırakırsanız son kayıtlar listelenir)",
        key="admin_search",
    )
    df = _load_users(search)
    if df.empty:
        st.warning(
            "Bu aramayla kayıtlı müşteri bulunamadı. Müşteri farklı bir e-postayla "
            "kayıt olmuş olabilir; ona yazıp ReOrder hesabının e-postasını sorun."
        )
        return
    st.dataframe(df, use_container_width=True, hide_index=True)

    _section("2 · Planı aktifleştir")
    email = st.selectbox("Müşteri", df["E-posta"].tolist(), key="admin_email")
    c1, c2 = st.columns(2)
    with c1:
        plan = st.selectbox("Satın aldığı plan", list(_PLAN_LABEL), index=1, key="admin_plan")
    with c2:
        period = st.radio(
            "Dönem", list(_PERIOD_LABEL), format_func=_PERIOD_LABEL.get,
            horizontal=True, key="admin_period",
        )

    price, unit = _PLAN_PRICES[period][plan]
    st.info(
        f"**{email}** → **{plan}** ({_PERIOD_LABEL[period]}). "
        f"Shopier'de bu ürünün fiyatı ₺{f'{price:,}'.replace(',', '.')}{unit} olmalı; "
        "tutarı siparişte kontrol edin."
    )

    if st.button("✅ Planı aktifleştir", type="primary", use_container_width=True, key="admin_go"):
        try:
            res = activate_user_plan(email, plan, period)
        except ValueError as exc:
            st.error(str(exc))
            return
        if res is None:
            st.error("Kullanıcı bulunamadı.")
            return
        print(
            f"[ADMIN_ACTIVATE] by={user.get('email')} target={email} plan={plan} period={period} "
            f"expires={res['expires_at']:%Y-%m-%d}",
            flush=True,
        )
        st.success(
            f"✅ {html.escape(email)} artık **{plan}**. Bitiş tarihi: "
            f"**{res['expires_at']:%d.%m.%Y}**. Müşteri sayfayı yenileyince planı görür."
        )
        st.caption("Aynı plan yenilemesinde süre mevcut bitişin üstüne eklenir.")
