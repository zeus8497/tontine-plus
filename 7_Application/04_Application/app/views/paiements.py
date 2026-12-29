"""Paiements mobiles (Wave, Orange Money) : initiation, retour, notifications des opérateurs."""
import json
import uuid

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from .. import services
from ..db import one, transaction
from ..extensions import limiter
from ..providers import ErreurPaiement, OrangeMoney, Sandbox, Wave, fournisseur
from ..security import login_required

bp = Blueprint("paiements", __name__, url_prefix="/paiements")
webhooks = Blueprint("webhooks", __name__, url_prefix="/webhooks")

MODES_MOBILES = ("Wave", "Orange Money")


def _objet(type_objet, id_objet):
    """Charge l'objet à payer et vérifie qu'il appartient à l'utilisateur courant."""
    uid = g.user["id_utilisateur"]
    if type_objet == "cotisation":
        o = one("""SELECT d.*, d.montant_du - d.montant_paye AS reste, g.statut AS statut_groupe, g.nom AS groupe
                   FROM v_cotisation_detail d JOIN groupe g USING (id_groupe)
                   WHERE d.id_cotisation = %s AND d.id_utilisateur = %s""", (id_objet, uid))
        if o and o["statut"] in ("Payée", "Exonérée"):
            o = None
        libelle = o and f"Cotisation du tour {o['numero_tour']} — {o['groupe']}"
    elif type_objet == "penalite":
        o = one("""SELECT pe.*, pe.montant AS reste, d.id_groupe, g.statut AS statut_groupe, g.nom AS groupe
                   FROM penalite pe JOIN v_cotisation_detail d USING (id_cotisation) JOIN groupe g USING (id_groupe)
                   WHERE pe.id_penalite = %s AND d.id_utilisateur = %s AND pe.statut = 'Due'""", (id_objet, uid))
        libelle = o and f"Pénalité — {o['groupe']}"
    elif type_objet == "pret":
        o = one("""SELECT p.*, g.statut AS statut_groupe, g.nom AS groupe FROM pret p JOIN adhesion a USING (id_adhesion)
                   JOIN groupe g ON g.id_groupe = p.id_groupe
                   WHERE p.id_pret = %s AND a.id_utilisateur = %s AND p.statut IN ('En remboursement','En défaut')""",
                (id_objet, uid))
        if o:
            o["reste"] = services.reste_pret(id_objet)
        libelle = o and f"Remboursement de prêt — {o['groupe']}"
    else:
        abort(404)
    if not o or o["reste"] <= 0:
        abort(404)
    if o["statut_groupe"] != "Actif":
        flash("Cette tontine est suspendue : les paiements sont bloqués.", "erreur")
        abort(403)
    return o, libelle


