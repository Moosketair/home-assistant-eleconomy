# Utiliser Eleconomy

**Français** · [English](USER-GUIDE.md)

## Installer

1. Vérifiez la [compatibilité](HA-COMPATIBILITY.md) et effectuez les [sauvegardes](#sauvegarder-et-restaurer).
2. À partir de HA 2026.11, ouvrez **Paramètres → Marketplace → Ajouter depuis un lien**. Connectez GitHub si demandé ; collez `https://github.com/Moosketair/home-assistant-eleconomy` et choisissez **Intégration** si le type n’est pas détecté.
3. Ouvrez la fiche Eleconomy, puis **⋮ → Inclure les préversions**. Sélectionnez `0.1.0-beta.6`. L’absence d’icône dans Marketplace avant installation n’empêche pas l’installation d’un dépôt ajouté par lien.
4. Installez cette version et redémarrez Home Assistant. Pour une installation neuve, ouvrez **Paramètres → Appareils et services → Ajouter une intégration → Eleconomy**.

Le [Marketplace natif](https://www.home-assistant.io/integrations/marketplace/) succède à HACS dès 2026.11. Home Assistant **2026.11.1** est le minimum pris en charge. Ce parcours utilise le dépôt personnalisé existant et ne nécessite aucune installation manuelle.

## Configuration initiale

1. Choisissez **Local** pour vos capteurs HA. **Enedis** utilise une passerelle sans compteur local obligatoire ; **Hybride** ajoute les données de la passerelle à une mesure locale du même compteur. Ces deux modes sont expérimentaux.
2. Pour suivre une facture, choisissez **Électricité achetée au réseau**. **Consommation totale du logement** inclut la production consommée sur place et ne correspond pas nécessairement à la facture. Choisissez un compteur cumulé (kWh) ou, à défaut, un capteur de puissance active (W).
3. Sélectionnez les équipements proposés depuis **Énergie**, individuellement ou tous, ajoutez-les à la main ou continuez sans équipement. Eleconomy ne modifie pas vos préférences Énergie. Les sous-compteurs déclarés dans Énergie sont exclus de la liste d’import, et les équipements ne s’ajoutent pas au compteur général.
4. Sélectionnez **Base**, **HP/HC** ou **Tempo**. Si vous avez un capteur de tarif actif, associez ses états exacts aux catégories proposées, un par ligne. Vérifiez les suggestions : un état inconnu peut rester non associé. Un index tarifaire est un compteur, pas un prix.
5. Si vous les connaissez, saisissez la date d’effet, le prix TTC du kWh et l’abonnement. Le point et la virgule sont acceptés (`0,2400` ou `0.2400`), sans séparateur de milliers. En HP/HC, utilisez **Ajouter** pour choisir le début et la fin de chaque plage. Une plage peut traverser minuit ; si le sélecteur affiche les secondes, laissez-les à `00`. Ajoutez éventuellement un budget, une température ou des mesures de comparaison du même périmètre. Aucun prix manquant ne vaut zéro.
6. Vérifiez le **Récapitulatif** : noms des capteurs, tarifs et horaires, avec les informations manquantes signalées. Vous pouvez revenir à une étape sans créer l’entrée. Ouvrez ensuite **Eleconomy → Configuration** (roue dentée). **Appareils et services → Eleconomy → Configurer** reste disponible en secours. Consultez le [guide des six pages](INTERFACE.md).

| Grandeur | Comment la lire |
|---|---|
| Puissance active (W / kW) | Rythme de consommation à un instant ; 1 kW = 1 000 W. Les VA sont de la puissance apparente, pas une mesure de puissance active. |
| Énergie (kWh) | Quantité consommée sur une durée ; 1 kW pendant une heure correspond à 1 kWh. |
| Consommation cumulée | Total sur une plage ; pour un compteur, le calcul tient compte des variations et doit distinguer les ruptures et données manquantes d’un vrai zéro. |
| Index tarifaire | Compteur cumulé d’un registre, par exemple HC ; ce n’est ni le prix ni la période actuellement active. |
| Coût instantané (€/h) | Rythme de dépense d’énergie si la puissance active et le prix du moment sont connus ; ce n’est pas le total TTC de la journée ni l’abonnement. |

Un ZLinky TIC ou une pince sont des exemples possibles, pas des prérequis. Le libellé TIC `LTARF` peut indiquer le tarif actif ; `NTARF` et les index `EASF` sont des numéros ou compteurs propres au contrat. Eleconomy ne leur attribue pas automatiquement une catégorie. Vérifiez unités, catégorie et périmètre plutôt que la marque. Voir [Collecte](COLLECTION.md) et l’onglet **Fiabilité**.

### Choisir ses sources locales

L’assistant natif demande la connexion Enedis avant les sources locales lorsqu’elle est nécessaire ; rien n’est vérifié auprès de la passerelle ni enregistré avant **Créer l’intégration** au récapitulatif. Les noms et valeurs des capteurs proposés ne remplacent pas la confirmation du périmètre. La liste **Énergie** est en lecture seule ; les actions « tout sélectionner » et « tout désélectionner » sont appliquées à la validation de cette page.

Pour HP/HC, choisissez le capteur, le calendrier ou les deux. Les correspondances entièrement reconnues peuvent être validées sans saisie manuelle. Les horaires ne sont pas les prix : choisissez des créneaux quotidiens, deux saisons complémentaires ou des périodes personnalisées. Saisissez ensuite l’abonnement fixe TTC par mois ou par an, et, séparément, la mensualité réellement prélevée et le cycle si vous les connaissez. Le budget personnel reste facultatif. En changeant de régime, il faut ressaisir les données spécifiques de l’ancien régime ; les équipements ne changent pas.

La [récupération historique Home Assistant](HISTORY.md) est facultative. Depuis **Fiabilité** ou **Configurer**, vérifiez la couverture et ciblez la source et la période manquantes. Recorder peut conserver des états directs et des statistiques ; leur présence seule ne prouve pas la continuité d’un compteur. Pour le parcours expérimental Local → Hybride, **Ajouter Enedis à cette installation** est proposé pour le soutirage réseau dans le fuseau Europe/Paris. L’[import de fichiers Enedis](ENEDIS-IMPORT.md) est distinct et ne nécessite pas de connexion à une passerelle.

## Tarifs et tableau de bord

Dans les options **Contrat, tarifs et budget**, enregistrez un barème séparément du budget, de l’échéancier et des groupes. Si un compteur doit être reconfirmé, enregistrez d’abord les sources seules, puis ouvrez les options du contrat. Une soumission mixte ne valide ni le compteur ni le barème.

En HP/HC, ajoutez des plages quotidiennes ou des saisons, pas les deux. Pour une saison, choisissez son premier jour et ses plages ; seule la combinaison jour/mois se répète. Pour modifier un calendrier enregistré, saisissez sa date d’effet et choisissez **Charger les plages existantes à cette date**. Cela ne modifie rien. Éditez ou retirez les plages, puis validez avec l’option de correction. Pour retirer tout le calendrier, choisissez explicitement **Effacer le calendrier existant à cette date**. Laisser les horaires vides conserve le calendrier lors d’une correction. Laisser la date de fin vide la conserve aussi, sauf si vous demandez explicitement de la supprimer.

Dans **Contrat et budget**, vérifiez l’aperçu avant de publier un changement daté. Les dépenses générales incluent la part fixe connue ; les coûts d’équipement ne l’incluent pas. La régularisation, la mensualité conseillée et le simulateur annuel sont indicatifs. Le simulateur n’écrit pas dans l’échéancier. Voir [tarifs, budget et prévisions](FINANCE.md).

Dans un tableau de bord HA, cherchez **Eleconomy** dans le sélecteur de cartes. Voir le [catalogue des entités et des cinq cartes](ENTITES-ET-CARTES.md) et les [exemples YAML](lovelace-51d.yaml). Le type historique `custom:eleconomy-card` conserve ses options. Les cartes fonctionnent sans ajouter d’entités ni de ressource manuelle. Rechargez la page si le sélecteur était déjà ouvert avant le redémarrage.

## Sauvegarder et restaurer

- **Fichiers remplacés** : `<config>/custom_components/eleconomy/`. **Données** : `<config>/.storage/eleconomy/<entry_id>.nucleus.sqlite` depuis beta.5, tout éventuel fichier auxiliaire ou stockage historique, le Store de consentement financier, l’entrée HA, les registres et les tableaux de bord. Les identifiants de passerelle sont dans `.storage/eleconomy.gateway.<référence>`. Les préférences du panneau locales au navigateur ne suivent pas la sauvegarde HA.
- Préparez une **sauvegarde native HA**, configuration et historique Recorder s’il est local, et une **copie complète à froid** du volume `/config` après arrêt normal de HA, avec fichiers cachés, fichiers auxiliaires et permissions. Protégez les copies et gardez la clé d’urgence séparément. Traitez Recorder externe selon sa propre procédure. La restauration native chiffrée et celle des identifiants de passerelle ne sont pas qualifiées.
- Vérifiez le point de restauration dans un **volume neuf isolé** avant de l’utiliser. Avec une sauvegarde native, restaurez depuis l’accueil HA ; avec une copie à froid, peuplez le volume avant le démarrage du conteneur compatible. Comparez sources, options, tarifs, historiques, provenance et carte. N’échangez jamais la seule base en fonctionnement : le remplacement externe simultané SQLite/journal n’est pas pris en charge. Un tar natif à chaud ne garantit pas une transaction commune avec `.storage`. Voir le [guide détaillé](SAUVEGARDE.md#sauvegarder-et-restaurer-sans-dissocier-les-données).

## Mettre à jour, revenir en arrière ou désinstaller

Depuis beta.5, sauvegardez, ouvrez le dépôt existant dans Marketplace, activez les préversions et sélectionnez `0.1.0-beta.6`. Ne désinstallez pas l’intégration et ne recréez pas l’entrée. Redémarrez Home Assistant, actualisez la page et vérifiez les sources, l’historique, le contrat et les cartes. L’historique admissible se complète de façon ciblée ; examinez les lacunes dans **Fiabilité** avant d’agir.

En cas de problème, désactivez d’abord l’intégration ; n’effacez pas SQLite. Gardez une copie à froid du volume récent, y compris si un retour arrière est nécessaire. Restaurez le point cohérent vérifié sur un volume de remplacement avec le paquet et la version HA correspondants : un ancien point ne contient pas les données acquises depuis.

Pour un retrait volontaire, sauvegardez, retirez les cartes de vos vues, supprimez l’entrée Eleconomy, désinstallez les fichiers via le gestionnaire qui les a installés et redémarrez. Pour le paquet manuel, suivez le [repli manuel](SAUVEGARDE.md#désactiver-désinstaller-et-revenir-en-arrière). La base dédiée est conservée ; une nouvelle entrée ne récupère pas automatiquement son historique. Révoquez séparément un éventuel consentement de passerelle.

## Enedis expérimental et limites

N’utilisez ce parcours que pour une évaluation volontaire. Obtenez votre consentement et vos identifiants chez [MyElectricalData V2](https://www.v2.myelectricaldata.fr/) ou [Conso API](https://conso.boris.sh/), puis sélectionnez **Enedis uniquement** ou **Hybride** dans les options, choisissez la passerelle et saisissez PRM et identifiant personnel directement dans HA. En Hybride, la source locale doit correspondre au même compteur de soutirage. Suivez les états dans **Fiabilité**, sans multiplier les appels ni contourner les quotas. Ne partagez ni identifiants ni exports privés. Voir [passerelles, consentement et quotas](GATEWAYS.md) et [import administrateur avec aperçu](ENEDIS-IMPORT.md).

Comptes réels, courbes, consolidation Hybride, fichiers authentiques et horaires HP/HC distants restent à qualifier. Les prix commerciaux n’ont pas de source universelle ; les notifications métier sont reportées après la V1. La répétition à l’identique d’une publication HA v1 après remplacement du contrat est refusée plutôt que réattribuée. Pas de compte Eleconomy ni de télémétrie.

## Dépannage

- **Onglet ou cartes absents après mise à jour** : contrôlez la version dans Marketplace, redémarrez HA une fois et rechargez le navigateur. Les cartes historiques conservent leur type.
- **Capteur financier absent** : vérifiez la [sélection et le consentement](ENTITES-ET-CARTES.md#confidentialité) depuis un compte administrateur. Une donnée absente reste inconnue ; vérifiez d’abord la source et le contrat dans **Fiabilité**.
- **Historique incomplet** : vérifiez les dates, le périmètre, les unités et la provenance dans **Fiabilité**. Préférez la réparation ciblée à une reconstruction. Voir les [limites de beta.6](releases/0.1.0-beta.6.md).
