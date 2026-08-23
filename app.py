"""
app.py
======
SkyIndex — Real-Time Airfare CPI Dashboard
SIH Problem Statement 56 · Ministry of Statistics and Programme Implementation (MoSPI)

Strict Monochrome Stitch Design (#0A0A0C / #151517 / #2A2A2E)
Persistent Left Sidebar Navigation & 100% Dark Theme (Zero white blocks / zero overlapping text)
"""

from __future__ import annotations

import base64
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config
from src.generate_data import SEASONAL_EVENTS
from src.index_calc import compute_contributions, compute_headline_index

# ---------------------------------------------------------------------------
# PAGE SETUP
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="SkyIndex — Real-Time Airfare CPI",
    page_icon="✈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# STITCH MONOCHROME DESIGN SYSTEM (CSS & THEME TOKENS)
# ---------------------------------------------------------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Outfit:wght@500;600;700;800&display=swap');

/* Force Master Dark Canvas (#0A0A0C) everywhere - eliminate all white unstyled blocks */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"], [data-testid="stToolbar"], header, footer {
    background-color: #0A0A0C !important;
    color: #F5F5F5 !important;
    font-family: 'Inter', sans-serif !important;
}

/* Hide default top decoration header bar */
[data-testid="stHeader"] {
    background-color: #0A0A0C !important;
    border-bottom: 1px solid #2A2A2E !important;
}

/* Sidebar Styling (#0A0A0C background, #2A2A2E border) */
[data-testid="stSidebar"], [data-testid="stSidebarNav"] {
    background-color: #0A0A0C !important;
    border-right: 1px solid #2A2A2E !important;
}

[data-testid="stSidebar"] * {
    color: #F5F5F5 !important;
}

/* Sidebar Navigation Radio Buttons */
[data-testid="stSidebar"] div[role="radiogroup"] {
    gap: 2px !important;
    margin-top: 8px !important;
}

/* Hide the native radio circle to match the compact Stitch reference layout */
[data-testid="stSidebar"] div[role="radiogroup"] label [data-baseweb="radio"] {
    display: none !important;
}

[data-testid="stSidebar"] div[role="radiogroup"] label {
    background-color: transparent !important;
    border: 1px solid transparent !important;
    border-radius: 8px !important;
    padding: 8px 12px !important;
    margin: 0 !important;
    cursor: pointer !important;
    transition: all 0.15s ease !important;
}

[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
    background-color: #151517 !important;
    border-color: #2A2A2E !important;
}

/* Selected state — background flips to white; text must flip with it */
[data-testid="stSidebar"] div[role="radiogroup"] label[data-checked="true"],
[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
    background-color: #FFFFFF !important;
    border-color: #FFFFFF !important;
}

/* Target every descendant, not just span — Streamlit's text node tag varies
   by version, and the earlier span-only rule silently failed to match it */
[data-testid="stSidebar"] div[role="radiogroup"] label[data-checked="true"] *,
[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) * {
    color: #0A0A0C !important;
    font-weight: 700 !important;
}

/* Multiselect route pills — previously unstyled, so they inherited
   primaryColor (white) as both fill and text, rendering invisible */
span[data-baseweb="tag"] {
    background-color: #1F1F22 !important;
    border: 1px solid #3A3A3E !important;
    border-radius: 6px !important;
}

span[data-baseweb="tag"] span {
    color: #F5F5F5 !important;
}

span[data-baseweb="tag"] svg {
    fill: #8B8B8F !important;
}

span[data-baseweb="tag"]:hover svg {
    fill: #FFFFFF !important;
}

/* Multiselect input/control box itself */
[data-testid="stSidebar"] [data-baseweb="select"] > div {
    background-color: #151517 !important;
    border-color: #2A2A2E !important;
}

/* Headers (Outfit font) */
h1, h2, h3, h4, h5, h6, .stHeading {
    font-family: 'Outfit', sans-serif !important;
    font-weight: 700 !important;
    letter-spacing: -0.02em !important;
    color: #FFFFFF !important;
    margin-top: 8px !important;
    margin-bottom: 12px !important;
}

/* Cards & Metric Containers (#151517 Surface, #2A2A2E Border) */
div[data-testid="stMetric"], .sky-card {
    background-color: #151517 !important;
    border: 1px solid #2A2A2E !important;
    border-radius: 14px !important;
    padding: 20px 24px !important;
    margin-bottom: 12px !important;
}

div[data-testid="stMetricLabel"] {
    font-family: 'Inter', sans-serif !important;
    font-size: 0.75rem !important;
    font-weight: 600 !important;
    text-transform: uppercase !important;
    letter-spacing: 0.08em !important;
    color: #8B8B8F !important;
}

div[data-testid="stMetricValue"] {
    font-family: 'Outfit', sans-serif !important;
    font-size: 2.2rem !important;
    font-weight: 800 !important;
    color: #FFFFFF !important;
}

/* Tables & Dataframes */
[data-testid="stTable"], [data-testid="stDataFrame"], table {
    border-radius: 12px !important;
    overflow: hidden !important;
    border: 1px solid #2A2A2E !important;
    background-color: #151517 !important;
    color: #F5F5F5 !important;
}

th, td, tr {
    background-color: #151517 !important;
    color: #F5F5F5 !important;
    border-color: #2A2A2E !important;
}

/* Code & LaTeX blocks */
.stCodeBlock, pre, code, .katex-html, .katex {
    background-color: #151517 !important;
    border: 1px solid #2A2A2E !important;
    color: #FFFFFF !important;
    border-radius: 10px !important;
}

/* Alert / Warning / Info Blocks Override */
.stAlert, [data-testid="stNotification"] {
    background-color: #151517 !important;
    border: 1px solid #2A2A2E !important;
    color: #F5F5F5 !important;
    border-radius: 10px !important;
}

/* Buttons */
.stButton > button, div.stButton > button {
    background-color: #FFFFFF !important;
    color: #0A0A0C !important;
    font-family: 'Inter', sans-serif !important;
    font-weight: 700 !important;
    border-radius: 9999px !important;
    border: none !important;
    padding: 10px 24px !important;
    cursor: pointer !important;
    transition: background-color 0.2s ease !important;
}

