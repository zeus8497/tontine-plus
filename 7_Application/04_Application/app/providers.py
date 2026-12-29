"""Connecteurs de paiement mobile : Wave, Orange Money, et un bac à sable pour la démo.

Principe de sécurité commun : une notification (webhook) n'est jamais crue sur parole.
On vérifie sa signature ou son jeton, PUIS on interroge l'API de l'opérateur pour lire
le statut réel du paiement avant de confirmer la transaction.
"""
import hashlib
import hmac
import time
import uuid

import requests
from flask import current_app, url_for

TIMEOUT = 15


class ErreurPaiement(Exception):
    pass


class Session:
    def __init__(self, session_externe, url_paiement, jeton_notification=None):
        self.session_externe = session_externe
        self.url_paiement = url_paiement
        self.jeton_notification = jeton_notification


def _url(endpoint, **kw):
    return current_app.config["PUBLIC_BASE_URL"] + url_for(endpoint, **kw)


# ---------------------------------------------------------------- Wave
class Wave:
    nom = "Wave"

    def __init__(self, cfg):
        self.base = cfg["WAVE_API_BASE"]
        self.cle = cfg["WAVE_API_KEY"]
        self.secret = cfg["WAVE_WEBHOOK_SECRET"]
        if not self.cle or not self.secret:
            raise ErreurPaiement("Wave n'est pas configuré (WAVE_API_KEY, WAVE_WEBHOOK_SECRET).")

    def _entetes(self, idem=None):
        h = {"Authorization": f"Bearer {self.cle}", "Content-Type": "application/json"}
        if idem:
            h["Idempotency-Key"] = idem
        return h

    def creer(self, montant, ref_locale, id_transaction):
        r = requests.post(f"{self.base}/v1/checkout/sessions", timeout=TIMEOUT, headers=self._entetes(ref_locale), json={
            "amount": str(int(montant)), "currency": "XOF", "client_reference": ref_locale,
            "success_url": _url("paiements.retour", id_transaction=id_transaction),
            "error_url": _url("paiements.retour", id_transaction=id_transaction),
        })
        if r.status_code >= 300:
            raise ErreurPaiement(f"Wave a refusé la création du paiement ({r.status_code}).")
        d = r.json()
        return Session(d["id"], d["wave_launch_url"])

    def verifier_signature(self, corps: bytes, entetes) -> bool:
        """En-tête Wave-Signature : t=<horodatage>,v1=<hmac-sha256 hex>[,v1=...]."""
        sig = entetes.get("Wave-Signature", "")
        parts = [p.split("=", 1) for p in sig.split(",") if "=" in p]
        t = next((v for k, v in parts if k == "t"), None)
        v1 = [v for k, v in parts if k == "v1"]
        if not t or not v1 or not t.isdigit() or abs(time.time() - int(t)) > 300:
            return False
        texte = corps.decode("utf-8")
        attendues = {hmac.new(self.secret.encode(), (t + texte).encode(), hashlib.sha256).hexdigest(),
                     hmac.new(self.secret.encode(), (t + "." + texte).encode(), hashlib.sha256).hexdigest()}
        return any(hmac.compare_digest(s, a) for s in v1 for a in attendues)

    def session_depuis_notification(self, donnees):
        return (donnees.get("data") or {}).get("id")

    def statut(self, session, montant_attendu):
        """True = payé, False = échec définitif, None = encore en attente."""
        r = requests.get(f"{self.base}/v1/checkout/sessions/{session['session_externe']}",
                         headers=self._entetes(), timeout=TIMEOUT)
        if r.status_code >= 300:
            raise ErreurPaiement(f"Wave : statut illisible ({r.status_code}).")
        d = r.json()
        if d.get("payment_status") == "succeeded":
            return int(float(d.get("amount", 0))) == int(montant_attendu), d
        if d.get("checkout_status") == "expired" or d.get("payment_status") == "cancelled":
            return False, d
        return None, d


