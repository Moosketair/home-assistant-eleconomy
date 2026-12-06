# Panneau et carte Eleconomy

Le panneau local propose Résumé, Historique, Équipements, Contrat et budget et Fiabilité. Les vues distinguent total connu, jour ouvert provisoire, valeur partielle, estimation et prévision. Les couleurs complètent les libellés ; une lacune d’observation ne vaut pas zéro. Voir [tarifs](FINANCE.md) et [sources](COLLECTION.md).

En bêta 3, **Fiabilité → Couverture et provenance** sépare la source, la méthode et la vérification journalière. Les intervalles statistiques disponibles ne garantissent pas la couverture d’un compteur en direct. **Fiabilité → Actualiser** relit également l’état du dernier [import Home Assistant](HISTORY.md).

## Carte Lovelace

Dans le sélecteur de cartes, ajoutez **Eleconomy**, puis choisissez un préréglage : Consommation, Dépenses et budget, Tarif actuel, Équipements, Historique ou Fiabilité. Ces six modèles appartiennent à `custom:eleconomy-card` ; ils n’exigent pas de seconde installation. Rechargez la page Home Assistant si le sélecteur était déjà ouvert et ne propose pas encore la carte. Les données détaillées et les opérations sensibles restent soumises aux permissions administrateur.

Exemple de [résumé synthétique mobile](design/captures-05a/12-mobile.png). L’[identité visuelle et les notices](../THIRD-PARTY-NOTICES.md) sont documentées séparément.
