"""Règles de gestion de Tontine+ (celles que la base ne peut pas porter seule)."""
import calendar
import secrets
from datetime import date, timedelta

from .db import execute, one, query, transaction

SCORE_MIN_PRET = 40


class RegleMetier(Exception):
    """Violation d'une règle de gestion : message destiné à l'utilisateur."""


# ---------------------------------------------------------------- notifications
def notifier(cur, id_utilisateur, type_notif, message, canal="App"):
    cur.execute("INSERT INTO notification (id_utilisateur, type_notif, canal, message) VALUES (%s, %s, %s, %s)",
                (id_utilisateur, type_notif, canal, message[:500]))


def notifier_gestionnaires(cur, id_groupe, type_notif, message):
    cur.execute("SELECT id_utilisateur FROM adhesion WHERE id_groupe = %s AND date_sortie IS NULL "
                "AND role_groupe IN ('Admin','Trésorier')", (id_groupe,))
    for r in cur.fetchall():
        notifier(cur, r["id_utilisateur"], type_notif, message)


def notifier_super_admins(cur, type_notif, message):
    cur.execute("SELECT id_utilisateur FROM utilisateur WHERE role_plateforme = 'Super admin' "
                "AND statut_compte = 'Actif'")
    for r in cur.fetchall():
        notifier(cur, r["id_utilisateur"], type_notif, message)


# ---------------------------------------------------------------- cycles
def _ajouter_mois(d, n):
    m = d.month - 1 + n
    annee, mois = d.year + m // 12, m % 12 + 1
    return date(annee, mois, min(d.day, calendar.monthrange(annee, mois)[1]))


def date_tour(debut, frequence, i):
    if frequence == "Hebdomadaire":
        return debut + timedelta(weeks=i)
    if frequence == "Bimensuelle":
        return debut + timedelta(weeks=2 * i)
    return _ajouter_mois(debut, i)


