"""Tontines : création, paramètres, vue d'ensemble analytique, cycles, tours, cotisations, versements,
finances et exports, annonces, relances groupées."""
import csv
import io
from datetime import date

from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for

from .. import analytics, mail, services
from ..db import execute, one, query, transaction
from ..security import ROLES_ADMIN, ROLES_GESTION, acces_groupe, journaliser, login_required, motif
from ..services import RegleMetier

bp = Blueprint("groupes", __name__, url_prefix="/tontines")

TYPES = ("Tontine", "Association", "Mutuelle", "Dahira", "Groupe d'épargne")
ROLES = ("Admin", "Trésorier", "Secrétaire", "Membre")
FREQUENCES = ("Hebdomadaire", "Bimensuelle", "Mensuelle")
MODES = ("Tirage au sort", "Ordre fixe", "Enchère", "Besoin urgent validé")


def _entier(nom, mini=None, maxi=None):
    try:
        v = int(request.form.get(nom, ""))
    except ValueError:
        raise RegleMetier(f"Valeur numérique invalide : {nom}.")
    if (mini is not None and v < mini) or (maxi is not None and v > maxi):
        raise RegleMetier(f"Valeur hors limites : {nom}.")
    return v


def _retour(id_groupe, page="groupes.voir"):
    return redirect(url_for(page, id_groupe=id_groupe))


def _ctx(acces, onglet, **kw):
    return dict(a=acces, g_=acces.groupe, onglet=onglet, **kw)


@bp.route("/")
@login_required
def liste():
    groupes = query("""SELECT g.*, a.role_groupe, c.solde,
                              (SELECT COUNT(*) FROM adhesion x WHERE x.id_groupe = g.id_groupe AND x.date_sortie IS NULL) AS membres
                       FROM adhesion a JOIN groupe g USING (id_groupe) LEFT JOIN v_caisse_groupe c USING (id_groupe)
                       WHERE a.id_utilisateur = %s AND a.date_sortie IS NULL ORDER BY g.nom""", (g.user["id_utilisateur"],))
    return render_template("groupes/liste.html", groupes=groupes)


@bp.route("/nouvelle", methods=["GET", "POST"])
@login_required
def nouvelle():
    if request.method == "POST":
        nom = request.form.get("nom", "").strip()
        type_groupe = request.form.get("type_groupe")
        if not nom or type_groupe not in TYPES:
            flash("Nom et type de tontine obligatoires.", "erreur")
            return render_template("groupes/nouvelle.html", types=TYPES), 400
        with transaction() as cur:
            cur.execute("""INSERT INTO groupe (nom, type_groupe, description, id_createur)
                           VALUES (%s, %s, %s, %s) RETURNING id_groupe""",
                        (nom[:100], type_groupe, request.form.get("description", "")[:2000], g.user["id_utilisateur"]))
            gid = cur.fetchone()["id_groupe"]
            # RG2 : le créateur devient l'admin de la tontine
            cur.execute("INSERT INTO adhesion (id_utilisateur, id_groupe, role_groupe) VALUES (%s, %s, 'Admin')",
                        (g.user["id_utilisateur"], gid))
        flash("Tontine créée : vous en êtes l'admin. Ajoutez maintenant les participants.", "ok")
        return redirect(url_for("membres.liste", id_groupe=gid))
    return render_template("groupes/nouvelle.html", types=TYPES)


@bp.route("/<int:id_groupe>")
@login_required
def voir(id_groupe):
    acces = acces_groupe(id_groupe)
    cycles = query("""SELECT c.*, (SELECT COUNT(*) FILTER (WHERE statut = 'Versé') FROM tour t WHERE t.id_cycle = c.id_cycle) AS verses
                      FROM cycle c WHERE id_groupe = %s ORDER BY date_debut DESC LIMIT 5""", (id_groupe,))
    annonces = query("""SELECT an.*, u.prenom, u.nom FROM annonce an JOIN utilisateur u ON u.id_utilisateur = an.id_auteur
                        WHERE an.id_groupe = %s ORDER BY an.date_publication DESC LIMIT 3""", (id_groupe,))
    membres = analytics.classement_membres(id_groupe)
    top = sorted([m for m in membres if m["ponctualite"] is not None], key=lambda m: -m["ponctualite"])
    return render_template("groupes/voir.html", **_ctx(acces, "apercu", k=analytics.kpis_tontine(id_groupe),
                           ch=analytics.graphiques_tontine(id_groupe), cycles=cycles, annonces=annonces,
                           top=top[:6], retardataires=[m for m in membres if m["retards"]]))


