"""E-mails transactionnels : vérification d'adresse, invitation, réinitialisation, relances, annonces.

Chaque envoi est journalisé dans la table email_envoye (succès ou échec). Un échec SMTP n'interrompt
jamais l'action de l'utilisateur : il est tracé et visible dans la console super admin.
"""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from flask import current_app, render_template

from .db import execute

OUTBOX = []          # MAIL_BACKEND=memory (tests)


def envoyer(destinataire, sujet, modele, id_utilisateur=None, **ctx):
    """Rend templates/emails/<modele>.html et .txt puis envoie. Retourne True si l'envoi a réussi."""
    if not destinataire:
        return False
    cfg = current_app.config
    ctx.setdefault("plateforme", cfg["PLATFORM_NAME"])
    ctx.setdefault("base_url", cfg["PUBLIC_BASE_URL"])
    ctx.setdefault("support", cfg["SUPPORT_EMAIL"])
    html = render_template(f"emails/{modele}.html", sujet=sujet, **ctx)
    texte = render_template(f"emails/{modele}.txt", sujet=sujet, **ctx)

    msg = EmailMessage()
    msg["Subject"] = sujet
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = destinataire
    msg["Message-ID"] = make_msgid(domain="tontineplus.sn")
    msg.set_content(texte)
    msg.add_alternative(html, subtype="html")

    erreur = None
    try:
        backend = cfg["MAIL_BACKEND"]
        if backend == "memory":
            OUTBOX.append({"to": destinataire, "subject": sujet, "text": texte, "html": html, "modele": modele})
        elif backend == "console":
            current_app.logger.info("E-mail (console) à %s : %s\n%s", destinataire, sujet, texte)
        else:
            _smtp(cfg, msg)
    except Exception as e:                                    # réseau, authentification, refus du serveur
        erreur = str(e)[:250]
        current_app.logger.warning("Échec d'envoi d'e-mail à %s : %s", destinataire, erreur)
    try:
        execute("""INSERT INTO email_envoye (id_utilisateur, destinataire, modele, sujet, statut, erreur)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (id_utilisateur, destinataire[:120], modele, sujet[:200], "Échec" if erreur else "Envoyé", erreur))
    except Exception:                                         # le journal ne doit pas bloquer l'envoi
        current_app.logger.exception("Journal des e-mails indisponible")
    return erreur is None


def _smtp(cfg, msg):
    contexte = ssl.create_default_context()
    if cfg["MAIL_USE_SSL"]:
        serveur = smtplib.SMTP_SSL(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=15, context=contexte)
    else:
        serveur = smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=15)
    with serveur as s:
        if cfg["MAIL_USE_TLS"] and not cfg["MAIL_USE_SSL"]:
            s.starttls(context=contexte)
        if cfg["MAIL_USERNAME"]:
            s.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
        s.send_message(msg)
