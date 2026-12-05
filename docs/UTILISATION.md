# Utiliser Eleconomy — première bêta

**Français** · [English](USER-GUIDE.md)

## Installer après publication

1. Vérifiez la [compatibilité](HA-COMPATIBILITY.md) et effectuez les [sauvegardes](#sauvegarder-et-restaurer). Jusqu’à la publication du dépôt et de la préversion, ce parcours n’est pas disponible.
2. À partir de HA 2026.11, ouvrez **Paramètres → Marketplace → Ajouter depuis un lien**. Connectez GitHub si demandé ; collez `https://github.com/Moosketair/home-assistant-eleconomy` et choisissez **Intégration** si le type n’est pas détecté.
3. Ouvrez la fiche Eleconomy dans Marketplace, puis **⋮ → Inclure les préversions** et confirmez. Vérifiez que la version proposée est bien `0.1.0-beta.1` ; sinon, n’installez pas à la place une révision de la branche par défaut. Pour une intégration déjà installée, l’interrupteur **Préversion** est aussi disponible sur son appareil Marketplace (entité désactivée par défaut). Le parcours de première sélection n’a pas été essayé en situation réelle.
4. Installez, redémarrez HA, puis ouvrez **Paramètres → Appareils et services → Ajouter une intégration → Eleconomy**. Commencez en **Local**.

Le [Marketplace natif](https://www.home-assistant.io/integrations/marketplace/) remplace HACS dès 2026.11. Dans [HACS historique](https://www.hacs.xyz/docs/faq/custom_repositories/), le parcours équivalent est **⋮ → Dépôts personnalisés → URL → Intégration**, puis sélection d’une préversion à l’aide du [commutateur bêta](https://www.hacs.xyz/docs/use/entities/switch/). **Cette génération de HA est sous le minimum de la bêta** : ce n’est pas une autre méthode d’installation prise en charge. La [procédure manuelle](SAUVEGARDE.md) reste le repli validé en recette. Aucun téléchargement Marketplace/HACS n’a été testé.

## Choisir ses sources locales

Choisissez une entité qui mesure le **soutirage électrique total** sur votre périmètre, de préférence un compteur d’énergie compatible ; une source de puissance active compatible peut aussi être utilisée et son intégration produit une estimation d’énergie. Une fois la source principale choisie, ajoutez si utile les index par tarif, la période active, les équipements, une source de comparaison sur le même périmètre ou une température extérieure. Ne faites pas la somme du compteur général avec les appareils qu’il inclut. L’aperçu des préférences Énergie de HA est facultatif, en lecture seule et ne remplace pas la sélection manuelle.

| Grandeur | Comment la lire |
|---|---|
| Puissance active (W / kW) | Rythme de consommation à un instant ; 1 kW = 1 000 W. Les VA sont de la puissance apparente, pas une mesure de puissance active. |
| Énergie (kWh) | Quantité consommée sur une durée ; 1 kW pendant une heure correspond à 1 kWh. |
| Consommation cumulée | Total sur une plage ; pour un compteur, le calcul tient compte des variations et doit distinguer les ruptures et données manquantes d’un vrai zéro. |
| Index tarifaire | Compteur cumulé d’un registre, par exemple HC ; ce n’est ni le prix ni la période actuellement active. |
| Coût instantané (€/h) | Rythme de dépense d’énergie si la puissance active et le prix du moment sont connus ; ce n’est pas le total TTC de la journée ni l’abonnement. |

Un ZLinky TIC ou une pince sont des exemples possibles, pas des prérequis. Vérifiez unités, catégorie et périmètre mesuré plutôt que la marque. Consultez [Collecte](COLLECTION.md) pour les détails et l’onglet **Fiabilité** pour vérifier les sources.

## Tarifs et tableau de bord

Dans les options et l’onglet **Contrat et budget**, choisissez **Base**, **HP/HC** ou **Tempo**, renseignez les prix TTC par kWh et l’abonnement mensuel TTC, puis vérifiez les plages HP/HC ou les périodes et couleurs Tempo applicables à votre contrat. Pour un changement, datez la prise d’effet et vérifiez l’aperçu avant de publier le barème ; vous pouvez programmer un changement sans remplacer les anciens prix. Fixez le budget à suivre. Les prévisions sont des estimations, pas des factures ; un tarif manquant ne vaut pas zéro. Voir [tarifs, budget et prévisions](FINANCE.md).

Dans un tableau de bord HA, ajoutez **Eleconomy** depuis le sélecteur de cartes. Si elle n’apparaît pas juste après l’ajout de l’intégration, rechargez la page Home Assistant dans votre navigateur, puis rouvrez le sélecteur. La carte `custom:eleconomy-card` est fournie par l’intégration ; n’installez pas de ressource de tableau de bord séparée. Choisissez Consommation, Dépenses et budget, Tarif actuel, Équipements, Historique ou Fiabilité. Les données détaillées et les opérations sensibles restent soumises aux permissions administrateur HA. Voir [les modèles et réglages](INTERFACE.md#carte-lovelace).

## Sauvegarder et restaurer

- **Fichiers remplacés** : `<config>/custom_components/eleconomy/`. **Données** : `<config>/.storage/eleconomy/<entry_id>.sqlite` (v10) et fichiers auxiliaires éventuels ; entrée de configuration, registres et tableaux de bord dans le stockage natif HA ; identifiants des passerelles dans le Store distinct `.storage/eleconomy.gateway.<référence>`. Les préférences du panneau qui résident dans le navigateur ne suivent pas la sauvegarde HA. Un Store privé ne prouve pas un chiffrement au repos.
- Préparez une **sauvegarde native HA**, configuration et historique Recorder s’il est local, et une **copie complète à froid** du volume `/config` après arrêt normal de HA, avec fichiers cachés, fichiers auxiliaires et permissions. Protégez les copies et gardez la clé d’urgence séparément. Traitez Recorder externe selon sa propre procédure. La restauration native chiffrée et celle des identifiants de passerelle ne sont pas qualifiées.
- Vérifiez le point de restauration dans un **volume neuf isolé** avant de l’utiliser. Avec une sauvegarde native, restaurez depuis l’accueil HA ; avec une copie à froid, peuplez le volume avant le démarrage du conteneur compatible. Comparez sources, options, tarifs, historiques, provenance et carte. N’échangez jamais la seule base en fonctionnement : le remplacement externe simultané SQLite/journal n’est pas pris en charge. Un tar natif à chaud ne garantit pas une transaction commune avec `.storage`. Voir le [guide détaillé](SAUVEGARDE.md#sauvegarder-et-restaurer-sans-dissocier-les-données).

## Mettre à jour, revenir en arrière ou désinstaller

Sauvegardez, consultez les notes de version et le minimum HA, puis mettez à jour via **Paramètres → Mises à jour** et redémarrez. Une mise à jour normale remplace les fichiers du programme, sans supprimer l’entrée ni SQLite. Dès la première installation contenant de vraies données, leur historique intégral doit être préservé lors des futures mises à jour. La référence de départ est v10 ; les prototypes SQLite antérieurs ne sont pas des bases migrables.

En cas de problème, désactivez d’abord l’intégration ; n’effacez pas SQLite. Gardez une copie à froid du volume récent, y compris si un retour arrière est nécessaire. Restaurez le point cohérent vérifié sur un volume de remplacement avec le paquet et la version HA correspondants : un ancien point ne contient pas les données acquises depuis.

Pour un retrait volontaire, sauvegardez, retirez les cartes de vos vues, supprimez l’entrée Eleconomy, désinstallez les fichiers via le gestionnaire qui les a installés et redémarrez. Pour le paquet manuel, suivez le [repli manuel](SAUVEGARDE.md#désactiver-désinstaller-et-revenir-en-arrière). La base dédiée est conservée ; une nouvelle entrée ne récupère pas automatiquement son historique. Révoquez séparément un éventuel consentement de passerelle.

## Enedis expérimental et limites

N’utilisez ce parcours que pour une évaluation volontaire. Obtenez votre consentement et vos identifiants chez [MyElectricalData V2](https://www.v2.myelectricaldata.fr/) ou [Conso API](https://conso.boris.sh/), puis sélectionnez **Enedis uniquement** ou **Hybride** dans les options, choisissez la passerelle et saisissez PRM et identifiant personnel directement dans HA. En Hybride, la source locale doit correspondre au même compteur de soutirage. Suivez les états dans **Fiabilité**, sans multiplier les appels ni contourner les quotas. Ne partagez ni identifiants ni exports privés. Voir [passerelles, consentement et quotas](GATEWAYS.md) et [import administrateur avec aperçu](ENEDIS-IMPORT.md).

Comptes réels, courbes, consolidation Hybride, fichiers authentiques et horaires HP/HC distants restent à qualifier. Les prix commerciaux n’ont pas de source universelle ; les notifications métier sont reportées après la V1. La répétition à l’identique d’une publication HA v1 après remplacement du contrat est refusée plutôt que réattribuée. Pas de compte Eleconomy ni de télémétrie.
