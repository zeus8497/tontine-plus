"""Tests de bout en bout sur une vraie base PostgreSQL (celle de docker compose).

Lancement : docker compose run --rm web test
"""
import json
import os
import re
import secrets
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pyotp
import pytest
from werkzeug.security import generate_password_hash

from app import create_app, mail, services
from app.db import execute, one, query
from app.views.auth import connexion_oauth

MDP = "MotDePasse2026"


@pytest.fixture(scope="module")
def app():
    """Base dédiée aux tests (tontine_test), recréée à chaque exécution : la base de démonstration reste intacte."""
    url = os.environ["DATABASE_URL"]
    url_test = url.rsplit("/", 1)[0] + "/tontine_test"
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS tontine_test WITH (FORCE)")
        c.execute("CREATE DATABASE tontine_test")
    with psycopg.connect(url_test, autocommit=True) as c:
        c.execute((Path(os.environ.get("SQL_DIR", "/srv/sql")) / "01_schema_tontine_plus.sql").read_text(encoding="utf-8"))
    return create_app({"TESTING": True, "WTF_CSRF_ENABLED": False, "RATELIMIT_ENABLED": False,
                       "PAYMENT_MODE": "sandbox", "SECRET_KEY": "test-" + secrets.token_hex(8),
                       "SANDBOX_WEBHOOK_SECRET": "secret-test", "MAIL_BACKEND": "memory",
                       "DATABASE_URL": url_test})


def tel():
    return "+22178" + "".join(secrets.choice("0123456789") for _ in range(7))


def courriel(prefixe):
    return f"{prefixe.lower()}.{secrets.token_hex(4)}@exemple.sn"


def dernier_lien(destinataire, chemin):
    """Extrait du dernier e-mail envoyé à destinataire le lien contenant chemin (ex. /verifier-email/)."""
    m = next(m for m in reversed(mail.OUTBOX) if m["to"] == destinataire)
    url = next(u for u in re.findall(r"https?://\S+", m["text"]) if chemin in u)
    return urlparse(url).path


def inscrire(client, prenom):
    """Inscription par e-mail : compte en attente, puis confirmation par le lien reçu."""
    t, e = tel(), courriel(prenom)
    r = client.post("/inscription", data={"prenom": prenom, "nom": "Test", "email": e, "telephone": t,
                                          "commune": "Dakar", "mot_de_passe": MDP, "confirmation": MDP, "cgu": "1"})
    assert r.status_code == 200 and "Vérifiez votre boîte mail" in r.get_data(as_text=True)
    assert one("SELECT statut_compte FROM utilisateur WHERE telephone = %s", (t,))["statut_compte"] == "En attente"
    assert client.post("/connexion", data={"identifiant": t, "mot_de_passe": MDP}).status_code == 403
    r = client.get(dernier_lien(e, "/verifier-email/"))
    assert r.status_code == 302
    u = one("SELECT * FROM utilisateur WHERE telephone = %s", (t,))
    assert u["statut_compte"] == "Actif" and u["email_verifie_le"] is not None
    return t


def connecter(client, ident, mdp=MDP):
    client.post("/deconnexion")
    return client.post("/connexion", data={"identifiant": ident, "mot_de_passe": mdp})


def uid(t):
    return one("SELECT id_utilisateur FROM utilisateur WHERE telephone = %s", (t,))["id_utilisateur"]


