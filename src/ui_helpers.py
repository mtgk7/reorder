"""
ui_helpers.py — ReOrder paylaşılan UI sabitleri ve yardımcı fonksiyonlar.
Her sayfa dosyası buradan import eder.
"""
from __future__ import annotations
import streamlit as st

# ─── Plan sabitleri ───────────────────────────────────────────────────────────

_PLAN_LIMITS = {
    "Starter": {
        "max_stores":         1,
        "segments":           True,
        "campaigns":          False,
        "pdf_report":         False,
        "trendyol_api":       False,
        "weekly_report":      False,
        "stock_alerts":       True,
        "return_analysis":    True,
        "order_heatmap":      False,
        "product_reviews":    False,
        "campaign_roi":       False,
        "seller_scores":      True,
        "analytics_tabs": ["cohort", "return"],
    },
    "Pro": {
        "max_stores":         3,
        "segments":           True,
        "campaigns":          True,
        "pdf_report":         True,
        "trendyol_api":       False,
        "weekly_report":      True,
        "stock_alerts":       True,
        "return_analysis":    True,
        "order_heatmap":      True,
        "product_reviews":    True,
        "campaign_roi":       False,
        "seller_scores":      True,
        "analytics_tabs": ["cohort", "ltv", "retention", "product", "forecast", "crosssell", "return", "hourly", "city"],
    },
    "Enterprise": {
        "max_stores":         None,
        "segments":           True,
        "campaigns":          True,
        "pdf_report":         True,
        "trendyol_api":       True,
        "weekly_report":      True,
        "stock_alerts":       True,
        "return_analysis":    True,
        "order_heatmap":      True,
        "product_reviews":    True,
        "campaign_roi":       True,
        "seller_scores":      True,
        "analytics_tabs": ["cohort", "ltv", "retention", "product", "forecast", "crosssell", "return", "hourly", "city"],
    },
}

_PLAN_BADGE_COLOR = {"Starter": "#6B7280", "Pro": "#F27A1A", "Enterprise": "#8B5CF6"}
_PLAN_UPGRADE     = {"Starter": "Pro", "Pro": "Enterprise", "Enterprise": None}

_PLAN_PRICES = {
    "m": {"Starter": (500, "/ay"), "Pro": (999, "/ay"), "Enterprise": (1599, "/ay")},
    "q": {"Starter": (1350, "/3 ay"), "Pro": (2697, "/3 ay"), "Enterprise": (4317, "/3 ay")},
    "y": {"Starter": (4920, "/yıl"), "Pro": (9830, "/yıl"), "Enterprise": (15730, "/yıl")},
}
# Shopier ürün sayfası bağlantıları: (plan, dönem) -> URL. Boşsa ödeme düğmesi çıkmaz.
# Yalnızca https://www.shopier.com/ ile başlayan bağlantılar kabul edilir.
_SHOPIER_RAW = {
    ("Starter", "m"):    "https://www.shopier.com/reorderpanel/54411536",
    ("Starter", "q"):    "https://www.shopier.com/reorderpanel/54411682",
    ("Pro", "m"):        "https://www.shopier.com/reorderpanel/54411562",
    ("Pro", "q"):        "https://www.shopier.com/reorderpanel/54411690",
    ("Enterprise", "m"): "https://www.shopier.com/reorderpanel/54411599",
    ("Enterprise", "q"): "https://www.shopier.com/reorderpanel/54411704",
}
_SHOPIER_LINKS = {k: v for k, v in _SHOPIER_RAW.items() if v.startswith("https://www.shopier.com/")}
_PLAN_FEATURES = {
    "Starter":    ["1 Mağaza", "Dashboard & KPI", "Cohort Analizi", "PDF Rapor", "Temel E-posta Desteği"],
    "Pro":        ["3 Mağaza", "Dashboard & KPI", "Cohort + RFM", "PDF Rapor", "Segment Kampanya Raporu", "Öncelikli Destek"],
    "Enterprise": ["Sınırsız Mağaza", "Tüm Pro Özellikler", "Trendyol API Entegrasyonu", "Öncelikli Destek", "Özel Hesap Yöneticisi"],
}

# ─── Pazaryeri sabitleri ──────────────────────────────────────────────────────

MARKETPLACES = {
    "trendyol":    {"label": "Trendyol",       "icon": "🛍️"},
    "hepsiburada": {"label": "Hepsiburada",     "icon": "🧡"},
    "amazon":      {"label": "Amazon Türkiye",  "icon": "📦"},
    "other":       {"label": "Diğer Pazaryeri", "icon": "🏪"},
}


def marketplace_label(marketplace: str | None) -> str:
    return MARKETPLACES.get(marketplace or "trendyol", MARKETPLACES["trendyol"])["label"]


def marketplace_icon(marketplace: str | None) -> str:
    return MARKETPLACES.get(marketplace or "trendyol", MARKETPLACES["trendyol"])["icon"]


_ONBOARDING_BG = """
<div id="ob-bg" style="position:fixed;top:0;left:0;width:100vw;height:100vh;
background:linear-gradient(145deg,#0a2533,#0d3a4b,#134e5e,#0a2e3d);z-index:-1;pointer-events:none;"></div>
"""

# ─── Plan yardımcıları ────────────────────────────────────────────────────────

def _plan_limits() -> dict:
    plan = st.session_state.get("user", {}).get("plan", "Starter")
    return _PLAN_LIMITS.get(plan, _PLAN_LIMITS["Starter"])


def _plan_gate(feature: str) -> bool:
    limits = _plan_limits()
    if limits.get(feature, False):
        return True
    _plan_order = ["Starter", "Pro", "Enterprise"]
    min_plan = next(
        (p for p in _plan_order if _PLAN_LIMITS.get(p, {}).get(feature, False)),
        None,
    )
    if min_plan:
        st.warning(
            f"Bu özellik **{min_plan}** ve üzeri planlarda kullanılabilir. "
            f"Planınızı yükseltmek için **Ayarlar → Plan Yönetimi** sayfasını ziyaret edin."
        )
    return False

# ─── Render yardımcıları ──────────────────────────────────────────────────────

def _fmt_tl(val: float) -> str:
    return f"₺{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _kpi(label: str, value: str, sub: str = "", icon: str = "") -> None:
    icon_html = (
        f'<span style="position:absolute;top:.75rem;right:.8rem;width:34px;height:34px;'
        f'border-radius:9px;background:rgba(242,122,26,.1);display:inline-flex;'
        f'align-items:center;justify-content:center;font-size:1.1rem;">{icon}</span>'
    ) if icon else ""
    sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
    st.markdown(
        f'<div class="kpi-card" style="position:relative;">'
        f'{icon_html}'
        f'<div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def _header(icon: str, title: str, subtitle: str = "") -> None:
    st.markdown(
        f"""<div class="app-header">
               <span style="font-size:2rem;">{icon}</span>
               <div><h1>{title}</h1><p>{subtitle}</p></div>
            </div>""",
        unsafe_allow_html=True,
    )


def _section(title: str) -> None:
    st.markdown(f'<div class="section-title">{title}</div>', unsafe_allow_html=True)


_PAGE_MAP = {
    "dashboard": "page_views/dashboard.py",
    "upload":    "page_views/upload.py",
    "analytics": "page_views/analytics.py",
    "segments":  "page_views/segments.py",
    "campaigns": "page_views/campaigns.py",
    "settings":  "page_views/settings.py",
    "reviews":   "page_views/reviews.py",
}


def _go(page: str) -> None:
    """Belirtilen sayfaya geçer (session_state + rerun)."""
    st.session_state.page = page
    st.rerun()
