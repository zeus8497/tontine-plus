-- =====================================================================
-- Tontine+ : jeu de données FICTIF (démonstration et test des requêtes)
-- À exécuter après 01_schema_tontine_plus.sql. NE PAS charger en production.
-- Mot de passe de tous les comptes de démonstration : Demo2026!tontine
-- =====================================================================
SET search_path TO tontine;

INSERT INTO utilisateur (nom, prenom, telephone, email, commune, role_plateforme, statut_kyc, mot_de_passe_hash) VALUES
 ('Diop',   'Awa',      '+221770000001', 'awa.diop@exemple.sn',     'Médina',      'Utilisateur',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Ndiaye', 'Fatou',    '+221770000002', NULL,                      'Médina',      'Utilisateur',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Fall',   'Moussa',   '+221770000003', 'moussa.fall@exemple.sn',  'Pikine',      'Utilisateur',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Sarr',   'Mariama',  '+221770000004', NULL,                      'Guédiawaye',  'Utilisateur',   'En cours', 'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Ba',     'Ousmane',  '+221770000005', 'ousmane.ba@exemple.sn',   'Parcelles',   'Utilisateur',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Sow',    'Khady',    '+221770000006', NULL,                      'Pikine',      'Utilisateur',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Gueye',  'Ibrahima', '+221770000007', 'support@exemple.sn',      'Plateau',     'Agent support', 'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f'),
 ('Kane',   'Aminata',  '+221770000008', 'superadmin@exemple.sn',   'Plateau',     'Super admin',   'Vérifié',  'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f');

INSERT INTO groupe (nom, type_groupe, description, date_creation, id_createur) VALUES
 ('Natt des commerçantes de Sandaga', 'Tontine',     'Tontine mensuelle de 4 commerçantes', '2026-01-05', 1),
 ('Mutuelle des enseignants de Pikine', 'Mutuelle',  'Caisse de solidarité et prêts',       '2025-09-01', 3);

INSERT INTO reglement (id_groupe, version, fichier_url, date_adoption) VALUES
 (1, 1, 'docs/groupe1/reglement_v1.pdf', '2026-01-05'),
 (2, 1, 'docs/groupe2/reglement_v1.pdf', '2025-09-01'),
 (2, 2, 'docs/groupe2/reglement_v2.pdf', '2026-03-15');

INSERT INTO adhesion (id_utilisateur, id_groupe, role_groupe, date_entree) VALUES
 (1, 1, 'Admin',      '2026-01-05'),
 (2, 1, 'Trésorier',  '2026-01-05'),
 (4, 1, 'Membre',     '2026-01-05'),
 (6, 1, 'Membre',     '2026-01-05'),
 (3, 2, 'Admin',      '2025-09-01'),
 (5, 2, 'Trésorier',  '2025-09-01'),
 (6, 2, 'Membre',     '2025-09-01'),
 (4, 2, 'Membre',     '2025-10-01');

INSERT INTO cycle (id_groupe, libelle, montant_cotisation, frequence, date_debut, nb_tours,
                   mode_attribution, taux_penalite_jour, statut) VALUES
 (1, 'Cycle 2026-A', 50000, 'Mensuelle', '2026-09-30', 4, 'Tirage au sort', 1.00, 'En cours');

INSERT INTO participation (id_cycle, id_adhesion) VALUES (1, 1), (1, 2), (1, 3), (1, 4);

-- 4 tours mensuels ; bénéficiaires tirés au sort : Fatou, Khady, Awa, Mariama
INSERT INTO tour (id_cycle, numero, date_echeance, id_beneficiaire, montant_prevu, statut) VALUES
 (1, 1, '2026-09-30', 2, 200000, 'Collecte en cours'),
 (1, 2, '2026-10-31', 4, 200000, 'Collecte en cours'),
 (1, 3, '2026-11-30', 1, 200000, 'Collecte en cours'),
 (1, 4, '2026-12-31', 3, 200000, 'Planifié');

-- Une cotisation attendue par participant et par tour
INSERT INTO cotisation (id_tour, id_participation, id_cycle, montant_du)
SELECT t.id_tour, p.id_participation, t.id_cycle, cy.montant_cotisation * p.nb_parts
FROM tour t
JOIN participation p ON p.id_cycle = t.id_cycle
JOIN cycle cy        ON cy.id_cycle = t.id_cycle
ORDER BY t.id_tour, p.id_participation;

-- Paiements confirmés (le déclencheur met à jour cotisations et scores)
-- cotisation n = (tour-1)*4 + participation
INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_cotisation, sens, mode_paiement,
                             reference_operateur, montant, date_heure, statut) VALUES
 (1, 1, 1,  'Entrée', 'Wave',         'WV-2609-0001', 50000, '2026-09-28 10:12', 'Confirmée'),
 (1, 2, 2,  'Entrée', 'Orange Money', 'OM-2609-0002', 50000, '2026-09-29 18:40', 'Confirmée'),
 (1, 4, 3,  'Entrée', 'Espèces',      NULL,           50000, '2026-10-03 09:00', 'Confirmée'),
 (1, 6, 4,  'Entrée', 'Wave',         'WV-2609-0004', 50000, '2026-09-30 21:05', 'Confirmée'),
 (1, 1, 5,  'Entrée', 'Wave',         'WV-2610-0005', 50000, '2026-10-30 08:30', 'Confirmée'),
 (1, 2, 6,  'Entrée', 'Wave',         'WV-2610-0006', 50000, '2026-11-12 12:00', 'Confirmée'),
 (1, 4, 7,  'Entrée', 'Orange Money', 'OM-2610-0007', 30000, '2026-10-31 19:00', 'Confirmée'),
 (1, 6, 8,  'Entrée', 'Wave',         'WV-2610-0008', 50000, '2026-10-31 07:45', 'Confirmée'),
 (1, 1, 9,  'Entrée', 'Wave',         'WV-2611-0009', 50000, '2026-11-29 10:00', 'Confirmée'),
 (1, 2, 10, 'Entrée', 'Espèces',      NULL,           50000, '2026-11-30 17:00', 'Confirmée'),
 (1, 6, 12, 'Entrée', 'Wave',         'WV-2611-0012', 50000, '2026-12-02 11:20', 'Confirmée');

