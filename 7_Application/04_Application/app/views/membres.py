"""Participants d'une tontine : CRUD complet.

Créer   : ajouter un inscrit, ou inviter une nouvelle personne par e-mail (compte « En attente »), import CSV.
Lire    : liste filtrable avec indicateurs, fiche détaillée du participant (KPIs, graphique, historique).
Modifier: rôle ; identité et e-mail tant que l'invitation n'est pas acceptée ; renvoi de l'invitation.
Retirer : sortie datée (l'historique financier est conservé) ; réintégration possible.
"""
import csv
import io
import secrets

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .. import analytics, mail, services
from ..db import execute, one, query, transaction
from ..security import (ROLES_ADMIN, acces_groupe, journaliser, login_required, motif, normaliser_email,
                        normaliser_telephone)
from .auth import envoyer_invitation

bp = Blueprint("membres", __name__, url_prefix="/tontines/<int:id_groupe>/membres")

ROLES = ("Admin", "Trésorier", "Secrétaire", "Membre")
MAX_IMPORT = 200


def _adhesion(id_groupe, id_adhesion, active=True):
    a = one(f"""SELECT a.*, u.prenom, u.nom, u.telephone, u.email, u.commune, u.statut_compte, u.score_fiabilite,
                       u.email_verifie_le, u.date_inscription, v.palier
                FROM adhesion a JOIN utilisateur u USING (id_utilisateur) JOIN v_palier_membre v USING (id_utilisateur)
                WHERE a.id_adhesion = %s AND a.id_groupe = %s {'AND a.date_sortie IS NULL' if active else ''}""",
            (id_adhesion, id_groupe))
    if not a:
        abort(404)
    return a


def _nb_admins(id_groupe):
    return one("SELECT COUNT(*) AS n FROM adhesion WHERE id_groupe = %s AND role_groupe = 'Admin' "
               "AND date_sortie IS NULL", (id_groupe,))["n"]


def ajouter_participant(groupe, tel_brut, email_brut, prenom, nom, commune, role):
    """Ajoute un participant. Retourne (succès, message)."""
    tel = normaliser_telephone(tel_brut)
    email = normaliser_email(email_brut) if (email_brut or "").strip() else None
    if role not in ROLES:
        return False, "Rôle invalide."
    if not tel:
        return False, f"Téléphone invalide : {tel_brut or '(vide)'}."
    if (email_brut or "").strip() and not email:
        return False, f"E-mail invalide : {email_brut}."
    u = one("SELECT * FROM utilisateur WHERE telephone = %s", (tel,))
    if not u and email:
        u = one("SELECT * FROM utilisateur WHERE lower(email) = %s", (email,))
    auteur = f"{g.user['prenom']} {g.user['nom']}"
    nouveau = False
    if u:
        if u["statut_compte"] in ("Suspendu", "Fermé"):
            return False, f"Le compte {tel} est suspendu : contactez le support."
        if one("SELECT 1 FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s AND date_sortie IS NULL",
               (groupe["id_groupe"], u["id_utilisateur"])):
            return False, f"{u['prenom']} {u['nom']} est déjà membre."
    else:
        if not (prenom or "").strip() or not (nom or "").strip() or not email:
            return False, (f"{tel} n'a pas encore de compte : indiquez prénom, nom et e-mail pour l'inviter.")
        u = execute("""INSERT INTO utilisateur (nom, prenom, telephone, email, commune, mot_de_passe_hash, statut_compte)
                       VALUES (%s, %s, %s, %s, %s, %s, 'En attente') RETURNING *""",
                    (nom.strip()[:60], prenom.strip()[:80], tel, email, (commune or "").strip()[:80] or "Non renseignée",
                     generate_password_hash(secrets.token_urlsafe(32))))
        nouveau = True
    with transaction(motif()) as cur:
        cur.execute("INSERT INTO adhesion (id_utilisateur, id_groupe, role_groupe) VALUES (%s, %s, %s)",
                    (u["id_utilisateur"], groupe["id_groupe"], role))
        services.notifier(cur, u["id_utilisateur"], "Système",
                          f"{auteur} vous a ajouté(e) à « {groupe['nom']} » ({role}).")
    if nouveau or u["statut_compte"] == "En attente":
        envoye = envoyer_invitation(u, groupe["nom"], auteur)
        return True, f"Invitation envoyée à {u['prenom']} {u['nom']}" + ("" if envoye else " (échec de l'e-mail, renvoyez-la)") + "."
    if u["email"]:
        mail.envoyer(u["email"], f"Vous avez rejoint « {groupe['nom']} »", "ajout", u["id_utilisateur"],
                     prenom=u["prenom"], groupe=groupe["nom"], auteur=auteur, role=role,
                     lien=current_app.config["PUBLIC_BASE_URL"] + url_for("groupes.voir", id_groupe=groupe["id_groupe"]))
    return True, f"{u['prenom']} {u['nom']} ajouté(e) comme {role}."