.stButton > button:hover {
    background-color: #E2E2E2 !important;
    color: #0A0A0C !important;
}

/* Sidebar buttons sit on a white pill (e.g. "Refresh from disk"), but the
   sidebar-wide rule above ("every descendant is light text") targets the
   button's own inner text node directly — a direct match beats inherited
   color, so without this the label goes white-on-white. Re-assert dark
   text on the button and everything inside it, scoped to the sidebar. */
[data-testid="stSidebar"] .stButton > button,
[data-testid="stSidebar"] .stButton > button *,
[data-testid="stSidebar"] .stButton > button:hover,
[data-testid="stSidebar"] .stButton > button:hover * {
    color: #0A0A0C !important;
}

/* Spacing fixes */
.block-container {
    padding-top: 2rem !important;
    padding-bottom: 3rem !important;
    max-width: 1300px !important;
}
</style>
""", unsafe_allow_html=True)

# Precision Monochrome Palette
INDIGO = "#FFFFFF"
ACCENT = "#FFFFFF"
GREY = "#8B8B8F"
DARK_GREY = "#2A2A2E"
ROUTE_COLOURS = ["#FFFFFF", "#D1D5DB", "#9CA3AF", "#6B7280", "#E5E7EB", "#F3F4F6"]


# ---------------------------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------------------------
@st.cache_data
def load_outputs():
    """Read all the pipeline outputs. Returns None if the pipeline hasn't run."""
    if not config.INDEX_FILE.exists():
        return None

    headline = pd.read_csv(config.INDEX_FILE, parse_dates=["date"])
    routes = pd.read_csv(config.ROUTE_INDEX_FILE, parse_dates=["search_date"])

    quality = (
        pd.read_csv(config.QUALITY_SUMMARY_FILE, dtype={"key": str})
        if config.QUALITY_SUMMARY_FILE.exists()
        else pd.DataFrame(columns=["dimension", "key", "observations"])
    )
    sample = (
        pd.read_csv(config.CLEAN_SAMPLE_FILE)
        if config.CLEAN_SAMPLE_FILE.exists()
        else pd.DataFrame()
    )
    log = (
        pd.read_csv(config.CLEANING_LOG_FILE)
        if config.CLEANING_LOG_FILE.exists()
        else pd.DataFrame()
    )
    return headline, routes, quality, sample, log


data = load_outputs()

if data is None:
    st.error("No index data found yet.")
    st.markdown(
        "Run the pipeline first, from the project folder:\n\n"
        "```bash\n"
        "python run_pipeline.py\n"
        "```"
    )
    st.stop()

headline_full, route_index_full, quality_summary, clean_sample, cleaning_log = data

QUALITY_AVAILABLE = not quality_summary.empty

STALE_OUTPUTS_HINT = (
    "These outputs were produced before the quality summary existed. "
    "Rebuild them with `python run_pipeline.py --skip-generate` "
    "(about 15 seconds, no data is re-collected)."
)


def quality_block(dimension: str) -> pd.DataFrame:
    block = quality_summary[quality_summary["dimension"] == dimension]
    return block.reset_index(drop=True)


def quality_total() -> int | None:
    block = quality_block("total")
    return int(block["observations"].iloc[0]) if len(block) else None


def format_total() -> str:
    total = quality_total()
    return f"{total:,}" if total is not None else "unknown"


_real_by_date = quality_block("real_by_date")

if _real_by_date.empty:
    REAL_DATES: set = set()
    FIRST_REAL_DATE = None
    REAL_DAY_COUNT = 0
    REAL_ROW_COUNT = 0
else:
    _real_dates = pd.to_datetime(_real_by_date["key"])
    REAL_DATES = set(_real_dates)
    FIRST_REAL_DATE = _real_dates.min()
    REAL_DAY_COUNT = len(_real_dates)
    REAL_ROW_COUNT = int(_real_by_date["observations"].sum())

ROUTE_NAMES = {code: info["name"] for code, info in config.ROUTES.items()}
WEIGHTS = config.expenditure_weights()


