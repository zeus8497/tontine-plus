"""Prêts internes : demande, décision, suivi des remboursements."""
from datetime import date, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import services
from ..db import execute, one, query
from ..security import ROLES_GESTION, acces_groupe, login_required, motif
from ..services import RegleMetier

bp = Blueprint("prets", __name__, url_prefix="/tontines/<int:id_groupe>/prets")


@bp.route("/")
@login_required
def liste(id_groupe):
    acces = acces_groupe(id_groupe)
    filtre = "" if acces.gestion else "AND a.id_utilisateur = %(uid)s"
    prets = query(f"""SELECT p.*, a.id_utilisateur, u.prenom, u.nom, u.score_fiabilite,
                             p.montant * (1 + p.taux_interet / 100) AS total_du,
                             COALESCE((SELECT SUM(montant) FROM transaction_fin t WHERE t.id_pret = p.id_pret
                                       AND t.sens = 'Entrée' AND t.statut = 'Confirmée'), 0) AS rembourse
                      FROM pret p JOIN adhesion a USING (id_adhesion) JOIN utilisateur u USING (id_utilisateur)
                      WHERE p.id_groupe = %(g)s {filtre} ORDER BY p.date_demande DESC""",
                  {"g": id_groupe, "uid": g.user["id_utilisateur"]})
    return render_template("prets/liste.html", a=acces, g_=acces.groupe, prets=prets, onglet="prets",
                           solde=services.solde_caisse(id_groupe), uid=g.user["id_utilisateur"])


@bp.route("/demander", methods=["POST"])
@login_required
def demander(id_groupe):
    acces = acces_groupe(id_groupe, ecriture=True)
    adh = one("SELECT id_adhesion FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s AND date_sortie IS NULL",
              (id_groupe, g.user["id_utilisateur"]))
    try:
        if not adh:
            raise RegleMetier("Seul un membre de la tontine peut demander un prêt.")
        montant = int(request.form.get("montant", 0))
        duree = int(request.form.get("duree_jours", 90))
        if montant < 1000 or not 7 <= duree <= 365:
            raise RegleMetier("Montant minimum 1 000 FCFA, durée entre 7 et 365 jours.")
        if one("SELECT 1 FROM pret WHERE id_adhesion = %s AND statut IN ('Demandé','En remboursement','En défaut')",
               (adh["id_adhesion"],)):
            raise RegleMetier("Vous avez déjà un prêt en cours ou en attente.")
        execute("""INSERT INTO pret (id_groupe, id_adhesion, montant, taux_interet, date_echeance)
                   VALUES (%s, %s, %s, %s, %s)""",
                (id_groupe, adh["id_adhesion"], montant, 5, date.today() + timedelta(days=duree)))
        flash("Demande de prêt envoyée au trésorier.", "ok")
    except (RegleMetier, ValueError) as e:
        flash(str(e) if isinstance(e, RegleMetier) else "Valeurs invalides.", "erreur")
    return redirect(url_for("prets.liste", id_groupe=acces.groupe["id_groupe"]))


@bp.route("/<int:id_pret>/decision", methods=["POST"])
@login_required
def decision(id_groupe, id_pret):
    acces_groupe(id_groupe, ROLES_GESTION, ecriture=True)
    accorder = request.form.get("decision") == "accorder"
    mode = request.form.get("mode_paiement", "Espèces")
    if mode not in ("Espèces", "Wave", "Orange Money", "Virement"):
        mode = "Espèces"
    try:
        services.decider_pret(id_groupe, id_pret, accorder, mode, request.form.get("reference", "").strip()[:60],
                              g.user["id_utilisateur"], motif())
        flash("Prêt accordé et décaissé." if accorder else "Prêt refusé.", "ok")
    except RegleMetier as e:
        flash(str(e), "erreur")
    return redirect(url_for("prets.liste", id_groupe=id_groupe))
