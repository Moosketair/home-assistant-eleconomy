# Eleconomy pour Home Assistant

La **préversion 0.2.0b6** corrige l’interprétation des horodatages des courbes de consommation MyElectricalData V2. Eleconomy suit les dépenses du foyer, les consommations et les relevés Enedis. Le minimum déclaré est Home Assistant Core 2026.11.1.

## Mise à jour depuis b5

1. **Conservez l’entrée Eleconomy et le dossier `.storage`** avec les réglages, la connexion et les relevés.
2. Dans **HACS → Eleconomy**, affichez les préversions, sélectionnez **0.2.0b6**, téléchargez et redémarrez Home Assistant.
3. Dans **Eleconomy → Paramètres → Historique**, consultez la dernière lecture réussie, les dates reçues et la couverture. Le planificateur lit la veille au prochain créneau autorisé par la passerelle.
4. Dans l’historique du tableau de bord, choisissez la veille puis **Voir les relevés** pour connaître les kWh retenus, leur provenance et la couverture.

## Horodatages

MyElectricalData V2 indique le début du créneau. Pour une journée ordinaire, 96 quarts d’heure commencent entre 00 h 00 et 23 h 45 inclus. Les heures locales ambiguës du changement d’heure peuvent entraîner une couverture partielle lorsque le fournisseur omet le décalage horaire. Les relevés absents restent signalés.