def creer_cycle(id_groupe, libelle, montant, frequence, date_debut, mode, taux_penalite, adhesions, motif=None):
    """Crée un cycle complet : participations, un tour par participant, cotisations attendues.

    `adhesions` est la liste ordonnée des adhésions participantes (l'ordre sert en « Ordre fixe »).
    """
    if len(adhesions) < 2:
        raise RegleMetier("Un cycle demande au moins 2 participants.")
    if len(set(adhesions)) != len(adhesions):
        raise RegleMetier("Un participant est sélectionné deux fois.")
    if montant <= 0:
        raise RegleMetier("Le montant de la cotisation doit être positif.")
    if not 0 <= taux_penalite <= 10:
        raise RegleMetier("Le taux de pénalité journalier doit être compris entre 0 et 10 %.")
    if len(adhesions) > 100:
        raise RegleMetier("Un cycle compte au plus 100 participants.")

    ordre = list(adhesions)
    if mode == "Tirage au sort":
        secrets.SystemRandom().shuffle(ordre)           # tirage non prédictible
    attribue = mode in ("Tirage au sort", "Ordre fixe")

    with transaction(motif) as cur:
        cur.execute("SELECT COUNT(*) AS n FROM adhesion WHERE id_groupe = %s AND date_sortie IS NULL "
                    "AND id_adhesion = ANY(%s)", (id_groupe, adhesions))
        if cur.fetchone()["n"] != len(adhesions):
            raise RegleMetier("Tous les participants doivent être membres actifs de la tontine.")
        cur.execute("""INSERT INTO cycle (id_groupe, libelle, montant_cotisation, frequence, date_debut, nb_tours,
                                          mode_attribution, taux_penalite_jour, statut)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'En cours') RETURNING id_cycle""",
                    (id_groupe, libelle, montant, frequence, date_debut, len(ordre), mode, taux_penalite))
        id_cycle = cur.fetchone()["id_cycle"]
        part = {}
        for a in ordre:
            cur.execute("INSERT INTO participation (id_cycle, id_adhesion) VALUES (%s, %s) RETURNING id_participation",
                        (id_cycle, a))
            part[a] = cur.fetchone()["id_participation"]
        pot = montant * len(ordre)
        for i, a in enumerate(ordre):
            cur.execute("""INSERT INTO tour (id_cycle, numero, date_echeance, id_beneficiaire, montant_prevu, statut)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        (id_cycle, i + 1, date_tour(date_debut, frequence, i), part[a] if attribue else None, pot,
                         "Collecte en cours" if i == 0 else "Planifié"))
        cur.execute("""INSERT INTO cotisation (id_tour, id_participation, id_cycle, montant_du)
                       SELECT t.id_tour, p.id_participation, t.id_cycle, %s * p.nb_parts
                       FROM tour t JOIN participation p ON p.id_cycle = t.id_cycle
                       WHERE t.id_cycle = %s ORDER BY t.id_tour, p.id_participation""", (montant, id_cycle))
        cur.execute("""SELECT a.id_utilisateur FROM participation p JOIN adhesion a USING (id_adhesion)
                       WHERE p.id_cycle = %s""", (id_cycle,))
        for r in cur.fetchall():
            notifier(cur, r["id_utilisateur"], "Rappel échéance",
                     f"Nouveau cycle « {libelle} » : {len(ordre)} tours de {montant} FCFA ({frequence.lower()}).")
    return id_cycle


def attribuer_beneficiaire(id_tour, id_participation, motif=None):
    with transaction(motif) as cur:
        cur.execute("SELECT * FROM tour WHERE id_tour = %s FOR UPDATE", (id_tour,))
        t = cur.fetchone()
        if t["statut"] == "Versé":
            raise RegleMetier("Ce tour est déjà versé.")
        cur.execute("SELECT 1 FROM tour WHERE id_cycle = %s AND id_beneficiaire = %s AND id_tour <> %s",
                    (t["id_cycle"], id_participation, id_tour))
        if cur.fetchone():
            raise RegleMetier("Ce participant a déjà un tour dans ce cycle (RG5).")
        cur.execute("UPDATE tour SET id_beneficiaire = %s WHERE id_tour = %s", (id_participation, id_tour))


# ---------------------------------------------------------------- paiements
def montant_restant(id_cotisation):
    c = one("SELECT montant_du - montant_paye AS reste FROM cotisation WHERE id_cotisation = %s", (id_cotisation,))
    return int(c["reste"]) if c else 0


def enregistrer_especes(id_groupe, id_cotisation, montant, motif=None):
    """Paiement en espèces saisi par le trésorier : confirmé immédiatement (le déclencheur met à jour la cotisation)."""
    c = one("""SELECT c.*, a.id_utilisateur FROM cotisation c JOIN participation p USING (id_participation)
               JOIN adhesion a USING (id_adhesion) JOIN cycle cy ON cy.id_cycle = c.id_cycle
               WHERE c.id_cotisation = %s AND cy.id_groupe = %s""", (id_cotisation, id_groupe))
    if not c:
        raise RegleMetier("Cotisation introuvable dans cette tontine.")
    if c["statut"] in ("Payée", "Exonérée"):
        raise RegleMetier("Cette cotisation est déjà réglée.")
    if montant <= 0 or montant > c["montant_du"] - c["montant_paye"]:
        raise RegleMetier("Le montant doit être positif et ne pas dépasser le reste dû.")
    with transaction(motif) as cur:
        cur.execute("""INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_cotisation, sens, mode_paiement,
                                                    montant, statut)
                       VALUES (%s, %s, %s, 'Entrée', 'Espèces', %s, 'Confirmée')""",
                    (id_groupe, c["id_utilisateur"], id_cotisation, montant))
        notifier(cur, c["id_utilisateur"], "Versement",
                 f"Paiement en espèces de {montant} FCFA enregistré. Contestez-le dans Litiges s'il est inexact.")


def confirmer_transaction(id_transaction, succes, charge=None):
    """Applique le résultat d'un paiement mobile vérifié auprès de l'opérateur. Idempotent."""
    import json
    with transaction(uid=None) as cur:
        cur.execute("SELECT * FROM transaction_fin WHERE id_transaction = %s FOR UPDATE", (id_transaction,))
        t = cur.fetchone()
        if not t or t["statut"] != "Initiée":
            return t["statut"] if t else None          # déjà traité : rien à faire
        statut = "Confirmée" if succes else "Échouée"
        cur.execute("UPDATE transaction_fin SET statut = %s WHERE id_transaction = %s", (statut, id_transaction))
        cur.execute("UPDATE paiement_session SET date_retour = now(), charge_retour = %s WHERE id_transaction = %s",
                    (json.dumps(charge or {}, default=str), id_transaction))
        if not succes:
            notifier(cur, t["id_utilisateur"], "Versement", f"Paiement de {t['montant']} FCFA échoué ou annulé.")
            return statut
        notifier(cur, t["id_utilisateur"], "Versement",
                 f"Paiement de {t['montant']} FCFA via {t['mode_paiement']} confirmé.")
        if t["id_penalite"]:
            cur.execute("UPDATE penalite SET statut = 'Payée' WHERE id_penalite = %s", (t["id_penalite"],))
        if t["id_pret"]:
            _maj_pret_apres_remboursement(cur, t["id_pret"])
        if t["id_cotisation"]:
            cur.execute("""SELECT t.id_tour, t.numero, BOOL_AND(c.statut IN ('Payée','Exonérée')) AS complet
                           FROM cotisation c JOIN tour t USING (id_tour)
                           WHERE c.id_tour = (SELECT id_tour FROM cotisation WHERE id_cotisation = %s)
                           GROUP BY t.id_tour, t.numero""", (t["id_cotisation"],))
            r = cur.fetchone()
            if r and r["complet"]:
                notifier_gestionnaires(cur, t["id_groupe"], "Versement",
                                       f"Toutes les cotisations du tour {r['numero']} sont réglées : le pot peut être versé.")
        return statut


def _maj_pret_apres_remboursement(cur, id_pret):
    cur.execute("""SELECT p.*, a.id_utilisateur,
                          p.montant * (1 + p.taux_interet / 100) AS total_du,
                          COALESCE((SELECT SUM(montant) FROM transaction_fin
                                    WHERE id_pret = p.id_pret AND sens = 'Entrée' AND statut = 'Confirmée'), 0) AS rembourse
                   FROM pret p JOIN adhesion a USING (id_adhesion) WHERE p.id_pret = %s""", (id_pret,))
    p = cur.fetchone()
    if p["rembourse"] >= p["total_du"] and p["statut"] != "Soldé":
        cur.execute("UPDATE pret SET statut = 'Soldé' WHERE id_pret = %s", (id_pret,))
        cur.execute("SELECT ajuster_score(%s, 5, 'Prêt soldé', %s)", (p["id_utilisateur"], id_pret))


def verser_tour(id_groupe, id_tour, mode, reference, motif=None):
    """RG13 : le pot n'est versé que si toutes les cotisations du tour sont réglées."""
    t = one("""SELECT t.*, cy.id_groupe, a.id_utilisateur AS id_benef
               FROM tour t JOIN cycle cy USING (id_cycle)
               LEFT JOIN participation p ON p.id_participation = t.id_beneficiaire
               LEFT JOIN adhesion a ON a.id_adhesion = p.id_adhesion
               WHERE t.id_tour = %s AND cy.id_groupe = %s""", (id_tour, id_groupe))
    if not t:
        raise RegleMetier("Tour introuvable.")
    if t["statut"] == "Versé":
        raise RegleMetier("Ce tour est déjà versé.")
    if not t["id_benef"]:
        raise RegleMetier("Aucun bénéficiaire n'est attribué à ce tour.")
    if mode != "Espèces" and not reference:
        raise RegleMetier("La référence de l'opérateur est obligatoire pour un versement mobile.")
    if reference and one("SELECT 1 FROM transaction_fin WHERE reference_operateur = %s", (reference,)):
        raise RegleMetier("Cette référence d'opérateur est déjà enregistrée : vérifiez le transfert.")
    with transaction(motif) as cur:
        cur.execute("""SELECT COALESCE(SUM(montant_paye), 0) AS collecte,
                              BOOL_AND(statut IN ('Payée','Exonérée')) AS complet
                       FROM cotisation WHERE id_tour = %s""", (id_tour,))
        r = cur.fetchone()
        if not r["complet"]:
            raise RegleMetier("Toutes les cotisations du tour doivent être payées ou exonérées (RG13).")
        cur.execute("""INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_tour, sens, mode_paiement,
                                                    reference_operateur, montant, statut)
                       VALUES (%s, %s, %s, 'Sortie', %s, %s, %s, 'Confirmée')""",
                    (id_groupe, t["id_benef"], id_tour, mode, reference or None, r["collecte"]))
        cur.execute("UPDATE tour SET statut = 'Versé', montant_verse = %s, date_versement = now() WHERE id_tour = %s",
                    (r["collecte"], id_tour))
        cur.execute("""UPDATE tour SET statut = 'Collecte en cours'
                       WHERE id_cycle = %s AND numero = %s AND statut = 'Planifié'""", (t["id_cycle"], t["numero"] + 1))
        cur.execute("""UPDATE cycle SET statut = 'Terminé' WHERE id_cycle = %s
                       AND NOT EXISTS (SELECT 1 FROM tour WHERE id_cycle = %s AND statut <> 'Versé')""",
                    (t["id_cycle"], t["id_cycle"]))
        notifier(cur, t["id_benef"], "Versement", f"Vous avez reçu le pot du tour {t['numero']} : {r['collecte']} FCFA.")


