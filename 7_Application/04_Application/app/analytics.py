"""Indicateurs (KPIs) et séries temporelles : par tontine, par membre, pour toute la plateforme."""
from . import charts
from .db import one, query
from .filters import MOIS

_12_MOIS = """SELECT m::date AS mois FROM generate_series(date_trunc('month', CURRENT_DATE) - INTERVAL '11 months',
                                                        date_trunc('month', CURRENT_DATE), INTERVAL '1 month') m"""


def _lib_mois(d):
    return f"{MOIS[d.month - 1]} {str(d.year)[2:]}"


def _flux_mensuels(filtre_sql, params):
    rows = query(f"""WITH mois AS ({_12_MOIS})
        SELECT mois.mois,
               COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Entrée'), 0) AS entrees,
               COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Sortie'), 0) AS sorties
        FROM mois LEFT JOIN transaction_fin t
          ON date_trunc('month', t.date_heure) = mois.mois AND t.statut = 'Confirmée' {filtre_sql}
        GROUP BY mois.mois ORDER BY mois.mois""", params)
    return rows


# ---------------------------------------------------------------- une tontine
def kpis_tontine(id_groupe):
    return one("""SELECT
        (SELECT COUNT(*) FROM adhesion WHERE id_groupe = %(g)s AND date_sortie IS NULL) AS membres,
        (SELECT solde FROM v_caisse_groupe WHERE id_groupe = %(g)s) AS solde,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE id_groupe = %(g)s AND statut = 'Confirmée'
            AND sens = 'Entrée' AND id_cotisation IS NOT NULL) AS collecte,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE id_groupe = %(g)s AND statut = 'Confirmée'
            AND sens = 'Sortie' AND id_tour IS NOT NULL) AS verse,
        (SELECT ROUND(100.0 * SUM(LEAST(montant_paye, montant_du)) / NULLIF(SUM(montant_du), 0), 1)
           FROM v_cotisation_detail WHERE id_groupe = %(g)s AND date_echeance <= CURRENT_DATE
            AND statut <> 'Exonérée') AS recouvrement,
        (SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) / NULLIF(COUNT(*), 0), 1)
           FROM v_cotisation_detail WHERE id_groupe = %(g)s AND date_echeance <= CURRENT_DATE
            AND statut <> 'Exonérée') AS ponctualite,
        (SELECT COUNT(*) FROM v_cotisation_detail WHERE id_groupe = %(g)s AND statut = 'En retard') AS retards,
        (SELECT COALESCE(SUM(montant_du - montant_paye), 0) FROM v_cotisation_detail
          WHERE id_groupe = %(g)s AND statut = 'En retard') AS montant_retard,
        (SELECT COALESCE(SUM(pe.montant), 0) FROM penalite pe JOIN cotisation c USING (id_cotisation)
           JOIN cycle cy ON cy.id_cycle = c.id_cycle WHERE cy.id_groupe = %(g)s AND pe.statut = 'Due') AS penalites,
        (SELECT COUNT(*) FROM pret WHERE id_groupe = %(g)s AND statut IN ('En remboursement','En défaut')) AS prets,
        (SELECT COALESCE(SUM(p.montant * (1 + p.taux_interet / 100)
                 - COALESCE((SELECT SUM(t.montant) FROM transaction_fin t WHERE t.id_pret = p.id_pret
                             AND t.sens = 'Entrée' AND t.statut = 'Confirmée'), 0)), 0)
           FROM pret p WHERE p.id_groupe = %(g)s AND p.statut IN ('En remboursement','En défaut')) AS encours_prets,
        (SELECT COUNT(*) FROM litige WHERE id_groupe = %(g)s AND statut NOT IN ('Résolu','Rejeté')) AS litiges,
        (SELECT COUNT(*) FROM cycle WHERE id_groupe = %(g)s AND statut IN ('Ouvert','En cours')) AS cycles_actifs
        """, {"g": id_groupe})


