"""Console du super admin : pilotage de toute la plateforme et intervention sur toutes les tontines.

Toute action modifiant des données exige un motif, enregistré dans le journal d'audit (RG18).
"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import analytics, mail, services
from ..db import execute, one, query, transaction
from ..security import SUPER_ADMIN, journaliser, super_admin_required
from .groupes import _csv

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _motif_obligatoire():
    motif = (request.form.get("motif_intervention") or "").strip()
    if len(motif) < 10:
        flash("Un motif d'au moins 10 caractères est obligatoire.", "erreur")
        return None
    g.motif = motif
    return motif


def _tracer(table, id_ligne, motif, detail):
    execute("""INSERT INTO journal_audit (id_utilisateur, action, table_cible, id_ligne, motif, nouvelle_valeur)
               VALUES (%s, 'INTERVENTION', %s, %s, %s, jsonb_build_object('action', %s::text))""",
            (g.user["id_utilisateur"], table, id_ligne, motif, detail))


def _retour_sur(defaut):
    r = request.referrer
    return redirect(r if r and r.startswith(request.host_url) else defaut)


@bp.route("/")
@super_admin_required
def index():
    tontines = analytics.sante_tontines()
    return render_template("admin/index.html", onglet="pilotage", k=analytics.kpis_plateforme(),
                           ch=analytics.graphiques_plateforme(), a_risque=[t for t in tontines if t["sante"] < 70][:6],
                           top=sorted(tontines, key=lambda t: -float(t["volume"]))[:6])


@bp.route("/tontines")
@super_admin_required
def tontines():
    q, statut = request.args.get("q", "").strip(), request.args.get("statut", "")
    return render_template("admin/tontines.html", onglet="tontines", tontines=analytics.sante_tontines(q, statut),
                           q=q, statut=statut)


@bp.route("/tontines/<int:id_groupe>/statut", methods=["POST"])
@super_admin_required
def statut_groupe(id_groupe):
    statut = request.form.get("statut")
    motif = _motif_obligatoire()
    if motif and statut in ("Actif", "Suspendu", "Dissous"):
        with transaction(motif) as cur:
            cur.execute("UPDATE groupe SET statut = %s WHERE id_groupe = %s RETURNING nom", (statut, id_groupe))
            if not cur.fetchone():
                abort(404)
            services.notifier_gestionnaires(cur, id_groupe, "Système", f"Le super admin a passé la tontine en « {statut} » : {motif}")
        _tracer("groupe", id_groupe, motif, f"statut -> {statut}")
        flash(f"Tontine passée en « {statut} ».", "ok")
    return _retour_sur(url_for("admin.tontines"))


@bp.route("/tontines/<int:id_groupe>/admin", methods=["POST"])
@super_admin_required
def nommer_admin(id_groupe):
    """Nomme un admin de tontine (ex. admin injoignable ou défaillant)."""
    motif = _motif_obligatoire()
    id_adhesion = request.form.get("id_adhesion", type=int)
    if motif:
        r = execute("""UPDATE adhesion SET role_groupe = 'Admin' WHERE id_adhesion = %s AND id_groupe = %s
                       AND date_sortie IS NULL RETURNING id_utilisateur""", (id_adhesion, id_groupe), motif=motif)
        if r:
            _tracer("adhesion", id_adhesion, motif, "nomination admin")
            flash("Admin nommé.", "ok")
        else:
            flash("Membre introuvable.", "erreur")
    return redirect(url_for("membres.liste", id_groupe=id_groupe))


@bp.route("/utilisateurs")
@super_admin_required
def utilisateurs():
    q, statut = request.args.get("q", "").strip(), request.args.get("statut", "")
    users = query("""SELECT u.*, v.palier,
                            (SELECT COUNT(*) FROM adhesion a WHERE a.id_utilisateur = u.id_utilisateur AND a.date_sortie IS NULL) AS tontines
                     FROM utilisateur u JOIN v_palier_membre v USING (id_utilisateur)
                     WHERE (%(q)s = '' OR u.telephone ILIKE '%%' || %(q)s || '%%' OR u.email ILIKE '%%' || %(q)s || '%%'
                            OR (u.prenom || ' ' || u.nom) ILIKE '%%' || %(q)s || '%%')
                       AND (%(s)s = '' OR u.statut_compte = %(s)s)
                     ORDER BY u.date_inscription DESC LIMIT 300""", {"q": q, "s": statut})
    return render_template("admin/utilisateurs.html", onglet="utilisateurs", users=users, q=q, statut=statut)


@bp.route("/utilisateurs/<int:uid>/action", methods=["POST"])
@super_admin_required
def action_utilisateur(uid):
    action = request.form.get("action")
    motif = _motif_obligatoire()
    cible = one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (uid,))
    if not cible:
        abort(404)
    if motif:
        if cible["role_plateforme"] == SUPER_ADMIN and action == "suspendre":
            flash("Un super admin ne peut pas être suspendu depuis la console.", "erreur")
        elif action in ("suspendre", "reactiver", "deverrouiller", "reinitialiser_2fa", "activer"):
            sql = {"suspendre": "statut_compte = 'Suspendu'",
                   "reactiver": "statut_compte = 'Actif'",
                   "activer": "statut_compte = 'Actif', email_verifie_le = COALESCE(email_verifie_le, now())",
                   "deverrouiller": "tentatives_echec = 0, verrouille_jusqua = NULL",
                   "reinitialiser_2fa": "totp_secret = NULL"}[action]
            execute(f"UPDATE utilisateur SET {sql} WHERE id_utilisateur = %s", (uid,), motif=motif)
            _tracer("utilisateur", uid, motif, action)
            flash("Action effectuée.", "ok")
        else:
            abort(400)
    return _retour_sur(url_for("admin.utilisateurs"))


@bp.route("/transactions/<int:id_transaction>/corriger", methods=["POST"])
@super_admin_required
def corriger_transaction(id_transaction):
    """RG10 : une transaction confirmée n'est jamais modifiée ; on passe une écriture inverse."""
    motif = _motif_obligatoire()
    t = one("SELECT * FROM transaction_fin WHERE id_transaction = %s", (id_transaction,))
    if not t:
        abort(404)
    if motif:
        if t["statut"] != "Confirmée" or t["id_transaction_corrigee"] or \
                one("SELECT 1 FROM transaction_fin WHERE id_transaction_corrigee = %s", (id_transaction,)):
            flash("Seule une transaction confirmée, non encore corrigée, peut être contrepassée.", "erreur")
        else:
            with transaction(motif) as cur:
                cur.execute("""INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_transaction_corrigee, sens,
                                                            mode_paiement, reference_operateur, montant, statut)
                               VALUES (%s, %s, %s, %s, 'Virement', %s, %s, 'Confirmée')""",
                            (t["id_groupe"], t["id_utilisateur"], id_transaction,
                             "Sortie" if t["sens"] == "Entrée" else "Entrée", f"CORR-{id_transaction}", t["montant"]))
                if t["id_cotisation"] and t["sens"] == "Entrée":
                    cur.execute("""UPDATE cotisation c SET montant_paye = GREATEST(0, montant_paye - %s),
                                          statut = CASE WHEN t.date_echeance < CURRENT_DATE THEN 'En retard'
                                                        WHEN montant_paye - %s > 0 THEN 'Partielle' ELSE 'Attendue' END,
                                          date_paiement = CASE WHEN montant_paye - %s > 0 THEN date_paiement END
                                   FROM tour t WHERE t.id_tour = c.id_tour AND c.id_cotisation = %s""",
                                (t["montant"], t["montant"], t["montant"], t["id_cotisation"]))
                services.notifier(cur, t["id_utilisateur"], "Système",
                                  f"Une transaction de {t['montant']} FCFA a été contrepassée par le support : {motif}")
            _tracer("transaction_fin", id_transaction, motif, "contrepassation")
            flash("Écriture de correction enregistrée.", "ok")
    return _retour_sur(url_for("admin.index"))


