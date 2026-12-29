"""Tontine+ : plateforme de gestion de tontines, cotisations et prêts internes."""
import logging
import os
from datetime import timedelta

from flask import Flask, g, render_template, request, session
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .extensions import limiter

csrf = CSRFProtect()
VERSION = "1.0.0"


def _env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def create_app(test_config=None):
    app = Flask(__name__)
    https = _env_bool("HTTPS")
    env = os.environ.get
    app.config.update(
        SECRET_KEY=env("SECRET_KEY"),
        DATABASE_URL=env("DATABASE_URL"),
        PUBLIC_BASE_URL=env("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/"),
        PLATFORM_NAME=env("PLATFORM_NAME", "Tontine+"),
        SUPPORT_EMAIL=env("SUPPORT_EMAIL", "support@tontineplus.sn"),
        # --- Paiements
        PAYMENT_MODE=env("PAYMENT_MODE", "sandbox"),
        SANDBOX_WEBHOOK_SECRET=env("SANDBOX_WEBHOOK_SECRET", ""),
        WAVE_API_KEY=env("WAVE_API_KEY", ""),
        WAVE_WEBHOOK_SECRET=env("WAVE_WEBHOOK_SECRET", ""),
        WAVE_API_BASE=env("WAVE_API_BASE", "https://api.wave.com").rstrip("/"),
        OM_CLIENT_ID=env("OM_CLIENT_ID", ""),
        OM_CLIENT_SECRET=env("OM_CLIENT_SECRET", ""),
        OM_MERCHANT_KEY=env("OM_MERCHANT_KEY", ""),
        OM_TOKEN_URL=env("OM_TOKEN_URL", ""),
        OM_WEBPAY_URL=env("OM_WEBPAY_URL", ""),
        OM_STATUS_URL=env("OM_STATUS_URL", ""),
        OM_CURRENCY=env("OM_CURRENCY", "OUV"),
        # --- E-mails (SMTP). MAIL_BACKEND=console écrit dans les journaux, memory sert aux tests
        MAIL_BACKEND=env("MAIL_BACKEND", "smtp"),
        MAIL_SERVER=env("MAIL_SERVER", "localhost"),
        MAIL_PORT=int(env("MAIL_PORT", "587")),
        MAIL_USERNAME=env("MAIL_USERNAME", ""),
        MAIL_PASSWORD=env("MAIL_PASSWORD", ""),
        MAIL_USE_TLS=_env_bool("MAIL_USE_TLS", True),
        MAIL_USE_SSL=_env_bool("MAIL_USE_SSL", False),
        MAIL_FROM=env("MAIL_FROM", "Tontine+ <no-reply@tontineplus.sn>"),
        # --- OAuth (Google). Désactivé tant que l'identifiant client est vide
        GOOGLE_CLIENT_ID=env("GOOGLE_CLIENT_ID", ""),
        GOOGLE_CLIENT_SECRET=env("GOOGLE_CLIENT_SECRET", ""),
        # --- Sessions : cookie signé, inaccessible au JavaScript, expiration après 30 min d'inactivité
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=https,
        SESSION_COOKIE_NAME="__Host-tontine" if https else "tontine_session",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        SESSION_REFRESH_EACH_REQUEST=True,
        WTF_CSRF_TIME_LIMIT=3600,
        MAX_CONTENT_LENGTH=1 * 1024 * 1024,
        RATELIMIT_STORAGE_URI=env("RATELIMIT_STORAGE_URI", "memory://"),
        RATELIMIT_HEADERS_ENABLED=True,
        HTTPS=https,
        PREFERRED_URL_SCHEME="https" if https else "http",
    )
    if test_config:
        app.config.update(test_config)

    if not app.config["SECRET_KEY"] or app.config["SECRET_KEY"] == "changer-cette-cle":
        if not app.config.get("TESTING"):
            raise RuntimeError("SECRET_KEY manquante ou par défaut : définissez-la dans .env")
    if app.config["PAYMENT_MODE"] not in ("sandbox", "live"):
        raise RuntimeError("PAYMENT_MODE doit valoir sandbox ou live")

    logging.basicConfig(level=env("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")

    # Derrière un reverse proxy (Caddy, Nginx, Traefik) : IP et schéma réels du client
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    csrf.init_app(app)
    limiter.init_app(app)
    db.init_app(app)
    from . import oauth
    oauth.init_app(app)

    from .views import admin, auth, groupes, litiges, main, membres, paiements, prets
    for bp in (auth.bp, main.bp, groupes.bp, membres.bp, paiements.bp, paiements.webhooks, prets.bp,
               litiges.bp, admin.bp):
        app.register_blueprint(bp)
    csrf.exempt(paiements.webhooks)

    from .security import charger_utilisateur
    app.before_request(charger_utilisateur)

    @app.before_request
    def _session_permanente():
        session.permanent = True

    @app.after_request
    def _entetes_securite(resp):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if not request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-store"
        if app.config["HTTPS"]:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

    from . import filters
    filters.register(app)

    # Empreinte de la feuille de style : chaque déploiement invalide le cache des navigateurs
    import hashlib
    with app.open_resource("static/style.css", "rb") as f:
        asset_v = hashlib.sha256(f.read()).hexdigest()[:10]

    @app.context_processor
    def _contexte():
        from .security import est_super_admin
        u = g.get("user")
        ctx = {"user": u, "mode_paiement": app.config["PAYMENT_MODE"], "version": VERSION, "asset_v": asset_v,
               "google_actif": oauth.actif(), "est_super_admin": est_super_admin(u) if u else False,
               "nb_non_lues": 0, "mes_tontines": []}
        if u:
            ctx["nb_non_lues"] = db.one("SELECT COUNT(*) AS n FROM notification WHERE id_utilisateur = %s "
                                        "AND NOT est_lue", (u["id_utilisateur"],))["n"]
            ctx["mes_tontines"] = db.query("""SELECT g.id_groupe, g.nom, a.role_groupe FROM adhesion a
                                              JOIN groupe g USING (id_groupe)
                                              WHERE a.id_utilisateur = %s AND a.date_sortie IS NULL
                                              ORDER BY g.nom LIMIT 12""", (u["id_utilisateur"],))
        return ctx

    for code, titre in ((400, "Requête invalide"), (403, "Accès refusé"), (404, "Page introuvable"),
                        (413, "Fichier trop volumineux"), (429, "Trop de tentatives, réessayez plus tard"),
                        (500, "Erreur interne")):
        app.register_error_handler(code, _gestionnaire(code, titre))

    from . import cli
    cli.register(app)
    return app


def _gestionnaire(code, titre):
    def handler(_e):
        return render_template("erreur.html", code=code, titre=titre), code
    return handler