# ---------------------------------------------------------------- paramètres
@bp.route("/<int:id_groupe>/parametres", methods=["GET", "POST"])
@login_required
def parametres(id_groupe):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=request.method == "POST")
    if request.method == "POST":
        nom = request.form.get("nom", "").strip()
        type_groupe = request.form.get("type_groupe")
        if not nom or type_groupe not in TYPES:
            flash("Nom et type obligatoires.", "erreur")
        else:
            execute("UPDATE groupe SET nom = %s, type_groupe = %s, description = %s WHERE id_groupe = %s",
                    (nom[:100], type_groupe, request.form.get("description", "")[:2000], id_groupe), motif=motif())
            journaliser("UPDATE", "groupe", id_groupe, "paramètres", motif())
            flash("Paramètres enregistrés.", "ok")
        return _retour(id_groupe, "groupes.parametres")
    reglements = query("SELECT * FROM reglement WHERE id_groupe = %s ORDER BY version DESC", (id_groupe,))
    return render_template("groupes/parametres.html", **_ctx(acces, "parametres", types=TYPES, reglements=reglements))


@bp.route("/<int:id_groupe>/reglement", methods=["POST"])
@login_required
def ajouter_reglement(id_groupe):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    url = request.form.get("fichier_url", "").strip()
    if not url:
        flash("Lien du règlement obligatoire.", "erreur")
    else:
        execute("""INSERT INTO reglement (id_groupe, version, fichier_url, date_adoption)
                   SELECT %s, COALESCE(MAX(version), 0) + 1, %s, CURRENT_DATE FROM reglement WHERE id_groupe = %s""",
                (id_groupe, url[:255], id_groupe), motif=motif())
        flash("Nouvelle version du règlement enregistrée.", "ok")
    return _retour(id_groupe, "groupes.parametres")


# ---------------------------------------------------------------- annonces
@bp.route("/<int:id_groupe>/annonces", methods=["GET", "POST"])
@login_required
def annonces(id_groupe):
    acces = acces_groupe(id_groupe, ROLES_ADMIN if request.method == "POST" else None, ecriture=request.method == "POST")
    if request.method == "POST":
        titre, contenu = request.form.get("titre", "").strip(), request.form.get("contenu", "").strip()
        if len(titre) < 3 or len(contenu) < 5:
            flash("Titre et message obligatoires.", "erreur")
            return _retour(id_groupe, "groupes.annonces")
        par_email = bool(request.form.get("email"))
        with transaction(motif()) as cur:
            cur.execute("INSERT INTO annonce (id_groupe, id_auteur, titre, contenu) VALUES (%s, %s, %s, %s)",
                        (id_groupe, g.user["id_utilisateur"], titre[:120], contenu[:4000]))
            cur.execute("""SELECT u.id_utilisateur, u.email, u.prenom FROM adhesion a JOIN utilisateur u USING (id_utilisateur)
                           WHERE a.id_groupe = %s AND a.date_sortie IS NULL AND u.statut_compte = 'Actif'""", (id_groupe,))
            dest = cur.fetchall()
            for d in dest:
                services.notifier(cur, d["id_utilisateur"], "Annonce", f"{acces.groupe['nom']} : {titre}")
        envoyes = 0
        if par_email:
            for d in dest:
                if d["email"] and mail.envoyer(d["email"], f"{acces.groupe['nom']} : {titre}", "annonce",
                                               d["id_utilisateur"], prenom=d["prenom"], titre=titre, contenu=contenu,
                                               groupe=acces.groupe["nom"]):
                    envoyes += 1
        flash(f"Annonce publiée auprès de {len(dest)} membre(s)" + (f", {envoyes} e-mail(s) envoyé(s)." if par_email else "."), "ok")
        return _retour(id_groupe, "groupes.annonces")
    rows = query("""SELECT an.*, u.prenom, u.nom FROM annonce an JOIN utilisateur u ON u.id_utilisateur = an.id_auteur
                    WHERE an.id_groupe = %s ORDER BY an.date_publication DESC""", (id_groupe,))
    return render_template("groupes/annonces.html", **_ctx(acces, "annonces", annonces=rows))


