-- =====================================================================
-- Tontine+ : 30 requêtes (10 simples, 10 intermédiaires, 10 avancées)
-- PostgreSQL 14+ ; exécuter après 01_schema_tontine_plus.sql
-- Les paramètres sont notés :nom (variables psql), ex. \set id_groupe 1
-- =====================================================================
SET search_path TO tontine;

-- =====================================================================
-- A. REQUÊTES SIMPLES
-- =====================================================================

-- S1. Groupes d'un utilisateur et son rôle dans chacun
SELECT g.nom, g.type_groupe, a.role_groupe, a.date_entree
FROM adhesion a JOIN groupe g ON g.id_groupe = a.id_groupe
WHERE a.id_utilisateur = :id_utilisateur AND a.date_sortie IS NULL
ORDER BY g.nom;

-- S2. Membres actifs d'un groupe, par ordre alphabétique
SELECT u.nom, u.prenom, u.telephone, a.role_groupe
FROM adhesion a JOIN utilisateur u ON u.id_utilisateur = a.id_utilisateur
WHERE a.id_groupe = :id_groupe AND a.date_sortie IS NULL
ORDER BY u.nom, u.prenom;

-- S3. Cycles en cours avec leur montant et leur fréquence
SELECT g.nom AS groupe, c.libelle, c.montant_cotisation, c.frequence, c.date_debut, c.nb_tours
FROM cycle c JOIN groupe g ON g.id_groupe = c.id_groupe
WHERE c.statut = 'En cours'
ORDER BY c.date_debut;

-- S4. Échéancier d'un cycle : tours, dates et bénéficiaires
SELECT t.numero, t.date_echeance, u.prenom || ' ' || u.nom AS beneficiaire, t.montant_prevu, t.statut
FROM tour t
LEFT JOIN participation p ON p.id_participation = t.id_beneficiaire
LEFT JOIN adhesion a      ON a.id_adhesion = p.id_adhesion
LEFT JOIN utilisateur u   ON u.id_utilisateur = a.id_utilisateur
WHERE t.id_cycle = :id_cycle
ORDER BY t.numero;

-- S5. Cotisations en retard
SELECT id_cotisation, id_groupe, numero_tour, date_echeance, id_utilisateur,
       montant_du - montant_paye AS reste_du, jours_retard
FROM v_cotisation_detail
WHERE statut = 'En retard'
ORDER BY jours_retard DESC;

-- S6. Transactions Wave confirmées du mois en cours
SELECT id_transaction, id_groupe, id_utilisateur, sens, montant, reference_operateur, date_heure
FROM transaction_fin
WHERE mode_paiement = 'Wave' AND statut = 'Confirmée'
  AND date_heure >= date_trunc('month', CURRENT_DATE)
ORDER BY date_heure DESC;

-- S7. Prêts en cours d'un groupe
SELECT p.id_pret, u.prenom || ' ' || u.nom AS emprunteur, p.montant, p.taux_interet,
       p.date_octroi, p.date_echeance, p.statut
FROM pret p
JOIN adhesion a    ON a.id_adhesion = p.id_adhesion
JOIN utilisateur u ON u.id_utilisateur = a.id_utilisateur
WHERE p.id_groupe = :id_groupe AND p.statut IN ('Accordé','En remboursement')
ORDER BY p.date_echeance;

-- S8. Litiges non clôturés
SELECT id_litige, id_groupe, type_litige, statut, date_ouverture
FROM litige
WHERE statut IN ('Ouvert','En médiation','Escaladé')
ORDER BY date_ouverture;

-- S9. Notifications non lues d'un utilisateur
SELECT type_notif, canal, message, date_envoi
FROM notification
WHERE id_utilisateur = :id_utilisateur AND est_lue = FALSE
ORDER BY date_envoi DESC;

-- S10. Score et palier d'un membre
SELECT prenom, nom, score_fiabilite, palier
FROM v_palier_membre
WHERE id_utilisateur = :id_utilisateur;

