"""Comptes : inscription avec confirmation par e-mail, connexion (téléphone ou e-mail, Google OAuth),
verrouillage, double authentification TOTP, mot de passe oublié, invitations."""
import base64
import io
import secrets
from datetime import datetime, timedelta

import pyotp
import qrcode
import qrcode.image.svg
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import mail, oauth, tokens
from ..db import execute, one
from ..extensions import limiter
from ..security import (est_super_admin, login_required, normaliser_email, normaliser_telephone, ouvrir_session,
                        politique_mot_de_passe)

bp = Blueprint("auth", __name__)

MAX_ECHECS = 5
DUREE_VERROU = timedelta(minutes=15)
# Hash factice : la vérification prend le même temps que le compte existe ou non
_HASH_FACTICE = generate_password_hash("compte-inexistant-0000")


def _journal(action, uid, detail=None):
    execute("INSERT INTO journal_audit (id_utilisateur, action, table_cible, id_ligne, nouvelle_valeur) "
            "VALUES (%s, %s, 'utilisateur', %s, jsonb_build_object('ip', %s::text, 'detail', %s::text))",
            (uid, action, uid, request.remote_addr, detail))


def _suivant(defaut=None):
    nxt = request.args.get("next", "")
    # Redirection interne uniquement (pas de redirection ouverte)
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else (defaut or url_for("main.tableau_de_bord"))


def _url(endpoint, **kw):
    return current_app.config["PUBLIC_BASE_URL"] + url_for(endpoint, **kw)


def envoyer_verification(u):
    lien = _url("auth.verifier_email", jeton=tokens.creer("verification", u))
    return mail.envoyer(u["email"], "Confirmez votre adresse e-mail", "verification", u["id_utilisateur"],
                        prenom=u["prenom"], lien=lien)


def envoyer_invitation(u, groupe, auteur):
    lien = _url("auth.invitation", jeton=tokens.creer("invitation", u))
    return mail.envoyer(u["email"], f"{auteur} vous invite à rejoindre « {groupe} »", "invitation",
                        u["id_utilisateur"], prenom=u["prenom"], lien=lien, groupe=groupe, auteur=auteur)


def _finaliser_connexion(u, methode):
    """Ouvre la session puis applique la double authentification si nécessaire."""
    execute("UPDATE utilisateur SET tentatives_echec = 0, verrouille_jusqua = NULL WHERE id_utilisateur = %s",
            (u["id_utilisateur"],))
    nxt = session.get("next") or _suivant()
    ouvrir_session(u, totp_ok=False)
    session["next"] = nxt
    if u["totp_secret"]:
        return redirect(url_for("auth.totp"))
    if est_super_admin(u):
        return redirect(url_for("auth.totp_activation"))
    session["totp_ok"] = True
    _journal("LOGIN", u["id_utilisateur"], methode)
    return redirect(session.pop("next"))


# ---------------------------------------------------------------- inscription
@bp.route("/inscription", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def inscription():
    if g.user:
        return redirect(url_for("main.tableau_de_bord"))
    if request.method == "POST":
        f = request.form
        tel = normaliser_telephone(f.get("telephone"))
        email = normaliser_email(f.get("email"))
        erreur = None
        if not f.get("nom", "").strip() or not f.get("prenom", "").strip() or not f.get("commune", "").strip():
            erreur = "Prénom, nom et commune sont obligatoires."
        elif not tel:
            erreur = "Numéro de téléphone invalide."
        elif not email:
            erreur = "Adresse e-mail invalide."
        elif f.get("mot_de_passe") != f.get("confirmation"):
            erreur = "Les mots de passe ne correspondent pas."
        elif not f.get("cgu"):
            erreur = "Vous devez accepter les conditions d'utilisation."
        else:
            erreur = politique_mot_de_passe(f.get("mot_de_passe", ""))
        if not erreur and one("SELECT 1 FROM utilisateur WHERE telephone = %s OR lower(email) = %s", (tel, email)):
            erreur = "Un compte existe déjà avec ce numéro ou cette adresse e-mail."
        if erreur:
            flash(erreur, "erreur")
            return render_template("auth/inscription.html", f=f), 400
        u = execute("""INSERT INTO utilisateur (nom, prenom, telephone, email, commune, mot_de_passe_hash, statut_compte)
                       VALUES (%s, %s, %s, %s, %s, %s, 'En attente') RETURNING *""",
                    (f["nom"].strip()[:60], f["prenom"].strip()[:80], tel, email, f["commune"].strip()[:80],
                     generate_password_hash(f["mot_de_passe"])))
        envoyer_verification(u)
        return render_template("auth/verifier_boite.html", email=email)
    return render_template("auth/inscription.html", f={})


@bp.route("/verifier-email/<jeton>")
def verifier_email(jeton):
    d = tokens.lire("verification", jeton)
    u = d and one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (d["uid"],))
    if not u or (u["email"] or "").lower() != (d["email"] or "").lower():
        flash("Lien de confirmation invalide ou expiré. Demandez un nouvel envoi.", "erreur")
        return redirect(url_for("auth.renvoyer_verification"))
    if u["statut_compte"] in ("Suspendu", "Fermé"):
        abort(403)
    execute("""UPDATE utilisateur SET email_verifie_le = COALESCE(email_verifie_le, now()),
                      statut_compte = CASE WHEN statut_compte = 'En attente' THEN 'Actif' ELSE statut_compte END
               WHERE id_utilisateur = %s""", (u["id_utilisateur"],))
    mail.envoyer(u["email"], "Bienvenue sur Tontine+", "bienvenue", u["id_utilisateur"], prenom=u["prenom"],
                 lien=_url("auth.login"))
    flash("Adresse e-mail confirmée : votre compte est actif.", "ok")
    return redirect(url_for("auth.login"))


