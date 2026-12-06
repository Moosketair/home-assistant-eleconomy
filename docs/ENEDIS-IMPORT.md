# Import manuel d’un historique Enedis

Dans **Historique → Importer un historique Enedis**, utilisez un compte administrateur Home Assistant et un historique de **soutirage réseau**, dans une installation réglée sur `Europe/Paris`. Disponible en Local, Enedis et Hybride, sans passerelle ni Internet. Un fichier importé est une déclaration de l’administrateur, pas un original authentifié par Enedis. Ne fournissez pas de facture, d’adresse ni de document qui contient un secret.

Pour obtenir un fichier de soutirage : ouvrez [l’aide Enedis](https://www.enedis.fr/jaccede-mes-donnees-de-consommation-et-de-production-delectricite), connectez-vous à votre espace client, puis ouvrez le suivi de la consommation et téléchargez la période proposée. Eleconomy ne se connecte pas à cet espace. Le format authentique disponible sur votre compte peut différer des tableaux documentés ci-dessous.

## Variantes prises en charge sur fixtures

[Enedis confirme l’accès aux historiques dans l’espace client](https://www.enedis.fr/jaccede-mes-donnees-de-consommation-et-de-production-delectricite) mais ne publie pas sur cette page un contrat CSV. Les deux tableaux ci-dessous sont décrits avec exemples dans [Parsewatt, section « Espace particulier »](https://parsewatt.fr/blog/formats-courbe-de-charge-enedis#espace-particulier), consultée le 04/12/2026. **Aucun export authentique non nominatif n’a été utilisé.** Ces prises en charge désignent précisément les tableaux décrits, pas un engagement sur le fichier natif de l’espace Enedis.

| Tableau pris en charge | En-tête exact | Interprétation |
|---|---|---|
| Journalier particulier | `Date;Valeur (en kWh)` | Date `JJ/MM/AAAA`, énergie du jour civil, kWh décimaux. |
| Courbe particulier (tableau CSV de l’onglet horaire d’un classeur) | `Début;Fin;Valeur (en kW)` | Deux bornes `JJ/MM/AAAA HH:MM:SS` (décalage `±HH:MM` facultatif) ; puissance active moyenne en kW multipliée par la durée réelle en heures. Au plus 60 min par intervalle, pas de répartition d’un intervalle coupant minuit ni inférence d’un décalage ambigu. |
| Courbe [Conso Downloader](https://github.com/bokub/conso-downloader) | `debut;fin;kW` | UTF‑8, point-virgule, valeurs décimales au point ou à la virgule, deux horodatages ISO et demi-heures physiques. Garder le fichier original `historique_conso_<PRM>_<AAAA-MM-JJ>.csv`. Production refusée. Le PRM de nom de fichier est seulement un contrôle de cohérence ; l’appartenance et le soutirage restent attestés par l’administrateur. Contrat de format dérivé de la [fonction d’export publique](https://github.com/bokub/conso-downloader/blob/master/downloader.js) et exercé sur fixtures synthétiques. |

Pour les deux tableaux particulier : séparateur `;` ou `,` ; guillemets CSV pour une virgule décimale si le séparateur est aussi une virgule. UTF‑8 (BOM facultatif), ou Windows‑1252 si les caractères et en-têtes sont valides. Une colonne `PRM` en dernière position est **une extension Eleconomy**, pas une variante officielle annoncée : chaque ligne doit contenir le même PRM. Le fichier ne doit pas contenir d’autres métadonnées ni de lignes en dehors de la table. Pas d’import XLSX (structure complète du classeur natif non établie), M021, flux professionnel, index CSV, injection ou format générique. Il n’est pas nécessaire de modifier un fichier compatible. Aucune automatisation de l’espace client. Préservez l’original sur votre poste et ne convertissez pas un PRM vers un nombre Excel.

## Aperçu, confirmation et reprise

1. Sélectionnez un fichier, saisissez le PRM et attestez le soutirage de ce PRM. Le champ est masqué et l’aperçu ne renvoie pas le PRM. Sans PRM dans le fichier, le rattachement est **attesté**, non vérifié dans le fichier. En Enedis/Hybride le PRM doit également correspondre à la configuration courante. Une histoire qui possède déjà une liaison à un PRM ne peut pas recevoir un autre compteur. Importer ne requalifie aucune époque d’un capteur HA et ne démontre pas à lui seul l’équivalence d’un périmètre local.
2. Cliquez **Analyser sans écrire**. L’aperçu présente le nom local du fichier, sa période, son énergie totale, l’énergie des journées importables, les manques, les jours déjà présents à l’identique et les conflits ignorés. Ouvrez les détails pour le format, la résolution, l’encodage et les recoupements. Une ligne malformée ou une ambiguïté dans le fichier arrête l’analyse, sans import silencieux. Fermer avant confirmation n’écrit rien.
3. Cliquez **Importer uniquement les nouvelles données**. Les données existantes ne sont pas écrasées. Un jour de fichier en conflit avec le journalier, une courbe déjà conservée ou un autre fichier n’est pas écrit ; une redondance vérifiée est ignorée. Une mesure locale n’est ni remplacée dans sa source, ni additionnée. La règle de sélection temporelle est commune aux trois modes. Le résultat sépare les journées et kWh écrits des jours identiques et des conflits ; une importation partielle n’est pas présentée comme complète.
4. Le serveur compare les conflits observés, l’identité et le catalogue dans la transaction avant d’accepter la confirmation. Si la situation a changé, refaire l’aperçu. Une interruption avant commit ne laisse aucune journée partiellement écrite ; une réponse perdue après commit se résout en refaisant l’aperçu (doublons) ; après redémarrage, refaire l’aperçu.

Limites : 6 Mio, 100 000 lignes, période maximale de 3 660 jours ; jours clos, depuis 2000, et pas de stockage du fichier, du nom du fichier ni du corps de requête dans Eleconomy. Analyse hors boucle HA et écriture transactionnelle locale. Le chemin statique ne sert aucune donnée d’import. Le délai de lecture est borné. Les coûts sont calculés en Python pour les dates importées avec les tarifs historiques configurés. Sans barème applicable, les kWh sont conservés sans coût complet ; un jour n’a qu’une part d’abonnement. La rétention de la courbe détaillée s’applique dès l’import.

## Qualification réelle restante

Sur autorisation distincte, sur un **HA isolé** et avec un véritable export légalement obtenu :

1. Vérifier la nature exacte de l’export (fichier natif ou tableau converti), feuille, en-têtes, encodage, point décimal, unité, sens, PRM, précision et bornes. Noter les variantes jamais observées ; ne pas assimiler un autre format sur la seule extension `.csv`.
2. Comparer au portail sur une journée ordinaire et, si disponibles, 23 h et 25 h. Conserver les offsets, distinguer heures répétées, vérifier si l’export donne `Début/Fin` ou un horodatage unique ; ne pas supposer sa convention. Vérifier les jours partiels et valeurs manquantes.
3. Importer plusieurs jours avec et sans barème; contrôler kWh, couverture, coûts, abonnement, réimport identique, conflits avec le journalier et la courbe, refus d’un fichier d’un autre PRM et comportement après redémarrage.
4. Ne partager que structure anonymisée et chiffres agrégés nécessaires. Ne versionner aucun fichier réel, même si les noms ont été masqués, aucun PRM ou chronologie identifiable et aucune capture nominative.

## English quick path

Download your **consumption / grid import** data via the [Enedis customer area](https://www.enedis.fr/jaccede-mes-donnees-de-consommation-et-de-production-delectricite). In Eleconomy, open **History → Import Enedis history** with a Home Assistant administrator account. Select the CSV, enter the meter ID, attest the grid-import scope, preview, then import only new data. No gateway account is needed and the file is processed offline.

Supported formats on fixtures: the two documented CSV tables above and the original **consumption** CSV from Conso Downloader. Do not edit a compatible file. Authentic Enedis downloads and XLSX workbooks have not been qualified.