@bp.route("/<int:id_groupe>/annonces/<int:id_annonce>/supprimer", methods=["POST"])
@login_required
def supprimer_annonce(id_groupe, id_annonce):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    r = execute("DELETE FROM annonce WHERE id_annonce = %s AND id_groupe = %s RETURNING id_annonce", (id_annonce, id_groupe))
    if r:
        journaliser("DELETE", "annonce", id_annonce, None, motif())
    flash("Annonce supprimée." if r else "Annonce introuvable.", "ok" if r else "erreur")
    return _retour(id_groupe, "groupes.annonces")


# ---------------------------------------------------------------- relance groupée
@bp.route("/<int:id_groupe>/relancer", methods=["POST"])
@login_required
def relancer(id_groupe):
    """Relance tous les membres en retard : notification dans l'application + e-mail récapitulatif."""
    acces = acces_groupe(id_groupe, ROLES_GESTION, ecriture=True)
    rows = query("""SELECT u.id_utilisateur, u.prenom, u.email, COUNT(*) AS nb, SUM(d.montant_du - d.montant_paye) AS reste
                    FROM v_cotisation_detail d JOIN utilisateur u USING (id_utilisateur)
                    WHERE d.id_groupe = %s AND d.statut = 'En retard'
                    GROUP BY u.id_utilisateur""", (id_groupe,))
    with transaction(motif()) as cur:
        for r in rows:
            services.notifier(cur, r["id_utilisateur"], "Retard",
                              f"{acces.groupe['nom']} : {r['nb']} cotisation(s) en retard, {int(r['reste'])} FCFA à régler.")
    emails = sum(1 for r in rows if r["email"] and mail.envoyer(
        r["email"], f"Rappel : cotisation en retard — {acces.groupe['nom']}", "relance", r["id_utilisateur"],
        prenom=r["prenom"], groupe=acces.groupe["nom"], nb=r["nb"], reste=int(r["reste"]),
        lien=current_app.config["PUBLIC_BASE_URL"] + url_for("main.tableau_de_bord")))
    journaliser("UPDATE", "groupe", id_groupe, f"relance de {len(rows)} membre(s)", motif())
    flash(f"{len(rows)} membre(s) relancé(s), {emails} e-mail(s) envoyé(s)." if rows else "Aucun membre en retard.", "ok")
    retour = request.form.get("retour", "")
    return redirect(retour if retour.startswith("/") and not retour.startswith("//")
                    else url_for("groupes.voir", id_groupe=id_groupe))


# ---------------------------------------------------------------- finances et exports
@bp.route("/<int:id_groupe>/finances")
@login_required
def finances(id_groupe):
    acces = acces_groupe(id_groupe)
    f = {k: request.args.get(k, "").strip() for k in ("sens", "mode", "statut")}
    page = max(1, request.args.get("page", 1, type=int))
    filtre_membre = "" if acces.gestion else "AND t.id_utilisateur = %(uid)s"
    rows = query(f"""SELECT t.*, u.prenom, u.nom FROM transaction_fin t JOIN utilisateur u USING (id_utilisateur)
                     WHERE t.id_groupe = %(g)s {filtre_membre}
                       AND (%(sens)s = '' OR t.sens = %(sens)s) AND (%(mode)s = '' OR t.mode_paiement = %(mode)s)
                       AND (%(statut)s = '' OR t.statut = %(statut)s)
                     ORDER BY t.date_heure DESC LIMIT 30 OFFSET %(off)s""",
                 {**f, "g": id_groupe, "uid": g.user["id_utilisateur"], "off": (page - 1) * 30})
    return render_template("groupes/finances.html", **_ctx(acces, "finances", rows=rows, f=f, page=page,
                           k=analytics.kpis_tontine(id_groupe), ch=analytics.graphiques_tontine(id_groupe)))