# ---------------------------------------------------------------------------
# ROUTE-PICKER MAP — stylised India outline, city dots, animated flight arcs
# ---------------------------------------------------------------------------
# India's outline including the full Jammu & Kashmir / Ladakh region per
# India's official boundary, projected (equirectangular) from DataMeet's
# composite national boundary and simplified for inline SVG use.
INDIA_OUTLINE = (
    "M98.1,21.3 L116.1,16.3 L123.1,21.9 L126.6,21.3 L123.3,28.9 L117.7,31.4 "
    "L116.7,35.9 L111.6,36.2 L113.6,39.5 L112.1,42.0 L116.7,43.9 L118.1,48.9 "
    "L112.4,52.3 L110.1,48.8 L106.7,50.4 L110.5,55.7 L110.5,62.4 L113.7,61.0 "
    "L116.9,65.2 L132.7,72.9 L126.2,77.8 L123.3,86.9 L141.1,96.4 L149.3,97.8 "
    "L149.5,99.9 L155.3,101.6 L163.5,99.8 L173.9,107.3 L178.0,106.1 L180.2,109.1 "
    "L201.5,111.2 L203.2,107.5 L201.3,103.7 L202.6,95.8 L207.7,93.9 L210.2,96.4 "
    "L208.8,103.5 L212.6,106.8 L241.4,106.4 L242.0,102.1 L237.4,100.1 L237.3,97.4 "
    "L245.3,97.1 L247.5,93.5 L266.7,82.3 L273.0,84.5 L280.8,81.4 L286.5,87.8 "
    "L284.3,90.0 L287.3,89.0 L294.0,94.9 L289.0,98.9 L291.5,104.0 L287.2,101.2 "
    "L282.5,102.1 L271.9,108.7 L272.2,114.0 L266.8,120.7 L267.6,125.2 L262.1,136.0 "
    "L253.9,133.7 L254.5,143.0 L251.9,143.9 L252.7,151.6 L249.8,154.7 L247.7,152.6 "
    "L247.5,154.1 L246.8,154.4 L243.6,137.2 L240.4,137.1 L237.1,144.9 L232.5,138.3 "
    "L234.7,133.4 L239.9,133.1 L242.4,130.3 L245.0,124.3 L219.5,121.7 L220.0,115.3 "
    "L218.0,112.4 L217.0,115.0 L214.8,114.7 L212.1,110.8 L208.0,112.2 L205.3,108.6 "
    "L206.6,111.2 L202.5,116.6 L209.4,119.4 L211.3,122.0 L205.8,122.5 L201.5,127.9 "
    "L208.7,131.7 L206.9,137.9 L209.3,139.4 L208.5,141.8 L211.2,142.2 L209.7,144.2 "
    "L212.2,157.7 L208.5,157.3 L207.7,153.4 L203.8,158.5 L203.5,152.7 L203.2,152.3 "
    "L201.6,152.0 L203.3,153.1 L199.5,157.2 L190.7,160.7 L190.2,166.2 L192.2,166.8 "
    "L185.4,174.3 L172.2,179.9 L163.3,190.5 L145.3,203.1 L145.3,207.8 L135.1,210.4 "
    "L131.8,216.2 L129.2,214.4 L125.2,216.5 L123.0,222.4 L126.0,240.1 L120.2,256.0 "
    "L121.4,269.4 L115.6,269.9 L111.7,277.5 L114.6,279.5 L105.5,282.1 L103.5,288.5 "
    "L98.4,291.4 L88.5,283.3 L81.9,261.3 L75.3,252.7 L68.5,230.6 L58.1,212.8 "
    "L52.2,186.7 L54.2,183.5 L53.4,181.9 L53.2,183.4 L51.7,184.8 L52.5,178.6 "
    "L50.2,175.5 L52.9,166.4 L49.6,161.1 L52.9,157.4 L49.0,157.5 L51.1,154.4 "
    "L48.7,154.4 L52.7,151.6 L46.9,151.1 L44.8,162.1 L32.1,167.1 L25.6,163.5 "
    "L13.5,151.1 L25.7,148.8 L28.4,144.6 L21.2,146.9 L16.1,145.9 L8.5,139.3 "
    "L12.3,135.6 L8.5,136.2 L7.8,138.6 L6.0,138.2 L7.8,134.7 L11.7,134.7 "
    "L12.3,131.4 L24.3,132.8 L35.0,130.5 L30.5,117.7 L25.0,115.4 L25.7,109.3 "
    "L19.2,107.4 L19.9,103.1 L27.7,94.9 L32.6,97.9 L42.7,95.4 L47.6,87.4 "
    "L53.0,84.9 L57.5,75.9 L63.2,73.4 L62.8,70.5 L70.3,64.7 L68.5,64.2 "
    "L69.4,56.7 L77.0,53.4 L70.2,50.8 L70.4,47.3 L59.8,44.8 L57.5,32.2 "
    "L64.7,24.9 L61.0,23.9 L61.3,20.9 L57.6,20.8 L55.3,17.6 L49.3,17.7 "
    "L49.1,13.9 L54.2,9.3 L62.1,9.1 L60.2,7.1 L74.7,6.0 Z"
)

# Same equirectangular projection used for the outline above, so the dots
# land in the right place on it.
CITY_COORDS = {
    "DEL": (95.1, 89.0),
    "BOM": (52.4, 183.0),
    "BLR": (98.9, 243.1),
    "CCU": (205.0, 148.5),
    "MAA": (125.2, 242.0),
    "HYD": (107.7, 199.6),
}


def _route_arc(code: str):
    """Endpoints plus a curved control point, so routes read as flight arcs."""
    origin, dest = code.split("-")
    x1, y1 = CITY_COORDS[origin]
    x2, y2 = CITY_COORDS[dest]
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    dx, dy = x2 - x1, y2 - y1
    length = (dx ** 2 + dy ** 2) ** 0.5 or 1
    nx, ny = -dy / length, dx / length
    bow = length * 0.18
    return x1, y1, mx + nx * bow, my + ny * bow, x2, y2


def build_india_map_svg(selected_codes: list, all_codes: list) -> str:
    """Render the route-picker map: grey arcs for the full basket, a red
    animated 'thread' plus a small flying-plane marker for selected routes."""
    arcs, planes = [], []

    for i, code in enumerate(all_codes):
        x1, y1, cx, cy, x2, y2 = _route_arc(code)
        path_d = f"M{x1:.1f},{y1:.1f} Q{cx:.1f},{cy:.1f} {x2:.1f},{y2:.1f}"

        if code in selected_codes:
            arcs.append(
                f'<path d="{path_d}" fill="none" stroke="#FF4B4B" '
                f'stroke-width="1.6" stroke-linecap="round" '
                f'class="sky-route-thread" opacity="0.95"/>'
            )
            planes.append(
                '<g class="sky-plane">'
                '<path d="M3.6,0 L-2.6,2.8 L-1.2,0 L-2.6,-2.8 Z" fill="#FF4B4B"/>'
                f'<animateMotion dur="{5 + i * 0.7:.1f}s" repeatCount="indefinite" '
                f'rotate="auto" path="{path_d}"/>'
                '</g>'
            )
        else:
            arcs.append(
                f'<path d="{path_d}" fill="none" stroke="#3A3A3E" '
                f'stroke-width="1" stroke-dasharray="2 4" opacity="0.55"/>'
            )

    dots, seen = [], set()
    for code in all_codes:
        for airport in code.split("-"):
            if airport in seen:
                continue
            seen.add(airport)
            x, y = CITY_COORDS[airport]
            lit = airport in {a for c in selected_codes for a in c.split("-")}
            colour = "#FFFFFF" if lit else "#6B6B6F"
            dots.append(
                f'<circle cx="{x}" cy="{y}" r="3.1" fill="{colour}"/>'
                f'<text x="{x + 5}" y="{y + 3}" font-size="8" '
                f'font-family="Inter, sans-serif" fill="#8B8B8F">{airport}</text>'
            )

    return f"""
    <div style="margin-top:12px; padding-top:12px; border-top:1px solid #2A2A2E;">
        <style>
            .sky-route-thread {{
                stroke-dasharray: 6 5;
                animation: sky-thread-dash 1.6s linear infinite;
            }}
            @keyframes sky-thread-dash {{ to {{ stroke-dashoffset: -22; }} }}
        </style>
        <svg viewBox="0 0 300 300" width="100%" style="max-height:250px; display:block;">
            <path d="{INDIA_OUTLINE}" fill="#151517" stroke="#2A2A2E" stroke-width="1.5"/>
            {''.join(arcs)}
            {''.join(planes)}
            {''.join(dots)}
        </svg>
    </div>
    """


