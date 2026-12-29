"""Connexion « Continuer avec Google » (OpenID Connect, via Authlib).

Activée uniquement si GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET sont renseignés.
URI de redirection à déclarer dans la console Google : <PUBLIC_BASE_URL>/connexion/google/retour
"""
from authlib.integrations.flask_client import OAuth
from flask import current_app

oauth = OAuth()


def init_app(app):
    oauth.init_app(app)
    if app.config.get("GOOGLE_CLIENT_ID") and app.config.get("GOOGLE_CLIENT_SECRET"):
        oauth.register(
            name="google",
            client_id=app.config["GOOGLE_CLIENT_ID"],
            client_secret=app.config["GOOGLE_CLIENT_SECRET"],
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )


def actif():
    try:
        return bool(current_app.config.get("GOOGLE_CLIENT_ID") and current_app.config.get("GOOGLE_CLIENT_SECRET"))
    except RuntimeError:
        return False


def client():
    return oauth.create_client("google")
