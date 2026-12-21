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

## Contre-audit (phase 3) — bootstrap apparié, regroupé par match, IC 95 %

| Changement | Δlog loss [IC 95 %] | Décision |
|---|---|---|
| NBA tirs de 3 (ligne typique) | −0,0218 [−0,0335 ; −0,0098] | gardé (binomiale négative) |
| NBA tirs de 3 (ligne 0,5) | −0,0144 [−0,0259 ; −0,0022] | gardé |
| NBA rebonds | −0,0058 [−0,0107 ; −0,0007] | gardé |
| NBA passes | +0,0003 [−0,0091 ; +0,0101] | annulé (normale) |
| NFL attrapés / verges sur réception | −0,0019 [non significatif] | annulé (normale) |
| LNH K=1 vs K=3 | −0,0058 [−0,0164 ; +0,0038] | gardé pour la cohérence des 2 calculs, gain NON significatif |
| NFL nombres clés (par match) | −0,0007 [−0,0028 ; +0,0012] | désactivé |

Scripts : phase3_c1_props.py, phase3_c2_nhl.py, phase3_c3_nfl.py (+ boot.py).

## Audit final (20 déc. soir)
- `audit_a1_poids_nfl.py` : poids marché/modèle NFL sur 3617 matchs 2012-2026 (moneylines nfldata, réplique ridge sans EPA ni QB).
  Tout poids du modèle fait PIRE que 100 % marché : 90/10 Δ +0,0007 [+0,0000 ; +0,0014], 75/25 Δ +0,0027 [+0,0010 ; +0,0044].
  Paris simulés (edge 3-12 %) : poids 35 % -> ROI −7,8 % [−14,5 ; −0,6]. -> bonus +10 % retiré.
- Écart-type NFL intra-échantillon trop petit (médiane 10,9) -> plancher 13,5.
- Clé anti-doublon avec la date (match revanche), suivi devenu pari compté une fois dans les stats.
