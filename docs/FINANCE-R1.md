# Rattachement des prélèvements au cycle — bêta 4 R1

Le calcul du coût (énergie et abonnement), le budget et la date de clôture de la consommation ne dépendent pas du calendrier de prélèvements. En revanche, la régularisation et la mensualité de remplacement, y compris en simulation, exigent une association valide entre le cycle et les dates auxquelles les versements lui sont imputés.

## Matrice des mutations

| Mutation | Règle de conservation du rattachement |
|---|---|
| Prix, abonnement, budget, montant d’un prélèvement, montant mensuel, montant simulé | Inchangé si le cycle, la date de régularisation et les dates imputées ne changent pas. |
| Déclarer réglé à la date prévue ; modifier le caractère fixe d’un débit à la même date | L’association est conservée. Le moteur ne compte un montant comme versé que si le statut et la date le permettent. |
| Annuler une échéance, supprimer une exception qui retirait ou ajoutait un montant | Aucun montant annulé n’est imputé. La confirmation reste valable si toutes les dates encore imputées ont déjà été confirmées. |
| Supprimer une exception ou restaurer une échéance annulée | Si cela réactive une date déjà confirmée pour ce cycle, l’association reste valable ; une date absente de la confirmation actuelle doit être confirmée. |
| Ajouter une échéance, déplacer un prélèvement (exception ou générateur) | Toute date imputée non couverte retire le rattachement, même si les dates de consommation et le montant n’ont pas changé. Une date extérieure à la consommation peut être confirmée explicitement. |
| Modifier, remplacer ou retirer le générateur | Décision sur les dates après application des exceptions, pas sur les paramètres de génération eux-mêmes. La disparition d’une date seule ne peut pas imputer un nouveau versement. |
| Changer ou retirer une borne du cycle ou la date de régularisation, y compris passer de connue à inconnue | Le rattachement doit être confirmé à nouveau. |
| Combiner plusieurs modifications ou revenir à d’anciennes dates après une invalidation | La sauvegarde ambiguë retire l’association. Des éditions suivantes ne réactivent pas une confirmation retirée. |
| Nouveau rattachement explicite | La confirmation couvre le cycle, la date de régularisation éventuelle et les dates imputées de l’échéancier résultant à la soumission. |
| Redémarrage, rechargement, restauration cohérente | Le même contrôle est réappliqué à l’association persistée ; aucun nouveau consentement n’est déduit du redémarrage. |
| Ancien calendrier généré ou confirmation bêta 4 limitée aux deux bornes du cycle | Les données restent disponibles, mais ce lien ne prouve pas les dates de versement : confirmer le calendrier actuel. |
| Liste historique bêta 3 sans générateur ni rattachement explicite | Compatibilité pour la liste historique strictement validée dans son cycle. Toute édition utilise la règle R1 à partir de la liste connue, sans promouvoir une date ajoutée. |

L’association mémorise les bornes, la date de régularisation et les dates actives après génération et application des exceptions. Le moteur contrôle leur couverture à chaque calcul depuis les options enregistrées. Ni un rechargement refusé ni une sauvegarde du budget ne rétablissent un lien retiré. Le formulaire dédié et le formulaire financier avancé refusent une nouvelle déclaration de paiement futur. Si l’association manque, les versements déclarés et programmés restent consultables, mais aucun solde ni aucune mensualité de remplacement ne peut être déduit. Aucun changement de schéma SQLite.