# ---------------------------------------------------------------- lire
@bp.route("/")
@login_required
def liste(id_groupe):
    acces = acces_groupe(id_groupe)
    q = request.args.get("q", "").strip().lower()
    role = request.args.get("role", "")
    vue = request.args.get("vue", "actifs")
    if vue == "anciens":
        membres = query("""SELECT a.*, u.prenom, u.nom, u.telephone, u.email FROM adhesion a JOIN utilisateur u USING (id_utilisateur)
                           WHERE a.id_groupe = %s AND a.date_sortie IS NOT NULL
                             AND NOT EXISTS (SELECT 1 FROM adhesion x WHERE x.id_groupe = a.id_groupe
                                             AND x.id_utilisateur = a.id_utilisateur AND x.date_sortie IS NULL)
                           ORDER BY a.date_sortie DESC""", (id_groupe,))
    else:
        membres = analytics.classement_membres(id_groupe)
    if q:
        membres = [m for m in membres if q in f"{m['prenom']} {m['nom']} {m['telephone']} {m['email'] or ''}".lower()]
    if role:
        membres = [m for m in membres if m["role_groupe"] == role]
    compte = one("""SELECT COUNT(*) FILTER (WHERE a.date_sortie IS NULL) AS actifs,
                           COUNT(*) FILTER (WHERE a.date_sortie IS NULL AND u.statut_compte = 'En attente') AS invites
                    FROM adhesion a JOIN utilisateur u USING (id_utilisateur) WHERE a.id_groupe = %s""", (id_groupe,))
    return render_template("membres/liste.html", a=acces, g_=acces.groupe, onglet="membres", membres=membres, q=q,
                           role=role, vue=vue, roles=ROLES, compte=compte)


@bp.route("/<int:id_adhesion>")
@login_required
def fiche(id_groupe, id_adhesion):
    acces = acces_groupe(id_groupe)
    m = _adhesion(id_groupe, id_adhesion, active=False)
    # Un membre simple ne voit que sa propre fiche ; les gestionnaires voient toutes les fiches
    if not (acces.gestion or acces.role == "Secrétaire" or m["id_utilisateur"] == g.user["id_utilisateur"]):
        abort(403)
    cotisations = query("""SELECT d.*, cy.libelle FROM v_cotisation_detail d JOIN cycle cy USING (id_cycle)
                           WHERE d.id_groupe = %s AND d.id_utilisateur = %s
                           ORDER BY d.date_echeance DESC LIMIT 24""", (id_groupe, m["id_utilisateur"]))
    transactions = query("""SELECT * FROM transaction_fin WHERE id_groupe = %s AND id_utilisateur = %s
                            ORDER BY date_heure DESC LIMIT 15""", (id_groupe, m["id_utilisateur"]))
    prets = query("""SELECT p.*, p.montant * (1 + p.taux_interet / 100) AS total_du FROM pret p
                     WHERE p.id_groupe = %s AND p.id_adhesion IN
                           (SELECT id_adhesion FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s)
                     ORDER BY p.date_demande DESC""", (id_groupe, id_groupe, m["id_utilisateur"]))
    return render_template("membres/fiche.html", a=acces, g_=acces.groupe, onglet="membres", mb=m, roles=ROLES,
                           k=analytics.fiche_membre(id_groupe, m["id_utilisateur"]), cotisations=cotisations,
                           transactions=transactions, prets=prets)


