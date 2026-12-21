# Validation 3.1 (20 décembre 2026)

Scripts qui ont servi à choisir les corrections de la version 3.1. Chaque prédiction utilise seulement
les données d'AVANT l'événement (validation chronologique, aucune fuite du futur).

| Script | Question | Données | Résultat |
|---|---|---|---|
| v1_props.py, v1b.py | Quelle loi pour chaque stat de joueur ? | feuilles NBA (cache_joueurs_nba.csv, branche donnees), nflverse stats_player_week_2026.csv | binomiale négative pour les comptes, gamma pour les verges sur réception, normale ailleurs (voir distributions.py) |
| v2_gardien.py | Poids du gardien LNH (K) | cache_saison_lnh.csv + cache_departs_lnh.csv (424 matchs testés) | K = 1 (log loss 0,6789) ; K = 3 (avant) était le pire (0,6847) |
| v4_nfl.py | Nombres clés 3 et 7 en NFL | nflverse/nfldata games.csv, estimé 2010-2019, testé 2020-2025 | log loss 0,68287 -> 0,68213 |

Chemins des fichiers : copier les CSV dans /tmp/val/ (voir le haut de chaque script).
Non validé faute de données : prolongation LNH (colonne « fin » enregistrée à partir du 21 déc.),
pénalité des absents NBA (BPM), poids marché/modèle (probabilités enregistrées à partir de la 3.1).