-- Versement du tour 1 à Fatou
INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_tour, sens, mode_paiement,
                             reference_operateur, montant, date_heure, statut)
VALUES (1, 2, 1, 'Sortie', 'Wave', 'WV-2610-PAY1', 200000, '2026-10-04 10:00', 'Confirmée');
UPDATE tour SET montant_verse = 200000, date_versement = '2026-10-04 10:00', statut = 'Versé'
 WHERE id_tour = 1;

-- Cotisations restantes échues et non soldées : passage en retard + pénalité
UPDATE cotisation c SET statut = 'En retard'
  FROM tour t
 WHERE t.id_tour = c.id_tour AND t.date_echeance < DATE '2026-12-15'
   AND c.statut IN ('Attendue','Partielle');

INSERT INTO penalite (id_cotisation, motif, montant, date_calcul) VALUES
 (7,  'Paiement partiel tour 2 (20 000 restants)',  2000, '2026-11-15'),
 (11, 'Aucun paiement tour 3',                       5000, '2026-12-10');

-- Prêts de la mutuelle
INSERT INTO pret (id_groupe, id_adhesion, montant, taux_interet, date_demande, date_octroi, date_echeance,
                  statut, id_validateur) VALUES
 (2, 7, 150000, 5, '2026-06-01', '2026-06-05', '2026-09-05', 'Soldé',            5),
 (2, 8, 100000, 5, '2026-08-10', '2026-08-12', '2026-11-12', 'En remboursement', 5);

INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_pret, sens, mode_paiement, reference_operateur,
                             montant, date_heure, statut) VALUES
 (2, 6, 1, 'Sortie', 'Wave',         'WV-2606-PR01', 150000, '2026-06-05 09:00', 'Confirmée'),
 (2, 6, 1, 'Entrée', 'Wave',         'WV-2609-RB01', 157500, '2026-09-01 09:00', 'Confirmée'),
 (2, 4, 2, 'Sortie', 'Orange Money', 'OM-2608-PR02', 100000, '2026-08-12 15:00', 'Confirmée'),
 (2, 4, 2, 'Entrée', 'Orange Money', 'OM-2609-RB02',  40000, '2026-09-30 15:00', 'Confirmée');

INSERT INTO litige (id_groupe, id_ouvreur, id_mediateur, id_transaction, type_litige, description,
                    statut, decision, date_ouverture, date_cloture) VALUES
 (1, 4, 1, 3,  'Paiement non reconnu', 'Paiement en espèces du 3 octobre non confirmé par la trésorière',
  'Résolu', 'Reçu retrouvé, paiement validé', '2026-10-05 10:00', '2026-10-07 16:00');
