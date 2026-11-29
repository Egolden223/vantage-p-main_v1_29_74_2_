# PROTOCOL VANTAGE v1.29.74.8

Application FastAPI de pronostic PMU (trot, plat, obstacle). Déploiement Render (`render.yaml`, Dockerfile).

- Version courante : `app/version.py` (source de vérité). Historique : `CHANGELOG.md` (seul changelog autorisé).
- Règles du dépôt : 100 fichiers maximum (`tests/test_regressions.py::test_repo_file_budget`), caches et `data/` hors dépôt.
- Archives locales : `{AAAA-MM-JJ}_R{n}C{m}_{discipline}_{hippodrome}_{distance}m` ; Hugging Face : `{JJ-MM-AA}-{discipline}-{hippodrome}-{distance}m`.

## Pistes d'optimisation v1.29.74.8 (29 novembre 2026)

- Risque de non-classement au trot (D, couverture de C, ticket A), gain minimal des échanges de C, fiabilité de l'écart et plancher de probabilité de B ; tous actifs avec coupe-circuit ; mesures et limites (fuite de données du rejeu trot) dans `CHANGELOG.md`.

## Version finale v1.29.74.7 (28 novembre 2026)

- Les 4 tickets sont en production et indépendants (aucune exclusion de chevaux : un cheval bien placé peut figurer dans les quatre) : **A** couverture qualité, **B** value contrôlée, **C** ancre marché (outsiders de tout rang admis s'ils améliorent la couverture du top 5), **D** probabilités (8 plus grandes P(Top 5)).
- Au moins 1 cheval de chaque tranche (T4a+T4b = T4) garanti sur A, B et C ; échange min1 de C corrigé ; l'interface affiche les 4 tickets. Détail dans `CHANGELOG.md`.

## Min 1 cheval par tranche v1.29.74.5 (26 novembre 2026)

- A, B et C : au moins 1 cheval de chaque tranche T1/T2/T3/T4 (T4a+T4b = T4), garanti ; la bande T1+T2 / T3+T4 [3,5] est supprimée du GMO-V et des contraintes dures ; audit : clé `diversification_tickets` ; détail dans `CHANGELOG.md`.

## Ticket C sans plafond de rang 8 v1.29.74.4 (25 novembre 2026)

- Un outsider ou longshot de tout rang entre dans C s'il améliore la couverture du top 5 (P(Top 5) supérieure au membre remplacé), sans casser le minimum par tranche ; texte de règle corrigé ; coupe-circuit `VANTAGE_C_COUVERTURE_TOP5=0` ; détail dans `CHANGELOG.md`.

## Ticket D v1.29.74.3 (25 novembre 2026)

- Ticket challenger « pur P(top5) » : les 8 plus grandes P(Top 5), sans tranche ni quota, pour mesurer le coût des contraintes d'A, B et C. A/B/C inchangés ; coupe-circuit `VANTAGE_TICKET_D=0` ; détail dans `CHANGELOG.md`.

## Nettoyage v1.29.74.2 (25 novembre 2026)

- Garde-fous d'identité du routeur restaurés (concordance des noms, arbitrage de discipline par l'API PMU, label R/C forcé) ; dépôt ramené à 100 fichiers ; détail dans `CHANGELOG.md`.

## Correctif v1.29.74.1 (25 novembre 2026)

- **Router** : construction de `attendu` (URLs + `expected_identity` + hippodrome) avant le secours PMU ; signature `expected_identity` restaurée ; contrôle via `identite_incoherente`.
- Corrige le NameError silencieux qui rendait le secours PMU inopérant.

## v1.29.74 — Geny / PMU / formules / non-régression

- Geny : tentative **direct-first** avant proxy/ScraperAPI (économie de crédits).
- Secours collecte **API JSON PMU** gratuite si toutes les sources HTML échouent.
- Formules tickets A/B/C : poids intra-tranche calibrés (Forme T1, Marché/Ecart T2, veto favori sans forme).
- Module `nonreg_baseline` : comparaison au corpus walk-forward historique (versions réellement utilisées pour les 160 courses).
- Philosophies tickets distinctes (A couverture qualité, B laboratoire value/GRU, C ancre marché) avec **min 1 par tranche** conservé.

## Recalibrage actif v1.29.69

Les coefficients actifs par défaut sont : SRI proxy gains `0.65`, proxy cote `0.40`, plancher `0.50`; bonus catalogue B `0.90` et répétitions d’une famille `0.75`; malus M DEGRADE `0.75` et MINIMAL `0.50`; MPA style inconnu `0.50` et MPA négatif sans pénétromètre `0.20`; tocard T3–T4 `0.75`; plafond de rangs marché ≥9 `A:2,B:2`. Le SRI observé, les signaux stricts et les positifs MPA restent inchangés.

## Min1 par tranche actif v1.29.70

La sélection min1 est active par défaut pour A, B et C : au moins un cheval en T1, T2, T3 et T4, lorsque ces tranches sont présentes. **T4 regroupe T4a et T4b**. Les anciennes bornes [3,5]/[5,3] entre T1+T2 et T3+T4 sont abandonnées pour les tickets finaux.