@bp.route("/payer/<type_objet>/<int:id_objet>", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour", methods=["POST"])
def payer(type_objet, id_objet):
    o, libelle = _objet(type_objet, id_objet)
    reste = int(o["reste"])
    if request.method == "GET":
        return render_template("paiements/payer.html", libelle=libelle, reste=reste, partiel=type_objet != "penalite")
    mode = request.form.get("mode_paiement")
    if mode not in MODES_MOBILES:
        abort(400)
    montant = reste
    if type_objet != "penalite":
        try:
            montant = int(request.form.get("montant") or reste)
        except ValueError:
            abort(400)
        if montant < 100 or montant > reste:
            flash("Le montant doit être compris entre 100 FCFA et le reste dû.", "erreur")
            return redirect(request.path)
    try:
        prov = fournisseur(mode)
    except ErreurPaiement as e:
        flash(str(e), "erreur")
        return redirect(request.path)

    ref_locale = str(uuid.uuid4())
    colonne = {"cotisation": "id_cotisation", "penalite": "id_penalite", "pret": "id_pret"}[type_objet]
    with transaction() as cur:
        # Transaction créée d'abord (référence provisoire) pour que l'opérateur reçoive son identifiant de retour
        cur.execute(f"""INSERT INTO transaction_fin (id_groupe, id_utilisateur, {colonne}, sens, mode_paiement,
                                                     reference_operateur, montant, statut)
                        VALUES (%s, %s, %s, 'Entrée', %s, %s, %s, 'Initiée') RETURNING id_transaction""",
                    (o["id_groupe"], g.user["id_utilisateur"], id_objet, mode, "EN-COURS-" + ref_locale, montant))
        id_tx = cur.fetchone()["id_transaction"]
    try:
        s = prov.creer(montant, ref_locale, id_tx)
    except (ErreurPaiement, Exception) as e:          # opérateur injoignable : la transaction échoue proprement
        services.confirmer_transaction(id_tx, False, {"erreur": str(e)[:200]})
        current_app.logger.warning("Création de paiement impossible : %s", e)
        flash("Le service de paiement est indisponible. Réessayez plus tard.", "erreur")
        return redirect(request.path)
    with transaction() as cur:
        cur.execute("UPDATE transaction_fin SET reference_operateur = %s WHERE id_transaction = %s",
                    (s.session_externe, id_tx))
        cur.execute("""INSERT INTO paiement_session (id_transaction, fournisseur, reference_locale, session_externe,
                                                     jeton_notification, url_paiement)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (id_tx, prov.nom, ref_locale, s.session_externe, s.jeton_notification, s.url_paiement))
    # Page intermédiaire : l'utilisateur rejoint l'opérateur par un lien (compatible avec la CSP form-action 'self')
    return render_template("paiements/redirection.html", url=s.url_paiement, mode=mode, montant=montant,
                           libelle=libelle, sandbox=isinstance(prov, Sandbox))


def _session_par_transaction(id_transaction):
    return one("""SELECT ps.*, t.montant, t.statut, t.id_utilisateur, t.mode_paiement
                  FROM paiement_session ps JOIN transaction_fin t USING (id_transaction)
                  WHERE ps.id_transaction = %s""", (id_transaction,))


def _verifier_aupres_operateur(s):
    """Interroge l'opérateur et applique le résultat. Retourne le statut de la transaction."""
    if s["statut"] != "Initiée" or s["fournisseur"] == "Sandbox":
        return s["statut"]
    try:
        paye, charge = fournisseur(s["mode_paiement"]).statut(s, s["montant"])
    except ErreurPaiement as e:
        current_app.logger.warning("Vérification de paiement impossible : %s", e)
        return s["statut"]
    if paye is None:
        return "Initiée"
    return services.confirmer_transaction(s["id_transaction"], paye, charge)


@bp.route("/<int:id_transaction>/retour")
@login_required
def retour(id_transaction):
    s = _session_par_transaction(id_transaction)
    if not s or s["id_utilisateur"] != g.user["id_utilisateur"]:
        abort(404)
    # Le retour navigateur ne prouve rien : on relit le statut auprès de l'opérateur
    statut = _verifier_aupres_operateur(s)
    return render_template("paiements/retour.html", s=s, statut=statut)


# ---------------------------------------------------------------- bac à sable
@bp.route("/sandbox/<session_externe>", methods=["GET", "POST"])
@login_required
def sandbox_caisse(session_externe):
    if current_app.config["PAYMENT_MODE"] != "sandbox":
        abort(404)
    s = one("""SELECT ps.*, t.montant, t.statut, t.id_utilisateur, t.mode_paiement FROM paiement_session ps
               JOIN transaction_fin t USING (id_transaction)
               WHERE ps.session_externe = %s AND ps.fournisseur = 'Sandbox'""", (session_externe,))
    if not s or s["id_utilisateur"] != g.user["id_utilisateur"]:
        abort(404)
    if request.method == "POST":
        # Simule l'appel serveur-à-serveur de l'opérateur : corps JSON signé HMAC
        corps = json.dumps({"session": session_externe, "statut": request.form.get("resultat"),
                            "montant": int(s["montant"])}).encode()
        prov = Sandbox(current_app.config)
        _traiter_sandbox(corps, {"X-Sandbox-Signature": prov.signer(corps)})
        return redirect(url_for("paiements.retour", id_transaction=s["id_transaction"]))
    return render_template("paiements/sandbox.html", s=s)


def _traiter_sandbox(corps, entetes):
    prov = Sandbox(current_app.config)
    if not prov.verifier_signature(corps, entetes):
        abort(401)
    d = json.loads(corps)
    s = one("""SELECT ps.*, t.montant FROM paiement_session ps JOIN transaction_fin t USING (id_transaction)
               WHERE ps.session_externe = %s""", (d.get("session"),))
    if not s:
        abort(404)
    succes = d.get("statut") == "succes" and int(d.get("montant", 0)) == int(s["montant"])
    services.confirmer_transaction(s["id_transaction"], succes, d)


# ---------------------------------------------------------------- notifications des opérateurs
@webhooks.route("/sandbox", methods=["POST"])
@limiter.limit("120 per minute")
def webhook_sandbox():
    if current_app.config["PAYMENT_MODE"] != "sandbox":
        abort(404)
    _traiter_sandbox(request.get_data(), request.headers)
    return {"ok": True}


@webhooks.route("/wave", methods=["POST"])
@limiter.limit("120 per minute")
def webhook_wave():
    try:
        prov = fournisseur("Wave")
    except ErreurPaiement:
        abort(404)
    if not isinstance(prov, Wave):
        abort(404)
    corps = request.get_data()
    if not prov.verifier_signature(corps, request.headers):
        abort(401)
    d = json.loads(corps or b"{}")
    sid = prov.session_depuis_notification(d)
    s = one("""SELECT ps.*, t.montant, t.statut, t.mode_paiement FROM paiement_session ps
               JOIN transaction_fin t USING (id_transaction) WHERE ps.session_externe = %s""", (sid,))
    if s:
        _verifier_aupres_operateur(s)
    return {"ok": True}             # 200 même si inconnu : évite les relances infinies


@webhooks.route("/orange-money", methods=["POST"], endpoint="webhook_orange")
@limiter.limit("120 per minute")
def webhook_orange():
    try:
        prov = fournisseur("Orange Money")
    except ErreurPaiement:
        abort(404)
    if not isinstance(prov, OrangeMoney):
        abort(404)
    d = request.get_json(silent=True) or request.form.to_dict()
    s = one("""SELECT ps.*, t.montant, t.statut, t.mode_paiement FROM paiement_session ps
               JOIN transaction_fin t USING (id_transaction)
               WHERE ps.fournisseur = 'Orange Money' AND ps.jeton_notification = %s""", (d.get("notif_token", ""),))
    if not s or not prov.verifier_notification(d, s):
        abort(401)
    _verifier_aupres_operateur(s)
    return {"ok": True}
