# Beta.5.N4 — une seule référence, une reconstruction

Core minimal **2026.11.1**. Le [contrat N1 amendé](NUCLEUS-N1.md), les
[révisions N2.R1](NUCLEUS-N2.md#amendement-n2r1--révisions-et-fiabilité) et
l'[ordre d’enfilement N3](NUCLEUS-N3.md#transport--résultat-sur-les-deux-core)
restent applicables. Les verdicts et les mécanismes historiques se consultent
dans les commits des lots correspondants.

## Transition depuis le paquet public beta.4

1. Sauvegarder la configuration et le stockage de Home Assistant à froid,
   avec le paquet beta.4 exact. Si Recorder est externe, protéger aussi sa
   sauvegarde. Voir [sauvegarde et repli](SAUVEGARDE.md).
2. Remplacer le paquet, sans supprimer l’entrée ni renommer la base v10.
   Dans **Paramètres → Système → Corrections** (*Repairs*), ouvrir l’avis Eleconomy.
   Tant que l’on n’a pas confirmé, aucune nouvelle collecte n’est active.
3. Lire les conséquences et confirmer. La base `<entry_id>.sqlite` reste
   inactive et intacte. Une base `<entry_id>.nucleus.sqlite` liée à l’entrée
   est initialisée avec le catalogue vérifié ; jamais avec les anciennes
   consommations, allocations, valeurs monétaires ou tâches. Un SQLite
   étranger, manquant ou lié à un autre fichier n’autorise pas un nouveau départ.
4. Suivre la reconstruction dans le panneau. Une fermeture du navigateur ne
   change rien. Après une coupure, Home Assistant reprend le dernier travail
   non committé. Si la préparation de la base a réussi mais que l’entrée
   n’a pas encore été activée, rouvrir Corrections et confirmer à nouveau.
   Si les paramètres ne se vérifient plus, ne pas supprimer la base en
   dépannage : conserver les copies et rétablir un point cohérent.
5. Vérifier les dates et les coûts réellement disponibles. Des lacunes,
   une énergie sans prix ou une reconstruction partielle n’équivalent pas
   à un échec. La collecte récente continue. Les deux sources d’une
   reconstruction Hybride ont chacune leur bilan de progression.

La lecture v10 se limite aux paramètres de catalogue et aux contrôles nécessaires
pour ne pas lever une restriction d’identité. Si un WAL ou journal subsiste
après l’arrêt de beta.4, la récupération SQLite se fait sur une copie de travail
privée, jamais sur l’original. Il n’y a ni sauvegarde automatique à chaque
démarrage ni effacement automatique.

V10 ne porte pas l’identifiant d’entrée HA. Son nom de fichier ou son fuseau
ne suffisent pas : une confirmation de source, une commande tarifaire
committée ou une référence de passerelle validée doit correspondre. Si ce
rattachement manque, restaurer le couple entrée/base de la même sauvegarde ou
vérifier à nouveau les paramètres dans beta.4 avant la transition. Le verrou
d’égalité d’un compteur précédemment reconnu reste valable même en mode Local ;
il ne comporte aucune donnée énergétique.

| Origine | Conservé | Non repris |
|---|---|---|
| Entrée et stockage HA | Mode, périmètres, sélection des index/puissance/période/température, équipements et alias, graphe, budget et échéancier éditable, exceptions, cycle et association, réglages avancés, passerelle et référence vers son coffre, Lovelace. | Ancienne commande de tarif, jeton de source non enregistrée, ancienne demande et son curseur. |
| V10 | Contrats, révisions et bornes du catalogue, grilles et abonnement, couleurs Tempo `manual` et corrections/retraits ; limites et suspensions connues des sources ; attestations Recorder contrôlables, réévaluées dans Recorder ; cooldown et éventuel refus de passerelle. | Profils, index/checkpoints, preuves énergétiques, euros, calendriers Tempo d’origine automatique, attestation d’époque non vérifiable, réservations, anciens marqueurs de révision énergétique, anciennes tâches. |

Une association de groupe ne s’applique qu’aux sources restées identiques et
dont l’ancien rattachement est prouvé. Les noms et les groupes restent éditables
même si l’attestation doit être reconfirmée. Une source sans identité de
registre, suspendue, remplacée, ou dont Recorder ne peut plus prouver le passé
peut nécessiter une reconfirmation ou un historique partiel. Une référence de
coffre manquante ou des paramètres invalides nécessitent d’abord de réparer
la configuration ; aucun secret ou paramètre manquant n’est inventé.

Recorder applique ses limites d’identité, de série et de fenêtre sur les
statistiques horaires et états cumulés encore présents. Pour Enedis, les
réservations existantes imposent leur cadence ; MyElectricalData intercale la
collecte récente entre les fenêtres journalières historiques bornées. Conso API ne
garantit que sa fenêtre récente (au plus sept jours). Une fenêtre indisponible
est comptée comme manquante ; les refus d’accès et erreurs temporaires ne
deviennent pas des zéros. En Hybride, la référence officielle et le comparatif
local restent distincts.

## Reprise ciblée (5.1.A)

- Une attestation committée de beta.4 est attachée à la source qui l’a reçue,
  pas à la dernière demande. Le rôle, l’époque active, l’identité et les dates
  du registre, ainsi que l’identifiant et l’unité statistiques, doivent
  concorder. L’ancien v10 n’est jamais utilisé pour ses consommations. Le
  candidat réutilise les attestations déjà admises dans Nucleus. Une transition
  beta.5 terminée n’a pas conservé les éléments permettant de rattacher de
  nouveau un v10 au reçu de reconstruction. Un ancien v10 simplement présent
  au bon chemin ne peut donc pas rouvrir l’historique : si une attestation
  n’a jamais été transférée, confirmer uniquement la source concernée.
- **Un nom convivial ou une icône n’est pas un remplacement.** Un changement
  purement descriptif observé par Eleconomy peut conserver la borne de registre
  précédemment connue si la série est toujours la même. La date de modification
  seule ne permet pas de reconnaître le contenu d’une édition hors ligne. Un
  renommage d’identifiant, une réaffectation, une suspension ou une série
  incompatible n’hérite pas du passé. Une date de remplacement ne peut pas
  autoriser une autre série sous l’époque actuelle. Un nouvel équipement
  indépendant, sans affectation antérieure connue dans une base native, conserve
  la borne de son propre registre ; un changement de rôle ne l’efface pas.
- Dans **Paramètres → Appareils et services → Eleconomy → Configurer →
  Récupération historique Home Assistant**, choisir les sources et, pour une
  période fermée, le premier et le dernier jour inclus. Laisser la continuité
  inconnue lorsqu’une preuve valable est déjà réutilisable ou en cas de doute.
  Ne confirmer une continuité que pour la source dont l’identité et la mesure
  sont réellement connues. Une date de remplacement ne peut qu’imposer une
  limite ; elle n’autorise pas le jour du remplacement.
- Les données absentes, les intervalles non contigus et les écarts de compteurs
  irréconciliables restent des lacunes, pas des zéros. Le statut de reprise
  est celui de la demande affichée ; les bilans antérieurs des autres sources
  restent consultables. La puissance, l’énergie générale et les index tarifaires
  restent indépendants ; aucune conversion VA→W ni reconstruction HP/HC à partir
  d’un écart d’énergie n’est tentée.

### Cohérence de la lecture Recorder (5.1.A.C)

Les API publiques examinées ne renvoient pas l’ID natif effectivement lu avec
l’unité et les valeurs horaires. L’adaptateur Recorder isole donc une jointure
ORM bornée en lecture seule, sans cache de métadonnées : une substitution de
nom ne peut plus faire passer les valeurs de B pour celles de A. La signature
est vérifiée avant publication ; les protections d’époque, de registre, de
génération, de remplacement et de validation du curseur restent en place.
Cette signature ne prouve ni la continuité physique ni l’absence d’une
suppression suivie d’un réimport. Une incompatibilité de l’adaptateur bloque la
reprise statistique sans repli vers une lecture dissociée. Voir
[Historique Home Assistant](HISTORY.md).

## Paquet installé

Un seul parcours financier : les vues lisent le bilan durable, `valuation.value`
et le catalogue TTC sous un même instantané. Le moteur historique n’est pas
livré. Les cinq tables du noyau sont `days`, `packets`, `state`, `detail`, `jobs`.
Quatre tables de catalogue et d’idempotence subsistent : `contracts`,
`contract_revisions`, `tempo_revisions`, `finance_commands`. L’import publie la
preuve et son curseur dans la même transaction, vérifie les bilans et les coûts
justifiables, puis seulement affiche le bilan final. Pas de cache financier,
de consolidation concurrente, de montant figé, d’archive `finance_evidence`,
d’empreinte de prix gelé ou de recalcul financier à la purge.

Conservés : normalisation, identités, protections de coupure, catalogue,
adaptateurs HA et Enedis, validation CSV, groupes, prévisions et paiements.
Le détail demi-horaire expire sans supprimer les preuves horaires sélectionnées
utiles aux bilans. L’ancien v10 ne sert qu’à la récupération ponctuelle des
paramètres et des attestations d’identité ; il n’est jamais interrogé par le
moteur de valorisation.