def test_parcours_complet(app):
    c = app.test_client()
    with app.app_context():
        ta, tb, tc, td = (inscrire(c, n) for n in ("Awa", "Bineta", "Coumba", "Dieynaba"))

        # --- Connexion par e-mail aussi bien que par téléphone
        email_a = one("SELECT email FROM utilisateur WHERE telephone = %s", (ta,))["email"]
        assert connecter(c, email_a.upper()).status_code == 302

        # --- A crée la tontine et en devient admin
        r = c.post("/tontines/nouvelle", data={"nom": "Natt test", "type_groupe": "Tontine"})
        gid = int(re.search(r"/tontines/(\d+)/", r.headers["Location"]).group(1))
        assert one("SELECT role_groupe FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s",
                   (gid, uid(ta)))["role_groupe"] == "Admin"

        # --- CRUD participants : ajout d'inscrits, invitation d'une nouvelle personne
        c.post(f"/tontines/{gid}/membres/", data={"telephone": tb, "role_groupe": "Trésorier"})
        c.post(f"/tontines/{gid}/membres/", data={"telephone": tc, "role_groupe": "Membre"})
        invite_tel, invite_mail = tel(), courriel("Fatou")
        r = c.post(f"/tontines/{gid}/membres/", data={"telephone": invite_tel, "email": invite_mail, "prenom": "Fatou",
                                                      "nom": "Invitée", "commune": "Thiès", "role_groupe": "Membre"})
        assert r.status_code == 302
        assert one("SELECT statut_compte FROM utilisateur WHERE telephone = %s", (invite_tel,))["statut_compte"] == "En attente"
        adh = {r["id_utilisateur"]: r["id_adhesion"] for r in query(
            "SELECT id_adhesion, id_utilisateur FROM adhesion WHERE id_groupe = %s", (gid,))}
        assert len(adh) == 4
        # Lecture : liste, fiche ; modification de l'identité tant que l'invitation n'est pas acceptée
        assert c.get(f"/tontines/{gid}/membres/").status_code == 200
        assert c.get(f"/tontines/{gid}/membres/{adh[uid(invite_tel)]}").status_code == 200
        c.post(f"/tontines/{gid}/membres/{adh[uid(invite_tel)]}/modifier",
               data={"role_groupe": "Secrétaire", "prenom": "Fatou", "nom": "Ndiaye", "telephone": invite_tel,
                     "email": invite_mail})
        assert one("SELECT nom FROM utilisateur WHERE telephone = %s", (invite_tel,))["nom"] == "Ndiaye"
        assert one("SELECT role_groupe FROM adhesion WHERE id_adhesion = %s", (adh[uid(invite_tel)],))["role_groupe"] == "Secrétaire"
        # L'invitée active son compte par le lien reçu
        lien = dernier_lien(invite_mail, "/invitation/")
        c.post("/deconnexion")
        assert c.post(lien, data={"mot_de_passe": MDP, "confirmation": MDP}).status_code == 302
        assert one("SELECT statut_compte FROM utilisateur WHERE telephone = %s", (invite_tel,))["statut_compte"] == "Actif"
        assert c.post(lien, data={"mot_de_passe": "Autre2026xyz", "confirmation": "Autre2026xyz"}).status_code in (302, 400)
        assert connecter(c, invite_tel).status_code == 302                 # le lien n'est plus réutilisable
        # Retrait puis réintégration de l'invitée
        connecter(c, ta)
        c.post(f"/tontines/{gid}/membres/{adh[uid(invite_tel)]}/retirer")
        assert one("SELECT date_sortie FROM adhesion WHERE id_adhesion = %s", (adh[uid(invite_tel)],))["date_sortie"]
        c.post(f"/tontines/{gid}/membres/{adh[uid(invite_tel)]}/reintegrer")
        assert one("SELECT COUNT(*) AS n FROM adhesion WHERE id_groupe = %s AND date_sortie IS NULL", (gid,))["n"] == 4
        c.post(f"/tontines/{gid}/membres/{one('SELECT id_adhesion FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s AND date_sortie IS NULL', (gid, uid(invite_tel)))['id_adhesion']}/retirer")

        # --- RG2 : impossible de rétrograder le dernier admin
        c.post(f"/tontines/{gid}/membres/{adh[uid(ta)]}/role", data={"role_groupe": "Membre"})
        assert one("SELECT role_groupe FROM adhesion WHERE id_adhesion = %s", (adh[uid(ta)],))["role_groupe"] == "Admin"

        # --- Cycle en ordre fixe : A, B, C
        debut = date.today() + timedelta(days=3)
        part = [adh[uid(t)] for t in (ta, tb, tc)]
        r = c.post(f"/tontines/{gid}/cycles/nouveau", data={
            "libelle": "Cycle test", "montant_cotisation": "10000", "frequence": "Mensuelle",
            "date_debut": debut.isoformat(), "mode_attribution": "Ordre fixe", "taux_penalite_jour": "1",
            "participants": [str(a) for a in part]})
        assert r.status_code == 302, r.data
        cid = one("SELECT id_cycle FROM cycle WHERE id_groupe = %s", (gid,))["id_cycle"]
        assert one("SELECT COUNT(*) AS n FROM tour WHERE id_cycle = %s", (cid,))["n"] == 3
        assert one("SELECT COUNT(*) AS n FROM cotisation WHERE id_cycle = %s", (cid,))["n"] == 9
        tour1 = one("SELECT id_tour FROM tour WHERE id_cycle = %s AND numero = 1", (cid,))["id_tour"]
        cot = {r["id_utilisateur"]: r["id_cotisation"] for r in query(
            "SELECT id_cotisation, id_utilisateur FROM v_cotisation_detail WHERE id_tour = %s", (tour1,))}
        # Un participant d'un cycle en cours ne peut pas être retiré
        c.post(f"/tontines/{gid}/membres/{adh[uid(tc)]}/retirer")
        assert one("SELECT date_sortie FROM adhesion WHERE id_adhesion = %s", (adh[uid(tc)],))["date_sortie"] is None

        # --- Contrôle d'accès : un membre simple ne gère pas, un inconnu ne voit rien
        connecter(c, tc)
        assert c.post(f"/tontines/{gid}/membres/", data={"telephone": td}).status_code == 403
        assert c.get(f"/tontines/{gid}/membres/{adh[uid(ta)]}").status_code == 403     # fiche d'autrui
        assert c.get(f"/tontines/{gid}/export/membres.csv").status_code == 403
        assert c.post(f"/tontines/{gid}/cycles/{cid}/cotisations/{cot[uid(ta)]}/especes",
                      data={"montant": "10000"}).status_code == 403
        assert c.get(f"/paiements/payer/cotisation/{cot[uid(ta)]}").status_code == 404   # cotisation d'autrui
        connecter(c, td)
        assert c.get(f"/tontines/{gid}").status_code == 403

        # --- C paie par Wave (bac à sable) : session, simulateur signé, confirmation
        connecter(c, tc)
        score_avant = one("SELECT score_fiabilite FROM utilisateur WHERE id_utilisateur = %s", (uid(tc),))["score_fiabilite"]
        r = c.post(f"/paiements/payer/cotisation/{cot[uid(tc)]}", data={"mode_paiement": "Wave", "montant": "10000"})
        assert r.status_code == 200
        s = one("""SELECT ps.* FROM paiement_session ps JOIN transaction_fin t USING (id_transaction)
                   WHERE t.id_cotisation = %s""", (cot[uid(tc)],))
        assert s and s["fournisseur"] == "Sandbox"
        corps = json.dumps({"session": s["session_externe"], "statut": "succes", "montant": 10000}).encode()
        r = c.post("/webhooks/sandbox", data=corps, headers={"X-Sandbox-Signature": "faux"},
                   content_type="application/json")
        assert r.status_code == 401                                        # notification falsifiée refusée
        assert one("SELECT statut FROM cotisation WHERE id_cotisation = %s", (cot[uid(tc)],))["statut"] == "Attendue"
        r = c.post(f"/paiements/sandbox/{s['session_externe']}", data={"resultat": "succes"})
        assert r.status_code == 302
        assert one("SELECT statut FROM cotisation WHERE id_cotisation = %s", (cot[uid(tc)],))["statut"] == "Payée"
        assert one("SELECT score_fiabilite FROM utilisateur WHERE id_utilisateur = %s",
                   (uid(tc),))["score_fiabilite"] == score_avant + 2

        # --- RG10 : transaction confirmée immuable
        with pytest.raises(psycopg.errors.RaiseException):
            execute("UPDATE transaction_fin SET montant = 1 WHERE id_transaction = %s", (s["id_transaction"],))

        # --- RG13 : versement refusé tant que tout n'est pas payé
        ref_versement = "WV-TEST-" + secrets.token_hex(4)
        connecter(c, tb)
        c.post(f"/tontines/{gid}/cycles/{cid}/tours/{tour1}/verser", data={"mode_paiement": "Espèces"})
        assert one("SELECT statut FROM tour WHERE id_tour = %s", (tour1,))["statut"] != "Versé"
        for u in (ta, tb):
            r = c.post(f"/tontines/{gid}/cycles/{cid}/cotisations/{cot[uid(u)]}/especes", data={"montant": "10000"})
            assert r.status_code == 302
        c.post(f"/tontines/{gid}/cycles/{cid}/tours/{tour1}/verser", data={"mode_paiement": "Wave", "reference": ref_versement})
        t1 = one("SELECT * FROM tour WHERE id_tour = %s", (tour1,))
        assert t1["statut"] == "Versé" and t1["montant_verse"] == 30000
        assert one("SELECT solde FROM v_caisse_groupe WHERE id_groupe = %s", (gid,))["solde"] == 0

        # --- Pages analytiques et exports (trésorier)
        for url in (f"/tontines/{gid}", f"/tontines/{gid}/finances", f"/tontines/{gid}/cycles",
                    f"/tontines/{gid}/cycles/{cid}", f"/tontines/{gid}/membres/", f"/tontines/{gid}/prets/",
                    f"/tontines/{gid}/litiges/", f"/tontines/{gid}/annonces", "/tableau-de-bord", "/profil",
                    "/notifications", "/tontines/"):
            assert c.get(url).status_code == 200, url
        r = c.get(f"/tontines/{gid}/export/transactions.csv")
        assert r.status_code == 200 and r.mimetype == "text/csv" and ref_versement in r.get_data(as_text=True)
        assert one("""SELECT COUNT(*) AS n FROM journal_audit WHERE action = 'EXPORT' AND id_ligne = %s""", (gid,))["n"] >= 1
        k = c.get(f"/tontines/{gid}").get_data(as_text=True)
        assert "<svg class=\"chart\"" in k and "Taux de recouvrement" in k

        # --- Annonce de l'admin, notifiée et envoyée par e-mail
        connecter(c, ta)
        nb_mails = len(mail.OUTBOX)
        c.post(f"/tontines/{gid}/annonces", data={"titre": "Réunion samedi", "contenu": "Rendez-vous à 10 h.", "email": "1"})
        assert one("SELECT COUNT(*) AS n FROM annonce WHERE id_groupe = %s", (gid,))["n"] == 1
        assert len(mail.OUTBOX) >= nb_mails + 3

        # --- Tâches quotidiennes : retard et pénalité sur le tour 2, puis relance groupée
        echeance2 = one("SELECT date_echeance FROM tour WHERE id_cycle = %s AND numero = 2", (cid,))["date_echeance"]
        bilan = services.taches_quotidiennes(echeance2 + timedelta(days=5))
        assert bilan["cotisations_en_retard"] >= 3
        pen = one("""SELECT pe.montant FROM penalite pe JOIN v_cotisation_detail d USING (id_cotisation)
                     WHERE d.id_cycle = %s AND d.numero_tour = 2 LIMIT 1""", (cid,))
        assert pen and pen["montant"] == 500          # 10 000 × 1 % × 5 jours
        nb_mails = len(mail.OUTBOX)
        c.post(f"/tontines/{gid}/relancer")
        assert any(m["modele"] == "relance" for m in mail.OUTBOX[nb_mails:])

        # --- Mot de passe oublié : lien à usage unique
        email_b = one("SELECT email FROM utilisateur WHERE telephone = %s", (tb,))["email"]
        c.post("/deconnexion")
        c.post("/mot-de-passe-oublie", data={"email": email_b})
        lien = dernier_lien(email_b, "/reinitialiser/")
        assert c.post(lien, data={"mot_de_passe": "Nouveau2026mdp", "confirmation": "Nouveau2026mdp"}).status_code == 302
        assert connecter(c, tb).status_code == 401
        assert connecter(c, tb, "Nouveau2026mdp").status_code == 302
        c.post("/deconnexion")
        assert c.get(lien).status_code in (302, 400)                     # jeton invalidé par le changement

        # --- Verrouillage après 5 échecs
        for _ in range(5):
            assert connecter(c, td, "mauvais-mot-de-passe").status_code == 401
        assert connecter(c, td).status_code == 429

        # --- Super admin : 2FA obligatoire, console, intervention motivée et tracée
        tsa = tel()
        execute("""INSERT INTO utilisateur (nom, prenom, telephone, commune, role_plateforme, mot_de_passe_hash)
                   VALUES ('Admin', 'Super', %s, 'Plateforme', 'Super admin', %s)""", (tsa, generate_password_hash(MDP)))
        r = connecter(c, tsa)
        assert "/connexion/activer-2fa" in r.headers["Location"]
        assert c.get("/admin/").status_code == 302                        # bloqué tant que la 2FA n'est pas active
        c.get("/connexion/activer-2fa")
        with c.session_transaction() as sess:
            secret = sess["totp_en_cours"]
        assert c.post("/connexion/activer-2fa", data={"code": pyotp.TOTP(secret).now()}).status_code == 302
        for url in ("/admin/", "/admin/tontines", "/admin/utilisateurs", "/admin/litiges", "/admin/annonces",
                    "/admin/emails", "/admin/audit", f"/tontines/{gid}"):
            assert c.get(url).status_code == 200, url
        r = c.get("/admin/export/tontines.csv")
        assert r.status_code == 200 and "Natt test" in r.get_data(as_text=True)
        c.post(f"/admin/tontines/{gid}/statut", data={"statut": "Suspendu", "motif_intervention": "court"})
        assert one("SELECT statut FROM groupe WHERE id_groupe = %s", (gid,))["statut"] == "Actif"
        c.post(f"/admin/tontines/{gid}/statut", data={"statut": "Suspendu",
                                                       "motif_intervention": "Suspicion de fraude signalée"})
        assert one("SELECT statut FROM groupe WHERE id_groupe = %s", (gid,))["statut"] == "Suspendu"
        assert one("""SELECT COUNT(*) AS n FROM journal_audit WHERE action = 'INTERVENTION' AND id_ligne = %s
                      AND motif = 'Suspicion de fraude signalée'""", (gid,))["n"] >= 1
        # Intervention sur une tontine dont il n'est pas membre : motif exigé
        assert c.post(f"/tontines/{gid}/membres/", data={"telephone": td}).status_code == 400
        # Annonce à toute la plateforme
        c.post("/admin/annonces", data={"titre": "Maintenance", "contenu": "Interruption dimanche de 2 h à 3 h."})
        assert one("SELECT COUNT(*) AS n FROM annonce WHERE id_groupe IS NULL AND titre = 'Maintenance'")["n"] == 1

        # Tontine suspendue : le paiement est bloqué pour les membres
        connecter(c, tc)
        cot2 = one("""SELECT id_cotisation FROM v_cotisation_detail WHERE id_cycle = %s AND numero_tour = 2
                      AND id_utilisateur = %s""", (cid, uid(tc)))["id_cotisation"]
        assert c.get(f"/paiements/payer/cotisation/{cot2}").status_code == 403

        # Journal d'audit en ajout seul ; e-mails journalisés
        with pytest.raises(psycopg.errors.RaiseException):
            execute("DELETE FROM journal_audit WHERE id_audit = (SELECT MIN(id_audit) FROM journal_audit)")
        assert one("SELECT COUNT(*) AS n FROM email_envoye WHERE destinataire = %s", (invite_mail,))["n"] >= 1


