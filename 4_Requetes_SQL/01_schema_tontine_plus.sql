-- =====================================================================
-- Tontine+ : plateforme de gestion de tontines et de cotisations
-- DIT 2026 - Master 1 IA - Base de données 1 - Projet 3
-- MPD : script de création (PostgreSQL 14+)
-- =====================================================================

DROP SCHEMA IF EXISTS tontine CASCADE;
CREATE SCHEMA tontine;
SET search_path TO tontine;

-- ---------------------------------------------------------------------
-- 1. Utilisateurs
-- ---------------------------------------------------------------------
CREATE TABLE utilisateur (
    id_utilisateur    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nom               VARCHAR(60)  NOT NULL,
    prenom            VARCHAR(80)  NOT NULL,
    telephone         VARCHAR(20)  NOT NULL UNIQUE
                      CHECK (telephone ~ '^\+?[0-9]{9,15}$'),
    email             VARCHAR(120) UNIQUE,
    email_verifie_le  TIMESTAMP,                          -- confirmation par lien e-mail ou OAuth
    google_sub        VARCHAR(64)  UNIQUE,                -- identifiant OAuth Google (connexion « Continuer avec Google »)
    commune           VARCHAR(80)  NOT NULL,
    mot_de_passe_hash VARCHAR(255) NOT NULL,
    totp_secret       VARCHAR(64),
    tentatives_echec  SMALLINT     NOT NULL DEFAULT 0 CHECK (tentatives_echec >= 0),
    verrouille_jusqua TIMESTAMP,
    role_plateforme   VARCHAR(20)  NOT NULL DEFAULT 'Utilisateur'
                      CHECK (role_plateforme IN ('Super admin','Agent support','Utilisateur')),
    statut_kyc        VARCHAR(20)  NOT NULL DEFAULT 'Non vérifié'
                      CHECK (statut_kyc IN ('Non vérifié','En cours','Vérifié','Rejeté')),
    statut_compte     VARCHAR(20)  NOT NULL DEFAULT 'Actif'
                      CHECK (statut_compte IN ('En attente','Actif','Suspendu','Fermé')),  -- En attente : e-mail à confirmer ou invitation
    score_fiabilite   NUMERIC(5,2) NOT NULL DEFAULT 50
                      CHECK (score_fiabilite BETWEEN 0 AND 100),
    date_inscription  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------------------------------------------------------------------
-- 2. Groupes, règlements, adhésions
-- ---------------------------------------------------------------------
CREATE TABLE groupe (
    id_groupe      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nom            VARCHAR(100) NOT NULL,
    type_groupe    VARCHAR(30)  NOT NULL
                   CHECK (type_groupe IN ('Tontine','Association','Mutuelle','Dahira','Groupe d''épargne')),
    description    TEXT,
    date_creation  DATE         NOT NULL DEFAULT CURRENT_DATE,
    statut         VARCHAR(20)  NOT NULL DEFAULT 'Actif'
                   CHECK (statut IN ('Actif','Suspendu','Dissous')),
    id_createur    BIGINT       NOT NULL REFERENCES utilisateur(id_utilisateur)
);

CREATE TABLE reglement (
    id_reglement   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe      BIGINT       NOT NULL REFERENCES groupe(id_groupe) ON DELETE CASCADE,
    version        SMALLINT     NOT NULL CHECK (version > 0),
    fichier_url    VARCHAR(255) NOT NULL,
    date_adoption  DATE         NOT NULL,
    UNIQUE (id_groupe, version)
);

CREATE TABLE adhesion (
    id_adhesion     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_utilisateur  BIGINT      NOT NULL REFERENCES utilisateur(id_utilisateur),
    id_groupe       BIGINT      NOT NULL REFERENCES groupe(id_groupe),
    role_groupe     VARCHAR(20) NOT NULL DEFAULT 'Membre'
                    CHECK (role_groupe IN ('Admin','Trésorier','Secrétaire','Membre')),
    date_entree     DATE        NOT NULL DEFAULT CURRENT_DATE,
    date_sortie     DATE,
    CHECK (date_sortie IS NULL OR date_sortie >= date_entree)
);
-- Une seule adhésion active par utilisateur et par groupe
CREATE UNIQUE INDEX ux_adhesion_active
    ON adhesion (id_utilisateur, id_groupe) WHERE date_sortie IS NULL;

-- ---------------------------------------------------------------------
-- 3. Cycles, participations, tours
-- ---------------------------------------------------------------------
CREATE TABLE cycle (
    id_cycle            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe           BIGINT        NOT NULL REFERENCES groupe(id_groupe),
    libelle             VARCHAR(100)  NOT NULL,
    montant_cotisation  NUMERIC(12,0) NOT NULL CHECK (montant_cotisation > 0),   -- en FCFA
    frequence           VARCHAR(15)   NOT NULL
                        CHECK (frequence IN ('Hebdomadaire','Bimensuelle','Mensuelle')),
    date_debut          DATE          NOT NULL,
    nb_tours            SMALLINT      NOT NULL CHECK (nb_tours BETWEEN 2 AND 100),
    mode_attribution    VARCHAR(25)   NOT NULL
                        CHECK (mode_attribution IN ('Tirage au sort','Ordre fixe','Enchère','Besoin urgent validé')),
    taux_penalite_jour  NUMERIC(5,2)  NOT NULL DEFAULT 1.00
                        CHECK (taux_penalite_jour BETWEEN 0 AND 10),          -- % du montant dû par jour
    statut              VARCHAR(15)   NOT NULL DEFAULT 'Brouillon'
                        CHECK (statut IN ('Brouillon','Ouvert','En cours','Terminé','Annulé'))
);

CREATE TABLE participation (
    id_participation  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_cycle          BIGINT   NOT NULL REFERENCES cycle(id_cycle),
    id_adhesion       BIGINT   NOT NULL REFERENCES adhesion(id_adhesion),
    nb_parts          SMALLINT NOT NULL DEFAULT 1 CHECK (nb_parts BETWEEN 1 AND 5),
    UNIQUE (id_cycle, id_adhesion),
    UNIQUE (id_participation, id_cycle)          -- cible des clés étrangères composées
);

CREATE TABLE tour (
    id_tour          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_cycle         BIGINT        NOT NULL REFERENCES cycle(id_cycle),
    numero           SMALLINT      NOT NULL CHECK (numero > 0),
    date_echeance    DATE          NOT NULL,
    id_beneficiaire  BIGINT,
    montant_prevu    NUMERIC(14,0) NOT NULL CHECK (montant_prevu > 0),
    montant_verse    NUMERIC(14,0) CHECK (montant_verse >= 0),
    date_versement   TIMESTAMP,
    statut           VARCHAR(20)   NOT NULL DEFAULT 'Planifié'
                     CHECK (statut IN ('Planifié','Collecte en cours','Versé','Reporté')),
    UNIQUE (id_cycle, numero),
    UNIQUE (id_cycle, id_beneficiaire),          -- RG : un bénéficiaire une seule fois par cycle
    UNIQUE (id_tour, id_cycle),
    FOREIGN KEY (id_beneficiaire, id_cycle)
        REFERENCES participation (id_participation, id_cycle),
    CHECK (statut <> 'Versé' OR (montant_verse IS NOT NULL AND date_versement IS NOT NULL
                                 AND id_beneficiaire IS NOT NULL))
);

-- ---------------------------------------------------------------------
-- 4. Cotisations
-- ---------------------------------------------------------------------
CREATE TABLE cotisation (
    id_cotisation     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_tour           BIGINT        NOT NULL,
    id_participation  BIGINT        NOT NULL,
    id_cycle          BIGINT        NOT NULL,     -- redondant, garantit tour et participant du même cycle
    montant_du        NUMERIC(12,0) NOT NULL CHECK (montant_du > 0),
    montant_paye      NUMERIC(12,0) NOT NULL DEFAULT 0 CHECK (montant_paye >= 0),
    date_paiement     DATE,
    statut            VARCHAR(15)   NOT NULL DEFAULT 'Attendue'
                      CHECK (statut IN ('Attendue','Payée','Partielle','En retard','Exonérée')),
    UNIQUE (id_tour, id_participation),
    FOREIGN KEY (id_tour, id_cycle)          REFERENCES tour (id_tour, id_cycle),
    FOREIGN KEY (id_participation, id_cycle) REFERENCES participation (id_participation, id_cycle),
    CHECK (statut <> 'Payée' OR (montant_paye >= montant_du AND date_paiement IS NOT NULL))
);

-- ---------------------------------------------------------------------
-- 5. Pénalités et prêts
-- ---------------------------------------------------------------------
CREATE TABLE penalite (
    id_penalite    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_cotisation  BIGINT        NOT NULL REFERENCES cotisation(id_cotisation),
    motif          VARCHAR(150)  NOT NULL,
    montant        NUMERIC(12,0) NOT NULL CHECK (montant > 0),
    date_calcul    DATE          NOT NULL DEFAULT CURRENT_DATE,
    statut         VARCHAR(10)   NOT NULL DEFAULT 'Due'
                   CHECK (statut IN ('Due','Payée','Annulée'))
);

CREATE TABLE pret (
    id_pret         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe       BIGINT        NOT NULL REFERENCES groupe(id_groupe),
    id_adhesion     BIGINT        NOT NULL REFERENCES adhesion(id_adhesion),   -- emprunteur
    montant         NUMERIC(12,0) NOT NULL CHECK (montant > 0),
    taux_interet    NUMERIC(5,2)  NOT NULL DEFAULT 0 CHECK (taux_interet BETWEEN 0 AND 30),  -- % sur la durée
    date_demande    DATE          NOT NULL DEFAULT CURRENT_DATE,
    date_octroi     DATE,
    date_echeance   DATE,
    statut          VARCHAR(20)   NOT NULL DEFAULT 'Demandé'
                    CHECK (statut IN ('Demandé','Refusé','Accordé','En remboursement','Soldé','En défaut')),
    id_validateur   BIGINT        REFERENCES utilisateur(id_utilisateur),
    CHECK (date_echeance IS NULL OR date_octroi IS NULL OR date_echeance > date_octroi),
    CHECK (statut IN ('Demandé','Refusé') OR (date_octroi IS NOT NULL AND id_validateur IS NOT NULL))
);

-- ---------------------------------------------------------------------
-- 6. Transactions financières (immuables une fois confirmées)
-- ---------------------------------------------------------------------
CREATE TABLE transaction_fin (
    id_transaction           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe                BIGINT        NOT NULL REFERENCES groupe(id_groupe),
    id_utilisateur           BIGINT        NOT NULL REFERENCES utilisateur(id_utilisateur), -- payeur ou bénéficiaire
    id_cotisation            BIGINT        REFERENCES cotisation(id_cotisation),
    id_tour                  BIGINT        REFERENCES tour(id_tour),          -- versement du pot
    id_pret                  BIGINT        REFERENCES pret(id_pret),          -- décaissement ou remboursement
    id_penalite              BIGINT        REFERENCES penalite(id_penalite),
    id_transaction_corrigee  BIGINT        REFERENCES transaction_fin(id_transaction),
    sens                     VARCHAR(7)    NOT NULL CHECK (sens IN ('Entrée','Sortie')),
    mode_paiement            VARCHAR(15)   NOT NULL
                             CHECK (mode_paiement IN ('Espèces','Wave','Orange Money','Free Money','Virement')),
    reference_operateur      VARCHAR(60)   UNIQUE,
    montant                  NUMERIC(12,0) NOT NULL CHECK (montant > 0),
    date_heure               TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    statut                   VARCHAR(10)   NOT NULL DEFAULT 'Initiée'
                             CHECK (statut IN ('Initiée','Confirmée','Échouée','Annulée')),
    -- une transaction porte sur exactement un objet (ou corrige une autre transaction)
    CHECK (num_nonnulls(id_cotisation, id_tour, id_pret, id_penalite, id_transaction_corrigee) = 1),
    CHECK (mode_paiement = 'Espèces' OR reference_operateur IS NOT NULL)
);

-- Sessions de paiement mobile (Wave, Orange Money) : rapprochement avec l'opérateur
CREATE TABLE paiement_session (
    id_session          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_transaction      BIGINT       NOT NULL UNIQUE REFERENCES transaction_fin(id_transaction),
    fournisseur         VARCHAR(15)  NOT NULL CHECK (fournisseur IN ('Wave','Orange Money','Sandbox')),
    reference_locale    UUID         NOT NULL UNIQUE,     -- envoyée à l'opérateur (client_reference / order_id)
    session_externe     VARCHAR(120) NOT NULL UNIQUE,     -- id de session ou pay_token de l'opérateur
    jeton_notification  VARCHAR(255),                     -- notif_token Orange Money
    url_paiement        TEXT         NOT NULL,
    date_creation       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    date_retour         TIMESTAMP,
    charge_retour       JSONB
);

-- ---------------------------------------------------------------------
-- 7. Litiges
-- ---------------------------------------------------------------------
CREATE TABLE litige (
    id_litige          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe          BIGINT       NOT NULL REFERENCES groupe(id_groupe),
    id_ouvreur         BIGINT       NOT NULL REFERENCES utilisateur(id_utilisateur),
    id_mediateur       BIGINT       REFERENCES utilisateur(id_utilisateur),
    id_cotisation      BIGINT       REFERENCES cotisation(id_cotisation),
    id_transaction     BIGINT       REFERENCES transaction_fin(id_transaction),
    id_tour            BIGINT       REFERENCES tour(id_tour),
    id_pret            BIGINT       REFERENCES pret(id_pret),
    type_litige        VARCHAR(30)  NOT NULL
                       CHECK (type_litige IN ('Paiement non reconnu','Montant erroné','Ordre de passage',
                                              'Pénalité contestée','Prêt','Autre')),
    description        TEXT         NOT NULL,
    piece_jointe_url   VARCHAR(255),
    statut             VARCHAR(15)  NOT NULL DEFAULT 'Ouvert'
                       CHECK (statut IN ('Ouvert','En médiation','Escaladé','Résolu','Rejeté')),
    decision           TEXT,
    date_ouverture     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    date_cloture       TIMESTAMP,
    CHECK (num_nonnulls(id_cotisation, id_transaction, id_tour, id_pret) <= 1),
    CHECK (statut NOT IN ('Résolu','Rejeté') OR (date_cloture IS NOT NULL AND decision IS NOT NULL)),
    CHECK (date_cloture IS NULL OR date_cloture >= date_ouverture)
);

-- ---------------------------------------------------------------------
-- 8. Score de fiabilité (historique)
-- ---------------------------------------------------------------------
CREATE TABLE mouvement_score (
    id_mouvement    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_utilisateur  BIGINT       NOT NULL REFERENCES utilisateur(id_utilisateur),
    source          VARCHAR(25)  NOT NULL
                    CHECK (source IN ('Paiement à l''heure','Retard','Pénalité impayée',
                                      'Prêt soldé','Défaut de prêt','Ajustement manuel')),
    id_reference    BIGINT,                      -- id de la cotisation, du prêt... selon la source
    variation       NUMERIC(5,2) NOT NULL CHECK (variation <> 0),
    score_apres     NUMERIC(5,2) NOT NULL CHECK (score_apres BETWEEN 0 AND 100),
    date_mouvement  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------------------------------------------------------------------
-- 9. Notifications et journal d'audit
-- ---------------------------------------------------------------------
CREATE TABLE notification (
    id_notification  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_utilisateur   BIGINT       NOT NULL REFERENCES utilisateur(id_utilisateur),
    type_notif       VARCHAR(25)  NOT NULL
                     CHECK (type_notif IN ('Rappel échéance','Retard','Versement','Litige',
                                           'Changement de palier','Prêt','Système','Annonce')),
    canal            VARCHAR(10)  NOT NULL DEFAULT 'App'
                     CHECK (canal IN ('App','SMS','WhatsApp','Email')),
    message          VARCHAR(500) NOT NULL,
    est_lue          BOOLEAN      NOT NULL DEFAULT FALSE,
    date_envoi       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE journal_audit (
    id_audit         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_utilisateur   BIGINT       REFERENCES utilisateur(id_utilisateur),   -- NULL = action système
    date_heure       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    action           VARCHAR(15)  NOT NULL
                     CHECK (action IN ('INSERT','UPDATE','DELETE','LOGIN','LOGIN_ECHEC','LOGOUT',
                                       'EXPORT','INTERVENTION')),
    table_cible      VARCHAR(40)  NOT NULL,
    id_ligne         BIGINT,
    ancienne_valeur  JSONB,
    nouvelle_valeur  JSONB,
    motif            VARCHAR(255)
);

-- Annonces : publiées par l'admin d'une tontine (id_groupe) ou par le super admin à toute la plateforme (NULL)
CREATE TABLE annonce (
    id_annonce        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_groupe         BIGINT       REFERENCES groupe(id_groupe),
    id_auteur         BIGINT       NOT NULL REFERENCES utilisateur(id_utilisateur),
    titre             VARCHAR(120) NOT NULL,
    contenu           TEXT         NOT NULL,
    date_publication  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Journal des e-mails transactionnels (vérification, invitation, réinitialisation, relances)
CREATE TABLE email_envoye (
    id_email        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_utilisateur  BIGINT       REFERENCES utilisateur(id_utilisateur),
    destinataire    VARCHAR(120) NOT NULL,
    modele          VARCHAR(40)  NOT NULL,
    sujet           VARCHAR(200) NOT NULL,
    statut          VARCHAR(10)  NOT NULL CHECK (statut IN ('Envoyé','Échec')),
    erreur          VARCHAR(255),
    date_envoi      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------------------------------------------------------------------
-- 10. Index
-- ---------------------------------------------------------------------
CREATE INDEX ix_adhesion_groupe       ON adhesion (id_groupe);
CREATE INDEX ix_cycle_groupe          ON cycle (id_groupe, statut);
CREATE INDEX ix_tour_echeance         ON tour (date_echeance);
CREATE INDEX ix_cotisation_statut     ON cotisation (statut);
CREATE INDEX ix_cotisation_part       ON cotisation (id_participation);
CREATE INDEX ix_transaction_groupe    ON transaction_fin (id_groupe, date_heure);
CREATE INDEX ix_transaction_cotis     ON transaction_fin (id_cotisation);
CREATE INDEX ix_pret_groupe           ON pret (id_groupe, statut);
CREATE INDEX ix_litige_statut         ON litige (statut);
CREATE INDEX ix_mouvement_user        ON mouvement_score (id_utilisateur, date_mouvement);
CREATE INDEX ix_notification_nonlue   ON notification (id_utilisateur) WHERE est_lue = FALSE;
CREATE INDEX ix_audit_cible           ON journal_audit (table_cible, id_ligne);
CREATE INDEX ix_annonce_groupe        ON annonce (id_groupe, date_publication);
CREATE INDEX ix_email_date            ON email_envoye (date_envoi);

-- ---------------------------------------------------------------------
-- 11. Vues
-- ---------------------------------------------------------------------
-- Palier de fiabilité de chaque utilisateur
CREATE VIEW v_palier_membre AS
SELECT u.id_utilisateur, u.prenom, u.nom, u.score_fiabilite,
       CASE WHEN u.score_fiabilite >= 90 THEN 'Exemplaire'
            WHEN u.score_fiabilite >= 70 THEN 'Très fiable'
            WHEN u.score_fiabilite >= 40 THEN 'Fiable'
            ELSE 'À risque' END AS palier
FROM utilisateur u;

-- Solde de caisse de chaque groupe (transactions confirmées uniquement)
CREATE VIEW v_caisse_groupe AS
SELECT g.id_groupe, g.nom,
       COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Entrée'), 0) AS total_entrees,
       COALESCE(SUM(t.montant) FILTER (WHERE t.sens = 'Sortie'), 0) AS total_sorties,
       COALESCE(SUM(CASE WHEN t.sens = 'Entrée' THEN t.montant ELSE -t.montant END), 0) AS solde
FROM groupe g
LEFT JOIN transaction_fin t ON t.id_groupe = g.id_groupe AND t.statut = 'Confirmée'
GROUP BY g.id_groupe, g.nom;

-- Cotisations avec leur échéance, leur payeur et leur retard (en jours)
CREATE VIEW v_cotisation_detail AS
SELECT c.id_cotisation, c.id_cycle, cy.id_groupe, t.id_tour, t.numero AS numero_tour,
       t.date_echeance, a.id_utilisateur, c.montant_du, c.montant_paye,
       c.date_paiement, c.statut,
       GREATEST(0, COALESCE(c.date_paiement, CURRENT_DATE) - t.date_echeance) AS jours_retard
FROM cotisation c
JOIN tour t           ON t.id_tour = c.id_tour
JOIN cycle cy         ON cy.id_cycle = c.id_cycle
JOIN participation p  ON p.id_participation = c.id_participation
JOIN adhesion a       ON a.id_adhesion = p.id_adhesion;

-- ---------------------------------------------------------------------
-- 12. Fonctions et déclencheurs
-- ---------------------------------------------------------------------
-- 12.1 Ajuste le score (borné 0-100) et historise le mouvement
CREATE FUNCTION ajuster_score(p_user BIGINT, p_variation NUMERIC, p_source VARCHAR, p_ref BIGINT)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE v_nouveau NUMERIC(5,2);
BEGIN
    UPDATE utilisateur
       SET score_fiabilite = LEAST(100, GREATEST(0, score_fiabilite + p_variation))
     WHERE id_utilisateur = p_user
    RETURNING score_fiabilite INTO v_nouveau;
    INSERT INTO mouvement_score (id_utilisateur, source, id_reference, variation, score_apres)
    VALUES (p_user, p_source, p_ref, p_variation, v_nouveau);
END $$;

-- 12.2 Une transaction confirmée est immuable : on la corrige par une écriture inverse
CREATE FUNCTION fn_transaction_immuable() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.statut = 'Confirmée' THEN
        RAISE EXCEPTION 'Transaction % confirmée : modification interdite, créer une écriture de correction',
                        OLD.id_transaction;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_transaction_immuable
BEFORE UPDATE OR DELETE ON transaction_fin
FOR EACH ROW EXECUTE FUNCTION fn_transaction_immuable();

-- 12.3 À la confirmation d'un paiement de cotisation : mise à jour de la cotisation et du score
CREATE FUNCTION fn_paiement_confirme() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE v_echeance DATE; v_du NUMERIC; v_paye NUMERIC;
BEGIN
    IF NEW.statut = 'Confirmée' AND NEW.id_cotisation IS NOT NULL AND NEW.sens = 'Entrée'
       AND (TG_OP = 'INSERT' OR OLD.statut <> 'Confirmée') THEN

        UPDATE cotisation
           SET montant_paye  = montant_paye + NEW.montant,
               date_paiement = NEW.date_heure::DATE,
               statut = CASE WHEN montant_paye + NEW.montant >= montant_du THEN 'Payée' ELSE 'Partielle' END
         WHERE id_cotisation = NEW.id_cotisation
        RETURNING montant_du, montant_paye INTO v_du, v_paye;

        IF v_paye >= v_du THEN
            SELECT t.date_echeance INTO v_echeance
              FROM cotisation c JOIN tour t ON t.id_tour = c.id_tour
             WHERE c.id_cotisation = NEW.id_cotisation;
            IF NEW.date_heure::DATE <= v_echeance THEN
                PERFORM ajuster_score(NEW.id_utilisateur, 2, 'Paiement à l''heure', NEW.id_cotisation);
            ELSE
                PERFORM ajuster_score(NEW.id_utilisateur, -3, 'Retard', NEW.id_cotisation);
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_paiement_confirme
AFTER INSERT OR UPDATE OF statut ON transaction_fin
FOR EACH ROW EXECUTE FUNCTION fn_paiement_confirme();

-- 12.4 Journal d'audit en ajout seul
CREATE FUNCTION fn_audit_ajout_seul() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Le journal d''audit est en ajout seul';
END $$;

CREATE TRIGGER trg_audit_ajout_seul
BEFORE UPDATE OR DELETE ON journal_audit
FOR EACH ROW EXECUTE FUNCTION fn_audit_ajout_seul();

-- 12.5 Audit automatique des tables sensibles
CREATE FUNCTION fn_audit() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO journal_audit (id_utilisateur, action, table_cible, id_ligne, ancienne_valeur, nouvelle_valeur, motif)
    VALUES (NULLIF(current_setting('tontine.id_utilisateur', TRUE), '')::BIGINT,
            TG_OP, TG_TABLE_NAME,
            CASE WHEN TG_OP = 'DELETE' THEN (to_jsonb(OLD) ->> TG_ARGV[0])::BIGINT
                 ELSE (to_jsonb(NEW) ->> TG_ARGV[0])::BIGINT END,
            CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE to_jsonb(OLD) END,
            CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE to_jsonb(NEW) END,
            NULLIF(current_setting('tontine.motif', TRUE), ''));
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_audit_transaction AFTER INSERT OR UPDATE OR DELETE ON transaction_fin
FOR EACH ROW EXECUTE FUNCTION fn_audit('id_transaction');
CREATE TRIGGER trg_audit_cotisation  AFTER UPDATE OR DELETE ON cotisation
FOR EACH ROW EXECUTE FUNCTION fn_audit('id_cotisation');
CREATE TRIGGER trg_audit_tour        AFTER UPDATE OR DELETE ON tour
FOR EACH ROW EXECUTE FUNCTION fn_audit('id_tour');
CREATE TRIGGER trg_audit_pret        AFTER INSERT OR UPDATE OR DELETE ON pret
FOR EACH ROW EXECUTE FUNCTION fn_audit('id_pret');
CREATE TRIGGER trg_audit_penalite    AFTER INSERT OR UPDATE OR DELETE ON penalite
FOR EACH ROW EXECUTE FUNCTION fn_audit('id_penalite');