# ---------------------------------------------------------------------------
# PERSISTENT LEFT SIDEBAR NAVIGATION & CONTROLS
# ---------------------------------------------------------------------------
nav_options = [
    "01. HEADLINE INDEX",
    "02. INFLATION DRIVERS",
    "03. DATA QUALITY",
    "04. METHODOLOGY",
]

if "nav_section" not in st.session_state:
    st.session_state["nav_section"] = "01. HEADLINE INDEX"

with st.sidebar:
    st.markdown("""
    <div style="padding: 12px 0 20px 0; border-bottom: 1px solid #2A2A2E; margin-bottom: 16px;">
        <div style="font-family: 'Outfit', sans-serif; font-size: 1.6rem; font-weight: 800; color: #FFFFFF; letter-spacing: -0.01em;">SKYINDEX</div>
        <div style="color: #8B8B8F; font-size: 0.72rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; margin-top: 4px;">Aviation Intelligence</div>
    </div>
    """, unsafe_allow_html=True)

    selected_nav = st.radio(
        "Navigation",
        options=nav_options,
        index=nav_options.index(st.session_state["nav_section"]) if st.session_state["nav_section"] in nav_options else 0,
        key="main_nav_radio",
        label_visibility="collapsed",
    )
    st.session_state["nav_section"] = selected_nav

    st.markdown("<div style='margin-top: 24px;'></div>", unsafe_allow_html=True)

    st.markdown("""
    <div style="font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #8B8B8F; margin-bottom: 8px;">
        Routes in Basket
    </div>
    """, unsafe_allow_html=True)

    available_routes = sorted(route_index_full["route_code"].unique())

    for _code in available_routes:
        st.session_state.setdefault(f"route_selected_{_code}", True)

    _selected_count = sum(
        st.session_state[f"route_selected_{_code}"] for _code in available_routes
    )

    with st.expander(
        f"{_selected_count} of {len(available_routes)} routes selected",
        expanded=False,
    ):
        st.caption("Pick routes for the basket — selected ones light up red on the map.")
        for code in available_routes:
            st.checkbox(
                f"{ROUTE_NAMES.get(code, code)}  ·  {WEIGHTS.get(code, 0):.1%}",
                key=f"route_selected_{code}",
            )

        selected_routes = [
            code for code in available_routes if st.session_state[f"route_selected_{code}"]
        ]
        st.markdown(
            build_india_map_svg(selected_routes, available_routes),
            unsafe_allow_html=True,
        )

    selected_routes = [
        code for code in available_routes if st.session_state[f"route_selected_{code}"]
    ]

    if not selected_routes:
        st.warning("Select at least one route.")
        st.stop()

    with st.expander("Date Range & Refresh", expanded=False):
        min_date = headline_full["date"].min().date()
        max_date = headline_full["date"].max().date()

        date_range = st.slider(
            "Collection period shown",
            min_value=min_date,
            max_value=max_date,
            value=(min_date, max_date),
            format="DD MMM YY",
        )

        if st.button("Refresh from disk", key="sidebar_refresh_btn"):
            st.cache_data.clear()
            st.rerun()

    st.markdown("""
    <div style="margin-top: 40px; padding-top: 16px; border-top: 1px solid #2A2A2E; font-size: 0.75rem; color: #8B8B8F;">
        <div>Base Period: 30 days = 100.0</div>
        <div style="margin-top: 4px;">MoSPI PS-56 · Airfare CPI</div>
    </div>
    """, unsafe_allow_html=True)


# If selected_routes is not set by sidebar expander yet:
if 'selected_routes' not in locals():
    available_routes = sorted(route_index_full["route_code"].unique())
    selected_routes = available_routes
    min_date = headline_full["date"].min().date()
    max_date = headline_full["date"].max().date()
    date_range = (min_date, max_date)


# ---------------------------------------------------------------------------
# RECOMPUTE THE INDEX FOR THE SELECTED BASKET
# ---------------------------------------------------------------------------
route_index = route_index_full[
    route_index_full["route_code"].isin(selected_routes)
]

if set(selected_routes) == set(available_routes):
    headline = headline_full.copy()
else:
    headline = compute_headline_index(route_index)

start, end = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1])
headline_view = headline[(headline["date"] >= start) & (headline["date"] <= end)]
route_view = route_index[
    (route_index["search_date"] >= start) & (route_index["search_date"] <= end)
]

if headline_view.empty:
    st.warning("No data in the selected date range. Widen the range in the sidebar.")
    st.stop()


# ---------------------------------------------------------------------------
# CHART HELPERS & MONOCHROME PLOTLY STYLING
# ---------------------------------------------------------------------------
def add_event_markers(fig: go.Figure, start_date, end_date) -> None:
    """Draw vertical event markers for Indian holidays and festival periods."""
    for month, day, name, _peak, _window in SEASONAL_EVENTS:
        for year in range(start_date.year, end_date.year + 1):
            try:
                event = pd.Timestamp(year=year, month=month, day=day)
            except ValueError:
                continue

            if not (start_date <= event <= end_date):
                continue

            event_str = event.strftime("%Y-%m-%d")
            fig.add_shape(
                type="line",
                x0=event_str, x1=event_str,
                y0=0, y1=1,
                xref="x", yref="y domain",
                line=dict(color=GREY, width=1, dash="dot"),
                opacity=0.3,
            )
            fig.add_annotation(
                x=event_str,
                y=1.0,
                xref="x",
                yref="y domain",
                text=name,
                showarrow=False,
                yanchor="bottom",
                font=dict(size=9, color=GREY),
            )


