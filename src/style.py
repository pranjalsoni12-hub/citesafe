"""'Aged Gazette' theme: aged-newsprint palette, serif headlines, paper-reveal motion.

`GAZETTE_CSS` is injected once per run by app.py. It also sets the shadcn CSS variables so
streamlit-shadcn-ui components inherit the palette.
"""

TOKENS = {
    "bg": "#F4F0E8",            # aged newsprint parchment
    "surface": "#FDFBF7",       # pressed cream
    "ink": "#1A1815",           # charcoal ink
    "caption": "#5C554E",       # weathered ink
    "border": "rgba(44, 36, 26, 0.14)",
    "rule": "rgba(44, 36, 26, 0.25)",
    "verified_bar": "#1E5E3A", "verified_bg": "#EEF7F1", "verified_fg": "#14472B",
    "misquoted_bar": "#A25700", "misquoted_bg": "#FEF7E8", "misquoted_fg": "#7A4100",
    "fabricated_bar": "#8B1E1E", "fabricated_bg": "#FDF1F1", "fabricated_fg": "#6E1717",
}
SERIF = "'Playfair Display', 'Newsreader', Georgia, serif"
SANS = "'Inter', system-ui, sans-serif"

_T = TOKENS
GAZETTE_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Newsreader:opsz,wght@6..72,400;500&family=Playfair+Display:wght@500;700&display=swap');

:root {{
  --gz-bg: {_T['bg']}; --gz-surface: {_T['surface']}; --gz-ink: {_T['ink']}; --gz-caption: {_T['caption']};
  --gz-border: {_T['border']}; --gz-rule: {_T['rule']};
  /* shadcn tokens inherit the palette */
  --background: {_T['bg']}; --foreground: {_T['ink']};
  --card: {_T['surface']}; --card-foreground: {_T['ink']};
  --popover: {_T['surface']}; --popover-foreground: {_T['ink']};
  --primary: {_T['ink']}; --primary-foreground: {_T['surface']};
  --secondary: #ECE6DA; --secondary-foreground: {_T['ink']};
  --muted: #ECE6DA; --muted-foreground: {_T['caption']};
  --accent: #ECE6DA; --accent-foreground: {_T['ink']};
  --border: {_T['border']}; --input: {_T['border']}; --ring: {_T['rule']};
  --radius: 0.5rem;
}}

/* ---- global surface ---- */
.stApp, [data-testid="stAppViewContainer"] {{ background: {_T['bg']}; color: {_T['ink']}; font-family: {SANS}; }}
[data-testid="stHeader"] {{ background: {_T['bg']}; border-bottom: 1px solid {_T['rule']}; }}
[data-testid="stSidebar"] {{ background: {_T['surface']}; border-right: 1px solid {_T['border']}; }}
.block-container {{ max-width: 1120px; padding-top: 2.2rem; }}
h1, h2, h3, h4, .cs-serif {{ font-family: {SERIF}; color: {_T['ink']} !important; letter-spacing: -0.01em; }}
p, li, label, .stMarkdown, .stCaption, [data-testid="stCaptionContainer"] {{ font-family: {SANS}; color: {_T['ink']}; }}
.cs-caption, [data-testid="stCaptionContainer"], .cs-muted {{ color: {_T['caption']} !important; }}
a {{ color: {_T['verified_bar']}; }}

/* ---- Streamlit controls in the gazette palette ---- */
.stButton > button, .stDownloadButton > button, [data-testid^="stBaseButton"] {{
  background: {_T['ink']}; color: {_T['surface']}; border: 1px solid {_T['ink']}; border-radius: 6px;
  font-family: {SANS}; font-weight: 500; transition: transform .15s ease, box-shadow .15s ease;
}}
.stButton > button:hover {{ background: #33302B; color: {_T['surface']}; transform: translateY(-2px);
  box-shadow: 0 4px 12px rgba(44, 36, 26, 0.08); }}
