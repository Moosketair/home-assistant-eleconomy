# Eleconomy 0.2.0b1

Préversion pour Home Assistant. Suivez les kWh du foyer, les dépenses TTC et les appareils d’Énergie depuis la page Eleconomy. L’interface est en français.

**Entrée neuve obligatoire.** Les entrées et les données des versions 0.1 ne sont pas compatibles. Cette préversion ne migre pas l’historique ni les réglages. Ne l’installez pas par-dessus une entrée existante. Pour conserver votre installation, utilisez une instance séparée. Sauvegardez vos données avant tout remplacement.

## Installation avec HACS ou Marketplace

1. Dans les dépôts personnalisés, ajoutez `https://github.com/Moosketair/home-assistant-eleconomy` en tant qu’intégration si le dépôt est absent.
2. Ouvrez Eleconomy et affichez les préversions. Sélectionnez explicitement **0.2.0b1** dans les versions proposées. Téléchargez cette version, puis redémarrez Home Assistant si nécessaire.
3. Dans **Paramètres → Appareils et services → Ajouter une intégration**, ajoutez une nouvelle entrée Eleconomy.
4. Avec un compte administrateur, ouvrez **Eleconomy** dans le menu latéral. Confirmez le compteur, le contrat et les dates d’effet. Les réglages ultérieurs se trouvent dans **Paramètres** sur cette même page.

Le dépôt utilise le dossier `custom_components/eleconomy` du tag. Pour une installation manuelle, copiez uniquement ce dossier depuis l’archive du tag dans le répertoire de configuration de Home Assistant.

## Relevés et tarifs

- Home Assistant 2026.11.1 minimum déclaré, fuseau Europe/Paris. Utilisez un index d’énergie cumulé en kWh ou Wh avec des statistiques Recorder. La puissance en direct, facultative, peut venir d’un capteur distinct en W ou kW.
- Les appareils configurés dans Énergie sont repris à la configuration. Leur consommation reste comprise dans celle du foyer.
- Confirmez les prix TTC, l’abonnement mensuel, les dates et toutes les plages d’heures creuses du contrat. Les contrats Base et HP/HC sont pris en charge. Les kWh dont le tarif reste indéterminé sont conservés sans coût complet.
- L’import se déroule en arrière-plan. **Voir les relevés** distingue couverture et progression. En cas de chevauchement, la série retenue privilégie la couverture, puis le pas le plus fin et enfin Home Assistant. Une correction de contrat recalcule les dépenses sans importer à nouveau les kWh.

## Enedis facultatif

L’accès aux courbes de soutirage passe par MyElectricalData V2 après autorisation. Vérifiez le compteur et saisissez les identifiants uniquement dans votre interface Home Assistant sécurisée. Le stockage privé local et ses sauvegardes sont sensibles. La déconnexion locale ne révoque pas l’autorisation chez le fournisseur.

Les essais de cette préversion utilisent des réponses simulées. La connexion à un compte réel reste expérimentale. Le rattrapage de 365 jours, par lots de sept jours au plus, peut prendre plusieurs semaines. Les relevés disponibles varient selon le compteur et les autorisations.

[Licence MIT](LICENSE) · [Mentions du panneau](custom_components/eleconomy/ui/THIRD-PARTY-NOTICES.txt)