def test_oauth_google(app):
    """Profil Google vérifié : rattachement à un compte existant ou inscription simplifiée."""
    c = app.test_client()
    with app.app_context():
        sub, email = "g-" + secrets.token_hex(6), courriel("Google")
        with app.test_request_context():
            r = connexion_oauth({"sub": sub, "email": email, "email_verified": True,
                                 "given_name": "Khady", "family_name": "Sarr"})
            assert "/inscription/completer" in r.headers["Location"]
            # Adresse non vérifiée chez Google : refus
            r = connexion_oauth({"sub": sub, "email": email, "email_verified": False})
            assert "/connexion" in r.headers["Location"]
        with c.session_transaction() as sess:
            sess["oauth_profil"] = {"sub": sub, "email": email, "prenom": "Khady", "nom": "Sarr"}
        t = tel()
        r = c.post("/inscription/completer", data={"prenom": "Khady", "nom": "Sarr", "telephone": t,
                                                   "commune": "Rufisque", "cgu": "1"})
        assert r.status_code == 302
        u = one("SELECT * FROM utilisateur WHERE telephone = %s", (t,))
        assert u["google_sub"] == sub and u["statut_compte"] == "Actif" and u["email_verifie_le"]
        assert c.get("/tableau-de-bord").status_code == 200


def test_pages_publiques_et_entetes(app):
    c = app.test_client()
    with app.app_context():
        assert c.get("/").status_code == 200
        assert c.get("/sante").get_json() == {"statut": "ok"}
        r = c.get("/connexion")
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert "prototype" not in c.get("/").get_data(as_text=True).lower()