INSERT INTO litige (id_groupe, id_ouvreur, id_cotisation, type_litige, description, date_ouverture) VALUES
 (1, 4, 7, 'Pénalité contestée', 'Je conteste la pénalité : le réseau Orange Money était en panne', '2026-11-16 08:00');

SELECT ajuster_score(4, -5, 'Pénalité impayée', 1);
SELECT ajuster_score(6, 5,  'Prêt soldé', 1);

INSERT INTO notification (id_utilisateur, type_notif, canal, message, est_lue) VALUES
 (4, 'Retard',           'SMS', 'Votre cotisation du tour 3 (50 000 FCFA) est en retard.', FALSE),
 (3, 'Rappel échéance',  'App', 'Échéance du tour 4 le 31/12 : 50 000 FCFA.',               FALSE),
 (2, 'Versement',        'App', 'Vous avez reçu le pot du tour 1 : 200 000 FCFA.',          TRUE),
 (1, 'Litige',           'App', 'Nouveau litige ouvert par Mariama Sarr.',                  FALSE);

-- ---------------------------------------------------------------------
-- Historique 2026 : un cycle terminé pour la Natt, un cycle de 8 tours pour la mutuelle
-- ---------------------------------------------------------------------
INSERT INTO utilisateur (nom, prenom, telephone, email, commune, role_plateforme, statut_kyc, mot_de_passe_hash, date_inscription) VALUES
 ('Ndour',  'Seynabou', '+221770000009', 'seynabou.ndour@exemple.sn', 'Pikine',     'Utilisateur', 'Vérifié', 'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f', '2025-10-20'),
 ('Mbaye',  'Cheikh',   '+221770000010', NULL,                        'Thiaroye',   'Utilisateur', 'Vérifié', 'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f', '2025-10-28'),
 ('Faye',   'Astou',    '+221770000011', 'astou.faye@exemple.sn',     'Keur Massar','Utilisateur', 'En cours','scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f', '2026-01-08'),
 ('Diallo', 'Mamadou',  '+221770000012', NULL,                        'Pikine',     'Utilisateur', 'Vérifié', 'scrypt:32768:8:1$wO6inOzp9lMGwuiX$896bcde2db65cfff73f8f2136659569727678c15ca93378ac76788c58e33aae1318d9c47f623dd30885c0bde6c4e4be8c5d963e125fc4e6fcb546a88d531e51f', '2026-01-30');
UPDATE utilisateur SET email_verifie_le = date_inscription WHERE email IS NOT NULL;
UPDATE utilisateur SET date_inscription = DATE '2025-08-15' + (id_utilisateur * 9)::int WHERE id_utilisateur <= 8;

INSERT INTO adhesion (id_utilisateur, id_groupe, role_groupe, date_entree) VALUES
 (9, 2, 'Secrétaire', '2025-11-01'), (10, 2, 'Membre', '2025-11-01'),
 (11, 2, 'Membre', '2026-01-10'),    (12, 2, 'Membre', '2026-02-01');

INSERT INTO cycle (id_groupe, libelle, montant_cotisation, frequence, date_debut, nb_tours,
                   mode_attribution, taux_penalite_jour, statut) VALUES
 (1, 'Cycle 2026-P',           50000, 'Mensuelle', '2026-02-28', 4, 'Ordre fixe',     1.00, 'Terminé'),
 (2, 'Caisse solidarité 2026', 25000, 'Mensuelle', '2026-05-31', 8, 'Tirage au sort', 0.50, 'En cours');

INSERT INTO participation (id_cycle, id_adhesion)
SELECT c.id_cycle, a.id_adhesion FROM cycle c
JOIN adhesion a ON a.id_groupe = c.id_groupe AND a.date_sortie IS NULL
WHERE c.libelle IN ('Cycle 2026-P', 'Caisse solidarité 2026')
ORDER BY c.id_cycle, a.id_adhesion;

-- Un tour par participant, échéance en fin de mois
INSERT INTO tour (id_cycle, numero, date_echeance, id_beneficiaire, montant_prevu, statut)
SELECT p.id_cycle, ROW_NUMBER() OVER w,
       (date_trunc('month', c.date_debut) + ROW_NUMBER() OVER w * INTERVAL '1 month' - INTERVAL '1 day')::date,
       p.id_participation, c.montant_cotisation * c.nb_tours, 'Planifié'