def _csv(nom, entetes, lignes):
    buf = io.StringIO()
    buf.write("﻿")                                    # BOM : ouverture correcte dans Excel
    w = csv.writer(buf, delimiter=";")
    w.writerow(entetes)
    for l in lignes:
        # Neutralise l'injection de formules dans les tableurs
        w.writerow([("'" + str(v)) if isinstance(v, str) and v[:1] in "=+-@" else v for v in l])
    return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


@bp.route("/<int:id_groupe>/export/<quoi>.csv")
@login_required
def exporter(id_groupe, quoi):
    acces = acces_groupe(id_groupe, ROLES_GESTION + ("Secrétaire",))
    if quoi == "transactions":
        rows = query("""SELECT t.id_transaction, t.date_heure, u.prenom || ' ' || u.nom, t.sens, t.mode_paiement,
                               t.reference_operateur, t.montant, t.statut
                        FROM transaction_fin t JOIN utilisateur u USING (id_utilisateur)
                        WHERE t.id_groupe = %s ORDER BY t.date_heure""", (id_groupe,))
        ent = ["N°", "Date", "Membre", "Sens", "Mode", "Référence", "Montant (FCFA)", "Statut"]
    elif quoi == "cotisations":
        rows = query("""SELECT cy.libelle, d.numero_tour, d.date_echeance, u.prenom || ' ' || u.nom, d.montant_du,
                               d.montant_paye, d.statut, d.jours_retard
                        FROM v_cotisation_detail d JOIN cycle cy USING (id_cycle) JOIN utilisateur u USING (id_utilisateur)
                        WHERE d.id_groupe = %s ORDER BY cy.date_debut, d.numero_tour, u.nom""", (id_groupe,))
        ent = ["Cycle", "Tour", "Échéance", "Membre", "Dû", "Payé", "Statut", "Jours de retard"]
    elif quoi == "membres":
        rows = [(m["prenom"], m["nom"], m["telephone"], m["email"] or "", m["role_groupe"], m["date_entree"],
                 int(m["score_fiabilite"]), m["palier"], int(m["total_paye"]), m["retards"],
                 m["ponctualite"] if m["ponctualite"] is not None else "")
                for m in analytics.classement_membres(id_groupe)]
        ent = ["Prénom", "Nom", "Téléphone", "E-mail", "Rôle", "Entrée", "Score", "Palier", "Total versé",
               "Retards", "Ponctualité (%)"]
    else:
        abort(404)
    if quoi != "membres":
        rows = [list(r.values()) for r in rows]
    journaliser("EXPORT", "groupe", id_groupe, quoi)
    return _csv(f"tontine-{id_groupe}-{quoi}-{date.today().isoformat()}.csv", ent, rows)


# ---------------------------------------------------------------- cycles
@bp.route("/<int:id_groupe>/cycles")
@login_required
def cycles(id_groupe):
    acces = acces_groupe(id_groupe)
    rows = query("""SELECT c.*,
                           (SELECT COUNT(*) FROM tour t WHERE t.id_cycle = c.id_cycle AND t.statut = 'Versé') AS verses,
                           (SELECT COALESCE(SUM(montant_paye), 0) FROM cotisation x WHERE x.id_cycle = c.id_cycle) AS collecte,
                           (SELECT COALESCE(SUM(montant_du), 0) FROM cotisation x WHERE x.id_cycle = c.id_cycle) AS attendu
                    FROM cycle c WHERE id_groupe = %s ORDER BY date_debut DESC""", (id_groupe,))
    return render_template("groupes/cycles.html", **_ctx(acces, "cycles", cycles=rows))


