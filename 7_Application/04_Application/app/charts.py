"""Graphiques SVG rendus côté serveur.

Aucun JavaScript ni style en ligne : compatible avec la CSP stricte de l'application.
Les couleurs suivent une palette catégorielle validée (ordre fixe : bleu, orange, aqua) ;
chaque marque porte une infobulle native (<title>) et chaque graphique a sa vue tableau.
"""
import math
from html import escape

from markupsafe import Markup

from .filters import compact

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2"]
INK2, GRID, AXIS, SURFACE = "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"


def _ticks(maxi, n=4):
    if maxi <= 0:
        return [0, 1]
    brut = maxi / n
    mag = 10 ** math.floor(math.log10(brut))
    pas = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= brut)
    return [pas * i for i in range(n + 1) if pas * i <= maxi + pas * 0.999][: n + 2]


def _barre(x, y, w, h, base, couleur, titre):
    """Barre aux extrémités arrondies (4 px) côté données, ancrée à plat sur la ligne de base."""
    if h <= 0:
        return ""
    r = min(4, w / 2, h)
    d = (f"M{x:.1f},{base:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
         f"H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{base:.1f} Z")
    return f'<path d="{d}" fill="{couleur}"><title>{escape(titre)}</title></path>'


def barres(categories, series, titre_aria, hauteur=240, format_valeur=None):
    """Histogramme groupé. series = [(nom, [valeurs]), ...]"""
    fmt = format_valeur or (lambda v: f"{int(v):,}".replace(",", " ") + " FCFA")
    W, H, gauche, droite, haut, bas = 720, hauteur, 56, 12, 14, 28
    maxi = max([max(v or [0]) for _, v in series] + [0])
    ticks = _ticks(maxi)
    top = ticks[-1] or 1
    pw, ph = W - gauche - droite, H - haut - bas
    base = haut + ph
    out = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(titre_aria)}" '
           f'preserveAspectRatio="xMidYMid meet">']
    for t in ticks:
        y = base - t / top * ph
        out.append(f'<line x1="{gauche}" x2="{W - droite}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID if t else AXIS}" stroke-width="1"/>')
        out.append(f'<text x="{gauche - 8}" y="{y + 4:.1f}" text-anchor="end" class="tick">{compact(t)}</text>')
    n = max(1, len(categories))
    slot = pw / n
    ns = max(1, len(series))
    groupe = min(slot * 0.72, 18 * ns + 2 * (ns - 1))
    bw = (groupe - 2 * (ns - 1)) / ns
    for i, cat in enumerate(categories):
        x0 = gauche + slot * i + (slot - groupe) / 2
        for j, (nom, vals) in enumerate(series):
            v = vals[i] or 0
            h = v / top * ph
            out.append(_barre(x0 + j * (bw + 2), base - h, bw, h, base, SERIES[j], f"{cat} · {nom} : {fmt(v)}"))
        if n <= 14 or i % 2 == 0:
            out.append(f'<text x="{gauche + slot * i + slot / 2:.1f}" y="{H - 8}" text-anchor="middle" class="tick">{escape(str(cat))}</text>')
    out.append("</svg>")
    return Markup("".join(out))