.stButton > button:disabled {{ background: #CFC8BB; color: #7C746A; border-color: #CFC8BB; }}
.stTextArea textarea, .stTextInput input, .stNumberInput input {{
  background: {_T['surface']}; border: 1px solid {_T['border']}; color: {_T['ink']}; font-family: {SANS}; }}
[data-testid="stFileUploaderDropzone"] {{ background: {_T['surface']}; border: 1px dashed {_T['rule']}; }}
button[data-baseweb="tab"] {{ font-family: {SANS}; color: {_T['caption']}; }}
button[data-baseweb="tab"][aria-selected="true"] {{ color: {_T['ink']}; }}
[data-testid="stExpander"] {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-radius: 8px; }}

/* ---- motion ---- */
@keyframes paperReveal {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: translateY(0); }} }}
.cs-card, .cs-paper, .cs-metric, .cs-exhibit {{ animation: paperReveal 0.35s ease-out both; }}
.cs-card, .cs-paper, .cs-metric, .cs-exhibit {{ transition: transform 0.15s ease, box-shadow 0.15s ease; }}
.cs-card:hover, .cs-paper:hover, .cs-metric:hover, .cs-exhibit:hover {{
  transform: translateY(-2px); box-shadow: 0 4px 12px rgba(44, 36, 26, 0.08); }}
@media (prefers-reduced-motion: reduce) {{
  .cs-card, .cs-paper, .cs-metric, .cs-exhibit {{ animation: none; transition: none; }}
  .cs-card:hover, .cs-paper:hover, .cs-metric:hover, .cs-exhibit:hover {{ transform: none; }}
}}

/* ---- masthead & paper surfaces ---- */
.cs-masthead {{ border-top: 3px double {_T['rule']}; border-bottom: 1px solid {_T['rule']};
  padding: .55rem 0; margin-bottom: 1.4rem; display: flex; flex-wrap: wrap; justify-content: space-between;
  gap: .4rem 1rem; font-family: {SANS}; font-size: .74rem; letter-spacing: .14em; text-transform: uppercase;
  color: {_T['caption']}; }}
.cs-masthead b {{ color: {_T['ink']}; letter-spacing: .16em; }}
.cs-paper {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-radius: 10px;
  padding: 1.1rem 1.25rem; }}
.cs-headline {{ font-family: {SERIF}; font-size: clamp(2rem, 4.6vw, 3.1rem); line-height: 1.08; margin: .2rem 0 .5rem; }}
.cs-subhead {{ font-family: '{'Newsreader'}', {SERIF}; font-size: 1.2rem; color: {_T['caption']}; font-style: italic; }}
.cs-story {{ font-family: 'Newsreader', Georgia, serif; font-size: 1.12rem; line-height: 1.65; }}
.cs-story .cs-time {{ font-family: {SANS}; font-weight: 600; font-size: .8rem; letter-spacing: .08em; color: {_T['fabricated_bar']}; }}
.cs-nav-title {{ font-family: {SERIF}; font-size: 1.6rem; margin: 0; }}
.cs-sources {{ font-size: .78rem; color: {_T['caption']}; }}

/* ---- verdict badges & cards ---- */
.cs-badge {{ display: inline-block; padding: .12rem .6rem; border-radius: 999px; font-family: {SANS};
  font-size: .74rem; font-weight: 600; border: 1px solid; margin-right: .35rem; }}
.cs-green {{ background: {_T['verified_bg']}; border-color: {_T['verified_bar']}55; color: {_T['verified_fg']}; }}
.cs-orange {{ background: {_T['misquoted_bg']}; border-color: {_T['misquoted_bar']}55; color: {_T['misquoted_fg']}; }}
.cs-red {{ background: {_T['fabricated_bg']}; border-color: {_T['fabricated_bar']}55; color: {_T['fabricated_fg']}; }}
.cs-card {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-left: 4px solid {_T['border']};
  border-radius: 8px; padding: .75rem 1rem; margin: .6rem 0; }}
.cs-verdict-green {{ border-left-color: {_T['verified_bar']}; }}
.cs-verdict-orange {{ border-left-color: {_T['misquoted_bar']}; }}
.cs-verdict-red {{ border-left-color: {_T['fabricated_bar']}; }}
.cs-card summary {{ cursor: pointer; list-style: none; }}
.cs-card summary::-webkit-details-marker {{ display: none; }}
.cs-case {{ font-family: {SERIF}; font-size: 1.02rem; }}
.cs-body {{ margin-top: .6rem; border-top: 1px solid {_T['border']}; padding-top: .55rem; font-size: .92rem; }}
.cs-body blockquote {{ margin: .4rem 0; padding: .3rem .8rem; border-left: 3px solid {_T['rule']};
  color: {_T['caption']}; background: {_T['bg']}; font-family: 'Newsreader', Georgia, serif; }}
