"""Look « app de paris » : style, en-tête et cartes de picks."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

VERT, ROUGE, JAUNE = "#00D26A", "#FF4D5E", "#FFC53D"

CSS = f"""
<style>
.stApp {{ background:#0D1117; color:#F0F6FC; }}
.block-container {{ padding-top: 1.2rem; padding-bottom: 4rem; max-width: 760px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.entete {{ display:flex; align-items:center; justify-content:space-between; margin-bottom:.4rem; }}
.entete .logo {{ font-size:1.55rem; font-weight:800; letter-spacing:-.02em; }}
.entete .logo span {{ color:{VERT}; }}
.entete .date {{ color:#8B949E; font-size:.8rem; text-align:right; }}
.bandeau {{ background:#161B22; border:1px solid #232A33; border-radius:12px; padding:.55rem .8rem;
           color:#8B949E; font-size:.78rem; margin:.2rem 0 .8rem; }}
.carte {{ background:#161B22; border:1px solid #232A33; border-radius:16px; padding:14px 16px; margin:0 0 12px; }}
.carte.jouable {{ border-color:{VERT}55; box-shadow:0 0 0 1px {VERT}22 inset; }}
.carte.attenue {{ opacity:.6; }}
.haut {{ display:flex; justify-content:space-between; align-items:center; color:#8B949E; font-size:.78rem; }}
.match {{ font-weight:600; color:#C9D1D9; }}
.marche {{ text-transform:uppercase; letter-spacing:.06em; font-size:.68rem; color:#8B949E; margin-top:10px; }}
.selection {{ font-size:1.25rem; font-weight:800; margin:2px 0 10px; color:#F0F6FC; }}
.ligne-cotes {{ display:flex; gap:8px; flex-wrap:wrap; }}
.cote {{ flex:1; min-width:96px; background:#0D1117; border:1px solid #232A33; border-radius:12px; padding:8px 10px; }}
.cote .lbl {{ font-size:.66rem; color:#8B949E; text-transform:uppercase; letter-spacing:.05em; }}
.cote .val {{ font-size:1.15rem; font-weight:800; color:#F0F6FC; }}
.cote .sub {{ font-size:.7rem; color:#8B949E; }}
.cote.ok {{ border-color:{VERT}; }} .cote.ok .val {{ color:{VERT}; }}
.cote.ko {{ border-color:{ROUGE}66; }} .cote.ko .val {{ color:{ROUGE}; }}
.barre {{ height:8px; background:#0D1117; border-radius:99px; position:relative; margin:12px 0 4px; overflow:hidden; }}
.barre .bot {{ position:absolute; left:0; top:0; bottom:0; background:{VERT}; border-radius:99px; }}
.barre .mkt {{ position:absolute; top:-2px; bottom:-2px; width:2px; background:#F0F6FC; }}
.legende {{ display:flex; justify-content:space-between; font-size:.72rem; color:#8B949E; }}
.badge {{ display:inline-block; padding:2px 8px; border-radius:99px; font-size:.7rem; font-weight:700; }}
.badge.edge {{ background:{VERT}22; color:{VERT}; }}
.badge.neg {{ background:{ROUGE}22; color:{ROUGE}; }}
.note {{ margin-top:8px; font-size:.74rem; color:{JAUNE}; }}
.stats {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:12px; }}
.stat {{ background:#161B22; border:1px solid #232A33; border-radius:14px; padding:10px 12px; }}
.stat .lbl {{ font-size:.66rem; color:#8B949E; text-transform:uppercase; letter-spacing:.05em; }}
.stat .val {{ font-size:1.15rem; font-weight:800; }}
.vide {{ background:#161B22; border:1px dashed #2D333B; border-radius:16px; padding:18px; text-align:center; color:#8B949E; }}
.vide b {{ color:#F0F6FC; display:block; font-size:1rem; margin-bottom:4px; }}
div[data-testid="stTabs"] button p {{ font-weight:600; }}
</style>
"""


def style():
    st.markdown(CSS, unsafe_allow_html=True)


def entete(date_txt: str):
    st.markdown(f"""<div class="entete"><div class="logo">Bot<span>Paris</span></div>
<div class="date">{html.escape(date_txt)}<br>Argent fictif · pas un conseil financier</div></div>""",
                unsafe_allow_html=True)


def bandeau(txt: str):
    st.markdown(f'<div class="bandeau">{html.escape(txt)}</div>', unsafe_allow_html=True)


def us(c):
    if c is None or pd.isna(c):
        return "—"
    c = int(c)
    return f"+{c}" if c > 0 else str(c)


def carte_pick(r: pd.Series, mon_site: str | None, quand: str, icone: str, attenue: bool = False):
    e = lambda x: html.escape(str(x))
    ok = r.get("Jouable") == "✅"
    ko = r.get("Jouable") == "❌"
    classes = "carte" + (" jouable" if ok else "") + (" attenue" if attenue else "")
    p_bot, p_m = float(r["p_bot"]), float(r["p_marche"])
    edge = float(r["Edge"])
    cote_site = r.get("Cote mon site")
    bloc_site = ""
    if mon_site:
        etat = "ok" if ok else "ko" if ko else ""
        sous = "✅ Jouable" if ok else "❌ Trop bas" if ko else "Pas offert"
        bloc_site = (f'<div class="cote {etat}"><div class="lbl">{e(mon_site)}</div>'
                     f'<div class="val">{us(cote_site)}</div><div class="sub">{sous}</div></div>')
    note = f'<div class="note">⚠️ {e(r["Note"])}</div>' if str(r.get("Note") or "").strip() else ""
    st.markdown(f"""<div class="{classes}">
<div class="haut"><span>{icone} <span class="match">{e(r["Match"])}</span></span><span>{e(quand)}</span></div>
<div class="marche">{e(r["Marché"])}</div>
<div class="selection">{e(r["Sélection"])}</div>
<div class="ligne-cotes">
  <div class="cote"><div class="lbl">Meilleure cote</div><div class="val">{us(r["Cote"])}</div><div class="sub">{e(r["Book"])}</div></div>
  {bloc_site}
  <div class="cote"><div class="lbl">Cote min.</div><div class="val">{us(r["Cote min."])}</div><div class="sub">à exiger</div></div>
</div>
<div class="barre"><div class="bot" style="width:{p_bot*100:.1f}%"></div><div class="mkt" style="left:{p_m*100:.1f}%"></div></div>
<div class="legende"><span>Bot {p_bot:.0%} · Marché {p_m:.0%}</span>
<span class="badge {'edge' if edge >= 0 else 'neg'}">Edge {edge:+.1%}</span></div>
{note}
</div>""", unsafe_allow_html=True)


def cartes(df: pd.DataFrame, mon_site, col_quand: str, icone: str, attenue: bool = False):
    for _, r in df.iterrows():
        carte_pick(r, mon_site, str(r.get(col_quand, "")), icone, attenue)


def vide(titre: str, txt: str = ""):
    st.markdown(f'<div class="vide"><b>{html.escape(titre)}</b>{html.escape(txt)}</div>', unsafe_allow_html=True)


def stats(items: list[tuple[str, str, str | None]]):
    """items = [(libellé, valeur, couleur)]"""
    blocs = "".join(f'<div class="stat"><div class="lbl">{html.escape(l)}</div>'
                    f'<div class="val" style="color:{c or "#F0F6FC"}">{html.escape(v)}</div></div>'
                    for l, v, c in items)
    st.markdown(f'<div class="stats">{blocs}</div>', unsafe_allow_html=True)
