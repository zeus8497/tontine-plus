"""Accès PostgreSQL : pool de connexions et requêtes paramétrées uniquement.

Chaque transaction renseigne tontine.id_utilisateur et tontine.motif : les déclencheurs
d'audit du schéma enregistrent ainsi l'auteur et la justification de chaque modification.
"""
from contextlib import contextmanager

from flask import g
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool = None


def init_app(app):
    global _pool
    if _pool is None and app.config.get("DATABASE_URL"):
        _pool = ConnectionPool(
            app.config["DATABASE_URL"], min_size=1, max_size=10, open=True,
            kwargs={"row_factory": dict_row, "options": "-c search_path=tontine"},
        )


def _uid():
    try:
        u = g.get("user")
    except RuntimeError:          # hors requête (commandes CLI)
        return None
    return u["id_utilisateur"] if u else None


@contextmanager
def transaction(motif=None, uid=None):
    """Ouvre une transaction : commit si tout réussit, rollback sinon."""
    with _pool.connection() as conn:
        with conn.cursor() as cur:
            auteur = uid if uid is not None else _uid()
            cur.execute(
                "SELECT set_config('tontine.id_utilisateur', %s, true), set_config('tontine.motif', %s, true)",
                (str(auteur) if auteur else "", (motif or "")[:255]),
            )
            yield cur


def query(sql, params=None):
    with transaction() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=None, motif=None):
    with transaction(motif) as cur:
        cur.execute(sql, params)
        return cur.fetchone() if cur.description else None
