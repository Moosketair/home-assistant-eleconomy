# Corpus de référence Beta.5.N1

Toutes les données sont synthétiques. Exécuter depuis la racine :

```sh
python3 -B tests/reference/nucleus_n1/check_arithmetic.py
```

Le script contrôle des égalités rationnelles indépendantes (sommes de produits). Il ne sélectionne aucun bloc, ne lit ni SQLite ni Home Assistant et n’exécute aucun scénario métier. Les `attendu` et les étapes de `cases.json` constituent les assertions à porter sur le **futur** noyau. Aucun PASS applicatif n’est déduit de ce contrôle.

Conventions : kWh et € TTC hors fixe sauf mention, heures locales Europe/Paris et intervalles `[a,b)` ; jours J distincts par scénario sauf dates explicites. Les heures de DST comportent un offset. `null` signifie indisponible ou non applicable selon le champ, jamais 0. Un coût estimé n’est pas à ajouter au sous-total sous l’étiquette « exact ». Les variantes sont à rejouer sur des copies indépendantes sauf suite explicitement ordonnée. Un support noté en plages ne postule pas d’observation en dehors. Les périodes non décrites n’établissent rien. Périmètres, époques et catégories sont compatibles seulement lorsque le scénario les donne comme tels. Les décimales JSON sont des chaînes pour éviter les flottants ; les fractions `p/q` sont exactes.

Pour N2, comparer aussi la **forme normalisée de la preuve** (quantité par bloc, bornes/support, qualité, origine, appartenance et borne ouverte), pas seulement les sommes. Le contrôle arithmétique ne recoupe pas automatiquement le texte des étapes : les mêmes chiffres doivent être relus à partir des entrées. Les références de paiement et de restitution n’exigent pas de réimplémenter les vues ou l’échéancier en N2.

### Propriétés à rejouer

| Propriété | Séquences du corpus |
|---|---|
| Prix indépendant, partition exclusive, aucune précision fictive | `index-base`, `index-registres`, `frontiere-courte`, `frontiere-interdite`, `temoin-index-prix`, `tempo`, `minuit`, `prix-en-lecture`, `partitions` |
| Idempotence (y compris tâche en attente), déterminisme et non-chevauchement | `fusion`, `r1-suffixe`, `r1-rejeu`, `distribution-et-heures`, `fichier` ; permuter les apports indépendants, pas des révisions causales. |
| Rétention (comparatifs aussi), sélection et revalorisation futures | `temoin-5-decembre`, `temoin-jour`, `equipement`, `retention-prefixe`, `retention-stat`, `distribution-et-heures`, `enedis`, `hybride` |
| Stabilité/invalidation ciblée, absence d’ancien commit, reprise tout ou rien | `r1-suffixe`, `r1-rejeu`, `distribution-et-heures`, `reprise-reset`, `import`, `concurrence-effacement` ; interrompre avant/après commit avec barrières déterministes. |
| Progression et modes | `import`, `fichier`, `enedis`, `hybride` ; vérifier l’état relu et les bilans indépendamment du navigateur. |

Références normatives : [contrat N1](../../../docs/NUCLEUS-N1.md), [clôture R1](../../../docs/releases/0.1.0-beta.5-r1.md).

**N2.R1** laisse les 29 scénarios et les 71 égalités inchangés. Les témoins supplémentaires dans [`test_nucleus_n2_r1.py`](../../test_nucleus_n2_r1.py) vérifient les permutations de révisions et l’alerte sur une ventilation liée contradictoire, sans supprimer le sous-total calculable de la référence. Un simple écart avec un comparatif local ne change pas la qualité du coût officiel.

**N3** pérennise les deux témoins du plafond partagé par deux cellules natives, sans modifier le noyau : 2,5 kWh revendiqués pour 2 kWh donnent 0,5 kWh d’excès et aucun TTC exact ; à 2 kWh revendiqués, aucune alerte et le TTC de référence de 1,00 € reste lisible.
