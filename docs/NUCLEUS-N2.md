# Beta.5.N2 — noyau de laboratoire

**Qualification historique N2 (`c06be81`) : FAIL.** Le retrait officiel et le conflit Tempo restaient bloquants après les deux cycles correctifs. N2.R1 est un lot distinct ; voir son verdict dans le [suivi](PROGRESS.md). Aucun raccordement ni activation.

Le paquet `custom_components/eleconomy/nucleus/` n’est importé par aucun chemin actif de l’intégration. Il s’exécute sans Core. L’interface, le runtime, le stockage v10 et l’état de qualification beta.5/R1 ne changent pas. Voir le [contrat N1 amendé](NUCLEUS-N1.md#6-porte-dacceptation-n2) : la bascule reconstruira l’énergie disponible dans une base neuve ; elle ne convertira pas les anciens bilans. N2 ne livre aucune opération de bascule.

## Appels de laboratoire

| Entrée | Effet |
|---|---|
| `Store(path)` | Ouvre ou crée une base de laboratoire par entrée ; refuse une base étrangère, sans la convertir. Le fuseau et le mode sont fixes pour une base de ce lot. |
| `collect(observations, era=…, session=…)` | Points déjà associés à une identité/époque (`Series`), unité explicite et observations restaurées écartées. Réutilise les contrôles d’index de `engine.model`. Le lot est acquitté au commit. L’appelant change l’identifiant de session à chaque nouveau démarrage ; seule une continuité d’index explicitement attestée peut traverser deux sessions. Pas de pont W. |
| `ticket(changes)` puis `apply(changes, ticket)` | Publication indépendante du transport. Les entrées `Change` portent le jour, le périmètre, la provenance, les blocs et la version d’origine. Un ajout complète sans recouvrir, un remplacement explicite plus récent désigne sa fenêtre, une absence simple ne retire rien. Un bloc insécable contradictoire est retiré entier, jamais diminué au prorata. |
| `close(at, era=…)`, `boundary_needed(at, series)` | Borne civile monotone, y compris au réveil ; une date sans preuve reste sans énergie. Consultation d’une frontière utile pour demander un vrai point à l’adaptateur futur ; changement de couleur, de catégorie ou de prix sans observation ne fabrique pas un point. |
| `read`, `window`, `live` | Instantané du bilan et du catalogue, lecture à la demande. `window` expose des vues disjointes au lieu d’attribuer les ponts aux deux civils ; il peut décrire Tempo 06–06. `live` utilise la fraîcheur de la session et, si configuré, l’état tarifaire frais. |
| `Imports` | Une demande et un curseur pour toutes les origines. Les conditions connues de fenêtre, d’exclusion et de retrait sont fournies par les substituts d’adaptateur. La vérification finale relit les jours et leurs coûts avant un statut terminal ; la disponibilité des prix ne détermine pas le succès énergétique. |
| `prepared_read`, `deliver`, `simulate_erase` | Le test utilise une remise **non bloquante**, sous le même ordre SQLite que la coupure simulée. En N3 reprise, cette borne correspond à l’enfilement natif côté HA, pas à l’envoi réseau. La base dédiée est la seule cible ; un ancien ticket ou une réponse ancienne est refusé. Un marqueur factory arrête la collecte ; le retrait d’une entité HA n’est pas implémenté dans le noyau isolé. |

Le fichier du laboratoire est identifié par `application_id`, pas par une migration. À la première ouverture, le fichier complet est publié sans écrasement par lien atomique depuis le même répertoire (système de fichiers de laboratoire compatible requis). L’appelant possède déjà une base autorisée et des données synthétiques : aucune authentification, réservation distante, acquisition réseau, confirmation native ou adaptation de transport HA n’est fournie. Ces protections devront être qualifiées lors du raccordement, pas remplacées par un ticket de laboratoire. L’état tarifaire actuel ne crée pas une preuve historique et les prix ne sont pas déduits des connecteurs.

## Formes de stockage

| Table | Responsabilité |
|---|---|
| `days` | Bilan et révision logique par périmètre/jour. Forme native et au plus une partition admissible, comparatif local non additif, et preuve de comparaison avec une courbe officielle liée le cas échéant. Un bloc trans-civil est inscrit une fois sous le jour de début, séparé du total civil. |
| `packets` | Seulement les alternatives non retenues encore disponibles et les marqueurs nécessaires de correction. La preuve choisie est reconstruite pour les **écritures** à partir de `days` et complétée par les candidats ; la lecture n’ouvre pas cette table. |
| `state` | Configuration de laboratoire, époques/points observés et motifs d’interruption, catalogue TTC et couleurs, borne civile, ère, coupure et marqueurs de retrait officiel par domaine/compteur. Ni allocation ni montant journalier en euros. |
| `detail` | Points bruts du laboratoire (72 h), graphe demi-horaire dérivé facultatif (90 j). Aucune entrée dans la sélection ou la tarification. |
| `jobs` | Plan de jours-source, issue des lots, avancement et résultat final. Aucun contrôle de validité sur les lectures. |

Un groupe code la provenance une fois, les intervalles réguliers par départ UTC/durée commune et suite de quantités rationnelles ; les supports irréguliers restent explicites. Une heure statistique reste indivisible et sa quantité reste accessible. Une purge supprime des lots bornés dans `detail` et `packets`, ne réécrit pas les bilans et ne lit pas le catalogue. Une correction civile retire aussi tout pont de la même série dont elle contredit le support réel (recherche sur les seules dates d’ancrage possibles). Pour les ponts et les courbes officielles, la même carte compacte de planchers de révision par fenêtre empêche aussi le rejeu de candidats contredits qui avaient déjà expiré. Un retrait officiel partiel conserve les cellules de courbe disjointes ; une cellule indivisible contredite est retirée entière. Une nouvelle preuve officielle du domaine retiré doit porter une révision expressément postérieure au retrait. Ce sont des révisions **normalisées** du laboratoire, pas les numéros bruts d’un fournisseur. Une ancienne correction trop fine peut nécessiter un nouvel apport admissible. Ne pas traiter une preuve déclarée, estimée ou statistique comme une mesure vérifiée. Le site derrière solaire/batterie n’est pas valorisé au prix des achats simplement par égalité d’unité.

Le chemin financier est `valuation.value` : évaluer la forme native et, le cas échéant, l’unique partition alternative admissible via la même allocation ; n’en ajouter qu’une au résultat. Une projection conserve la partition si elle contient toute sa preuve native, même sans contenir le jour civil entier ; elle ne scinde pas une quantité mesurée. Le catalogue et les tranches civiles viennent d’`engine.tariffs.Catalog` ; la mémoire des tranches ne vit que pendant une lecture. L’estimation de répartition de 600 s est distincte du prix justifié et du modèle d’énergie intégré depuis W. L’abonnement est calculé par civil avec `Catalog.subscription`. Le moteur actif ne profite pas de ces changements avant une bascule qualifiée.

### Amendement N2.R1 : révisions et fiabilité

| Avant (N2) | Règle et effet attendus en N2.R1 |
|---|---|
| Un retrait posait un plancher, mais retirait aussi une cellule intersectante déjà arrivée, même plus récente. | Journalier et courbe déclarent le même domaine normalisé `Series.authority` et le même compteur pour que le retrait soit transversal sur ce jour/périmètre. Leur rattachement est conservé dans `state` pour toute l’époque, même après retrait ou purge. On réutilise la carte d’intervalles pour comparer les révisions sur le support concerné : ignorer les cellules obsolètes, conserver les plus récentes et les disjointes, retrait prioritaire en cas d’égalité. Une série sans autorité attestée ne subit pas le retrait d’une autre série. Ne pas comparer des compteurs ou versions brutes indépendants. |
| Une courbe masquée pouvait rester un candidat temporaire, indépendamment de sa révision. | Garder le paquet **courant** d’une courbe corrective liée à une autorité (pas ses versions passées) s’il est masqué par un journalier. Sinon, une purge entre l’arrivée de la courbe récente et le retrait tardif du journalier détruirait une preuve encore valide. Pas de table ni de migration pour cette conservation ; les autres candidats suivent la purge existante. La convergence ne reconstitue pas une courbe initiale non sélectionnée qui a légalement expiré : signaler une lacune à défaut de réapport admissible. |
| Le contrôle de conflit utilisait une catégorie native à la fois et ne signalait pas certains conflits Tempo ni des quantités incompatibles sur le même support. | Cumuler les bornes attestées par catégorie *du même régime* : une seule valeur maximale pour une catégorie commune. Pour chaque couverture requise par un fragment, partager le plafond des cellules générales natives entières entre tous les fragments couverts (sans prorata ni recherche de combinaisons). Une alternative partielle ne fixe pas de plafond pour le natif. Écarter les estimations du contrôle, y compris si elles sont agrégées avec des kWh attestés demeurant utilisables. Pour la fixture Tempo : 4 kWh, sous-total de référence rouge 1,40 €, `partition_conflict`, `partition_excess_kwh = 1`, et `total = null`. Le sous-total `justified` est à présenter avec l’avertissement ; l’excès est une borne démontrable, pas une énergie ajoutée ni un supplément estimé. |
| La comparaison d’une partition porte sur un même total, pas sur le comparatif local. | Inchangé explicitement : un écart Local/Enedis ne rétrograde pas la référence officielle admissible. Afficher les deux vues et leur écart, ne pas redistribuer. HP/HC et Tempo gardent un seul parcours et la même estimation temporelle bornée. |

Pour une autorité normalisée, `version=0` s’ajoute comme preuve initiale ; une version positive est portée par une correction explicite de fenêtre. La portée du retrait du journalier est son flux et les courbes associées, pas un autre journalier indépendant. Une révision énergétique du bilan est distincte de ces versions d’origine.

L’import vérifie le support retenu de chaque jour-source jusqu’au statut terminal, pas seulement la présence d’un résultat sur le jour. Un jour-source dont le support rétrécit reste compté comme partiellement disponible et interdit le statut de succès complet. Les supports temporaires de vérification ne sont plus conservés après le verdict terminal de la demande vérifiée.

Une remontée normale utilise sa clé de reprise, puis au plus ses jours touchés et leurs blocs, sans lecture des dates historiques pour les resélectionner. Le volume du **jour** courant peut faire varier son coût ; les mesures accélérées ne fixent ni délai maximal d’écriture avant committage ni limite cible en production. La persistance des lots, le contrôle d’ère et le retrait des preuves contredites sont distincts du statut d’un import.

## Recette reproductible hors HA

```sh
python3 -B tests/reference/nucleus_n1/check_arithmetic.py
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider \
  tests/test_nucleus_n2.py tests/test_nucleus_n2_comparison.py tests/test_nucleus_n2_r1.py
python3 -B -m tests.benchmark_nucleus_n2
```

Le corpus d’origine continue de documenter l’oracle ; les tests portent ses 29 scénarios dans SQLite, contrôlent les états intermédiaires et reproduisent les deux P1 R1 en bases séparées (avec les deux formes de rétention). L’échéancier utilise le consommateur existant, non une nouvelle implémentation. Les bancs à 302 j × 22 et 1 096 j × 33 injectent les preuves normalisées sans API Recorder ; ils mesurent la publication et la vérification séparément, la poursuite de l’acquisition, les lectures et la taille SQLite/WAL. Ils ne mesurent ni la restauration d’une vraie installation ni l’ensemble des délais de Home Assistant.

Sur les deux charges, le canari index exécute **13 instructions SQL et modifie 3 lignes** avant et après chargement ; une lecture de la ligne du jour déjà créée rend une ligne de plus (238 → 242 instructions de machine virtuelle SQLite). La sélection du jour se fait par clé primaire. Autres canaris, relevés sous Python 3.13/SQLite 3.46 :

| Événement | SQL, transactions incluses | Lignes lues renvoyées | Lignes modifiées | Instructions VM |
|---|---:|---:|---:|---:|
| W avec delta | 13 | 1 | 3 | 238 |
| Minuit | 6 | 1 | 1 | 112 |
| Correction d’une heure statistique | 10 | 2 | 2 | 195 |
| Publication d’import, sept jours | 44 | 8 | 8 | 718 |

Ce décompte distingue les lignes renvoyées des visites internes de SQLite (non exposées par la bibliothèque Python standard) ; le plan d’accès et les instructions VM complètent la mesure. L’instrumentation n’est pas incluse dans les échantillons de latence. Pour le noyau isolé, le périmètre de comptage ARCH donne 5 fichiers Python, 1 398 lignes physiques (1 231 hors blancs/commentaires de ligne) et 90 fonctions/méthodes AST ; le carrefour R1 compte 5 fichiers, 2 738 lignes et 146 fonctions. Les périmètres ne sont pas fonctionnellement identiques : aucun de ces chiffres ne signifie suppression du code actif.

À une future activation devront disparaître de la voie active les montants gelés, leurs empreintes, `finance_evidence`, les exceptions de génération, les filtres par état d’attente et les reconstructions financières à la purge. Aucun de ces composants n’est retiré par N2.