def courbe(categories, valeurs, titre_aria, couleur=SERIES[0], hauteur=240, nom="Solde"):
    """Courbe avec aire, pour une évolution dans le temps (solde cumulé, inscriptions...)."""
    W, H, gauche, droite, haut, bas = 720, hauteur, 56, 16, 14, 28
    if not valeurs:
        valeurs, categories = [0], [""]
    mini = min(0, min(valeurs))
    maxi = max(valeurs + [0])
    ticks = _ticks(maxi - mini)
    top = (ticks[-1] or 1)
    pw, ph = W - gauche - droite, H - haut - bas
    base = haut + ph
    n = len(valeurs)
    def px(i): return gauche + (pw * i / (n - 1) if n > 1 else pw / 2)
    def py(v): return base - (v - mini) / top * ph
    out = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(titre_aria)}">']
    for t in ticks:
        y = base - t / top * ph
        out.append(f'<line x1="{gauche}" x2="{W - droite}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID if t else AXIS}"/>')
        out.append(f'<text x="{gauche - 8}" y="{y + 4:.1f}" text-anchor="end" class="tick">{compact(t + mini)}</text>')
    pts = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(valeurs))
    out.append(f'<polygon points="{px(0):.1f},{base:.1f} {pts} {px(n - 1):.1f},{base:.1f}" fill="{couleur}" fill-opacity="0.12"/>')
    out.append(f'<polyline points="{pts}" fill="none" stroke="{couleur}" stroke-width="2" stroke-linejoin="round"/>')
    for i, v in enumerate(valeurs):
        # zone de survol plus large que le point
        out.append(f'<g class="pt"><circle cx="{px(i):.1f}" cy="{py(v):.1f}" r="12" fill="transparent"/>'
                   f'<circle cx="{px(i):.1f}" cy="{py(v):.1f}" r="4" fill="{couleur}" stroke="{SURFACE}" stroke-width="2"/>'
                   f'<title>{escape(str(categories[i]))} · {nom} : {compact(v)}</title></g>')
        if n <= 14 or i % 2 == 0:
            out.append(f'<text x="{px(i):.1f}" y="{H - 8}" text-anchor="middle" class="tick">{escape(str(categories[i]))}</text>')
    out.append("</svg>")
    return Markup("".join(out))


def anneau(items, titre_aria, centre="", sous_titre=""):
    """Anneau de répartition (≤ 5 parts). items = [(libellé, valeur), ...]"""
    total = sum(v for _, v in items) or 1
    R, r, cx, cy = 80, 54, 100, 100
    out = [f'<svg class="chart donut" viewBox="0 0 200 200" role="img" aria-label="{escape(titre_aria)}">']
    angle = -math.pi / 2
    for i, (lib, v) in enumerate(items):
        if v <= 0:
            continue
        a2 = angle + 2 * math.pi * v / total
        if v >= total:
            a2 -= 1e-4
        grand = 1 if a2 - angle > math.pi else 0
        p = lambda rad, a: (cx + rad * math.cos(a), cy + rad * math.sin(a))
        (x1, y1), (x2, y2), (x3, y3), (x4, y4) = p(R, angle), p(R, a2), p(r, a2), p(r, angle)
        d = (f"M{x1:.2f},{y1:.2f} A{R},{R} 0 {grand} 1 {x2:.2f},{y2:.2f} "
             f"L{x3:.2f},{y3:.2f} A{r},{r} 0 {grand} 0 {x4:.2f},{y4:.2f} Z")
        out.append(f'<path d="{d}" fill="{SERIES[i % len(SERIES)]}" stroke="{SURFACE}" stroke-width="2">'
                   f'<title>{escape(lib)} : {round(100 * v / total)} %</title></path>')
        angle = a2
    out.append(f'<text x="100" y="98" text-anchor="middle" class="donut-centre">{escape(centre)}</text>')
    out.append(f'<text x="100" y="118" text-anchor="middle" class="tick">{escape(sous_titre)}</text></svg>')
    return Markup("".join(out))


def legende(noms):
    return Markup("".join(f'<span class="leg"><svg width="10" height="10" aria-hidden="true">'
                          f'<rect width="10" height="10" rx="2" fill="{SERIES[i % len(SERIES)]}"/></svg>{escape(n)}</span>'
                          for i, n in enumerate(noms)))


def jauge(valeur, maxi=100, statut=True):
    """Petite barre de progression horizontale.

    statut=True : couleur d'état (bon / vigilance / critique) pour un taux à juger (ponctualité, santé).
    statut=False : couleur neutre de la marque pour une simple progression (tours versés).
    """
    v = max(0.0, min(float(valeur or 0), maxi))
    w = 120 * v / maxi
    if statut:
        couleur = "#0aac23" if v >= 80 else ("#f2a600" if v >= 50 else "#dc3c3d")
    else:
        couleur = "#0e7c66"
    return Markup(f'<svg class="jauge" width="120" height="6" viewBox="0 0 120 6" aria-hidden="true">'
                  f'<rect width="120" height="6" rx="3" fill="#eef0f3"/>'
                  f'<rect width="{w:.1f}" height="6" rx="3" fill="{couleur}"/></svg>')