@bp.route("/<int:id_groupe>/cycles/nouveau", methods=["GET", "POST"])
@login_required
def nouveau_cycle(id_groupe):
    acces = acces_groupe(id_groupe, ROLES_ADMIN, ecriture=request.method == "POST")
    membres = query("""SELECT a.id_adhesion, u.prenom, u.nom, u.score_fiabilite FROM adhesion a
                       JOIN utilisateur u USING (id_utilisateur)
                       WHERE a.id_groupe = %s AND a.date_sortie IS NULL ORDER BY u.nom""", (id_groupe,))
    ctx = _ctx(acces, "cycles", membres=membres, frequences=FREQUENCES, modes=MODES)
    if request.method == "POST":
        f = request.form
        try:
            participants = [int(x) for x in f.getlist("participants")]
            if f.get("frequence") not in FREQUENCES or f.get("mode_attribution") not in MODES:
                raise RegleMetier("Fréquence ou mode d'attribution invalide.")
            debut = date.fromisoformat(f.get("date_debut", ""))
            cid = services.creer_cycle(id_groupe, f.get("libelle", "").strip()[:100] or "Cycle",
                                       _entier("montant_cotisation", 100, 10_000_000), f["frequence"], debut,
                                       f["mode_attribution"], float(f.get("taux_penalite_jour") or 0),
                                       participants, motif())
        except (RegleMetier, ValueError) as e:
            flash(str(e) if isinstance(e, RegleMetier) else "Date ou valeur invalide.", "erreur")
            return render_template("groupes/nouveau_cycle.html", **ctx), 400
        flash("Cycle créé : échéancier et cotisations générés.", "ok")
        return redirect(url_for("groupes.cycle", id_groupe=id_groupe, id_cycle=cid))
    return render_template("groupes/nouveau_cycle.html", **ctx)


@bp.route("/<int:id_groupe>/cycles/<int:id_cycle>")
@login_required
def cycle(id_groupe, id_cycle):
    acces = acces_groupe(id_groupe)
    cy = one("SELECT * FROM cycle WHERE id_cycle = %s AND id_groupe = %s", (id_cycle, id_groupe))
    if not cy:
        abort(404)
    tours = query("""SELECT t.*, u.prenom || ' ' || u.nom AS beneficiaire,
                            (SELECT COALESCE(SUM(montant_paye), 0) FROM cotisation c WHERE c.id_tour = t.id_tour) AS collecte,
                            (SELECT COUNT(*) FILTER (WHERE statut IN ('Payée','Exonérée')) FROM cotisation c WHERE c.id_tour = t.id_tour) AS regles,
                            (SELECT COUNT(*) FROM cotisation c WHERE c.id_tour = t.id_tour) AS total
                     FROM tour t
                     LEFT JOIN participation p ON p.id_participation = t.id_beneficiaire
                     LEFT JOIN adhesion a ON a.id_adhesion = p.id_adhesion
                     LEFT JOIN utilisateur u ON u.id_utilisateur = a.id_utilisateur
                     WHERE t.id_cycle = %s ORDER BY t.numero""", (id_cycle,))
    cotisations = query("""SELECT d.*, u.prenom, u.nom, c.id_participation FROM v_cotisation_detail d
                           JOIN cotisation c USING (id_cotisation) JOIN utilisateur u USING (id_utilisateur)
                           WHERE d.id_cycle = %s ORDER BY d.numero_tour, u.nom""", (id_cycle,))
    participants = query("""SELECT p.id_participation, u.prenom, u.nom FROM participation p
                            JOIN adhesion a USING (id_adhesion) JOIN utilisateur u USING (id_utilisateur)
                            WHERE p.id_cycle = %s ORDER BY u.nom""", (id_cycle,))
    penalites = {p["id_cotisation"]: p for p in query(
        """SELECT pe.* FROM penalite pe JOIN cotisation c USING (id_cotisation)
           WHERE c.id_cycle = %s AND pe.statut = 'Due'""", (id_cycle,))}
    par_tour = {}
    for c in cotisations:
        par_tour.setdefault(c["id_tour"], []).append(c)
    collecte = sum(float(t["collecte"]) for t in tours)
    attendu = sum(float(c["montant_du"]) for c in cotisations)
    return render_template("groupes/cycle.html", **_ctx(acces, "cycles", cy=cy, tours=tours, par_tour=par_tour,
                           participants=participants, penalites=penalites, uid=g.user["id_utilisateur"],
                           collecte=collecte, attendu=attendu))


