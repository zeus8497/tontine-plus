# Tontine+ 1.0

Plateforme web de gestion de tontines. Elle couvre :

- les tontines, leurs cycles et leurs tours ;
- les cotisations et les paiements Wave et Orange Money ;
- les pénalités, les prêts internes et les litiges ;
- un score de fiabilité par membre ;
- des tableaux de bord avec indicateurs et courbes, par tontine et pour toute la plateforme ;
- une console super admin.

Pile technique : Python 3.12, Flask 3, PostgreSQL 16, Gunicorn, Docker. En production, Caddy assure le HTTPS et Redis sert à la limitation de débit.

La base est créée à partir de `../02_Base_de_donnees/01_schema_tontine_plus.sql`. Ce MPD est la seule source de vérité : contraintes, vues, et déclencheurs d'audit et de score.

## Fonctionnalités

| Domaine | Ce que fait la plateforme |
| --- | --- |
| Comptes | Inscription par e-mail avec lien de confirmation signé (48 h), connexion avec Google (OAuth 2.0 / OpenID Connect), connexion par téléphone ou e-mail, mot de passe oublié (lien à usage unique, 1 h), double authentification TOTP |
| Participants (CRUD) | Ajout d'un inscrit, invitation par e-mail d'une personne sans compte (lien valable 7 jours), import CSV, fiche détaillée, modification, changement de rôle, retrait, réintégration, filtres et export |
| Par tontine | KPI (caisse, recouvrement, ponctualité, retards, prêts), flux de caisse sur 12 mois, évolution du solde, moyens de paiement, recouvrement par tour, classement des membres ponctuels, retardataires avec relance groupée, annonces (avec envoi d'e-mail en option), journal financier filtrable, exports CSV |
| Par membre | Score de fiabilité, ponctualité, paiements par mois, échéances toutes tontines confondues |
| Plateforme (super admin) | KPI consolidés, volume mensuel, moyens de paiement, croissance des inscriptions, répartition de la fiabilité, indice de santé de chaque tontine, tontines à surveiller, intervention motivée sur toute tontine, gestion des comptes (suspendre, réactiver, déverrouiller, réinitialiser la 2FA), contre-passation, litiges escaladés, annonces globales, journal des e-mails, journal d'audit filtrable, exports |
| Paiements | Wave et Orange Money (mode `sandbox` simulé ou mode `live` réel), notification signée et vérifiée, relecture du statut auprès de l'opérateur, traitement idempotent |
| Automatisation | Service `scheduler` : passage en retard, pénalités, prêts en défaut, escalade des litiges, relances |

## Démarrer en local

Prérequis : Docker Desktop démarré.

```powershell
Copy-Item .env.example .env
```

Dans `.env`, remplacer au moins `POSTGRES_PASSWORD`, `SECRET_KEY` et `SANDBOX_WEBHOOK_SECRET` par des valeurs longues et aléatoires.

```powershell
docker compose up --build -d
```

| Adresse | Service |
| --- | --- |
| http://localhost:8000 | Tontine+ |
| http://localhost:8025 | Mailpit : boîte de réception qui capte tous les e-mails envoyés en local (confirmation de compte, invitations, relances) |

Au premier démarrage, le conteneur `web` crée le schéma et charge les données fictives (`LOAD_DEMO_DATA=true`). Les deux opérations se font dans une seule transaction. Les démarrages suivants ne touchent plus à la base.

Comptes de démonstration (mot de passe commun : `Demo2026!tontine`) :

| Téléphone | Compte | Rôle |
| --- | --- | --- |
| 77 000 00 01 | Awa Diop | Admin de « Natt des commerçantes de Sandaga » |
| 77 000 00 02 | Fatou Ndiaye | Trésorière de cette tontine |
| 77 000 00 04 | Mariama Sarr | Membre (en retard, un litige ouvert) |
| 77 000 00 03 | Moussa Fall | Admin de la « Mutuelle des enseignants de Pikine » |
| 77 000 00 08 | Aminata Kane | **Super admin** (2FA exigée à la première connexion) |

En mode `PAYMENT_MODE=sandbox`, une page interne simule Wave et Orange Money. Elle envoie une notification signée HMAC, comme le ferait l'opérateur.

### Tests

```powershell
docker compose run --rm web test
```

Les tests créent leur propre base, `tontine_test`, et la suppriment à chaque exécution : la démo n'est jamais modifiée. Ils couvrent :

- le parcours complet : inscription, confirmation par e-mail, OAuth, CRUD des participants, cycle, paiement, versement du pot, relances, réinitialisation du mot de passe ;
- les contrôles de sécurité ;
- la console super admin.

Pour repartir d'une démo neuve :

```powershell
docker compose down -v
```

```powershell
docker compose up -d
```

## Image Docker

L'image est construite depuis le dossier parent, pour embarquer le schéma SQL. Commande à lancer depuis `Projet_04_Tontine_plus` :

```powershell
docker build -f 04_Application/Dockerfile -t tontineplus:1.0.0 .
```

Caractéristiques :

- build multi-étapes sur `python:3.12-slim` ;
- exécution sans root (uid 10001) ;
- `HEALTHCHECK` sur `/sante` ;
- Gunicorn en workers `gthread`.

Le fichier `Dockerfile.dockerignore` liste explicitement ce qui entre dans l'image (liste blanche).

Le point d'entrée accepte un mode :

| Commande | Effet |
| --- | --- |
| `web` (défaut) | Attend la base, l'initialise si besoin, crée le super admin si `SUPERADMIN_*` est rempli, puis lance Gunicorn |
| `scheduler` | Attend le schéma, puis exécute `flask taches-quotidiennes` toutes les `SCHEDULER_INTERVAL` secondes (par défaut 3600) |
| `test` | Lance la suite de tests |
| autre | Exécutée telle quelle, par exemple `flask creer-super-admin --help` |

## Déployer en production

Sur un serveur Linux avec Docker, dont le nom de domaine pointe vers son adresse IP :

1. Copier tout le dossier `Projet_04_Tontine_plus`.
2. Créer `.env` à partir de `.env.example` :
   - des secrets longs et aléatoires ;
   - `DOMAIN=app.votre-domaine.sn` et `PUBLIC_BASE_URL=https://app.votre-domaine.sn` ;
   - un vrai serveur SMTP : `MAIL_SERVER`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_FROM` ;
   - `SUPERADMIN_TELEPHONE`, `SUPERADMIN_EMAIL` et `SUPERADMIN_PASSWORD`.
3. Lancer :
   ```powershell
   docker compose -f docker-compose.prod.yml up -d --build
   ```

La pile de production comprend :

- `db` (PostgreSQL), `redis` (limiteur de débit partagé entre workers) ;
- `web` et `scheduler`, en conteneurs en lecture seule avec `no-new-privileges` ;
- `caddy`, qui obtient et renouvelle seul le certificat HTTPS et transmet le trafic à `web:8000`.

`LOAD_DEMO_DATA` vaut `false` et `HTTPS` vaut `true` (cookies Secure et HSTS).

Sauvegarde quotidienne de la base :

```powershell
docker compose -f docker-compose.prod.yml exec db pg_dump -U tontine tontine > sauvegarde.sql
```

### Connexion avec Google

1. Console Google Cloud > API et services > Identifiants > Créer un ID client OAuth, type « Application Web ».
2. URI de redirection autorisée : `https://app.votre-domaine.sn/connexion/google/retour`.
3. Renseigner `GOOGLE_CLIENT_ID` et `GOOGLE_CLIENT_SECRET` dans `.env`, puis redémarrer `web`.

Le bouton « Continuer avec Google » n'apparaît que si ces valeurs sont présentes. Au premier passage, l'utilisateur complète son numéro de téléphone.

### Wave et Orange Money en réel

1. Obtenir les identifiants marchands :
   - **Wave Business** : une clé API et un secret de webhook. Déclarer `https://VOTRE-DOMAINE/webhooks/wave` comme URL de webhook.
   - **Orange Money** (Orange Developer / Sonatel) : `client_id`, `client_secret` et `merchant_key`, ainsi que les URL de l'API fournies par Orange.
2. Renseigner ces valeurs dans `.env` et passer à `PAYMENT_MODE=live`.

Deux points restent à valider avec chaque opérateur pendant l'intégration (`app/providers.py`) :

- le format exact de la signature `Wave-Signature` (les deux variantes connues sont acceptées) ;
- le contrat de l'API Orange Money : champs `webpayment` et `transactionstatus`, devise `OUV` en test et `XOF` en production.

Le versement du pot et le décaissement des prêts sont enregistrés avec la référence du transfert. Chaque référence est unique.

## Rôles

| Rôle | Portée | Peut |
| --- | --- | --- |
| Super admin | Toute la plateforme | Voir et intervenir sur **toutes** les tontines (motif obligatoire, tracé `INTERVENTION`), suspendre une tontine ou un compte, nommer un admin, contre-passer une transaction, trancher les litiges escaladés, publier une annonce globale, lire le journal d'audit |
| Admin de tontine | Sa tontine | Le créateur d'une tontine en devient l'admin. Il gère les participants et leurs rôles, les cycles, l'attribution des tours, les exonérations, les pénalités, les annonces et les litiges |
| Trésorier | Sa tontine | Enregistrer les espèces, verser le pot, accorder les prêts, relancer les retardataires |
| Secrétaire | Sa tontine | Publier les annonces, exporter les listes |
| Membre | Sa tontine | Payer (Wave ou Orange Money), demander un prêt, ouvrir un litige |

## Sécurité

- Mots de passe hachés avec scrypt : 10 caractères minimum, avec lettres et chiffres.
- Compte en attente tant que l'e-mail n'est pas confirmé. Liens signés et datés ; ceux de réinitialisation et d'invitation deviennent invalides après usage.
- Compte verrouillé 15 min après 5 échecs de connexion. Limitation de débit sur la connexion, l'inscription et les paiements (Redis en production).
- Double authentification TOTP **obligatoire pour le super admin**, facultative pour les autres.
- Session : cookie signé, HttpOnly, SameSite=Lax, Secure en HTTPS. Elle expire après 30 min d'inactivité et devient invalide quand le mot de passe change.
- Protection CSRF sur tous les formulaires. Les webhooks en sont exemptés mais authentifiés (signature HMAC ou jeton).
- En-têtes : CSP stricte (aucun script ni style en ligne ; les graphiques sont des SVG générés côté serveur), X-Frame-Options DENY, nosniff, Referrer-Policy, HSTS.
- Contrôle d'accès vérifié côté serveur sur chaque objet. Toutes les requêtes SQL sont paramétrées.
- Intégrité garantie par la base : une transaction confirmée est immuable, cinq tables sont auditées automatiquement et le journal d'audit est en ajout seul. Chaque e-mail envoyé est tracé.
- Paiements : le webhook seul ne suffit jamais. Avant confirmation, le statut est relu auprès de l'opérateur et le montant comparé.
- Conteneurs sans root. La base n'est pas exposée sur le réseau.

## Structure

```
app/
  __init__.py      configuration, en-têtes de sécurité, CSRF, contexte des gabarits
  db.py            pool PostgreSQL, transactions auditées
  security.py      sessions, rôles, interventions du super admin
  services.py      règles de gestion (cycles, versements, prêts, pénalités)
  analytics.py     indicateurs par membre, par tontine et pour la plateforme
  charts.py        graphiques SVG (barres, courbes, anneaux, jauges)
  mail.py          envoi des e-mails (SMTP, console, mémoire) et journalisation
  tokens.py        liens signés (confirmation, réinitialisation, invitation)
  oauth.py         connexion avec Google
  providers.py     Wave, Orange Money, bac à sable
  cli.py           init-db, creer-super-admin, taches-quotidiennes
  views/           auth, tableau de bord, tontines, participants, paiements, prêts, litiges, admin
  templates/       pages et e-mails (Jinja)
  static/          feuille de style, icône
tests/             tests de bout en bout
docker/            entrypoint.sh, Caddyfile
Dockerfile, Dockerfile.dockerignore, gunicorn.conf.py
docker-compose.yml        local : db, mailpit, web, scheduler
docker-compose.prod.yml   production : db, redis, web, scheduler, caddy
```