def graphiques_tontine(id_groupe):
    flux = _flux_mensuels("AND t.id_groupe = %(g)s", {"g": id_groupe})
    mois = [_lib_mois(r["mois"]) for r in flux]
    entrees = [float(r["entrees"]) for r in flux]
    sorties = [float(r["sorties"]) for r in flux]
    avant = one("""SELECT COALESCE(SUM(CASE WHEN sens = 'Entrée' THEN montant ELSE -montant END), 0) AS s
                   FROM transaction_fin WHERE id_groupe = %s AND statut = 'Confirmée'
                     AND date_heure < date_trunc('month', CURRENT_DATE) - INTERVAL '11 months'""", (id_groupe,))["s"]
    solde, cumul = [], float(avant)
    for e, s in zip(entrees, sorties):
        cumul += e - s
        solde.append(cumul)

    modes = query("""SELECT mode_paiement, SUM(montant) AS total FROM transaction_fin
                     WHERE id_groupe = %s AND statut = 'Confirmée' AND sens = 'Entrée'
                     GROUP BY mode_paiement ORDER BY total DESC""", (id_groupe,))
    cycle = one("""SELECT * FROM cycle WHERE id_groupe = %s
                   ORDER BY (statut IN ('En cours','Ouvert')) DESC, date_debut DESC LIMIT 1""", (id_groupe,))
    tours = query("""SELECT t.numero, SUM(c.montant_du) AS du, SUM(LEAST(c.montant_paye, c.montant_du)) AS paye
                     FROM tour t JOIN cotisation c USING (id_tour) WHERE t.id_cycle = %s
                     GROUP BY t.numero ORDER BY t.numero""", (cycle["id_cycle"],)) if cycle else []
    total_modes = sum(float(m["total"]) for m in modes)
    return {
        "flux": charts.barres(mois, [("Entrées", entrees), ("Sorties", sorties)], "Entrées et sorties de caisse par mois"),
        "flux_legende": charts.legende(["Entrées", "Sorties"]),
        "flux_table": list(zip(mois, entrees, sorties)),
        "solde": charts.courbe(mois, solde, "Évolution du solde de caisse"),
        "modes": charts.anneau([(m["mode_paiement"], float(m["total"])) for m in modes], "Répartition des encaissements",
                               centre=_compact(total_modes), sous_titre="encaissés"),
        "modes_table": [(m["mode_paiement"], float(m["total"]), round(100 * float(m["total"]) / total_modes) if total_modes else 0)
                        for m in modes],
        "modes_legende": charts.legende([m["mode_paiement"] for m in modes]),
        "cycle": cycle,
        "tours": charts.barres([f"T{t['numero']}" for t in tours],
                               [("Attendu", [float(t["du"]) for t in tours]), ("Encaissé", [float(t["paye"]) for t in tours])],
                               "Recouvrement par tour", hauteur=200) if tours else None,
        "tours_legende": charts.legende(["Attendu", "Encaissé"]),
    }


def _compact(v):
    from .filters import compact
    return compact(v)


def classement_membres(id_groupe):
    """Ponctualité, montants et retards de chaque membre actif de la tontine."""
    return query("""SELECT a.id_adhesion, a.role_groupe, a.date_entree, u.id_utilisateur, u.prenom, u.nom, u.telephone,
                           u.email, u.statut_compte, u.score_fiabilite, v.palier,
                           COALESCE(SUM(d.montant_paye), 0) AS total_paye,
                           COUNT(d.id_cotisation) FILTER (WHERE d.statut = 'En retard') AS retards,
                           COALESCE(SUM(d.montant_du - d.montant_paye) FILTER (WHERE d.statut = 'En retard'), 0) AS reste_retard,
                           ROUND(100.0 * COUNT(*) FILTER (WHERE d.statut = 'Payée' AND d.jours_retard = 0
                                                         AND d.date_echeance <= CURRENT_DATE)
                                 / NULLIF(COUNT(*) FILTER (WHERE d.date_echeance <= CURRENT_DATE
                                                           AND d.statut <> 'Exonérée'), 0), 0) AS ponctualite
                    FROM adhesion a JOIN utilisateur u USING (id_utilisateur)
                    JOIN v_palier_membre v USING (id_utilisateur)
                    LEFT JOIN v_cotisation_detail d ON d.id_groupe = a.id_groupe AND d.id_utilisateur = a.id_utilisateur
                    WHERE a.id_groupe = %s AND a.date_sortie IS NULL
                    GROUP BY a.id_adhesion, u.id_utilisateur, v.palier
                    ORDER BY u.nom, u.prenom""", (id_groupe,))