FROM participation p JOIN cycle c USING (id_cycle)
WHERE c.libelle IN ('Cycle 2026-P', 'Caisse solidarité 2026')
WINDOW w AS (PARTITION BY p.id_cycle ORDER BY p.id_participation);

INSERT INTO cotisation (id_tour, id_participation, id_cycle, montant_du)
SELECT t.id_tour, p.id_participation, t.id_cycle, c.montant_cotisation
FROM tour t JOIN participation p ON p.id_cycle = t.id_cycle JOIN cycle c ON c.id_cycle = t.id_cycle
WHERE c.libelle IN ('Cycle 2026-P', 'Caisse solidarité 2026')
ORDER BY t.id_tour, p.id_participation;

-- Paiements : la plupart avant l'échéance, quelques-uns en retard, certains encore impayés
INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_cotisation, sens, mode_paiement,
                             reference_operateur, montant, date_heure, statut)
SELECT d.id_groupe, d.id_utilisateur, d.id_cotisation, 'Entrée',
       (ARRAY['Wave','Orange Money','Wave','Espèces'])[1 + d.id_cotisation % 4],
       CASE WHEN d.id_cotisation % 4 = 3 THEN NULL ELSE 'DEMO-' || d.id_cotisation END,
       d.montant_du,
       (d.date_echeance - (d.id_cotisation % 5)::int
          + CASE WHEN c.libelle = 'Caisse solidarité 2026' AND d.id_cotisation % 7 = 0 THEN 6 ELSE 0 END
          - CASE WHEN d.date_echeance > DATE '2026-12-15' THEN 20 ELSE 0 END) + TIME '10:00',
       'Confirmée'
FROM v_cotisation_detail d JOIN cycle c USING (id_cycle)
WHERE c.libelle = 'Cycle 2026-P'
   OR (c.libelle = 'Caisse solidarité 2026' AND (
          (d.date_echeance <= DATE '2026-11-30' AND NOT (d.numero_tour >= 6 AND d.id_cotisation % 6 = 0))
       OR (d.date_echeance > DATE '2026-12-15' AND d.id_cotisation % 3 = 0)))
ORDER BY d.id_cotisation;

UPDATE cotisation c SET statut = 'En retard'
  FROM tour t
 WHERE t.id_tour = c.id_tour AND t.date_echeance < DATE '2026-12-15'
   AND c.statut IN ('Attendue','Partielle');

-- Versement des pots des tours entièrement réglés
INSERT INTO transaction_fin (id_groupe, id_utilisateur, id_tour, sens, mode_paiement, reference_operateur,
                             montant, date_heure, statut)
SELECT c.id_groupe, a.id_utilisateur, t.id_tour, 'Sortie', 'Wave', 'DEMO-POT-' || t.id_tour,
       SUM(co.montant_paye), MAX(co.date_paiement) + 2 + TIME '12:00', 'Confirmée'
FROM tour t JOIN cycle c USING (id_cycle)
JOIN cotisation co ON co.id_tour = t.id_tour
JOIN participation p ON p.id_participation = t.id_beneficiaire
JOIN adhesion a ON a.id_adhesion = p.id_adhesion
WHERE c.libelle IN ('Cycle 2026-P', 'Caisse solidarité 2026') AND t.date_echeance < DATE '2026-12-15'
GROUP BY t.id_tour, c.id_groupe, a.id_utilisateur
HAVING BOOL_AND(co.statut = 'Payée');

UPDATE tour t SET statut = 'Versé', montant_verse = tx.montant, date_versement = tx.date_heure
  FROM transaction_fin tx
 WHERE tx.id_tour = t.id_tour AND tx.sens = 'Sortie' AND t.statut <> 'Versé';
UPDATE tour t SET statut = 'Collecte en cours'
  FROM cycle c
 WHERE c.id_cycle = t.id_cycle AND c.libelle = 'Caisse solidarité 2026' AND t.statut = 'Planifié';

INSERT INTO annonce (id_groupe, id_auteur, titre, contenu, date_publication) VALUES
 (1, 1, 'Assemblée du 20 décembre', 'Réunion au marché Sandaga à 17 h pour préparer le cycle 2027.', '2026-12-05 09:00'),
 (NULL, 8, 'Paiement Wave et Orange Money', 'Vous pouvez désormais régler vos cotisations directement depuis Tontine+.', '2026-11-02 08:00');
