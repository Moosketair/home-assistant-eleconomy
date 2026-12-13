# Entités et cartes Eleconomy

**Français** · [English](ENTITIES-AND-CARDS.md)

## Utiliser les entités dans Home Assistant

Ouvrez **Eleconomy → Configuration → Entités Eleconomy** avec un compte administrateur. Choisissez une catégorie, cochez les entités individuellement ou sélectionnez la catégorie, puis appliquez. **Voir les valeurs** consulte le moteur sans publier d’état. Dans **Équipements et groupes**, choisissez d’abord un équipement ou un groupe. Les modifications sont appliquées par lots de 36 au maximum. Le résultat indique le nom `sensor.…` à utiliser dans les automatisations, notifications, cartes natives et assistants.

**Aucun nouveau capteur n’est actif après installation ou mise à jour.** L’ancien capteur facultatif d’état de collecte conserve son identifiant et son réglage. Les nouveaux capteurs conservent leur entrée du registre lorsque vous les désactivez. Un renommage dans le registre conserve l’identifiant unique. Un équipement est rattaché à sa portée Eleconomy, un groupe à son type (pièce ou catégorie) et à son libellé exact ; renommer le groupe donne une autre sélection. Si un équipement ou un groupe est retiré, son ancien capteur n’est plus alimenté. HA peut conserver sa fiche du registre ; utilisez ce registre pour désactiver ou supprimer la fiche si elle n’est plus nécessaire.

### Confidentialité

Une confirmation explicite est demandée quand une sélection comporte une **activation financière**. Cette autorisation concerne les états natifs sélectionnés. Une fois publiés, ces états suivent les règles de Home Assistant : selon la configuration et les services, ils sont accessibles à des comptes non administrateurs, à des automatisations, à Recorder et à des services externes. Le registre natif permet à un administrateur de suspendre ou réactiver une entité déjà autorisée. Retirer une exposition dans Eleconomy annule aussi le consentement : une nouvelle autorisation dans Eleconomy est alors requise. Eleconomy enregistre uniquement les choix d’exposition financière, sans montants, avant de confirmer l’opération. Les capteurs non financiers n’incluent ni prix, ni montants, ni informations sur les paiements.

Pour interrompre la publication, décochez l’entité et appliquez. **Désactiver ne supprime pas l’historique Recorder ni les valeurs déjà transmises.** Consultez [les filtres de Recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter) pour exclure les identifiants concernés (`recorder.exclude.entities`), et le service natif `recorder.purge_entities` pour l’historique déjà enregistré. L’exclusion n’agit pas sur les services externes.

Les appels du panneau et des cinq cartes restent administrateur côté serveur, quel que soit le choix d’exposition. Pour un tableau de bord non administrateur, utilisez une carte native lisant les entités que vous avez explicitement choisi de publier.

### Catalogue recommandé (15)

| Catégorie | Entités | Unité / état | Portée |
|---|---|---|---|
| Consommation | Aujourd’hui, hier, mois, année | `kWh` | Cumul électrique de référence |
| Dépenses | Aujourd’hui, hier, mois, année | `€` | Coût TTC, abonnement compris lorsqu’il est connu |
| Dépenses | Dépenses prévisionnelles du mois | `€` | Scénario qualifié de fin de mois |
| Tarification | Coût instantané | `€/h` | Puissance active fraîche et prix applicable ; sans abonnement |
| Tarification | Tarif actuel | `enum` | `base`, `hp`, `hc`, `blue_hp`, `blue_hc`, `white_hp`, `white_hc`, `red_hp`, `red_hc` |
| Tarification | Prix actuel du kWh | `€/kWh` | Prix TTC courant |
| Tarification | Prochain changement tarifaire | `timestamp` | Prochaine échéance certaine détectée sur le jour courant et les deux suivants. Un tarif Base sans changement dans cette fenêtre ou une borne intermédiaire inconnue laisse l’état `unknown`. |
| Budget | Régularisation estimée | `€` | Coût du cycle moins versements pris en compte ; **positif à payer, négatif à récupérer, zéro à l’équilibre**, selon l’arrondi au centime du moteur |
| Budget | Mensualité conseillée | `€` | Scénario annuel qualifié et nombre d’échéances configuré |

### Compléments

| Entité | Unité / état | Indisponibilité ou limite |
|---|---|---|
| Puissance active actuelle | `W`, classe `power` | Source active nécessaire ; aucun remplacement par des VA |
| Prochain prix du kWh | `€/kWh` | Inconnu si l’échéance ou son prix est inconnu |
| Coût prévisionnel du cycle | `€` | Inconnu si aucun scénario complet n’est disponible |
| Mensualité actuelle | `€` | Montant configuré ; pas une preuve de débit bancaire |
| Budget restant | `€` | Objectif moins constat calculable ; même qualification que les dépenses observées |
| État de l’import | `enum` | Aucun travail connu : `unknown` ; plusieurs candidats : `multiple` |
| Progression de l’import | `%` | Avancement du seul travail actif/interrompu, ou du seul travail connu s’il n’y en a pas d’actif ; pas de moyenne entre imports. `100 %` signifie une exécution terminée, éventuellement partielle. |
| Nombre de sources indisponibles | Nombre | Sources actuellement indisponibles, suspendues ou à reconfirmer ; aucune source configurée : `unknown` |
| Consommation ou coût énergétique d’un équipement ou groupe | `kWh` / `€` | Jour, mois, année. Seuls les choix appliqués créent des capteurs. Les groupes exigent des racines disjointes attestées, sans compter les enfants dans le même groupe. Aucun abonnement imputé. |