# ---------------------------------------------------------------- un membre
def fiche_membre(id_groupe, id_utilisateur):
    k = one("""SELECT COALESCE(SUM(montant_paye), 0) AS total_paye,
                      COALESCE(SUM(montant_du) FILTER (WHERE date_echeance <= CURRENT_DATE), 0) AS total_du_echu,
                      COUNT(*) FILTER (WHERE statut = 'En retard') AS retards,
                      COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) AS a_l_heure,
                      COUNT(*) FILTER (WHERE date_echeance <= CURRENT_DATE AND statut <> 'Exonérée') AS echues
               FROM v_cotisation_detail WHERE id_groupe = %s AND id_utilisateur = %s""", (id_groupe, id_utilisateur))
    flux = _flux_mensuels("AND t.id_groupe = %(g)s AND t.id_utilisateur = %(u)s", {"g": id_groupe, "u": id_utilisateur})
    mois = [_lib_mois(r["mois"]) for r in flux]
    k["graphique"] = charts.barres(mois, [("Versé par le membre", [float(r["entrees"]) for r in flux]),
                                          ("Reçu par le membre", [float(r["sorties"]) for r in flux])],
                                   "Paiements du membre par mois", hauteur=200)
    k["legende"] = charts.legende(["Versé par le membre", "Reçu par le membre"])
    k["ponctualite"] = round(100 * k["a_l_heure"] / k["echues"]) if k["echues"] else None
    return k


# ---------------------------------------------------------------- un utilisateur, toutes ses tontines
def synthese_utilisateur(uid):
    k = one("""SELECT
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE id_utilisateur = %(u)s AND statut = 'Confirmée'
           AND sens = 'Entrée') AS total_verse,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE id_utilisateur = %(u)s AND statut = 'Confirmée'
           AND sens = 'Sortie') AS total_recu,
        (SELECT COALESCE(SUM(montant_du - montant_paye), 0) FROM v_cotisation_detail WHERE id_utilisateur = %(u)s
           AND statut IN ('Attendue','Partielle','En retard')) AS reste_du,
        (SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) / NULLIF(COUNT(*), 0))
           FROM v_cotisation_detail WHERE id_utilisateur = %(u)s AND date_echeance <= CURRENT_DATE
            AND statut <> 'Exonérée') AS ponctualite
        """, {"u": uid})
    flux = _flux_mensuels("AND t.id_utilisateur = %(u)s", {"u": uid})
    mois = [_lib_mois(r["mois"]) for r in flux]
    k["graphique"] = charts.barres(mois, [("Versé", [float(r["entrees"]) for r in flux]),
                                          ("Reçu", [float(r["sorties"]) for r in flux])],
                                   "Mes paiements et pots reçus par mois", hauteur=210)
    k["legende"] = charts.legende(["Versé", "Reçu"])
    return k


