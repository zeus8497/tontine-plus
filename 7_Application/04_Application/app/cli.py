"""Commandes d'exploitation : flask init-db, flask creer-super-admin, flask taches-quotidiennes."""
import os
from pathlib import Path

import click
import psycopg
from werkzeug.security import generate_password_hash

from . import services
from .db import execute, one
from .security import normaliser_email, normaliser_telephone, politique_mot_de_passe

SQL_DIR = Path(os.environ.get("SQL_DIR", "/srv/sql"))


def register(app):
    @app.cli.command("init-db")
    @click.option("--demo/--sans-demo", default=lambda: os.environ.get("LOAD_DEMO_DATA", "false").lower() == "true")
    def init_db(demo):
        """Crée le schéma au premier démarrage (sans jamais écraser une base existante)."""
        url = app.config["DATABASE_URL"]
        with psycopg.connect(url, autocommit=True) as conn:
            # Verrou consultatif : un seul conteneur initialise la base même si plusieurs démarrent ensemble
            conn.execute("SELECT pg_advisory_lock(4242)")
            try:
                existe = conn.execute("SELECT to_regclass('tontine.utilisateur') IS NOT NULL").fetchone()[0]
                if existe:
                    click.echo("Base déjà initialisée : rien à faire.")
                    return
                # Une seule transaction : en cas d'erreur, rien n'est créé et le prochain démarrage réessaie
                with conn.transaction():
                    click.echo("Création du schéma Tontine+…")
                    conn.execute((SQL_DIR / "01_schema_tontine_plus.sql").read_text(encoding="utf-8"))
                    if demo:
                        click.echo("Chargement des données de démonstration…")
                        conn.execute((SQL_DIR / "02_donnees_test.sql").read_text(encoding="utf-8"))
                click.echo("Base prête.")
            finally:
                conn.execute("SELECT pg_advisory_unlock(4242)")

    @app.cli.command("creer-super-admin")
    @click.option("--telephone", default=lambda: os.environ.get("SUPERADMIN_TELEPHONE", ""))
    @click.option("--email", default=lambda: os.environ.get("SUPERADMIN_EMAIL", ""))
    @click.option("--nom", default="Super")
    @click.option("--prenom", default="Admin")
    @click.option("--si-absent", is_flag=True, help="Ne fait rien si ce compte existe déjà (démarrage du conteneur).")
    def creer_super_admin(telephone, email, nom, prenom, si_absent):
        """Crée (ou promeut) le compte super admin. Mot de passe lu dans SUPERADMIN_PASSWORD ou demandé."""
        tel = normaliser_telephone(telephone)
        if not tel:
            raise click.UsageError("Téléphone invalide (--telephone ou SUPERADMIN_TELEPHONE).")
        if si_absent and one("SELECT 1 FROM utilisateur WHERE telephone = %s", (tel,)):
            click.echo("Super admin déjà présent.")
            return
        email = normaliser_email(email) if email else None
        mdp = os.environ.get("SUPERADMIN_PASSWORD") or click.prompt("Mot de passe", hide_input=True,
                                                                    confirmation_prompt=True)
        if err := politique_mot_de_passe(mdp):
            raise click.UsageError(err)
        if one("SELECT 1 FROM utilisateur WHERE telephone = %s", (tel,)):
            execute("UPDATE utilisateur SET role_plateforme = 'Super admin', mot_de_passe_hash = %s, "
                    "statut_compte = 'Actif' WHERE telephone = %s", (generate_password_hash(mdp), tel),
                    motif="Création du super admin en ligne de commande")
        else:
            execute("""INSERT INTO utilisateur (nom, prenom, telephone, email, email_verifie_le, commune, role_plateforme,
                                                statut_kyc, mot_de_passe_hash)
                       VALUES (%s, %s, %s, %s, CASE WHEN %s::text IS NULL THEN NULL ELSE now() END, 'Plateforme',
                               'Super admin', 'Vérifié', %s)""",
                    (nom, prenom, tel, email, email, generate_password_hash(mdp)))
        click.echo(f"Super admin prêt : {tel}. La double authentification sera exigée à la première connexion.")

    @app.cli.command("taches-quotidiennes")
    def taches():
        """Retards, pénalités, prêts en défaut, escalade des litiges."""
        click.echo(services.taches_quotidiennes())