-- =====================================================================
-- B. REQUÊTES INTERMÉDIAIRES
-- =====================================================================

-- I1. Nombre de membres actifs par groupe
SELECT g.nom, COUNT(a.id_adhesion) AS nb_membres
FROM groupe g
LEFT JOIN adhesion a ON a.id_groupe = g.id_groupe AND a.date_sortie IS NULL
GROUP BY g.id_groupe, g.nom
ORDER BY nb_membres DESC;

-- I2. Montant collecté par cycle, comparé au montant attendu à ce jour
SELECT cy.libelle,
       SUM(c.montant_du)   FILTER (WHERE t.date_echeance <= CURRENT_DATE) AS attendu_a_date,
       SUM(c.montant_paye)                                                AS collecte,
       ROUND(100.0 * SUM(c.montant_paye)
             / NULLIF(SUM(c.montant_du) FILTER (WHERE t.date_echeance <= CURRENT_DATE), 0), 1) AS taux_collecte_pct
FROM cycle cy
JOIN cotisation c ON c.id_cycle = cy.id_cycle
JOIN tour t       ON t.id_tour = c.id_tour
GROUP BY cy.id_cycle, cy.libelle;

-- I3. Taux de ponctualité par membre (cotisations échues payées à l'heure)
SELECT u.prenom || ' ' || u.nom AS membre,
       COUNT(*) AS cotisations_echues,
       COUNT(*) FILTER (WHERE d.statut = 'Payée' AND d.jours_retard = 0) AS a_l_heure,
       ROUND(100.0 * COUNT(*) FILTER (WHERE d.statut = 'Payée' AND d.jours_retard = 0) / COUNT(*), 1)
           AS ponctualite_pct
FROM v_cotisation_detail d
JOIN utilisateur u ON u.id_utilisateur = d.id_utilisateur
WHERE d.date_echeance <= CURRENT_DATE
GROUP BY u.id_utilisateur, membre
ORDER BY ponctualite_pct DESC;

-- I4. Nombre de cotisations par statut et par groupe
SELECT g.nom, d.statut, COUNT(*) AS nb
FROM v_cotisation_detail d JOIN groupe g ON g.id_groupe = d.id_groupe
GROUP BY g.nom, d.statut
ORDER BY g.nom, d.statut;

-- I5. Pénalités dues par membre
SELECT u.prenom || ' ' || u.nom AS membre, COUNT(*) AS nb_penalites, SUM(pe.montant) AS total_du
FROM penalite pe
JOIN v_cotisation_detail d ON d.id_cotisation = pe.id_cotisation
JOIN utilisateur u         ON u.id_utilisateur = d.id_utilisateur
WHERE pe.statut = 'Due'
GROUP BY u.id_utilisateur, membre
ORDER BY total_du DESC;

-- I6. Solde de caisse par groupe
SELECT nom, total_entrees, total_sorties, solde
FROM v_caisse_groupe
ORDER BY solde DESC;

-- I7. Répartition des paiements par mode sur les 30 derniers jours
SELECT mode_paiement, COUNT(*) AS nb, SUM(montant) AS volume,
       ROUND(100.0 * SUM(montant) / SUM(SUM(montant)) OVER (), 1) AS part_pct
FROM transaction_fin
WHERE statut = 'Confirmée' AND sens = 'Entrée'
  AND date_heure >= CURRENT_DATE - INTERVAL '30 days'
GROUP BY mode_paiement
ORDER BY volume DESC;

-- I8. Top 10 des membres par score de fiabilité
SELECT prenom, nom, score_fiabilite, palier
FROM v_palier_membre
ORDER BY score_fiabilite DESC
LIMIT 10;

-- I9. Délai moyen de résolution des litiges par type (en heures)
SELECT type_litige, COUNT(*) AS nb_clotures,
       ROUND(AVG(EXTRACT(EPOCH FROM (date_cloture - date_ouverture)) / 3600)::NUMERIC, 1) AS delai_moyen_h
FROM litige
WHERE date_cloture IS NOT NULL
GROUP BY type_litige
ORDER BY delai_moyen_h DESC;

-- I10. Tours échus dont la collecte est incomplète
SELECT cy.libelle, t.numero, t.date_echeance, t.montant_prevu,
       SUM(c.montant_paye) AS collecte, t.montant_prevu - SUM(c.montant_paye) AS manque
FROM tour t
JOIN cycle cy     ON cy.id_cycle = t.id_cycle
JOIN cotisation c ON c.id_tour = t.id_tour
WHERE t.date_echeance < CURRENT_DATE
GROUP BY cy.libelle, t.id_tour, t.numero, t.date_echeance, t.montant_prevu
HAVING SUM(c.montant_paye) < t.montant_prevu
ORDER BY t.date_echeance;

-- =====================================================================
-- C. REQUÊTES AVANCÉES
-- =====================================================================

-- A1. Membres à risque : score < 40, ou au moins 2 retards sur 90 jours, ou prêt en défaut
WITH retards AS (
    SELECT id_utilisateur, COUNT(*) AS nb_retards_90j
    FROM v_cotisation_detail
    WHERE jours_retard > 0 AND date_echeance >= CURRENT_DATE - 90
    GROUP BY id_utilisateur
), defauts AS (
    SELECT a.id_utilisateur, COUNT(*) AS nb_prets_defaut
    FROM pret p JOIN adhesion a ON a.id_adhesion = p.id_adhesion
    WHERE p.statut = 'En défaut'
       OR (p.statut = 'En remboursement' AND p.date_echeance < CURRENT_DATE)
    GROUP BY a.id_utilisateur
)
SELECT v.prenom, v.nom, v.score_fiabilite, v.palier,
       COALESCE(r.nb_retards_90j, 0) AS retards_90j,
       COALESCE(d.nb_prets_defaut, 0) AS prets_en_defaut
FROM v_palier_membre v
LEFT JOIN retards r ON r.id_utilisateur = v.id_utilisateur
LEFT JOIN defauts d ON d.id_utilisateur = v.id_utilisateur
WHERE v.score_fiabilite < 40 OR r.nb_retards_90j >= 2 OR d.nb_prets_defaut > 0
ORDER BY v.score_fiabilite;

-- A2. Prévision du pot du prochain tour : montant attendu pondéré par la ponctualité de chaque payeur
WITH prochain AS (
    SELECT DISTINCT ON (id_cycle) id_cycle, id_tour, numero, date_echeance
    FROM tour
    WHERE date_echeance >= CURRENT_DATE AND statut <> 'Versé'
    ORDER BY id_cycle, date_echeance
), ponctualite AS (
    SELECT id_utilisateur,
           AVG(CASE WHEN statut = 'Payée' AND jours_retard = 0 THEN 1.0 ELSE 0.0 END) AS p_a_l_heure
    FROM v_cotisation_detail
    WHERE date_echeance < CURRENT_DATE
    GROUP BY id_utilisateur
)
SELECT pr.id_cycle, pr.numero, pr.date_echeance,
       SUM(d.montant_du) AS attendu,
       ROUND(SUM(d.montant_du * COALESCE(po.p_a_l_heure, 0.8))) AS prevision_a_l_echeance
FROM prochain pr
JOIN v_cotisation_detail d ON d.id_tour = pr.id_tour
LEFT JOIN ponctualite po   ON po.id_utilisateur = d.id_utilisateur
GROUP BY pr.id_cycle, pr.numero, pr.date_echeance;

-- A3. Classement des membres dans chaque groupe par ponctualité (fonction de fenêtre)
SELECT g.nom AS groupe, u.prenom || ' ' || u.nom AS membre,
       ROUND(AVG(d.jours_retard), 1) AS retard_moyen_j,
       RANK() OVER (PARTITION BY g.id_groupe ORDER BY AVG(d.jours_retard)) AS rang
FROM v_cotisation_detail d
JOIN groupe g      ON g.id_groupe = d.id_groupe
JOIN utilisateur u ON u.id_utilisateur = d.id_utilisateur
WHERE d.date_echeance <= CURRENT_DATE
GROUP BY g.id_groupe, g.nom, u.id_utilisateur, membre
ORDER BY groupe, rang;

-- A4. Évolution mensuelle des entrées par groupe, avec cumul
WITH mensuel AS (
    SELECT t.id_groupe, date_trunc('month', t.date_heure)::DATE AS mois, SUM(t.montant) AS entrees_du_mois
    FROM transaction_fin t
    WHERE t.statut = 'Confirmée' AND t.sens = 'Entrée'
    GROUP BY t.id_groupe, date_trunc('month', t.date_heure)::DATE
)
SELECT g.nom, m.mois, m.entrees_du_mois,
       SUM(m.entrees_du_mois) OVER (PARTITION BY m.id_groupe ORDER BY m.mois) AS cumul
FROM mensuel m JOIN groupe g ON g.id_groupe = m.id_groupe
ORDER BY g.nom, m.mois;

-- A5. Anomalies : paiements dont le payeur n'est pas le titulaire de la cotisation,
--     ou cotisations payées au-delà du montant dû
SELECT 'Payeur différent du titulaire' AS anomalie, t.id_transaction, t.id_cotisation,
       t.id_utilisateur AS payeur, d.id_utilisateur AS titulaire, t.montant
FROM transaction_fin t JOIN v_cotisation_detail d ON d.id_cotisation = t.id_cotisation
WHERE t.statut = 'Confirmée' AND t.id_utilisateur <> d.id_utilisateur
UNION ALL
SELECT 'Trop-perçu', NULL, d.id_cotisation, NULL, d.id_utilisateur, d.montant_paye - d.montant_du
FROM v_cotisation_detail d
WHERE d.montant_paye > d.montant_du;

-- A6. Risque de fuite : membres ayant déjà reçu le pot et en retard depuis
SELECT u.prenom || ' ' || u.nom AS membre, cy.libelle, tb.numero AS tour_recu, tb.date_versement,
       COUNT(d.id_cotisation) AS retards_apres_versement,
       SUM(d.montant_du - d.montant_paye) AS reste_du
FROM tour tb
JOIN cycle cy              ON cy.id_cycle = tb.id_cycle
JOIN participation p       ON p.id_participation = tb.id_beneficiaire
JOIN adhesion a            ON a.id_adhesion = p.id_adhesion
JOIN utilisateur u         ON u.id_utilisateur = a.id_utilisateur
JOIN v_cotisation_detail d ON d.id_cycle = tb.id_cycle AND d.id_utilisateur = a.id_utilisateur
                          AND d.date_echeance > tb.date_versement::DATE
WHERE tb.statut = 'Versé' AND d.statut IN ('En retard','Partielle')
GROUP BY u.id_utilisateur, membre, cy.libelle, tb.numero, tb.date_versement
ORDER BY reste_du DESC;

-- A7. Chronologie complète d'une cotisation (paiements, pénalités, litiges, audit)
SELECT date_heure AS horodatage, 'Transaction ' || statut || ' (' || mode_paiement || ')' AS evenement, montant
FROM transaction_fin WHERE id_cotisation = :id_cotisation
UNION ALL
SELECT date_calcul::TIMESTAMP, 'Pénalité ' || statut || ' : ' || motif, montant
FROM penalite WHERE id_cotisation = :id_cotisation
UNION ALL
SELECT date_ouverture, 'Litige ' || statut || ' : ' || type_litige, NULL
FROM litige WHERE id_cotisation = :id_cotisation
UNION ALL
SELECT date_heure, 'Audit ' || action || ' : statut ' || COALESCE(ancienne_valeur ->> 'statut', '-')
                   || ' -> ' || COALESCE(nouvelle_valeur ->> 'statut', '-'), NULL
FROM journal_audit WHERE table_cible = 'cotisation' AND id_ligne = :id_cotisation
ORDER BY horodatage;

-- A8. Indice de santé financière des groupes (0-100) et classement
WITH ponct AS (
    SELECT id_groupe,
           AVG(CASE WHEN statut = 'Payée' AND jours_retard = 0 THEN 100.0 ELSE 0 END) AS ponctualite
    FROM v_cotisation_detail WHERE date_echeance <= CURRENT_DATE
    GROUP BY id_groupe
), prets AS (
    SELECT id_groupe,
           100.0 * COUNT(*) FILTER (WHERE statut = 'En défaut'
                                    OR (statut = 'En remboursement' AND date_echeance < CURRENT_DATE))
                 / NULLIF(COUNT(*) FILTER (WHERE statut NOT IN ('Demandé','Refusé')), 0) AS taux_defaut
    FROM pret GROUP BY id_groupe
), lit AS (
    SELECT id_groupe, COUNT(*) FILTER (WHERE statut IN ('Ouvert','En médiation','Escaladé')) AS litiges_ouverts
    FROM litige GROUP BY id_groupe
)
SELECT g.nom,
       ROUND(COALESCE(po.ponctualite, 100), 1) AS ponctualite_pct,
       ROUND(COALESCE(pr.taux_defaut, 0), 1)   AS taux_defaut_pct,
       COALESCE(l.litiges_ouverts, 0)          AS litiges_ouverts,
       ROUND(0.6 * COALESCE(po.ponctualite, 100)
           + 0.3 * (100 - COALESCE(pr.taux_defaut, 0))
           + 0.1 * GREATEST(0, 100 - 20 * COALESCE(l.litiges_ouverts, 0)), 1) AS indice_sante,
       RANK() OVER (ORDER BY 0.6 * COALESCE(po.ponctualite, 100)
                            + 0.3 * (100 - COALESCE(pr.taux_defaut, 0))
                            + 0.1 * GREATEST(0, 100 - 20 * COALESCE(l.litiges_ouverts, 0)) DESC) AS rang
FROM groupe g
LEFT JOIN ponct po ON po.id_groupe = g.id_groupe
LEFT JOIN prets pr ON pr.id_groupe = g.id_groupe
LEFT JOIN lit   l  ON l.id_groupe  = g.id_groupe
ORDER BY rang;

-- A9. Taux de retard par mode de paiement et par fréquence de cycle
SELECT cy.frequence, t.mode_paiement,
       COUNT(*) AS nb_paiements,
       ROUND(100.0 * COUNT(*) FILTER (WHERE t.date_heure::DATE > d.date_echeance) / COUNT(*), 1) AS taux_retard_pct
FROM transaction_fin t
JOIN v_cotisation_detail d ON d.id_cotisation = t.id_cotisation
JOIN cycle cy              ON cy.id_cycle = d.id_cycle
WHERE t.statut = 'Confirmée' AND t.sens = 'Entrée'
GROUP BY cy.frequence, t.mode_paiement
ORDER BY taux_retard_pct DESC;

-- A10. Situation des prêts : montant dû avec intérêts, remboursé, reste, et retard
SELECT p.id_pret, u.prenom || ' ' || u.nom AS emprunteur, p.statut,
       p.montant * (1 + p.taux_interet / 100)                         AS total_du,
       COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Entrée'), 0)   AS rembourse,
       p.montant * (1 + p.taux_interet / 100)
         - COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Entrée'), 0) AS reste,
       GREATEST(0, CURRENT_DATE - p.date_echeance)                    AS jours_depasses
FROM pret p
JOIN adhesion a    ON a.id_adhesion = p.id_adhesion
JOIN utilisateur u ON u.id_utilisateur = a.id_utilisateur
LEFT JOIN transaction_fin t ON t.id_pret = p.id_pret AND t.statut = 'Confirmée'
WHERE p.statut NOT IN ('Demandé','Refusé')
GROUP BY p.id_pret, emprunteur
ORDER BY reste DESC;