# ---------------------------------------------------------------- plateforme
def kpis_plateforme():
    return one("""SELECT
        (SELECT COUNT(*) FROM utilisateur) AS utilisateurs,
        (SELECT COUNT(*) FROM utilisateur WHERE statut_compte = 'Actif') AS utilisateurs_actifs,
        (SELECT COUNT(*) FROM utilisateur WHERE statut_compte = 'En attente') AS en_attente,
        (SELECT COUNT(*) FROM utilisateur WHERE date_inscription >= CURRENT_DATE - 30) AS nouveaux_30j,
        (SELECT COUNT(*) FROM groupe) AS tontines,
        (SELECT COUNT(*) FROM groupe WHERE statut = 'Actif') AS tontines_actives,
        (SELECT COUNT(*) FROM groupe WHERE statut = 'Suspendu') AS tontines_suspendues,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE statut = 'Confirmée' AND sens = 'Entrée') AS volume_total,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE statut = 'Confirmée' AND sens = 'Entrée'
           AND date_heure >= date_trunc('month', CURRENT_DATE)) AS volume_mois,
        (SELECT COALESCE(SUM(montant), 0) FROM transaction_fin WHERE statut = 'Confirmée' AND sens = 'Entrée'
           AND date_heure >= date_trunc('month', CURRENT_DATE) - INTERVAL '1 month'
           AND date_heure < date_trunc('month', CURRENT_DATE)) AS volume_mois_prec,
        (SELECT COALESCE(SUM(solde), 0) FROM v_caisse_groupe) AS caisses,
        (SELECT ROUND(100.0 * SUM(LEAST(montant_paye, montant_du)) / NULLIF(SUM(montant_du), 0), 1)
           FROM v_cotisation_detail WHERE date_echeance <= CURRENT_DATE AND statut <> 'Exonérée') AS recouvrement,
        (SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) / NULLIF(COUNT(*), 0), 1)
           FROM v_cotisation_detail WHERE date_echeance <= CURRENT_DATE AND statut <> 'Exonérée') AS ponctualite,
        (SELECT COUNT(*) FROM pret WHERE statut IN ('En remboursement','En défaut')) AS prets_encours,
        (SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'En défaut')
                 / NULLIF(COUNT(*) FILTER (WHERE statut IN ('En remboursement','Soldé','En défaut')), 0), 1)
           FROM pret) AS taux_defaut,
        (SELECT COUNT(*) FROM litige WHERE statut NOT IN ('Résolu','Rejeté')) AS litiges,
        (SELECT COUNT(*) FROM litige WHERE statut = 'Escaladé') AS escalades,
        (SELECT COUNT(*) FROM transaction_fin WHERE statut = 'Initiée' AND date_heure < now() - INTERVAL '1 hour') AS paiements_bloques,
        (SELECT COUNT(*) FROM email_envoye WHERE statut = 'Échec' AND date_envoi >= now() - INTERVAL '7 days') AS emails_echec
        """)


