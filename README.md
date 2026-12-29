# Tontine+

Plateforme de gestion et de suivi des tontines et des cotisations. Projet de Base de données 1, Master 1 Intelligence Artificielle — Dakar Institute of Technology, groupe 14.

Ce dépôt contient le dernier livrable fourni : **14_Tontine_Livrables_Completes_v2 (2).zip**, décompressé avec son organisation de dossiers.

## Contenu

| Dossier | Contenu |
| --- | --- |
| `1_Document_de_presentation` | Cahier des charges et présentation synthétique révisée, Word et PDF |
| `2_MCD` | MCD Merise, atlas, vues détaillées et modèle natif Looping `.loo` |
| `3_Ecrans` | Captures des écrans de la plateforme |
| `4_Requetes_SQL` | MPD PostgreSQL, données fictives et 30 requêtes SQL |
| `5_Dossier_de_modelisation` | MLD, dictionnaire, règles, contexte et scénarios utilisateurs |
| `6_Rapport_de_projet` | Rapport de projet détaillé |
| `7_Application` | Application Flask/PostgreSQL, tests et déploiement Docker |
| `8_Controle_des_livrables` | Contrôle documentaire et couverture des exigences |
| `9_Sources_editables` | Sources éditables des schémas |

## Démarrer la démonstration

Prérequis : Docker et Docker Compose.

```bash
cd 7_Application/04_Application
cp .env.example .env
# Renseigner les valeurs de configuration dans .env.
docker compose up --build -d
```

Application : http://localhost:8000 — Messagerie de démonstration Mailpit : http://localhost:8025.

La démonstration emploie des données fictives et les paiements sandbox. Ne pas utiliser les comptes ou paramètres de démonstration en production.

Instructions complètes : [README de l’application](7_Application/04_Application/README.md).

## Tests

Depuis `7_Application/04_Application`, après configuration :

```bash
docker compose run --rm web test
```

Les tests applicatifs et le déploiement ne sont pas rejoués lors de cette publication GitHub.

## Modèle Looping

Ouvrir [le fichier natif](2_MCD/14_Tontine_MCD_Looping.loo) depuis Looping : **Fichier → Ouvrir**.

Les règles SQL spécifiques restent dans le MPD du projet. Les intégrations Wave, Orange Money et Google réelles nécessitent leur propre configuration et validation.

## Versions

La branche `livrables-v2` porte la publication de ce livrable. La fusion vers `main` est soumise à validation.