# ---------------------------------------------------------------- prêts
def solde_caisse(id_groupe):
    r = one("SELECT solde FROM v_caisse_groupe WHERE id_groupe = %s", (id_groupe,))
    return int(r["solde"]) if r else 0


def decider_pret(id_groupe, id_pret, accorder, mode, reference, id_validateur, motif=None):
    p = one("""SELECT p.*, u.score_fiabilite, u.id_utilisateur FROM pret p JOIN adhesion a USING (id_adhesion)
               JOIN utilisateur u ON u.id_utilisateur = a.id_utilisateur
               WHERE p.id_pret = %s AND p.id_groupe = %s""", (id_pret, id_groupe))
    if not p or p["statut"] != "Demandé":
        raise RegleMetier("Ce prêt n'est pas en attente de décision.")
    with transaction(motif) as cur:
        if not accorder:
            cur.execute("UPDATE pret SET statut = 'Refusé' WHERE id_pret = %s", (id_pret,))
            notifier(cur, p["id_utilisateur"], "Prêt", f"Votre demande de prêt de {p['montant']} FCFA est refusée.")
            return
        if p["score_fiabilite"] < SCORE_MIN_PRET:
            raise RegleMetier(f"Score de fiabilité inférieur à {SCORE_MIN_PRET} : prêt impossible (RG14).")
        if p["montant"] > solde_caisse(id_groupe):
            raise RegleMetier("Le montant dépasse le solde de la caisse (RG14).")
        if mode != "Espèces" and not reference:
            raise RegleMetier("La référence de l'opérateur est obligatoire pour un décaissement mobile.")
        duree = max(1, (p["date_echeance"] - p["date_demande"]).days) if p["date_echeance"] else 90
        cur.execute("""UPDATE pret SET statut = 'En remboursement', date_octroi = CURRENT_DATE,
                              date_echeance = CURRENT_DATE + %s, id_validateur = %s WHERE id_pret = %s""",
                    (duree, id_validateur, id_pret))
        cur.execute("""INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_pret, sens, mode_paiement,
                                                    reference_operateur, montant, statut)
                       VALUES (%s, %s, %s, 'Sortie', %s, %s, %s, 'Confirmée')""",
                    (id_groupe, p["id_utilisateur"], id_pret, mode, reference or None, p["montant"]))
        notifier(cur, p["id_utilisateur"], "Prêt", f"Votre prêt de {p['montant']} FCFA est accordé.")