def graphiques_plateforme():
    flux = _flux_mensuels("", {})
    mois = [_lib_mois(r["mois"]) for r in flux]
    inscr = query(f"""WITH mois AS ({_12_MOIS})
        SELECT mois.mois, (SELECT COUNT(*) FROM utilisateur u WHERE u.date_inscription < mois.mois + INTERVAL '1 month') AS cumul
        FROM mois ORDER BY mois.mois""")
    modes = query("""SELECT mode_paiement, SUM(montant) AS total FROM transaction_fin
                     WHERE statut = 'Confirmée' AND sens = 'Entrée' GROUP BY mode_paiement ORDER BY total DESC""")
    paliers = query("""SELECT palier, COUNT(*) AS n FROM v_palier_membre GROUP BY palier
                       ORDER BY CASE palier WHEN 'Exemplaire' THEN 1 WHEN 'Très fiable' THEN 2 WHEN 'Fiable' THEN 3 ELSE 4 END""")
    total = sum(float(m["total"]) for m in modes)
    nb = sum(p["n"] for p in paliers)
    return {
        "flux": charts.barres(mois, [("Encaissé", [float(r["entrees"]) for r in flux]),
                                     ("Décaissé", [float(r["sorties"]) for r in flux])], "Volume mensuel de la plateforme"),
        "flux_legende": charts.legende(["Encaissé", "Décaissé"]),
        "flux_table": [(m, float(r["entrees"]), float(r["sorties"])) for m, r in zip(mois, flux)],
        "inscriptions": charts.courbe([_lib_mois(r["mois"]) for r in inscr], [float(r["cumul"]) for r in inscr],
                                      "Utilisateurs inscrits (cumul)", couleur=charts.SERIES[2], nom="Inscrits"),
        "modes": charts.anneau([(m["mode_paiement"], float(m["total"])) for m in modes], "Encaissements par moyen de paiement",
                               centre=_compact(total), sous_titre="encaissés"),
        "modes_legende": charts.legende([m["mode_paiement"] for m in modes]),
        "modes_table": [(m["mode_paiement"], float(m["total"]), round(100 * float(m["total"]) / total) if total else 0) for m in modes],
        "paliers": charts.anneau([(p["palier"], p["n"]) for p in paliers], "Répartition des membres par palier de fiabilité",
                                 centre=str(nb), sous_titre="membres"),
        "paliers_legende": charts.legende([p["palier"] for p in paliers]),
        "paliers_table": [(p["palier"], p["n"]) for p in paliers],
    }


def sante_tontines(q="", statut=""):
    """Tableau de santé de toutes les tontines, avec un indice composite 0-100."""
    return query("""WITH c AS (
            SELECT id_groupe,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE statut = 'Payée' AND jours_retard = 0) / NULLIF(COUNT(*), 0), 1) AS ponctualite,
                   ROUND(100.0 * SUM(LEAST(montant_paye, montant_du)) / NULLIF(SUM(montant_du), 0), 1) AS recouvrement,
                   COUNT(*) FILTER (WHERE statut = 'En retard') AS retards
            FROM v_cotisation_detail WHERE date_echeance <= CURRENT_DATE AND statut <> 'Exonérée' GROUP BY id_groupe),
          v AS (SELECT id_groupe, SUM(montant) AS volume FROM transaction_fin WHERE statut = 'Confirmée' AND sens = 'Entrée'
                GROUP BY id_groupe)
        SELECT g.id_groupe, g.nom, g.type_groupe, g.statut, g.date_creation, k.solde, COALESCE(v.volume, 0) AS volume,
               (SELECT COUNT(*) FROM adhesion a WHERE a.id_groupe = g.id_groupe AND a.date_sortie IS NULL) AS membres,
               (SELECT string_agg(u2.prenom || ' ' || u2.nom, ', ') FROM adhesion a2 JOIN utilisateur u2 USING (id_utilisateur)
                 WHERE a2.id_groupe = g.id_groupe AND a2.role_groupe = 'Admin' AND a2.date_sortie IS NULL) AS admins,
               (SELECT COUNT(*) FROM litige l WHERE l.id_groupe = g.id_groupe AND l.statut NOT IN ('Résolu','Rejeté')) AS litiges,
               c.ponctualite, c.recouvrement, COALESCE(c.retards, 0) AS retards,
               GREATEST(0, LEAST(100, ROUND(0.5 * COALESCE(c.ponctualite, 100) + 0.5 * COALESCE(c.recouvrement, 100)
                   - 5 * (SELECT COUNT(*) FROM litige l WHERE l.id_groupe = g.id_groupe AND l.statut NOT IN ('Résolu','Rejeté'))
               ))) AS sante
        FROM groupe g JOIN v_caisse_groupe k USING (id_groupe)
        LEFT JOIN c USING (id_groupe) LEFT JOIN v USING (id_groupe)
        WHERE (%(q)s = '' OR g.nom ILIKE '%%' || %(q)s || '%%')
          AND (%(s)s = '' OR g.statut = %(s)s)
        ORDER BY sante ASC, volume DESC""", {"q": q, "s": statut})
