# Eleconomy 0.2.0b4 · Préversion

Eleconomy affiche la consommation et les dépenses d’électricité dans Home Assistant. Cette préversion requiert Home Assistant 2026.11.1 ou ultérieur et le fuseau Europe/Paris.

## Mettre à jour depuis 0.2.0b3

1. **Gardez l’entrée Eleconomy 0.2.0b3 et son stockage `.storage`**, avec les réglages et l’historique existants. Ne supprimez ni ne recréez l’intégration.
2. Dans HACS, ouvrez Eleconomy, affichez les préversions et sélectionnez explicitement **0.2.0b4**. Utilisez **Retélécharger** si nécessaire pour choisir la version. Le dépôt personnalisé est [Moosketair/home-assistant-eleconomy](https://github.com/Moosketair/home-assistant-eleconomy), de type **Intégration**.
3. Redémarrez Home Assistant.

## Compléter MyElectricalData

1. Dans **Eleconomy → Paramètres → Historique**, choisissez **Compléter la connexion MyElectricalData**. Prenez le **Client ID** dans les paramètres API du portail MyElectricalData V2 et saisissez-le dans Home Assistant.
2. Eleconomy réutilise le PRM et le secret enregistrés s’ils sont disponibles et valides. Si MyElectricalData refuse les identifiants, vérifiez le Client ID et saisissez le secret actuel dans **Secret client de remplacement**. Saisissez les identifiants sur votre page Home Assistant.
3. Si le consentement Enedis doit être renouvelé, renouvelez-le sur le portail, puis choisissez **Reprendre après consentement** dans Eleconomy. Les identifiants enregistrés sont réutilisés.

Le compte MyElectricalData réel reste à vérifier par l’utilisateur. Le statut de la lecture et le prochain créneau figurent dans **Historique**.

## Lecture de la veille

La veille est prioritaire au créneau du compteur, entre 6 h et 8 h 30 en heure de Paris. Si elle reste partielle ou indisponible le matin, l’essai reprend à midi ou à l’heure annoncée par la passerelle. L’historique ancien reprend ensuite avec son curseur et sa cadence.