# ---------------------------------------------------------------- créer
@bp.route("/", methods=["POST"])
@login_required
def ajouter(id_groupe):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    f = request.form
    ok, msg = ajouter_participant(acces.groupe, f.get("telephone"), f.get("email"), f.get("prenom"), f.get("nom"),
                                  f.get("commune"), f.get("role_groupe", "Membre"))
    flash(msg, "ok" if ok else "erreur")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))


@bp.route("/importer", methods=["POST"])
@login_required
def importer(id_groupe):
    """Import CSV (séparateur ; ou ,) : prenom, nom, telephone, email, role."""
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    fichier = request.files.get("fichier")
    if not fichier or not fichier.filename.lower().endswith(".csv"):
        flash("Choisissez un fichier .csv.", "erreur")
        return redirect(url_for("membres.liste", id_groupe=id_groupe))
    try:
        contenu = fichier.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("Le fichier doit être encodé en UTF-8.", "erreur")
        return redirect(url_for("membres.liste", id_groupe=id_groupe))
    sep = ";" if contenu.count(";") >= contenu.count(",") else ","
    lignes = list(csv.DictReader(io.StringIO(contenu), delimiter=sep))
    if len(lignes) > MAX_IMPORT:
        flash(f"{MAX_IMPORT} lignes maximum par import.", "erreur")
        return redirect(url_for("membres.liste", id_groupe=id_groupe))
    ok_n, erreurs = 0, []
    for i, l in enumerate(lignes, start=2):
        l = {(k or "").strip().lower(): (v or "").strip() for k, v in l.items()}
        role = (l.get("role") or "Membre").capitalize()
        role = "Trésorier" if role.startswith("Tr") else role
        ok, msg = ajouter_participant(acces.groupe, l.get("telephone"), l.get("email"), l.get("prenom"),
                                      l.get("nom"), l.get("commune"), role)
        if ok:
            ok_n += 1
        else:
            erreurs.append(f"ligne {i} : {msg}")
    journaliser("INSERT", "adhesion", id_groupe, f"import CSV : {ok_n} ajout(s), {len(erreurs)} erreur(s)", motif())
    flash(f"Import terminé : {ok_n} participant(s) ajouté(s).", "ok")
    for e in erreurs[:8]:
        flash(e, "erreur")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))


# ---------------------------------------------------------------- modifier
@bp.route("/<int:id_adhesion>/modifier", methods=["GET", "POST"])
@login_required
def modifier(id_groupe, id_adhesion):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=request.method == "POST")
    m = _adhesion(id_groupe, id_adhesion)
    if request.method == "POST":
        f = request.form
        role = f.get("role_groupe")
        if role not in ROLES:
            abort(400)
        if m["role_groupe"] == "Admin" and role != "Admin" and _nb_admins(id_groupe) <= 1:
            flash("La tontine doit garder au moins un admin (RG2).", "erreur")
            return redirect(url_for("membres.modifier", id_groupe=id_groupe, id_adhesion=id_adhesion))
        execute("UPDATE adhesion SET role_groupe = %s WHERE id_adhesion = %s", (role, id_adhesion), motif=motif())
        # Identité modifiable seulement tant que la personne n'a pas activé son compte
        if m["statut_compte"] == "En attente":
            tel = normaliser_telephone(f.get("telephone"))
            email = normaliser_email(f.get("email"))
            if not tel or not email or not f.get("prenom", "").strip() or not f.get("nom", "").strip():
                flash("Prénom, nom, téléphone et e-mail valides obligatoires.", "erreur")
                return redirect(url_for("membres.modifier", id_groupe=id_groupe, id_adhesion=id_adhesion))
            if one("SELECT 1 FROM utilisateur WHERE (telephone = %s OR lower(email) = %s) AND id_utilisateur <> %s",
                   (tel, email, m["id_utilisateur"])):
                flash("Ce téléphone ou cet e-mail appartient déjà à un autre compte.", "erreur")
                return redirect(url_for("membres.modifier", id_groupe=id_groupe, id_adhesion=id_adhesion))
            execute("UPDATE utilisateur SET prenom = %s, nom = %s, telephone = %s, email = %s WHERE id_utilisateur = %s",
                    (f["prenom"].strip()[:80], f["nom"].strip()[:60], tel, email, m["id_utilisateur"]), motif=motif())
        journaliser("UPDATE", "adhesion", id_adhesion, f"rôle {m['role_groupe']} -> {role}", motif())
        flash("Participant mis à jour.", "ok")
        return redirect(url_for("membres.fiche", id_groupe=id_groupe, id_adhesion=id_adhesion))
    return render_template("membres/modifier.html", a=acces, g_=acces.groupe, onglet="membres", mb=m, roles=ROLES)