`quality` accompagne les états : `complete`, `partial`, `provisional`, `estimated`, `pending`, `unknown`, `unavailable`, ou une qualification propre à la source comme `measured`, `configured`, `scheduled`, `conflict`. Un montant peut être calculable partiellement même si son énergie est absente, par exemple si seul l’abonnement est connu. `evidence` précise, selon le capteur, une estimation incluse, la provenance tarifaire, le type d’import ou le sens du solde. Une valeur absente reste `unknown`/`unavailable` sans zéro de substitution.

`period_start` et `period_end_exclusive` sont des dates civiles dans le fuseau du moteur. La date de fin indique la définition de la période, pas la couverture effective. Les cumuls peuvent diminuer à une correction ou changer à minuit, au premier du mois ou au 1er janvier. Aucune `state_class` n’annonce des statistiques à long terme ; les kWh de période n’ont pas la classe `energy` et ne sont pas de nouvelles sources du tableau de bord Énergie. Le registre et Recorder restent natifs : les états identiques ne sont pas réécrits par Eleconomy.

La puissance et le tarif suivent les signaux du moteur, avec une lecture de secours au plus toutes les 30 s et un réveil à l’échéance connue. Les cumuls sont relus approximativement à la minute, les prévisions toutes les cinq minutes, ainsi qu’au changement de jour ou de plan. L’import suit les publications et la disponibilité des sources est vérifiée toutes les 30 s. Plusieurs capteurs actifs d’une même famille partagent une lecture. Les lectures financières lourdes ne sont pas déclenchées par chaque échantillon de puissance.

## Ajouter une carte

Dans **Modifier le tableau de bord → Ajouter une carte**, cherchez Eleconomy. La [vue YAML d’exemple](lovelace-51d.yaml) contient cinq configurations ; copiez une entrée `cards` dans l’éditeur YAML d’une carte ou copiez la vue dans un tableau de bord Sections. Dans l’éditeur visuel, Home Assistant affiche son aperçu standard. Pour un appareil ou groupe, sélectionnez-le dans la liste Eleconomy ; en YAML, `asset` accepte une portée (`equipment:…`), un identifiant proposé par l’éditeur, ou `room:Nom` / `category:Nom`. La source générale est la référence configurée dans Eleconomy ; `entry_id` est facultatif (par défaut, l’entrée Eleconomy chargée).

| Type YAML | Indicateurs par défaut | Autres options propres à la carte |
|---|---|---|
| `custom:eleconomy-live-card` | `power`, `hourly_cost`, `tariff`, `price`, `power_chart`, `availability` | `next_tariff` ; fenêtre `minutes` : 15, 30, **60**, 180, 360 ou 1440 ; courbe si Recorder fournit des points |
| `custom:eleconomy-spending-card` | `spending`, `consumption`, `comparison`, `enedis` | `chart`, `breakdown`, `reliability` ; `periods` contient une ou plusieurs périodes (**`[day, month]`**), ou `period` pour une seule |
| `custom:eleconomy-history-card` | `comparison`, `stacked`, `legend` | Graphique toujours présent ; `unit: €` par défaut, ou `kWh` ; `period: week` par défaut |
| `custom:eleconomy-equipment-card` | `name`, `spending`, `consumption`, `chart`, `reliability` | `comparison`, `breakdown`, `share` ; `asset` obligatoire pour les données ; `period: month` par défaut, sans `billing` ; `unit` pour le graphique |
| `custom:eleconomy-budget-card` | `settlement`, `cycle_cost`, `current_payment`, `recommended_payment` | `payment_progress`, `next_payment`, `remaining` ; solde estimé libellé à payer ou à récupérer. Aucun changement de paiement. |

Périodes : `day` (aujourd’hui), `yesterday`, `week`, `month`, `year`, `billing` (si cycle disponible). Les dépenses générales incluent toujours l’abonnement ; la ventilation tarifaire ne montre que les allocations que le moteur peut établir. Les comparaisons utilisent des intervalles comparables ; le cycle prend une référence adjacente de même durée observée. Le graphique comparatif s’interrompt là où les données comparables manquent. Les détails d’un groupe sont journaliers ou mensuels, sans courbe infrajournalière de groupe.

Options communes : `show_title`, `show_icon`, `show_link` valent `true` par défaut ; `title` et `icon` les personnalisent. `layout` vaut `vertical` par défaut ou `horizontal` pour une grille qui se replie selon la largeur réelle. `indicators` est la liste voulue ; `[]` est accepté. Les qualifications indispensables restent à côté des valeurs. La coche Enedis indique uniquement la provenance de la consommation et dépend de la présence du titre.

Dans les Sections, dimensionnez la carte via l’onglet **Disposition** (`grid_options` en YAML), sans tailles imposées par Eleconomy. Laissez la hauteur automatique pour les cartes denses, ou choisissez une hauteur fixe et faites défiler le contenu dans la carte. Pour une petite carte, sélectionnez quelques indicateurs ou désactivez le lien. Les cartes suivent le thème clair/sombre de Home Assistant.

`tap_action`, `double_tap_action`, `hold_action` acceptent `action: none` (défaut), `eleconomy` (page ou détail associé), `navigate` (`navigation_path: /chemin-local`) ou `more-info` (`entity: sensor.…`). Les contrôles internes des graphes restent interactifs ; les actions configurées sont aussi accessibles au clavier via le volet **Actions**. Les actions de service, les URLs externes et les modifications de paiements ne sont pas prises en charge.

Les cartes déjà enregistrées `custom:eleconomy-card` gardent leur type et leur YAML. Les cinq nouvelles cartes fonctionnent sans nouvelles entités actives. Après une mise à jour dans Marketplace, redémarrez Home Assistant puis rechargez le navigateur si le sélecteur de cartes était déjà ouvert.