@bp.route("/litiges")
@super_admin_required
def litiges():
    rows = query("""SELECT l.*, g.nom AS groupe, u.prenom, u.nom FROM litige l JOIN groupe g USING (id_groupe)
                    JOIN utilisateur u ON u.id_utilisateur = l.id_ouvreur
                    WHERE l.statut NOT IN ('Résolu','Rejeté')
                    ORDER BY (l.statut = 'Escaladé') DESC, l.date_ouverture""")
    return render_template("admin/litiges.html", onglet="litiges", litiges=rows)


@bp.route("/annonces", methods=["GET", "POST"])
@super_admin_required
def annonces():
    """Annonce à toute la plateforme (notification à chaque compte actif, e-mail en option)."""
    if request.method == "POST":
        titre, contenu = request.form.get("titre", "").strip(), request.form.get("contenu", "").strip()
        if len(titre) < 3 or len(contenu) < 5:
            flash("Titre et message obligatoires.", "erreur")
            return redirect(url_for("admin.annonces"))
        with transaction() as cur:
            cur.execute("INSERT INTO annonce (id_groupe, id_auteur, titre, contenu) VALUES (NULL, %s, %s, %s)",
                        (g.user["id_utilisateur"], titre[:120], contenu[:4000]))
            cur.execute("""INSERT INTO notification (id_utilisateur, type_notif, canal, message)
                           SELECT id_utilisateur, 'Annonce', 'App', %s FROM utilisateur WHERE statut_compte = 'Actif'""",
                        (f"Tontine+ : {titre}"[:500],))
            nb = cur.rowcount
        envoyes = 0
        if request.form.get("email"):
            for u in query("SELECT id_utilisateur, email, prenom FROM utilisateur WHERE statut_compte = 'Actif' AND email IS NOT NULL"):
                envoyes += mail.envoyer(u["email"], f"Tontine+ : {titre}", "annonce", u["id_utilisateur"],
                                        prenom=u["prenom"], titre=titre, contenu=contenu, groupe="Tontine+")
        journaliser("INSERT", "annonce", None, f"annonce plateforme : {titre}")
        flash(f"Annonce publiée auprès de {nb} utilisateur(s)" + (f", {envoyes} e-mail(s)." if request.form.get("email") else "."), "ok")
        return redirect(url_for("admin.annonces"))
    rows = query("""SELECT an.*, u.prenom, u.nom FROM annonce an JOIN utilisateur u ON u.id_utilisateur = an.id_auteur
                    WHERE an.id_groupe IS NULL ORDER BY an.date_publication DESC""")
    return render_template("admin/annonces.html", onglet="annonces", annonces=rows)