@bp.route("/<int:id_adhesion>/role", methods=["POST"])
@login_required
def changer_role(id_groupe, id_adhesion):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    m = _adhesion(id_groupe, id_adhesion)
    role = request.form.get("role_groupe")
    if role not in ROLES:
        abort(400)
    if m["role_groupe"] == "Admin" and role != "Admin" and _nb_admins(id_groupe) <= 1:
        flash("La tontine doit garder au moins un admin (RG2).", "erreur")
    else:
        execute("UPDATE adhesion SET role_groupe = %s WHERE id_adhesion = %s", (role, id_adhesion), motif=motif())
        journaliser("UPDATE", "adhesion", id_adhesion, f"rôle {m['role_groupe']} -> {role}", motif())
        flash(f"{m['prenom']} {m['nom']} est maintenant {role}.", "ok")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))


@bp.route("/<int:id_adhesion>/inviter", methods=["POST"])
@login_required
def renvoyer_invitation(id_groupe, id_adhesion):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    m = _adhesion(id_groupe, id_adhesion)
    if m["statut_compte"] != "En attente" or not m["email"]:
        flash("Ce participant a déjà activé son compte.", "erreur")
    else:
        u = one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (m["id_utilisateur"],))
        ok = envoyer_invitation(u, acces.groupe["nom"], f"{g.user['prenom']} {g.user['nom']}")
        flash("Invitation renvoyée." if ok else "L'e-mail n'a pas pu être envoyé.", "ok" if ok else "erreur")
    return redirect(url_for("membres.fiche", id_groupe=id_groupe, id_adhesion=id_adhesion))


# ---------------------------------------------------------------- retirer / réintégrer
@bp.route("/<int:id_adhesion>/retirer", methods=["POST"])
@login_required
def retirer(id_groupe, id_adhesion):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    m = _adhesion(id_groupe, id_adhesion)
    en_cours = one("""SELECT 1 FROM participation p JOIN cycle c USING (id_cycle)
                      WHERE p.id_adhesion = %s AND c.statut IN ('Ouvert','En cours')""", (id_adhesion,))
    pret = one("SELECT 1 FROM pret WHERE id_adhesion = %s AND statut IN ('Demandé','En remboursement','En défaut')",
               (id_adhesion,))
    if en_cours:
        flash("Ce membre participe à un cycle en cours : il ne peut pas être retiré avant la fin du cycle.", "erreur")
    elif pret:
        flash("Ce membre a un prêt en cours : il doit être soldé avant son retrait.", "erreur")
    elif m["role_groupe"] == "Admin" and _nb_admins(id_groupe) <= 1:
        flash("Impossible de retirer le dernier admin (RG2).", "erreur")
    else:
        execute("UPDATE adhesion SET date_sortie = CURRENT_DATE WHERE id_adhesion = %s", (id_adhesion,), motif=motif())
        journaliser("DELETE", "adhesion", id_adhesion, "retrait du participant", motif())
        flash(f"{m['prenom']} {m['nom']} a été retiré(e). Son historique est conservé.", "ok")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))


@bp.route("/<int:id_adhesion>/reintegrer", methods=["POST"])
@login_required
def reintegrer(id_groupe, id_adhesion):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    m = _adhesion(id_groupe, id_adhesion, active=False)
    if m["statut_compte"] in ("Suspendu", "Fermé"):
        flash("Ce compte est suspendu.", "erreur")
    elif one("SELECT 1 FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s AND date_sortie IS NULL",
             (id_groupe, m["id_utilisateur"])):
        flash("Cette personne est déjà membre.", "erreur")
    else:
        execute("INSERT INTO adhesion (id_utilisateur, id_groupe, role_groupe) VALUES (%s, %s, 'Membre')",
                (m["id_utilisateur"], id_groupe), motif=motif())
        journaliser("INSERT", "adhesion", id_adhesion, "réintégration", motif())
        flash(f"{m['prenom']} {m['nom']} a été réintégré(e).", "ok")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))