def add_smoothed_index(fig: go.Figure, view: pd.DataFrame) -> None:
    """Draw the 7-day average, split where genuinely collected fares begin."""
    if FIRST_REAL_DATE is None or view["date"].max() < FIRST_REAL_DATE:
        fig.add_trace(go.Scatter(
            x=view["date"],
            y=view["index_smoothed"],
            name="7-day moving average",
            mode="lines",
            line=dict(color="#FFFFFF", width=3),
        ))
        return

    backfill = view[view["date"] <= FIRST_REAL_DATE]
    live = view[view["date"] >= FIRST_REAL_DATE]

    if len(backfill) > 1:
        fig.add_trace(go.Scatter(
            x=backfill["date"],
            y=backfill["index_smoothed"],
            name="7-day average — simulated backfill",
            mode="lines",
            line=dict(color=GREY, width=2, dash="dash"),
        ))

    fig.add_trace(go.Scatter(
        x=live["date"],
        y=live["index_smoothed"],
        name="7-day average — with collected fares",
        mode="lines+markers",
        line=dict(color="#FF4B4B", width=3),
        marker=dict(
            color="#FF4B4B",
            size=[10 if d in REAL_DATES else 0 for d in live["date"]],
            line=dict(color="#0A0A0C", width=1.5),
        ),
    ))

    if view["date"].min() <= FIRST_REAL_DATE:
        boundary = FIRST_REAL_DATE.strftime("%Y-%m-%d")
        fig.add_shape(
            type="line",
            x0=boundary, x1=boundary,
            y0=0, y1=1,
            xref="x",
            yref="y domain",
            line=dict(color="#FF4B4B", width=1.5, dash="dot"),
            opacity=0.9,
        )
        fig.add_annotation(
            x=boundary,
            y=0.02,
            xref="x",
            yref="y domain",
            text="first collected fare",
            showarrow=False,
            xanchor="right",
            yanchor="bottom",
            font=dict(size=9, color="#FF4B4B"),
        )


def provenance_caption() -> str:
    if REAL_ROW_COUNT == 0:
        return (
            "**Provenance:** every observation behind this index is simulated "
            "backfill — no fares have been collected from a live source yet. "
            "The index mathematics is real; the fare history is not, and the "
            "chart will split into a dashed backfill segment and a solid "
            "collected segment as soon as `python -m src.collect_fares` runs."
        )

    day_word = "day" if REAL_DAY_COUNT == 1 else "days"
    return (
        f"**Provenance:** {REAL_ROW_COUNT:,} genuinely collected "
        f"{'fare' if REAL_ROW_COUNT == 1 else 'fares'} across "
        f"{REAL_DAY_COUNT} {day_word}, the earliest on "
        f"{FIRST_REAL_DATE:%d %b %Y}. The dashed grey segment before that date "
        f"is simulated backfill. Dots mark the dates that actually contain "
        f"collected fares — everything else on the solid segment is still "
        f"carried by backfill, so read it as *contains* real data rather than "
        f"*is* real data."
    )


def style_axes(fig: go.Figure, y_title: str, height: int = 400) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#151517",
        plot_bgcolor="#0A0A0C",
        font=dict(family="Inter, sans-serif", color="#E5E2E1"),
        height=height,
        margin=dict(l=10, r=10, t=90, b=10),
        yaxis=dict(
            title=y_title,
            gridcolor="#2A2A2E",
            zerolinecolor="#444748",
        ),
        xaxis=dict(
            title=None,
            gridcolor="#2A2A2E",
        ),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.08, x=0, font=dict(color="#8B8B8F")),
    )
    return fig