# ---------------------------------------------------------------- Orange Money
class OrangeMoney:
    """Orange Money Web Payment (API Orange Developer).

    Les URL sont configurables : Orange et Sonatel fournissent les adresses définitives
    (sandbox puis production) avec les identifiants marchands. À valider avec leur documentation.
    """
    nom = "Orange Money"

    def __init__(self, cfg):
        self.cfg = cfg
        for k in ("OM_CLIENT_ID", "OM_CLIENT_SECRET", "OM_MERCHANT_KEY", "OM_TOKEN_URL", "OM_WEBPAY_URL", "OM_STATUS_URL"):
            if not cfg.get(k):
                raise ErreurPaiement(f"Orange Money n'est pas configuré ({k}).")

    def _jeton(self):
        r = requests.post(self.cfg["OM_TOKEN_URL"], timeout=TIMEOUT, data={"grant_type": "client_credentials"},
                          auth=(self.cfg["OM_CLIENT_ID"], self.cfg["OM_CLIENT_SECRET"]))
        if r.status_code >= 300:
            raise ErreurPaiement("Orange Money : authentification refusée.")
        return r.json()["access_token"]

    def creer(self, montant, ref_locale, id_transaction):
        r = requests.post(self.cfg["OM_WEBPAY_URL"], timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {self._jeton()}", "Accept": "application/json"},
                          json={
                              "merchant_key": self.cfg["OM_MERCHANT_KEY"], "currency": self.cfg["OM_CURRENCY"],
                              "order_id": ref_locale, "amount": int(montant), "lang": "fr", "reference": "Tontine+",
                              "return_url": _url("paiements.retour", id_transaction=id_transaction),
                              "cancel_url": _url("paiements.retour", id_transaction=id_transaction),
                              "notif_url": _url("webhooks.webhook_orange"),
                          })
        if r.status_code >= 300:
            raise ErreurPaiement(f"Orange Money a refusé la création du paiement ({r.status_code}).")
        d = r.json()
        return Session(d["pay_token"], d["payment_url"], d.get("notif_token"))

    def verifier_notification(self, donnees, session) -> bool:
        jeton = donnees.get("notif_token", "")
        return bool(session and session["jeton_notification"]) and hmac.compare_digest(jeton, session["jeton_notification"])

    def statut(self, session, montant_attendu):
        r = requests.post(self.cfg["OM_STATUS_URL"], timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {self._jeton()}", "Accept": "application/json"},
                          json={"order_id": str(session["reference_locale"]), "amount": int(montant_attendu),
                                "pay_token": session["session_externe"]})
        if r.status_code >= 300:
            raise ErreurPaiement(f"Orange Money : statut illisible ({r.status_code}).")
        d = r.json()
        s = (d.get("status") or "").upper()
        if s == "SUCCESS":
            return True, d
        if s in ("FAILED", "EXPIRED", "CANCELLED"):
            return False, d
        return None, d


# ---------------------------------------------------------------- Bac à sable (démo)
class Sandbox:
    """Simule un opérateur : page de paiement interne + notification signée HMAC."""
    nom = "Sandbox"

    def __init__(self, cfg):
        self.secret = cfg["SANDBOX_WEBHOOK_SECRET"] or cfg["SECRET_KEY"]

    def creer(self, montant, ref_locale, id_transaction):
        sid = "SBX-" + uuid.uuid4().hex[:20].upper()
        return Session(sid, url_for("paiements.sandbox_caisse", session_externe=sid))

    def signer(self, corps: bytes) -> str:
        return hmac.new(self.secret.encode(), corps, hashlib.sha256).hexdigest()

    def verifier_signature(self, corps: bytes, entetes) -> bool:
        return hmac.compare_digest(entetes.get("X-Sandbox-Signature", ""), self.signer(corps))

    def statut(self, session, montant_attendu):
        return None, {}       # le bac à sable n'a pas d'API : seule la notification signée fait foi


def fournisseur(mode_paiement):
    """mode_paiement : 'Wave' ou 'Orange Money'. En mode sandbox, les deux sont simulés."""
    cfg = current_app.config
    if cfg["PAYMENT_MODE"] == "sandbox":
        return Sandbox(cfg)
    if mode_paiement == "Wave":
        return Wave(cfg)
    if mode_paiement == "Orange Money":
        return OrangeMoney(cfg)
    raise ErreurPaiement("Mode de paiement non pris en charge.")
