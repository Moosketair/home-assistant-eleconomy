# Panneau et carte Eleconomy

Le panneau local propose Résumé, Historique, Équipements, Contrat et budget et Fiabilité. Les vues distinguent total connu, jour ouvert provisoire, valeur partielle, estimation et prévision. Les couleurs complètent les libellés ; une lacune d’observation ne vaut pas zéro. Voir [tarifs](FINANCE.md) et [sources](COLLECTION.md).

En bêta 3, **Fiabilité → Couverture et provenance** sépare la source, la méthode et la vérification journalière. Les intervalles statistiques disponibles ne garantissent pas la couverture d’un compteur en direct. **Fiabilité → Actualiser** relit également l’état du dernier [import Home Assistant](HISTORY.md).

## Carte Lovelace

Dans le sélecteur de cartes, ajoutez **Eleconomy**, puis choisissez un préréglage : Consommation, Dépenses et budget, Tarif actuel, Équipements, Historique ou Fiabilité. Ces six modèles appartiennent à `custom:eleconomy-card` ; ils n’exigent pas de seconde installation. Rechargez la page Home Assistant si le sélecteur était déjà ouvert et ne propose pas encore la carte. Les données détaillées et les opérations sensibles restent soumises aux permissions administrateur.

L’accueil de l’éditeur bêta.4 regroupe modèle de départ, style et en-tête. Les pages Disposition, Contenu et ordre, Graphiques et périodes, Apparence et couleurs et Réglages avancés donnent accès aux réglages détaillés. Un style absent conserve la présentation existante ; les styles facultatifs sont Classique, Premium, Minimaliste et Technique. Les dimensions et la visibilité extérieures restent natives. Une simple ouverture ne sauvegarde rien ; les valeurs des réglages masqués restent dans la carte. Le choix de l’organisation de l’éditeur s’inspire de Tracearr HA (`bed667915d60ce2427e5056d37d953b8ada65e73`), sans code chargé depuis Tracearr ni dépendance envers cette intégration.

Exemple de [résumé synthétique mobile](design/captures-05a/12-mobile.png). L’[identité visuelle et les notices](../THIRD-PARTY-NOTICES.md) sont documentées séparément.
