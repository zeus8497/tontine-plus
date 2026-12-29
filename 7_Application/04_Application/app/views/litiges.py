"""Litiges : ouverture, médiation par l'admin de la tontine, escalade au super admin."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import services
from ..db import one, query, transaction
from ..security import ROLES_ADMIN, acces_groupe, est_super_admin, login_required, motif

bp = Blueprint("litiges", __name__, url_prefix="/tontines/<int:id_groupe>/litiges")

TYPES = ("Paiement non reconnu", "Montant erroné", "Ordre de passage", "Pénalité contestée", "Prêt", "Autre")


@bp.route("/")
@login_required
def liste(id_groupe):
    acces = acces_groupe(id_groupe)
    filtre = "" if acces.admin else "AND l.id_ouvreur = %(uid)s"
    litiges = query(f"""SELECT l.*, u.prenom, u.nom FROM litige l JOIN utilisateur u ON u.id_utilisateur = l.id_ouvreur
                        WHERE l.id_groupe = %(g)s {filtre} ORDER BY l.date_ouverture DESC""",
                    {"g": id_groupe, "uid": g.user["id_utilisateur"]})
    transactions = query("""SELECT id_transaction, mode_paiement, montant, date_heure FROM transaction_fin
                            WHERE id_groupe = %s AND id_utilisateur = %s ORDER BY date_heure DESC LIMIT 30""",
                         (id_groupe, g.user["id_utilisateur"]))
    return render_template("litiges/liste.html", a=acces, g_=acces.groupe, litiges=litiges, types=TYPES, onglet="litiges",
                           transactions=transactions)


@bp.route("/ouvrir", methods=["POST"])
@login_required
def ouvrir(id_groupe):
    acces_groupe(id_groupe)               # tout membre peut ouvrir un litige, même si la tontine est suspendue
    type_litige = request.form.get("type_litige")
    description = request.form.get("description", "").strip()
    id_tx = request.form.get("id_transaction", type=int)
    if type_litige not in TYPES or len(description) < 10:
        flash("Type obligatoire et description d'au moins 10 caractères.", "erreur")
        return redirect(url_for("litiges.liste", id_groupe=id_groupe))
    if id_tx and not one("SELECT 1 FROM transaction_fin WHERE id_transaction = %s AND id_groupe = %s",
                         (id_tx, id_groupe)):
        abort(400)
    with transaction() as cur:
        cur.execute("""INSERT INTO litige (id_groupe, id_ouvreur, id_transaction, type_litige, description)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (id_groupe, g.user["id_utilisateur"], id_tx, type_litige, description[:4000]))
        services.notifier_gestionnaires(cur, id_groupe, "Litige", f"Nouveau litige : {type_litige}.")
    flash("Litige ouvert. L'admin de la tontine va le traiter ; sans réponse sous 7 jours il est escaladé.", "ok")
    return redirect(url_for("litiges.liste", id_groupe=id_groupe))


@bp.route("/<int:id_litige>/traiter", methods=["POST"])
@login_required
def traiter(id_groupe, id_litige):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    l = one("SELECT * FROM litige WHERE id_litige = %s AND id_groupe = %s", (id_litige, id_groupe))
    if not l or l["statut"] in ("Résolu", "Rejeté"):
        abort(404)
    if l["statut"] == "Escaladé" and not est_super_admin():
        flash("Ce litige est escaladé : seul le super admin peut le trancher.", "erreur")
        return redirect(url_for("litiges.liste", id_groupe=id_groupe))
    if l["id_ouvreur"] == g.user["id_utilisateur"] and not acces.intervention:
        flash("Vous ne pouvez pas arbitrer votre propre litige : escaladez-le.", "erreur")
        return redirect(url_for("litiges.liste", id_groupe=id_groupe))
    action = request.form.get("action")
    decision = request.form.get("decision", "").strip()
    with transaction(motif()) as cur:
        if action == "mediation":
            cur.execute("UPDATE litige SET statut = 'En médiation', id_mediateur = %s WHERE id_litige = %s",
                        (g.user["id_utilisateur"], id_litige))
        elif action in ("resoudre", "rejeter") and len(decision) >= 5:
            cur.execute("""UPDATE litige SET statut = %s, decision = %s, date_cloture = now(),
                                  id_mediateur = COALESCE(id_mediateur, %s) WHERE id_litige = %s""",
                        ("Résolu" if action == "resoudre" else "Rejeté", decision[:4000], g.user["id_utilisateur"],
                         id_litige))
            services.notifier(cur, l["id_ouvreur"], "Litige", f"Votre litige est clos : {decision[:200]}")
        else:
            flash("Action invalide ou décision manquante.", "erreur")
            return redirect(url_for("litiges.liste", id_groupe=id_groupe))
    flash("Litige mis à jour.", "ok")
    return redirect(url_for("litiges.liste", id_groupe=id_groupe))


@bp.route("/<int:id_litige>/escalader", methods=["POST"])
@login_required
def escalader(id_groupe, id_litige):
    acces_groupe(id_groupe)
    l = one("SELECT * FROM litige WHERE id_litige = %s AND id_groupe = %s", (id_litige, id_groupe))
    if not l or l["statut"] not in ("Ouvert", "En médiation"):
        abort(404)
    if l["id_ouvreur"] != g.user["id_utilisateur"] and acces_groupe(id_groupe).role not in ROLES_ADMIN:
        abort(403)
    with transaction() as cur:
        cur.execute("UPDATE litige SET statut = 'Escaladé' WHERE id_litige = %s", (id_litige,))
        services.notifier_super_admins(cur, "Litige", f"Litige n°{id_litige} escaladé.")
    flash("Litige escaladé au super admin.", "ok")
    return redirect(url_for("litiges.liste", id_groupe=id_groupe))