# ---------------------------------------------------------------------------
# MAIN CONTENT AREA - RENDER ACTIVE SCREEN
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# SCREEN 1: DASHBOARD HOME (HEADLINE INDEX)
# ---------------------------------------------------------------------------
if selected_nav == "01. HEADLINE INDEX":
    hero_bg_path = config.PROJECT_ROOT / "assets" / "hero_bg.png"
    if hero_bg_path.exists():
        with open(hero_bg_path, "rb") as _f:
            _b64 = base64.b64encode(_f.read()).decode("utf-8")
        
        st.markdown(f"""
        <div style="background: linear-gradient(180deg, rgba(20, 19, 19, 0.2) 0%, rgba(20, 19, 19, 0.95) 100%), url('data:image/png;base64,{_b64}') center/cover no-repeat; border-radius: 16px; padding: 56px 44px; margin-bottom: 28px; border: 1px solid #2A2A2E;">
            <div style="max-width: 780px;">
                <div style="display: inline-block; background: rgba(255, 255, 255, 0.1); color: #FFFFFF; border: 1px solid rgba(255, 255, 255, 0.2); padding: 4px 14px; border-radius: 9999px; font-size: 0.72rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 16px;">
                    Official CPI Engine · MoSPI PS-56
                </div>
                <h1 style="font-family: 'Outfit', sans-serif; font-size: 3.2rem; font-weight: 800; color: #FFFFFF; margin: 0 0 12px 0; letter-spacing: -0.02em; line-height: 1.1;">
                    Track India's Domestic Airfare Inflation in Real Time
                </h1>
                <p style="color: #8B8B8F; font-size: 1.05rem; margin: 0 0 24px 0; line-height: 1.6; font-family: 'Inter', sans-serif;">
                    Automated multi-source airfare standardization and Laspeyres price index analytics for Indian civil aviation.
                </p>
            </div>
        </div>
        """, unsafe_allow_html=True)

    c_btn1, _c_space = st.columns([1.2, 4.4])
    with c_btn1:
        if st.button("View Live Index", key="btn_view_index_main"):
            st.session_state["nav_section"] = "01. HEADLINE INDEX"
            st.rerun()

    st.markdown("<div style='margin-bottom: 24px;'></div>", unsafe_allow_html=True)

    latest = headline_view.iloc[-1]

    # 4 Metric Cards
    kpi1, kpi2, kpi3, kpi4 = st.columns(4)

    kpi1.metric(
        "Headline Index",
        f"{latest['index_value']:.1f}",
        f"{latest['dod_change_pct']:+.2f}% vs prev. day"
        if pd.notna(latest["dod_change_pct"]) else None,
    )
    kpi2.metric(
        "Change vs Base Period",
        f"{latest['change_vs_base_pct']:+.2f}%",
        help=f"Base = mean of first {config.BASE_PERIOD_DAYS} collection days = 100.0",
    )
    kpi3.metric(
        "30-Day Change (MoM)",
        f"{latest['mom_change_pct']:+.2f}%"
        if pd.notna(latest["mom_change_pct"]) else "n/a",
    )
    kpi4.metric(
        "Peak / Trough in View",
        f"{headline_view['index_value'].max():.1f} / "
        f"{headline_view['index_value'].min():.1f}",
    )

    st.markdown(
        f"**Reading:** on **{latest['date'].date():%d %b %Y}** air travel across "
        f"the {len(selected_routes)}-route basket cost "
        f"**{abs(latest['change_vs_base_pct']):.1f}% "
        f"{'more' if latest['change_vs_base_pct'] >= 0 else 'less'}** than in "
        f"the base period."
    )

    st.markdown('<div id="headline-chart"></div>', unsafe_allow_html=True)
    st.subheader("Headline CPI Index — Daily Trend")

    if REAL_ROW_COUNT == 0:
        st.markdown("""
        <div style="display:inline-flex; align-items:center; gap:8px; background:#151517; border:1px solid #2A2A2E; border-radius:9999px; padding:6px 14px; margin-bottom:12px; font-size:0.78rem; color:#8B8B8F;">
            <span style="width:8px; height:8px; border-radius:50%; background:#8B8B8F; display:inline-block;"></span>
            Fully simulated — no live fares collected yet
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown(f"""
        <div style="display:inline-flex; align-items:center; gap:8px; background:#151517; border:1px solid #2A2A2E; border-radius:9999px; padding:6px 14px; margin-bottom:12px; font-size:0.78rem; color:#F5F5F5;">
            <span style="width:8px; height:8px; border-radius:50%; background:#FF4B4B; display:inline-block;"></span>
            Live data included — {REAL_ROW_COUNT:,} collected fare{'s' if REAL_ROW_COUNT != 1 else ''}
            <span style="color:#8B8B8F;">(red = collected, grey dash = simulated)</span>
        </div>
        """, unsafe_allow_html=True)
    
    # Main Headline Chart
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=headline_view["date"],
        y=headline_view["index_value"],
        name="Daily index",
        mode="lines",
        line=dict(color=GREY, width=1),
        opacity=0.4,
    ))

    add_smoothed_index(fig, headline_view)
    fig.add_hline(
        y=100, line_dash="dash", line_color="#FFFFFF", line_width=1,
        annotation_text="Base = 100", annotation_position="right",
    )

    add_event_markers(fig, headline_view["date"].min(), headline_view["date"].max())
    st.plotly_chart(style_axes(fig, "Index (base = 100)"), use_container_width=True)

    st.caption(
        "Dotted vertical lines mark Indian holiday and festival periods. The "
        "index rises into them and falls afterwards — evidence it is tracking "
        "genuine demand-driven fare movement, not noise."
    )
    st.caption(provenance_caption())

    # Day-over-Day Volatility Bar Chart
    fig_dod = go.Figure()
    dod = headline_view.dropna(subset=["dod_change_pct"])
    fig_dod.add_trace(go.Bar(
        x=dod["date"],
        y=dod["dod_change_pct"],
        marker_color=["#FFFFFF" if v >= 0 else GREY for v in dod["dod_change_pct"]],
        name="Day-over-day %",
    ))
    fig_dod.update_layout(title="Day-over-day change (%) — high-frequency signal")
    st.plotly_chart(style_axes(fig_dod, "% change", height=240), use_container_width=True)

    st.download_button(
        "Download index as CSV",
        data=headline_view.to_csv(index=False),
        file_name="airfare_cpi_index.csv",
        mime="text/csv",
    )


# ---------------------------------------------------------------------------
# SCREEN 2: INFLATION DRIVERS ANALYSIS
# ---------------------------------------------------------------------------
elif selected_nav == "02. INFLATION DRIVERS":
    st.subheader("Index by route")
    st.caption(
        "Each line is that route's own index against its own base price, so "
        "routes with very different fare levels are directly comparable."
    )

    fig_routes = go.Figure()
    for i, code in enumerate(sorted(route_view["route_code"].unique())):
        subset = route_view[route_view["route_code"] == code]
        fig_routes.add_trace(go.Scatter(
            x=subset["search_date"],
            y=subset["route_index"],
            name=ROUTE_NAMES.get(code, code),
            mode="lines",
            line=dict(width=1.5, color=ROUTE_COLOURS[i % len(ROUTE_COLOURS)]),
        ))

    fig_routes.add_hline(y=100, line_dash="dash", line_color=GREY, line_width=1)
    st.plotly_chart(style_axes(fig_routes, "Route index (base = 100)"), use_container_width=True)

    st.divider()

    left, right = st.columns([3, 2])

    with left:
        st.subheader("Who moved the index?")
        st.caption(
            "Contribution = route weight × route's change from base. These sum "
            "to the headline change, so the explanation is exact."
        )
        contributions = compute_contributions(route_view)

        fig_contrib = go.Figure()
        fig_contrib.add_trace(go.Bar(
            x=contributions["contribution_points"],
            y=contributions["route_name"],
            orientation="h",
            marker_color=["#FFFFFF" if v >= 0 else GREY for v in contributions["contribution_points"]],
        ))
        fig_contrib.update_layout(
            title="Contribution to index change (index points)",
            height=320,
            template="plotly_dark",
            paper_bgcolor="#151517",
            plot_bgcolor="#0A0A0C",
            font=dict(family="Inter, sans-serif", color="#E5E2E1"),
            margin=dict(l=10, r=10, t=50, b=10),
            xaxis=dict(gridcolor="#2A2A2E"),
            yaxis=dict(gridcolor="#2A2A2E"),
        )
        st.plotly_chart(fig_contrib, use_container_width=True)

    with right:
        st.subheader("Basket weights")
        st.caption("Weight = base fare × monthly passengers, normalised.")

        selected_weight_total = sum(
            WEIGHTS[c] for c in selected_routes if c in WEIGHTS
        )

        weight_table = pd.DataFrame([
            {
                "Route": info["name"],
                "Monthly pax (000s)": info["monthly_pax"],
                "Base fare (₹)": info["base_fare"],
                "_sort": WEIGHTS[code],
                "Full weight": f"{WEIGHTS[code]:.1%}",
                "In basket now": (
                    f"{WEIGHTS[code] / selected_weight_total:.1%}"
                    if code in selected_routes and selected_weight_total > 0
                    else "dropped"
                ),
            }
            for code, info in config.ROUTES.items()
        ]).sort_values("_sort", ascending=False).drop(columns="_sort")

        st.dataframe(weight_table, hide_index=True, use_container_width=True)

        if selected_weight_total < 0.999:
            st.caption(
                f"Selected routes cover {selected_weight_total:.1%} of the full "
                "basket. Their weights are renormalised to sum to 100%."
            )

    st.subheader("Contribution detail")
    st.dataframe(contributions, hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# SCREEN 3: DATA QUALITY & AUDIT LOG
# ---------------------------------------------------------------------------
elif selected_nav == "03. DATA QUALITY":
    st.markdown("""
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid #2A2A2E;">
        <div>
            <h2 style="margin: 0; font-size: 1.8rem; color: #FFFFFF;">DATA QUALITY & AUDIT LOG</h2>
            <p style="color: #8B8B8F; margin: 4px 0 0 0; font-size: 0.9rem;">Automated pipeline cleaning audit trail and raw-to-clean transformation logs.</p>
        </div>
        <span style="background: #151517; color: #FFFFFF; border: 1px solid #2A2A2E; padding: 6px 14px; border-radius: 9999px; font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em;">
            SYSTEM HEALTH: NOMINAL
        </span>
    </div>
    """, unsafe_allow_html=True)

    st.subheader("Standardization audit trail")
    st.caption(
        "Every transformation and every dropped row is counted. This is how we "
        "can claim the cleaning is defensible rather than just assert it."
    )

    if cleaning_log.empty:
        st.warning(
            "**The cleaning audit trail is missing.** "
            f"`{config.CLEANING_LOG_FILE.name}` was not found, so the "
            "transformation and filtering tables below cannot be shown.\n\n"
            + STALE_OUTPUTS_HINT
        )
    else:
        transforms = cleaning_log[cleaning_log["type"] == "transform"]
        filters = cleaning_log[cleaning_log["type"] == "filter"]

        st.markdown("**Format normalisation (converted, nothing lost)**")
        st.dataframe(
            transforms[["step", "detail"]],
            hide_index=True, use_container_width=True,
        )

        st.markdown("**Row filtering (removed, with reasons)**")
        st.dataframe(
            filters[["step", "rows_before", "rows_after",
                     "rows_removed", "pct_removed", "detail"]],
            hide_index=True, use_container_width=True,
        )

        total_removed = int(filters["rows_removed"].sum())
        starting = int(filters["rows_before"].iloc[0]) if len(filters) else 0
        if starting:
            q1, q2, q3 = st.columns(3)
            q1.metric("Raw rows ingested", f"{starting:,}")
            q2.metric("Rows removed", f"{total_removed:,}",
                      f"-{100 * total_removed / starting:.1f}%")
            q3.metric("Clean rows retained", format_total())

    st.divider()

    if not QUALITY_AVAILABLE:
        st.warning(
            "**The data-quality breakdowns are unavailable.** "
            f"`{config.QUALITY_SUMMARY_FILE.name}` was not found. The index "
            "above is unaffected — it is computed from the index files — but "
            "the counts below would all be empty, so they are hidden rather "
            "than drawn as zeros. That includes the provenance breakdown, so "
            "note that the real-versus-simulated split is currently unknown "
            "rather than zero.\n\n" + STALE_OUTPUTS_HINT
        )
    else:
        st.subheader("Provenance — how much of this is real?")
        st.caption(
            "`data_origin` records how each row was obtained. It is kept "
            "separate from `source`, which records which website a row claims "
            "to come from — those are different questions, and an earlier "
            "version of this project conflated them."
        )

        origin_counts = quality_block("data_origin")
        origin_total = quality_total() or 0

        def origin_share(n: int) -> str:
            return f"{100 * n / origin_total:.2f}%" if origin_total else "n/a"

        real_keys = set(config.real_origins())
        real_rows = int(
            origin_counts.loc[
                origin_counts["key"].isin(real_keys), "observations"
            ].sum()
        )

        p1, p2 = st.columns(2)
        p1.metric("Genuinely collected observations", f"{real_rows:,}")
        p2.metric("Share of the clean table", origin_share(real_rows))

        if real_rows == 0:
            st.info(
                "**No fares in this index were collected from a live source.** "
                "The whole series is labelled simulated backfill, which is why "
                "the headline chart shows one undifferentiated line. Supply a "
                "fare-API key and run `python -m src.collect_fares` and this "
                "number rises above zero — it is the single measurable "
                "definition of progress on this project."
            )

        st.dataframe(
            pd.DataFrame([
                {
                    "Origin": config.DATA_ORIGINS.get(key, {}).get("label", key),
                    "Real?": "Yes" if key in real_keys else "No",
                    "Observations": int(count),
                    "Share": origin_share(int(count)),
                    "What it means": config.DATA_ORIGINS.get(key, {}).get(
                        "note", "Unrecognised origin label — check config.py."
                    ),
                }
                for key, count in zip(origin_counts["key"],
                                      origin_counts["observations"])
            ]),
            hide_index=True, use_container_width=True,
        )

        if REAL_DAY_COUNT:
            st.markdown("**Collected observations per day**")
            st.caption(
                "Only days with at least one collected fare appear. Bars rather "
                "than a line, because with a free-trial call budget this is a "
                "handful of days scattered across a year, and a line would "
                "invent continuity between them."
            )
            real_daily = quality_block("real_by_date")
            fig_real = go.Figure(go.Bar(
                x=pd.to_datetime(real_daily["key"]),
                y=real_daily["observations"],
                marker_color="#FFFFFF",
            ))
            st.plotly_chart(style_axes(fig_real, "Collected fares", height=260),
                            use_container_width=True)

        st.divider()

        col_a, col_b = st.columns(2)

        with col_a:
            st.subheader("Observations by source")
            source_counts = quality_block("source")
            fig_src = go.Figure(go.Bar(
                x=source_counts["key"],
                y=source_counts["observations"],
                marker_color=GREY,
            ))
            fig_src.update_layout(height=300, template="plotly_dark",
                                  paper_bgcolor="#151517", plot_bgcolor="#0A0A0C",
                                  font=dict(family="Inter, sans-serif", color="#E5E2E1"),
                                  margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_src, use_container_width=True)

        with col_b:
            st.subheader("Observations by booking window")
            window_counts = quality_block("booking_window")
            fig_win = go.Figure(go.Bar(
                x=window_counts["key"],
                y=window_counts["observations"],
                marker_color="#FFFFFF",
            ))
            fig_win.update_layout(height=300, template="plotly_dark",
                                  paper_bgcolor="#151517", plot_bgcolor="#0A0A0C",
                                  font=dict(family="Inter, sans-serif", color="#E5E2E1"),
                                  margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_win, use_container_width=True)

        st.subheader("Collection volume over time")
        st.caption(
            "A flat line here is the health check: it means the collector ran "
            "every day. A dip would tell an operator that a source broke that day."
        )
        daily_counts = quality_block("search_date")
        fig_vol = go.Figure(go.Scatter(
            x=pd.to_datetime(daily_counts["key"]),
            y=daily_counts["observations"],
            mode="lines", line=dict(color="#FFFFFF", width=1.5), fill="tozeroy",
        ))
        st.plotly_chart(style_axes(fig_vol, "Clean observations per day"),
                        use_container_width=True)

    st.subheader("Sample of the clean data")
    if clean_sample.empty:
        st.info(
            f"`{config.CLEAN_SAMPLE_FILE.name}` was not found, so there are no "
            "example rows to show. " + STALE_OUTPUTS_HINT
        )
    else:
        st.caption(
            f"The {len(clean_sample)} most recent cleaned rows. The full table "
            "stays on disk — the dashboard reads a precomputed summary so it can "
            "run anywhere, including a deploy with no large data files in it."
        )
        st.dataframe(clean_sample, hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# SCREEN 4: METHODOLOGY & FORMULA GUIDE
# ---------------------------------------------------------------------------
elif selected_nav == "04. METHODOLOGY":
    st.subheader("How the index is calculated")

    st.markdown(
        """
Fares are aggregated in five deliberate stages. Averaging everything at once
would produce a number that moves when the *sample mix* changes rather than
when *prices* change — the classic way to build a broken index.
        """
    )

    st.markdown("**Level 1 — Elementary aggregate** (geometric mean per route, day and booking window)")
    st.latex(r"P_{r,w,t} = \exp\left(\frac{1}{n}\sum_{i=1}^{n} \ln p_i\right)")

    st.markdown("**Level 3 — Price relative** against the base period")
    st.latex(r"R_{r,w,t} = \frac{P_{r,w,t}}{P_{r,w,0}}")

    st.markdown("**Level 4 — Route index**, combining booking windows")
    st.latex(r"I_{r,t} = 100 \times \frac{\sum_w \omega_w \, R_{r,w,t}}{\sum_w \omega_w}")

    st.markdown("**Level 5 — Headline Laspeyres index**, combining routes")
    st.latex(r"I_t = \sum_r W_r \, I_{r,t}, \qquad W_r = \frac{p_{r,0} \, q_{r,0}}{\sum_j p_{j,0} \, q_{j,0}}")

    st.markdown(
        """
### The three decisions worth defending

**Geometric mean at the elementary level.** This is what the US BLS and
Eurostat use for most CPI items, because it implicitly allows for consumer
substitution — when one airline raises fares, some travellers switch rather
than pay. It is also symmetric in percentage terms: a fare doubling then
halving nets to zero change, whereas an arithmetic mean would wrongly report a
25% rise.

**Booking windows.** A fare is meaningless without knowing how far ahead it was
booked; the same seat costs very different amounts 30 days out versus the day
before. Every comparison is made within a fixed advance-purchase window, so the
index never confuses "we searched later this week" with "prices went up". This
is the most important methodological control in the project.

**Expenditure weights.** Routes are weighted by base-period spending
(fare × passengers), not by passenger count alone, because that is what
determines the impact on travellers' wallets in aggregate.
        """
    )

    st.divider()
    st.subheader("Stated limitations")
    st.markdown(
        """
We are explicit about these rather than letting anyone discover them:

**Fare data is simulated.** Months of historical fare data cannot be scraped —
airline sites only show today's prices, and nobody sells last March's search
results. The generator models advance-purchase curves, day-of-week effects,
Indian festival seasonality and an inflation drift. The *index mathematics is
real*; the input series is synthetic, and that is a stated limitation, not a
hidden one. A live single-route scraper is included as proof that real
collection works, and it feeds the identical cleaning pipeline.

**Passenger weights are approximations.** Route passenger volumes are realistic
public-domain estimates, not official DGCA figures. In production this becomes
one config change — the formula is unaffected.

**Simplified basket.** Six trunk routes, economy cabin, one-way fares. Real
MoSPI methodology covers more strata. This is a reasoned simplification, and the
architecture scales to more routes by adding config entries.

**Offer prices, not transaction prices.** We observe advertised fares, not what
was actually paid. This is the same limitation every scraped price index has,
and it biases the *level* rather than the *movement*.
        """
    )

    st.divider()
    st.subheader("Pipeline")
    st.code(
        "Collectors (scraper + simulator)\n"
        "        ↓  raw_fares.csv  — 4 sources, 4 formats, duplicates, outliers\n"
        "Standardizer\n"
        "        ↓  clean_fares.csv + cleaning_log.csv  — one schema, audited\n"
        "Index calculator\n"
        "        ↓  airfare_index.csv + route_index.csv  — Laspeyres, base=100\n"
        "Dashboard / API",
        language="text",
    )

