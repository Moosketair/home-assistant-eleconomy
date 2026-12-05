# Sources locales et qualité

- Sélectionnez les entités HA par grandeur, unités et périmètre, pas par fabricant. Un compteur cumulé Wh/kWh est à distinguer d’un capteur de puissance **active** W/kW. Les VA ne sont pas interprétés comme des watts. Une énergie dérivée de puissance est une estimation, pas un index physique ; une période sans observation exploitable reste inconnue.
- Le soutirage, les index tarifaires facultatifs, la période active, la comparaison, les équipements et la température sont des rôles indépendants. Comparez des périmètres cohérents ; les équipements ne s’ajoutent pas au compteur général. Un ZLinky TIC ou une pince ne convient que si l’entité expose la grandeur et le périmètre attendus.
- Si vous mappez les états d’une entité de période, saisissez les états exacts, par exemple `{"HC":"hc","HP":"hp"}`. Vérifiez la couverture, les ruptures et la provenance dans **Fiabilité**. Si une source est remplacée ou disparaît, vérifiez l’identité et reconfirmez la sélection si Home Assistant le demande.
- L’aperçu facultatif Énergie ne lit que les préférences déjà chargées et ne les modifie jamais. La sélection manuelle reste disponible. Après installation, le mode Local n’a besoin ni d’Enedis ni d’Internet.

[Configuration FR](UTILISATION.md#choisir-ses-sources-locales) · [English setup](USER-GUIDE.md#choose-local-sources)