@bp.route("/verifier-email", methods=["GET", "POST"], endpoint="renvoyer_verification")
@limiter.limit("5 per hour", methods=["POST"])
def renvoyer_verification():
    if request.method == "POST":
        email = normaliser_email(request.form.get("email"))
        u = email and one("SELECT * FROM utilisateur WHERE lower(email) = %s AND statut_compte = 'En attente' "
                          "AND email_verifie_le IS NULL", (email,))
        if u:
            envoyer_verification(u)
        # Même réponse dans tous les cas : on ne révèle pas quels e-mails sont inscrits
        return render_template("auth/verifier_boite.html", email=email or "")
    return render_template("auth/renvoyer.html")


# ---------------------------------------------------------------- connexion
@bp.route("/connexion", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if g.user and session.get("totp_ok"):
        return redirect(url_for("main.tableau_de_bord"))
    if request.method == "POST":
        ident = request.form.get("identifiant", request.form.get("telephone", "")).strip()
        mdp = request.form.get("mot_de_passe", "")
        if "@" in ident:
            u = one("SELECT * FROM utilisateur WHERE lower(email) = %s", (ident.lower(),))
        else:
            u = one("SELECT * FROM utilisateur WHERE telephone = %s", (normaliser_telephone(ident) or "",))
        if u and u["verrouille_jusqua"] and u["verrouille_jusqua"] > datetime.now():
            flash("Compte temporairement verrouillé après plusieurs échecs. Réessayez dans 15 minutes.", "erreur")
            return render_template("auth/login.html", ident=ident), 429
        valide = check_password_hash(u["mot_de_passe_hash"] if u else _HASH_FACTICE, mdp)
        if not u or not valide:
            if u:
                echecs = u["tentatives_echec"] + 1
                verrou = datetime.now() + DUREE_VERROU if echecs >= MAX_ECHECS else None
                execute("UPDATE utilisateur SET tentatives_echec = %s, verrouille_jusqua = %s WHERE id_utilisateur = %s",
                        (0 if verrou else echecs, verrou, u["id_utilisateur"]))
                _journal("LOGIN_ECHEC", u["id_utilisateur"], "verrouillage" if verrou else None)
            flash("Identifiant ou mot de passe incorrect.", "erreur")      # message identique dans tous les cas
            return render_template("auth/login.html", ident=ident), 401
        if u["statut_compte"] == "En attente":
            flash("Confirmez d'abord votre adresse e-mail : un lien vous a été envoyé.", "erreur")
            return render_template("auth/login.html", ident=ident, attente=True), 403
        if u["statut_compte"] != "Actif":
            flash("Ce compte est suspendu. Contactez le support.", "erreur")
            return render_template("auth/login.html", ident=ident), 403
        session["next"] = _suivant()
        return _finaliser_connexion(u, "mot de passe")
    return render_template("auth/login.html", ident="")


@bp.route("/connexion/code", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def totp():
    if g.user is None or not g.user["totp_secret"]:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        code = request.form.get("code", "").replace(" ", "")
        if pyotp.TOTP(g.user["totp_secret"]).verify(code, valid_window=1):
            session["totp_ok"] = True
            _journal("LOGIN", g.user["id_utilisateur"], "2FA")
            return redirect(session.pop("next", url_for("main.tableau_de_bord")))
        _journal("LOGIN_ECHEC", g.user["id_utilisateur"], "code 2FA")
        flash("Code incorrect.", "erreur")
    return render_template("auth/totp.html")


@bp.route("/connexion/activer-2fa", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def totp_activation():
    """Activation de la double authentification (obligatoire pour le super admin)."""
    if g.user is None:
        return redirect(url_for("auth.login"))
    if g.user["totp_secret"]:
        return redirect(url_for("main.profil"))
    secret = session.get("totp_en_cours") or pyotp.random_base32()
    session["totp_en_cours"] = secret
    if request.method == "POST":
        if pyotp.TOTP(secret).verify(request.form.get("code", "").replace(" ", ""), valid_window=1):
            execute("UPDATE utilisateur SET totp_secret = %s WHERE id_utilisateur = %s", (secret, g.user["id_utilisateur"]))
            session.pop("totp_en_cours")
            session["totp_ok"] = True
            _journal("LOGIN", g.user["id_utilisateur"], "activation 2FA")
            flash("Double authentification activée.", "ok")
            return redirect(session.pop("next", url_for("main.tableau_de_bord")))
        flash("Code incorrect : vérifiez l'heure de votre téléphone.", "erreur")
    uri = pyotp.TOTP(secret).provisioning_uri(name=g.user["telephone"], issuer_name="Tontine+")
    buf = io.BytesIO()
    qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage).save(buf)
    qr = "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()
    return render_template("auth/totp_activation.html", secret=secret, qr=qr, obligatoire=est_super_admin())


@bp.route("/deconnexion", methods=["POST"])
def logout():
    if g.user:
        _journal("LOGOUT", g.user["id_utilisateur"])
    session.clear()
    flash("Vous êtes déconnecté.", "ok")
    return redirect(url_for("auth.login"))


# ---------------------------------------------------------------- mot de passe oublié
@bp.route("/mot-de-passe-oublie", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def mot_de_passe_oublie():
    if request.method == "POST":
        email = normaliser_email(request.form.get("email"))
        u = email and one("SELECT * FROM utilisateur WHERE lower(email) = %s AND statut_compte IN ('Actif','En attente')",
                          (email,))
        if u:
            lien = _url("auth.reinitialiser", jeton=tokens.creer("reinitialisation", u))
            mail.envoyer(u["email"], "Réinitialisation de votre mot de passe", "reinitialisation",
                         u["id_utilisateur"], prenom=u["prenom"], lien=lien)
        flash("Si un compte correspond à cette adresse, un lien de réinitialisation vient d'être envoyé (valable 1 heure).", "ok")
        return redirect(url_for("auth.login"))
    return render_template("auth/oublie.html")


def _definir_mot_de_passe(usage, jeton, titre, gabarit):
    d = tokens.lire(usage, jeton)
    u = d and one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (d["uid"],))
    if not u or tokens.empreinte(u) != d.get("fp") or u["statut_compte"] in ("Suspendu", "Fermé"):
        flash("Ce lien est invalide, expiré ou déjà utilisé.", "erreur")
        return redirect(url_for("auth.mot_de_passe_oublie"))
    if request.method == "POST":
        f = request.form
        err = ("Les mots de passe ne correspondent pas." if f.get("mot_de_passe") != f.get("confirmation")
               else politique_mot_de_passe(f.get("mot_de_passe", "")))
        if err:
            flash(err, "erreur")
            return render_template(gabarit, u=u, titre=titre), 400
        # Lien reçu par e-mail = adresse prouvée : le compte est activé
        execute("""UPDATE utilisateur SET mot_de_passe_hash = %s, tentatives_echec = 0, verrouille_jusqua = NULL,
                          email_verifie_le = COALESCE(email_verifie_le, now()),
                          statut_compte = CASE WHEN statut_compte = 'En attente' THEN 'Actif' ELSE statut_compte END
                   WHERE id_utilisateur = %s""", (generate_password_hash(f["mot_de_passe"]), u["id_utilisateur"]))
        _journal("UPDATE", u["id_utilisateur"], usage)
        flash("Mot de passe enregistré : vous pouvez vous connecter.", "ok")
        return redirect(url_for("auth.login"))
    return render_template(gabarit, u=u, titre=titre)


@bp.route("/reinitialiser/<jeton>", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def reinitialiser(jeton):
    return _definir_mot_de_passe("reinitialisation", jeton, "Nouveau mot de passe", "auth/definir_mdp.html")


@bp.route("/invitation/<jeton>", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def invitation(jeton):
    return _definir_mot_de_passe("invitation", jeton, "Activez votre compte", "auth/definir_mdp.html")


# ---------------------------------------------------------------- Google OAuth
@bp.route("/connexion/google")
@limiter.limit("20 per minute")
def google():
    if not oauth.actif():
        abort(404)
    session["next"] = _suivant()
    return oauth.client().authorize_redirect(_url("auth.google_retour"))


@bp.route("/connexion/google/retour")
@limiter.limit("20 per minute")
def google_retour():
    if not oauth.actif():
        abort(404)
    try:
        jeton = oauth.client().authorize_access_token()
    except Exception as e:                       # état CSRF invalide, refus de l'utilisateur, erreur réseau
        current_app.logger.warning("OAuth Google refusé : %s", e)
        flash("La connexion avec Google a échoué ou a été annulée.", "erreur")
        return redirect(url_for("auth.login"))
    info = jeton.get("userinfo") or {}
    return connexion_oauth(info)


def connexion_oauth(info):
    """Rattache un profil Google vérifié à un compte, ou démarre une inscription simplifiée."""
    sub, email = info.get("sub"), normaliser_email(info.get("email"))
    if not sub or not email or not info.get("email_verified"):
        flash("Votre compte Google doit avoir une adresse e-mail vérifiée.", "erreur")
        return redirect(url_for("auth.login"))
    u = one("SELECT * FROM utilisateur WHERE google_sub = %s", (sub,)) or \
        one("SELECT * FROM utilisateur WHERE lower(email) = %s", (email,))
    if u:
        if u["statut_compte"] in ("Suspendu", "Fermé"):
            flash("Ce compte est suspendu. Contactez le support.", "erreur")
            return redirect(url_for("auth.login"))
        u = execute("""UPDATE utilisateur SET google_sub = %s, email_verifie_le = COALESCE(email_verifie_le, now()),
                              statut_compte = 'Actif' WHERE id_utilisateur = %s RETURNING *""", (sub, u["id_utilisateur"]))
        return _finaliser_connexion(u, "google")
    session["oauth_profil"] = {"sub": sub, "email": email, "prenom": (info.get("given_name") or "")[:80],
                               "nom": (info.get("family_name") or "")[:60]}
    return redirect(url_for("auth.completer"))


@bp.route("/inscription/completer", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def completer():
    p = session.get("oauth_profil")
    if not p:
        return redirect(url_for("auth.inscription"))
    if request.method == "POST":
        f = request.form
        tel = normaliser_telephone(f.get("telephone"))
        erreur = None
        if not tel:
            erreur = "Numéro de téléphone invalide."
        elif not f.get("prenom", "").strip() or not f.get("nom", "").strip() or not f.get("commune", "").strip():
            erreur = "Prénom, nom et commune sont obligatoires."
        elif not f.get("cgu"):
            erreur = "Vous devez accepter les conditions d'utilisation."
        elif one("SELECT 1 FROM utilisateur WHERE telephone = %s OR lower(email) = %s", (tel, p["email"])):
            erreur = "Ce numéro est déjà rattaché à un compte."
        if erreur:
            flash(erreur, "erreur")
            return render_template("auth/completer.html", p=p, f=f), 400
        u = execute("""INSERT INTO utilisateur (nom, prenom, telephone, email, email_verifie_le, google_sub, commune,
                                                mot_de_passe_hash, statut_compte)
                       VALUES (%s, %s, %s, %s, now(), %s, %s, %s, 'Actif') RETURNING *""",
                    (f["nom"].strip()[:60], f["prenom"].strip()[:80], tel, p["email"], p["sub"], f["commune"].strip()[:80],
                     generate_password_hash(secrets.token_urlsafe(32))))      # mot de passe inutilisable : connexion Google
        session.pop("oauth_profil", None)
        mail.envoyer(u["email"], "Bienvenue sur Tontine+", "bienvenue", u["id_utilisateur"], prenom=u["prenom"],
                     lien=_url("main.tableau_de_bord"))
        return _finaliser_connexion(u, "google (inscription)")
    return render_template("auth/completer.html", p=p, f=p)


# ---------------------------------------------------------------- profil
@bp.route("/profil/mot-de-passe", methods=["POST"])
@login_required
@limiter.limit("5 per hour")
def changer_mot_de_passe():
    f = request.form
    if not check_password_hash(g.user["mot_de_passe_hash"], f.get("actuel", "")):
        flash("Mot de passe actuel incorrect.", "erreur")
    elif f.get("nouveau") != f.get("confirmation"):
        flash("Les mots de passe ne correspondent pas.", "erreur")
    elif err := politique_mot_de_passe(f.get("nouveau", "")):
        flash(err, "erreur")
    else:
        execute("UPDATE utilisateur SET mot_de_passe_hash = %s WHERE id_utilisateur = %s",
                (generate_password_hash(f["nouveau"]), g.user["id_utilisateur"]))
        u = one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (g.user["id_utilisateur"],))
        ouvrir_session(u, totp_ok=True)          # les autres sessions sont invalidées
        flash("Mot de passe modifié.", "ok")
    return redirect(url_for("main.profil") + "#securite")