def _action(id_groupe, id_cycle, fn, succes):
    try:
        fn()
        flash(succes, "ok")
    except RegleMetier as e:
        flash(str(e), "erreur")
    return redirect(url_for("groupes.cycle", id_groupe=id_groupe, id_cycle=id_cycle))


@bp.route("/<int:id_groupe>/cycles/<int:id_cycle>/tours/<int:id_tour>/beneficiaire", methods=["POST"])
@login_required
def beneficiaire(id_groupe, id_cycle, id_tour):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    if not one("SELECT 1 FROM tour t JOIN cycle c USING (id_cycle) WHERE t.id_tour = %s AND c.id_cycle = %s "
               "AND c.id_groupe = %s", (id_tour, id_cycle, id_groupe)):
        abort(404)
    pid = request.form.get("id_participation", type=int)
    return _action(id_groupe, id_cycle, lambda: services.attribuer_beneficiaire(id_tour, pid, motif()),
                   "Bénéficiaire attribué.")


@bp.route("/<int:id_groupe>/cycles/<int:id_cycle>/cotisations/<int:id_cotisation>/especes", methods=["POST"])
@login_required
def especes(id_groupe, id_cycle, id_cotisation):
    acces_groupe(id_groupe, ROLES_GESTION, ecriture=True)
    return _action(id_groupe, id_cycle,
                   lambda: services.enregistrer_especes(id_groupe, id_cotisation, _entier("montant", 1), motif()),
                   "Paiement en espèces enregistré.")


@bp.route("/<int:id_groupe>/cycles/<int:id_cycle>/cotisations/<int:id_cotisation>/exonerer", methods=["POST"])
@login_required
def exonerer(id_groupe, id_cycle, id_cotisation):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    justification = request.form.get("justification", "").strip()

    def fn():
        if len(justification) < 5:
            raise RegleMetier("Une justification est obligatoire pour exonérer une cotisation.")
        r = execute("""UPDATE cotisation c SET statut = 'Exonérée' FROM cycle cy
                       WHERE c.id_cotisation = %s AND cy.id_cycle = c.id_cycle AND cy.id_groupe = %s
                         AND c.statut <> 'Payée' RETURNING c.id_cotisation""",
                    (id_cotisation, id_groupe), motif=motif() or justification)
        if not r:
            raise RegleMetier("Cotisation introuvable ou déjà payée.")
    return _action(id_groupe, id_cycle, fn, "Cotisation exonérée.")


@bp.route("/<int:id_groupe>/cycles/<int:id_cycle>/tours/<int:id_tour>/verser", methods=["POST"])
@login_required
def verser(id_groupe, id_cycle, id_tour):
    acces_groupe(id_groupe, ROLES_GESTION, ecriture=True)
    mode = request.form.get("mode_paiement")
    if mode not in ("Espèces", "Wave", "Orange Money", "Virement"):
        abort(400)
    return _action(id_groupe, id_cycle,
                   lambda: services.verser_tour(id_groupe, id_tour, mode,
                                                request.form.get("reference", "").strip()[:60], motif()),
                   "Pot versé au bénéficiaire.")


@bp.route("/<int:id_groupe>/penalites/<int:id_penalite>/annuler", methods=["POST"])
@login_required
def annuler_penalite(id_groupe, id_penalite):
    acces_groupe(id_groupe, ROLES_ADMIN, ecriture=True)
    r = execute("""UPDATE penalite pe SET statut = 'Annulée' FROM cotisation c JOIN cycle cy USING (id_cycle)
                   WHERE pe.id_penalite = %s AND c.id_cotisation = pe.id_cotisation AND cy.id_groupe = %s
                     AND pe.statut = 'Due' RETURNING pe.id_penalite""", (id_penalite, id_groupe),
                motif=motif() or request.form.get("justification", "")[:255])
    flash("Pénalité annulée." if r else "Pénalité introuvable ou déjà traitée.", "ok" if r else "erreur")
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                    else url_for("groupes.voir", id_groupe=id_groupe))
