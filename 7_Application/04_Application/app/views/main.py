"""Accueil public, tableau de bord personnel (toutes mes tontines), profil, notifications, santé du service."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import analytics, db
from ..db import execute, one, query
from ..security import login_required, normaliser_email
from .auth import envoyer_verification

bp = Blueprint("main", __name__)


@bp.route("/")
def accueil():
    if g.user:
        return redirect(url_for("main.tableau_de_bord"))
    chiffres = one("""SELECT (SELECT COUNT(*) FROM groupe WHERE statut = 'Actif') AS tontines,
                             (SELECT COUNT(*) FROM utilisateur WHERE statut_compte = 'Actif') AS membres,
                             (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin
                               WHERE statut = 'Confirmée' AND sens = 'Entrée') AS volume""")
    return render_template("accueil.html", chiffres=chiffres)


@bp.route("/sante")
def sante():
    """Sonde de disponibilité (Docker HEALTHCHECK, reverse proxy, supervision)."""
    try:
        db.one("SELECT 1 AS ok")
        return {"statut": "ok"}, 200
    except Exception:
        return {"statut": "base indisponible"}, 503


@bp.route("/tableau-de-bord")
@login_required
def tableau_de_bord():
    uid = g.user["id_utilisateur"]
    groupes = query("""SELECT g.id_groupe, g.nom, g.type_groupe, g.statut, a.role_groupe, c.solde,
                              (SELECT COUNT(*) FROM adhesion x WHERE x.id_groupe = g.id_groupe AND x.date_sortie IS NULL) AS membres,
                              (SELECT MIN(d.date_echeance) FROM v_cotisation_detail d WHERE d.id_groupe = g.id_groupe
                                 AND d.id_utilisateur = %(u)s AND d.statut IN ('Attendue','Partielle','En retard')) AS prochaine
                       FROM adhesion a JOIN groupe g USING (id_groupe)
                       LEFT JOIN v_caisse_groupe c USING (id_groupe)
                       WHERE a.id_utilisateur = %(u)s AND a.date_sortie IS NULL ORDER BY g.nom""", {"u": uid})
    echeances = query("""SELECT d.*, g.nom AS groupe FROM v_cotisation_detail d JOIN groupe g USING (id_groupe)
                         WHERE d.id_utilisateur = %s AND d.statut IN ('Attendue','Partielle','En retard')
                         ORDER BY d.date_echeance LIMIT 8""", (uid,))
    penalites = query("""SELECT pe.*, d.numero_tour, g.nom AS groupe FROM penalite pe
                         JOIN v_cotisation_detail d USING (id_cotisation) JOIN groupe g ON g.id_groupe = d.id_groupe
                         WHERE d.id_utilisateur = %s AND pe.statut = 'Due'""", (uid,))
    palier = one("SELECT palier FROM v_palier_membre WHERE id_utilisateur = %s", (uid,))
    annonces = query("""SELECT an.*, g.nom AS groupe, u.prenom, u.nom FROM annonce an
                        LEFT JOIN groupe g USING (id_groupe) JOIN utilisateur u ON u.id_utilisateur = an.id_auteur
                        WHERE an.id_groupe IS NULL OR an.id_groupe IN
                              (SELECT id_groupe FROM adhesion WHERE id_utilisateur = %s AND date_sortie IS NULL)
                        ORDER BY an.date_publication DESC LIMIT 4""", (uid,))
    return render_template("tableau_de_bord.html", groupes=groupes, echeances=echeances, penalites=penalites,
                           palier=palier["palier"], annonces=annonces, synthese=analytics.synthese_utilisateur(uid))


@bp.route("/profil", methods=["GET", "POST"])
@login_required
def profil():
    u = g.user
    if request.method == "POST":
        f = request.form
        prenom, nom, commune = f.get("prenom", "").strip(), f.get("nom", "").strip(), f.get("commune", "").strip()
        email = normaliser_email(f.get("email"))
        if not prenom or not nom or not commune or not email:
            flash("Prénom, nom, commune et e-mail valides sont obligatoires.", "erreur")
            return redirect(url_for("main.profil"))
        change = email != (u["email"] or "").lower()
        if change and one("SELECT 1 FROM utilisateur WHERE lower(email) = %s AND id_utilisateur <> %s",
                          (email, u["id_utilisateur"])):
            flash("Cette adresse e-mail est déjà utilisée.", "erreur")
            return redirect(url_for("main.profil"))
        nu = execute("""UPDATE utilisateur SET prenom = %s, nom = %s, commune = %s, email = %s,
                               email_verifie_le = CASE WHEN %s THEN NULL ELSE email_verifie_le END
                        WHERE id_utilisateur = %s RETURNING *""",
                     (prenom[:80], nom[:60], commune[:80], email, change, u["id_utilisateur"]))
        if change:
            envoyer_verification(nu)
            flash("Profil mis à jour. Confirmez votre nouvelle adresse via le lien envoyé.", "ok")
        else:
            flash("Profil mis à jour.", "ok")
        return redirect(url_for("main.profil"))
    mouvements = query("""SELECT * FROM mouvement_score WHERE id_utilisateur = %s
                          ORDER BY date_mouvement DESC LIMIT 20""", (u["id_utilisateur"],))
    palier = one("SELECT palier FROM v_palier_membre WHERE id_utilisateur = %s", (u["id_utilisateur"],))
    return render_template("profil.html", mouvements=mouvements, palier=palier["palier"])


@bp.route("/profil/renvoyer-confirmation", methods=["POST"])
@login_required
def renvoyer_confirmation():
    if g.user["email"] and not g.user["email_verifie_le"]:
        envoyer_verification(g.user)
        flash("Lien de confirmation envoyé.", "ok")
    return redirect(url_for("main.profil"))


@bp.route("/notifications")
@login_required
def notifications():
    filtre = request.args.get("filtre", "")
    notifs = query("""SELECT * FROM notification WHERE id_utilisateur = %s AND (%s = '' OR NOT est_lue)
                      ORDER BY date_envoi DESC LIMIT 100""", (g.user["id_utilisateur"], filtre))
    return render_template("notifications.html", notifs=notifs, filtre=filtre)


@bp.route("/notifications/lire", methods=["POST"])
@login_required
def tout_lire():
    execute("UPDATE notification SET est_lue = TRUE WHERE id_utilisateur = %s AND NOT est_lue",
            (g.user["id_utilisateur"],))
    return redirect(url_for("main.notifications"))