def reste_pret(id_pret):
    r = one("""SELECT p.montant * (1 + p.taux_interet / 100)
                      - COALESCE((SELECT SUM(montant) FROM transaction_fin WHERE id_pret = p.id_pret
                                  AND sens = 'Entrée' AND statut = 'Confirmée'), 0) AS reste
               FROM pret p WHERE id_pret = %s""", (id_pret,))
    return max(0, int(r["reste"])) if r else 0


# ---------------------------------------------------------------- tâches quotidiennes
def taches_quotidiennes(aujourdhui=None):
    """RG12, RG15 et prêts en défaut. Idempotent : peut tourner plusieurs fois par jour."""
    j = aujourdhui or date.today()
    bilan = {}
    with transaction(motif="Tâche quotidienne automatique") as cur:
        # RG12 : retards
        cur.execute("""UPDATE cotisation c SET statut = 'En retard' FROM tour t
                       WHERE t.id_tour = c.id_tour AND t.date_echeance < %s AND c.statut IN ('Attendue','Partielle')
                       RETURNING c.id_cotisation, c.id_participation, t.numero""", (j,))
        nouveaux = cur.fetchall()
        bilan["cotisations_en_retard"] = len(nouveaux)
        for c in nouveaux:
            cur.execute("""SELECT a.id_utilisateur FROM participation p JOIN adhesion a USING (id_adhesion)
                           WHERE p.id_participation = %s""", (c["id_participation"],))
            notifier(cur, cur.fetchone()["id_utilisateur"], "Retard",
                     f"Votre cotisation du tour {c['numero']} est en retard : une pénalité s'applique.", canal="SMS")
        # Pénalité = reste dû × taux journalier × jours de retard, recalculée tant que la cotisation n'est pas réglée
        cur.execute("""SELECT c.id_cotisation, (c.montant_du - c.montant_paye) * cy.taux_penalite_jour / 100
                              * (%s - t.date_echeance) AS montant
                       FROM cotisation c JOIN tour t USING (id_tour) JOIN cycle cy ON cy.id_cycle = c.id_cycle
                       WHERE c.statut = 'En retard' AND cy.taux_penalite_jour > 0""", (j,))
        for p in cur.fetchall():
            montant = round(p["montant"])
            if montant <= 0:
                continue
            cur.execute("""UPDATE penalite SET montant = %s, date_calcul = %s
                           WHERE id_cotisation = %s AND statut = 'Due' RETURNING id_penalite""",
                        (montant, j, p["id_cotisation"]))
            if not cur.fetchone():
                cur.execute("""INSERT INTO penalite (id_cotisation, motif, montant, date_calcul)
                               SELECT %s, 'Retard de paiement', %s, %s
                               WHERE NOT EXISTS (SELECT 1 FROM penalite WHERE id_cotisation = %s
                                                 AND statut = 'Payée' AND motif = 'Retard de paiement')""",
                            (p["id_cotisation"], montant, j, p["id_cotisation"]))
        # Prêts échus non soldés : en défaut, score -20
        cur.execute("""UPDATE pret p SET statut = 'En défaut' FROM adhesion a
                       WHERE a.id_adhesion = p.id_adhesion AND p.statut = 'En remboursement' AND p.date_echeance < %s
                       RETURNING p.id_pret, a.id_utilisateur""", (j,))
        defauts = cur.fetchall()
        bilan["prets_en_defaut"] = len(defauts)
        for p in defauts:
            cur.execute("SELECT ajuster_score(%s, -20, 'Défaut de prêt', %s)", (p["id_utilisateur"], p["id_pret"]))
            notifier(cur, p["id_utilisateur"], "Prêt", "Votre prêt a dépassé son échéance : il est déclaré en défaut.",
                     canal="SMS")
        # RG15 : litiges non résolus après 7 jours
        cur.execute("""UPDATE litige SET statut = 'Escaladé'
                       WHERE statut IN ('Ouvert','En médiation') AND date_ouverture < %s::timestamp - INTERVAL '7 days'
                       RETURNING id_litige""", (j,))
        esc = cur.fetchall()
        bilan["litiges_escalades"] = len(esc)
        if esc:
            notifier_super_admins(cur, "Litige", f"{len(esc)} litige(s) escaladé(s) après 7 jours sans résolution.")
    return bilan


# ---------------------------------------------------------------- tableaux de bord
def stats_groupe(id_groupe):
    return one("""SELECT
          (SELECT COUNT(*) FROM adhesion WHERE id_groupe = %(g)s AND date_sortie IS NULL) AS membres,
          (SELECT solde FROM v_caisse_groupe WHERE id_groupe = %(g)s) AS solde,
          (SELECT COUNT(*) FROM v_cotisation_detail WHERE id_groupe = %(g)s AND statut = 'En retard') AS retards,
          (SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) / NULLIF(COUNT(*), 0), 1)
             FROM v_cotisation_detail WHERE id_groupe = %(g)s AND date_echeance <= CURRENT_DATE) AS ponctualite,
          (SELECT COUNT(*) FROM pret WHERE id_groupe = %(g)s AND statut IN ('En remboursement','En défaut')) AS prets,
          (SELECT COUNT(*) FROM litige WHERE id_groupe = %(g)s AND statut NOT IN ('Résolu','Rejeté')) AS litiges
        """, {"g": id_groupe})