.cs-explain {{ font-style: italic; }}
.cs-compare {{ display: grid; grid-template-columns: 1fr 1fr; gap: .7rem; margin: .5rem 0; }}
@media (max-width: 640px) {{ .cs-compare {{ grid-template-columns: 1fr; }} }}
.cs-compare-col {{ background: {_T['bg']}; border: 1px solid {_T['border']}; border-radius: 6px; padding: .55rem .75rem; }}
.cs-compare-col.cs-claim {{ border-top: 3px solid {_T['misquoted_bar']}; }}
.cs-compare-col.cs-holding {{ border-top: 3px solid {_T['verified_bar']}; }}
.cs-compare-h {{ font-family: {SANS}; font-size: .7rem; font-weight: 600; letter-spacing: .1em; text-transform: uppercase;
  color: {_T['caption']}; margin-bottom: .2rem; }}
.cs-locked {{ background: #EFEADF; border: 1.5px dashed {_T['rule']}; border-left: 4px dashed {_T['rule']}; }}
.cs-pro {{ float: right; background: {_T['ink']}; color: {_T['surface']}; font-size: .66rem; font-weight: 600;
  padding: .1rem .5rem; border-radius: 6px; letter-spacing: .06em; }}
.cs-blurline {{ margin-top: .4rem; filter: blur(.6px); opacity: .75; }}
.cs-source summary {{ cursor: pointer; color: {_T['verified_bar']}; font-size: .85rem; }}
.cs-source-text {{ white-space: pre-wrap; max-height: 16rem; overflow: auto; background: {_T['bg']};
  border: 1px solid {_T['border']}; border-radius: 6px; padding: .5rem .7rem; font-size: .82rem; color: {_T['caption']}; margin-top: .3rem; }}
.cs-legend {{ display: flex; flex-direction: column; gap: .3rem; margin: .4rem 0 .6rem; }}
.cs-legend-item {{ display: flex; align-items: center; flex-wrap: wrap; gap: .3rem; }}
.cs-pill {{ display: inline-block; padding: .1rem .55rem; border-radius: 999px; border: 1px solid {_T['rule']};
  font-family: {SANS}; font-size: .74rem; color: {_T['ink']}; margin-right: .4rem; background: {_T['surface']}; }}
.cs-pill.cs-on::before {{ content: ''; display: inline-block; width: .5rem; height: .5rem; border-radius: 50%;
  background: {_T['verified_bar']}; margin-right: .35rem; }}
.cs-pill.cs-off::before {{ content: ''; display: inline-block; width: .5rem; height: .5rem; border-radius: 50%;
  background: {_T['misquoted_bar']}; margin-right: .35rem; }}

/* ---- metric & exhibit cards ---- */
.cs-metric {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-radius: 10px; padding: .9rem 1.1rem; margin-bottom: .6rem; }}
.cs-metric-label {{ font-family: {SANS}; font-size: .72rem; color: {_T['caption']}; font-weight: 600; text-transform: uppercase; letter-spacing: .08em; }}
.cs-metric-value {{ font-family: {SERIF}; font-size: 2.2rem; font-weight: 700; color: {_T['ink']}; line-height: 1.1; }}
.cs-tone-good {{ border-left: 4px solid {_T['verified_bar']}; }}
.cs-tone-bad {{ border-left: 4px solid {_T['fabricated_bar']}; }}
.cs-exhibit {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-left: 4px solid {_T['border']};
  border-radius: 8px; padding: .9rem 1.1rem; margin-bottom: .8rem; }}
.cs-exhibit-tag {{ font-family: {SANS}; font-size: .7rem; letter-spacing: .12em; text-transform: uppercase; color: {_T['caption']}; }}
.cs-gauge {{ text-align: center; }}
.cs-panel {{ background: {_T['surface']}; border: 1px solid {_T['border']}; border-radius: 10px; padding: 1rem 1.1rem; }}
</style>
"""


def inject_theme() -> None:
    import streamlit as st
    st.markdown(GAZETTE_CSS, unsafe_allow_html=True)
