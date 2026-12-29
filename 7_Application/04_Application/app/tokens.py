"""Jetons signés et datés (itsdangerous) pour les liens envoyés par e-mail.

Les jetons de réinitialisation et d'invitation embarquent l'empreinte du mot de passe :
ils deviennent invalides dès que le mot de passe change (usage unique de fait).
"""
from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

DUREES = {"verification": 48 * 3600, "reinitialisation": 3600, "invitation": 7 * 24 * 3600}


def _serializer(usage):
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=f"tontine-{usage}")


def empreinte(u):
    return u["mot_de_passe_hash"][-12:]


def creer(usage, u):
    data = {"uid": u["id_utilisateur"]}
    if usage == "verification":
        data["email"] = u["email"]
    else:
        data["fp"] = empreinte(u)
    return _serializer(usage).dumps(data)


def lire(usage, jeton):
    """Retourne le dictionnaire du jeton, ou None s'il est invalide ou expiré."""
    try:
        return _serializer(usage).loads(jeton, max_age=DUREES[usage])
    except (BadSignature, SignatureExpired):
        return None
