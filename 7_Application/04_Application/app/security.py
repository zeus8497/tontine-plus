"""Authentification, contrôle d'accès par rôle et interventions du super admin."""
import re
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

from .db import execute, one

SUPER_ADMIN = "Super admin"
ROLES_GESTION = ("Admin", "Trésorier")          # gestion financière d'une tontine
ROLES_ADMIN = ("Admin",)
RE_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")


def charger_utilisateur():
    g.user = None
    uid = session.get("uid")
    if uid is None:
        return
    u = one("SELECT * FROM utilisateur WHERE id_utilisateur = %s", (uid,))
    # Compte supprimé, suspendu ou fermé : la session est invalidée immédiatement
    if not u or u["statut_compte"] != "Actif" or session.get("ver") != _version(u):
        session.clear()
        return
    g.user = u


def _version(u):
    """Empreinte du hash : un changement de mot de passe invalide les autres sessions."""
    return u["mot_de_passe_hash"][-16:]


def ouvrir_session(u, totp_ok):
    session.clear()                      # nouvelle session : protège contre la fixation de session
    session["uid"] = u["id_utilisateur"]
    session["ver"] = _version(u)
    session["totp_ok"] = totp_ok


def est_super_admin(u=None):
    u = u or g.get("user")
    return bool(u) and u["role_plateforme"] == SUPER_ADMIN


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not session.get("totp_ok"):
            # Super admin (ou utilisateur ayant activé la 2FA) : code TOTP exigé
            if g.user["totp_secret"]:
                return redirect(url_for("auth.totp"))
            if est_super_admin():
                return redirect(url_for("auth.totp_activation"))
        return view(*args, **kwargs)
    return wrapped


def super_admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not est_super_admin():
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def politique_mot_de_passe(mdp):
    """Retourne un message d'erreur, ou None si le mot de passe est acceptable."""
    if len(mdp) < 10:
        return "Le mot de passe doit contenir au moins 10 caractères."
    if not re.search(r"[A-Za-z]", mdp) or not re.search(r"\d", mdp):
        return "Le mot de passe doit contenir des lettres et des chiffres."
    return None


def normaliser_telephone(tel):
    tel = re.sub(r"[\s.()-]", "", tel or "")
    if re.fullmatch(r"7\d{8}", tel):          # numéro sénégalais saisi sans indicatif
        tel = "+221" + tel
    if re.fullmatch(r"00\d{9,15}", tel):
        tel = "+" + tel[2:]
    if not re.fullmatch(r"\+?\d{9,15}", tel):
        return None
    return tel


def normaliser_email(email):
    email = (email or "").strip().lower()
    return email if RE_EMAIL.match(email) and len(email) <= 120 else None


class AccesGroupe:
    """Résultat d'un contrôle d'accès à une tontine."""

    def __init__(self, groupe, role, intervention):
        self.groupe = groupe
        self.role = role                      # rôle dans le groupe, None pour le super admin non membre
        self.intervention = intervention      # True = action du super admin hors de ses propres groupes

    @property
    def gestion(self):
        return self.role in ROLES_GESTION or self.intervention

    @property
    def admin(self):
        return self.role in ROLES_ADMIN or self.intervention

    @property
    def super_admin(self):
        return est_super_admin()


def role_dans_groupe(id_groupe, uid):
    r = one("SELECT role_groupe FROM adhesion WHERE id_groupe = %s AND id_utilisateur = %s "
            "AND date_sortie IS NULL", (id_groupe, uid))
    return r["role_groupe"] if r else None


def acces_groupe(id_groupe, roles=None, ecriture=False):
    """Vérifie l'accès de l'utilisateur courant à une tontine.

    roles=None : tout membre ; sinon le rôle doit figurer dans `roles`.
    Le super admin passe toujours, mais en écriture il doit fournir un motif
    (champ motif_intervention), journalisé comme INTERVENTION.
    """
    groupe = one("SELECT * FROM groupe WHERE id_groupe = %s", (id_groupe,))
    if not groupe:
        abort(404)
    role = role_dans_groupe(id_groupe, g.user["id_utilisateur"])
    autorise = role is not None if roles is None else role in roles
    if autorise:
        if ecriture and groupe["statut"] != "Actif":
            flash("Cette tontine est suspendue : seules les consultations sont possibles.", "erreur")
            abort(403)
        return AccesGroupe(groupe, role, False)
    if est_super_admin():
        acces = AccesGroupe(groupe, role, True)
        if ecriture:
            exiger_motif_intervention(id_groupe)
        return acces
    abort(403)


def exiger_motif_intervention(id_groupe):
    motif = (request.form.get("motif_intervention") or "").strip()
    if len(motif) < 10:
        flash("Intervention du super admin : un motif d'au moins 10 caractères est obligatoire.", "erreur")
        abort(400)
    g.motif = motif
    execute("INSERT INTO journal_audit (id_utilisateur, action, table_cible, id_ligne, motif, nouvelle_valeur) "
            "VALUES (%s, 'INTERVENTION', 'groupe', %s, %s, jsonb_build_object('route', %s::text))",
            (g.user["id_utilisateur"], id_groupe, motif, request.path))
    return motif


def motif():
    """Motif de l'action en cours (transmis aux déclencheurs d'audit)."""
    return g.get("motif")


def journaliser(action, table, id_ligne, detail=None, motif_=None):
    execute("""INSERT INTO journal_audit (id_utilisateur, action, table_cible, id_ligne, motif, nouvelle_valeur)
               VALUES (%s, %s, %s, %s, %s, jsonb_build_object('detail', %s::text, 'ip', %s::text))""",
            (g.user["id_utilisateur"] if g.get("user") else None, action, table, id_ligne, motif_,
             detail, request.remote_addr))