@bp.route("/emails")
@super_admin_required
def emails():
    statut = request.args.get("statut", "")
    rows = query("""SELECT * FROM email_envoye WHERE (%s = '' OR statut = %s)
                    ORDER BY id_email DESC LIMIT 200""", (statut, statut))
    stats = one("""SELECT COUNT(*) FILTER (WHERE statut = 'Envoyé') AS ok, COUNT(*) FILTER (WHERE statut = 'Échec') AS ko
                   FROM email_envoye WHERE date_envoi >= now() - INTERVAL '30 days'""")
    return render_template("admin/emails.html", onglet="emails", rows=rows, statut=statut, stats=stats)


@bp.route("/export/<quoi>.csv")
@super_admin_required
def exporter(quoi):
    if quoi == "tontines":
        rows = [(t["id_groupe"], t["nom"], t["type_groupe"], t["statut"], t["membres"], int(t["solde"]), int(t["volume"]),
                 t["ponctualite"] or "", t["recouvrement"] or "", t["retards"], t["litiges"], t["sante"])
                for t in analytics.sante_tontines()]
        ent = ["N°", "Tontine", "Type", "Statut", "Membres", "Caisse", "Volume encaissé", "Ponctualité %",
               "Recouvrement %", "Retards", "Litiges ouverts", "Indice de santé"]
    elif quoi == "utilisateurs":
        rows = [list(r.values()) for r in query(
            """SELECT u.id_utilisateur, u.prenom, u.nom, u.telephone, u.email, u.commune, u.role_plateforme,
                      u.statut_compte, u.score_fiabilite, u.date_inscription FROM utilisateur u ORDER BY u.id_utilisateur""")]
        ent = ["N°", "Prénom", "Nom", "Téléphone", "E-mail", "Commune", "Rôle", "Statut", "Score", "Inscription"]
    else:
        abort(404)
    journaliser("EXPORT", quoi, None, "export plateforme")
    return _csv(f"tontineplus-{quoi}-{date.today().isoformat()}.csv", ent, rows)


@bp.route("/audit")
@super_admin_required
def audit():
    f = {k: request.args.get(k, "").strip() for k in ("table", "action", "uid")}
    page = max(1, request.args.get("page", 1, type=int))
    rows = query("""SELECT j.*, u.prenom, u.nom FROM journal_audit j LEFT JOIN utilisateur u USING (id_utilisateur)
                    WHERE (%(table)s = '' OR j.table_cible = %(table)s)
                      AND (%(action)s = '' OR j.action = %(action)s)
                      AND (%(uid)s = '' OR j.id_utilisateur::text = %(uid)s)
                    ORDER BY j.id_audit DESC LIMIT 50 OFFSET %(off)s""", {**f, "off": (page - 1) * 50})
    return render_template("admin/audit.html", onglet="audit", rows=rows, f=f, page=page)


@bp.route("/taches", methods=["POST"])
@super_admin_required
def taches():
    bilan = services.taches_quotidiennes()
    flash("Tâches exécutées : " + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in bilan.items()), "ok")
    return redirect(url_for("admin.index"))
