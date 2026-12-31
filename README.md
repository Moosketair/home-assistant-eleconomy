# Eleconomy pour Home Assistant

La **préversion 0.2.0b8** affiche les dépenses de la veille entière sur l’accueil et dans un capteur en euros. Elle nécessite Home Assistant Core 2026.11.1 ou une version ultérieure.

## Avant la mise à jour

**Le capteur Eleconomy consommation du jour est retiré.** Les cartes et les automatisations qui utilisent son identifiant perdront cette référence. Vérifiez-les avant la mise à jour. Pour suivre une consommation en kWh, choisissez une autre source en kWh adaptée à cet usage. Le nouveau capteur exprime les dépenses de la veille en euros. La consommation en kWh reste visible dans l’historique Eleconomy.

## Mise à jour depuis 0.2.0b7

1. **Conservez l’entrée Eleconomy et le dossier `.storage`** pour garder les réglages, les contrats, la connexion et les relevés.
2. Dans **HACS → Eleconomy**, affichez les préversions et sélectionnez **0.2.0b8**. Au besoin, ouvrez le menu à trois points et choisissez **Télécharger à nouveau** pour [sélectionner une version](https://www.hacs.xyz/docs/use/repositories/dashboard/).
3. Téléchargez la mise à jour et redémarrez Home Assistant. Ouvrez **Eleconomy** et retrouvez **Eleconomy dépenses d’hier** dans les entités de l’intégration. Les quatre autres capteurs conservent leurs identifiants.

## Lire les dépenses de la veille

Sur la carte **Aujourd’hui**, la ligne « Hier, journée entière » donne le même montant que le capteur **Eleconomy dépenses d’hier**. La journée court de minuit à minuit, heure de Paris. Le montant comprend le coût de l’énergie et la part journalière de l’abonnement.

Les relevés locaux suffisent s’ils couvrent toute la journée. Les relevés Enedis peuvent ensuite corriger le total. S’il manque des relevés ou des tarifs, la ligne est omise et le capteur devient indisponible. Un total de 0,00 € reste affiché. Pour vérifier les sources et la couverture, sélectionnez la journée dans **Historique** puis **Voir les relevés**.

La flèche d’**Aujourd’hui** compare les dépenses à celles d’hier à la même heure. Ouvrez le chevron pour voir la référence et l’heure de comparaison. Le total de la veille reste indépendant de cet écart.
