"""Filtres Jinja : montants, dates, initiales, pourcentages."""
from datetime import date, datetime

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def fcfa(v):
    if v is None:
        return "–"
    return f"{int(round(v)):,}".replace(",", " ") + " FCFA"


def compact(v):
    """Montant abrégé pour les axes et les cartes : 1,2 M, 350 k."""
    if v is None:
        return "–"
    v = float(v)
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:.1f}".replace(".", ",").replace(",0", "") + " M"
    if abs(v) >= 1_000:
        return f"{v / 1_000:.0f} k"
    return f"{v:.0f}"


def date_fr(v, fmt="%d/%m/%Y"):
    return v.strftime(fmt) if v else "–"


def date_longue(v):
    if not v:
        return "–"
    return f"{v.day} {MOIS[v.month - 1]} {v.year}"


def relatif(v):
    if not v:
        return "–"
    if isinstance(v, date) and not isinstance(v, datetime):
        v = datetime(v.year, v.month, v.day)
    s = (datetime.now() - v).total_seconds()
    if s < 0:
        return date_longue(v)
    if s < 60:
        return "à l'instant"
    if s < 3600:
        return f"il y a {int(s // 60)} min"
    if s < 86400:
        return f"il y a {int(s // 3600)} h"
    if s < 7 * 86400:
        return f"il y a {int(s // 86400)} j"
    return date_longue(v)


def initiales(prenom, nom=""):
    return ((prenom or "?")[:1] + (nom or "")[:1]).upper()


def pct(v, decimales=0):
    if v is None:
        return "–"
    return f"{float(v):.{decimales}f}".replace(".", ",") + " %"


def register(app):
    app.add_template_filter(fcfa, "fcfa")
    app.add_template_filter(compact, "compact")
    app.add_template_filter(date_fr, "date")
    app.add_template_filter(date_longue, "date_longue")
    app.add_template_filter(relatif, "relatif")
    app.add_template_filter(pct, "pct")
    app.add_template_global(initiales, "initiales")
    from .charts import jauge
    app.add_template_global(jauge, "chart_jauge")
