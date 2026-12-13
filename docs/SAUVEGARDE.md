# Sauvegarde, restauration et repli manuel

## Sauvegarder et restaurer sans dissocier les données

| Élément | Emplacement |
|---|---|
| Programme et ressources installés | `/config/custom_components/eleconomy/`, remplaçable lors d’une mise à jour. Conserver la version et l’empreinte du paquet qui accompagne la sauvegarde. |
| Entrée de configuration, registres, tableaux de bord | Stockage natif de Home Assistant (`/config/.storage/` pour les éléments gérés en stockage natif). Ne pas recréer une entrée pour restaurer son identité. |
| Tarifs, historiques et provenance | Dans `/config/.storage/eleconomy/`, `<entry_id>.sqlite` pour beta.4 et `<entry_id>.nucleus.sqlite` dès beta.5 ; conserver leurs éventuels `-wal`, `-shm`, `-journal` avec la base correspondante. |
| Consentement aux entités financières | Store Home Assistant sous `/config/.storage/` ; inclure tout le volume pour restaurer les choix avec le registre correspondant. |
| Identifiants de passerelle expérimentale | `/config/.storage/eleconomy.gateway.<référence>` ; Store séparé, pas une preuve de chiffrement au repos. |

Les préférences du panneau qui résident dans le navigateur ne suivent pas la sauvegarde Home Assistant. Sauvegarder les données de Recorder externe séparément : elles ne sont pas dans la copie de `/config`.

1. Dans **Paramètres → Système → Sauvegardes**, produire une sauvegarde native locale de la configuration, avec l’historique si Recorder utilise sa SQLite locale. Préférer une sauvegarde chiffrée et conserver la clé d’urgence séparément ; protéger toute copie téléchargée, qui peut avoir été déchiffrée à l’export. La restauration native chiffrée et celle des identifiants de passerelle ne sont pas qualifiées.
2. En complément, arrêter complètement et normalement le bon Home Assistant. Sans écrivain actif, copier tout le volume `/config` vers une destination privée, permissions et fichiers cachés compris. Ne pas dissocier les fichiers auxiliaires de leur base. Si l’arrêt normal ou la source du volume sont incertains, interrompre la procédure. Contrôler l’intégrité de la copie puis redémarrer l’instance d’origine sans modifier son volume.
3. Vérifier la restauration sur une **instance isolée et un volume neuf**, avec version compatible. Importer l’archive native depuis l’accueil Home Assistant, ou peupler le volume arrêté avec la copie à froid avant démarrage. Comparer les sources, options, tarifs, historiques, provenance et tableau de bord ; vérifier aussi la collecte d’un nouvel incrément sans doublon. Le succès de la recette native ne garantit pas une transaction commune de tous les éléments de `.storage` lors de toutes les rotations de WAL.

Ne pas remplacer un fichier SQLite isolé pendant le fonctionnement. Le remplacement externe simultané SQLite et journal n’est pas pris en charge.

### Home Assistant Container sur Debian : copie à froid

1. Identifiez le conteneur et le montage **effectif** de `/config` (`docker inspect`, section `Mounts`, destination `/config`). Il peut s’agir d’un répertoire hôte ou d’un volume Docker nommé. Vérifiez également la version du conteneur et celle du paquet Eleconomy, et conservez leurs références. Si Recorder utilise une base externe, planifiez aussi sa sauvegarde avec l’outil natif de cette base.
2. Arrêtez normalement le service Home Assistant (`docker compose stop homeassistant`, en adaptant le nom du service). Vérifiez que le conteneur est arrêté et qu’aucun autre processus ou conteneur ne peut écrire dans le volume. Ne continuez pas si l’arrêt a forcé l’interruption d’une écriture ou si le montage ne peut pas être identifié.
3. Archivez **tout** `/config`, fichiers cachés, propriétaires et modes inclus, dans un répertoire privé hors de ce montage. Exemple pour un montage hôte confirmé : `sudo tar --numeric-owner -C "$CONFIG_SOURCE" -cpf "$ARCHIVE" .`. Pour un volume nommé, montez le volume en lecture seule dans un conteneur utilitaire éphémère, hors réseau, et écrivez l’archive dans un second montage. Les fichiers `-wal`, `-shm` et `-journal` présents restent avec leur base. Restreignez l’accès à l’archive, vérifiez `tar -tf "$ARCHIVE"` et conservez son SHA-256 hors du volume.
4. Extrayez dans un **volume de remplacement vide**, jamais sur l’instance active. Vérifiez les permissions et lancez la même version Core avec le paquet correspondant, en réseau isolé et sans appareils réels. Contrôlez `PRAGMA quick_check` sur la **copie**, avec SQLite compatible, ainsi que l’entrée, les options, un barème connu, un jour comptabilisé, la reprise des imports et les cartes. Une collecte synthétique ajoutée après redémarrage doit créer un nouvel incrément sans doubler les profils restaurés. Une fois la copie vérifiée, conservez le volume original pour pouvoir revenir à l’état récent.

Une sauvegarde peut inclure des secrets HA, des identifiants de passerelle, l’historique Recorder et des tableaux de bord privés. Ne la publiez pas et ne la joignez pas à un diagnostic. Une sauvegarde ancienne ne contient ni le nouvel historique ni les réglages acquis après sa date. Un **retour du code seul** vers la bêta 3 ne restaure pas un point cohérent et n’est pas qualifié après utilisation des nouveaux réglages de la bêta 4.

## Retour à beta.5 après beta.6

Arrêtez Home Assistant et conservez à part une copie complète à froid du volume beta.6. Dans un volume de remplacement vide, restaurez le point cohérent pris avant la mise à jour : version Core, code beta.5, configuration et `.storage` au complet, dont l’entrée, les registres, les cartes, la base Nucleus et ses éventuels fichiers auxiliaires. Restaurez le point Recorder correspondant s’il est externe. Contrôlez sur une instance isolée avant toute remise en service. Les nouveaux relevés et réglages de beta.6 ne figurent pas dans le point restauré.

Sélectionner beta.5 dans Marketplace remplace le code ; cela ne restaure ni les données ni les choix faits depuis la mise à jour. Conservez les deux volumes sans fusion manuelle.

## Retour à beta.4 après une reconstruction beta.5

Arrêter Home Assistant. Conserver séparément et au froid le volume beta.5
récent. Dans un volume de remplacement, restaurer le point **antérieur** à la
transition : paquet beta.4 exact, entrée HA, coffres privés, registres,
tableaux de bord et stockage v10 cohérent. Restaurer aussi le point Recorder
externe correspondant si le retour vise l’ensemble de l’installation. Vérifier
les options, les tarifs et la collecte dans un laboratoire isolé avant toute
décision de mise en service.

Un changement de version HACS seul ne restaure pas cette cohérence. Beta.4 ne
lit pas la nouvelle base, et un retour au point antérieur ne transporte pas
l’énergie ou les réglages acquis sous beta.5. Garder les deux sauvegardes ;
ne pas fusionner à la main. Voir la [transition beta.4 → beta.5](NUCLEUS-N4.md).

## Repli manuel

Après sauvegardes, vérifier [la compatibilité](HA-COMPATIBILITY.md) et utiliser le paquet complet d’un tag autorisé, avec le bundle déjà construit. Depuis ses fichiers, copier `custom_components/eleconomy/` dans la configuration Home Assistant, sans copier les sources de développement, archives ou tests et sans écraser un dossier actif. Redémarrer Home Assistant, ajouter **Eleconomy** et configurer le [mode Local](UTILISATION.md#choisir-ses-sources-locales). L’intégration n’écrit pas les préférences Énergie de Home Assistant. Ne pas mélanger le gestionnaire Marketplace et le repli manuel pour une même installation.

## Désactiver, désinstaller et revenir en arrière

- **Mise à jour :** sauvegarder, vérifier la version et remplacer le code sans supprimer l’entrée ni SQLite. Pour beta.4 → beta.5, l’ancien historique Eleconomy n’est pas converti : la base v10 reste intacte. La [reprise ciblée](NUCLEUS-N4.md#reprise-ciblée-51a) réutilise les attestations vérifiables et comble les trous avec Recorder, sans fusionner les deux bases.
- **Incident :** désactiver l’entrée est réversible. Avant un retour arrière, faire une copie à froid séparée de l’état récent, puis restaurer le point vérifié sur un volume de remplacement avec le paquet et la version Home Assistant correspondants. Un point ancien ne contient pas les données acquises depuis ; conserver le volume récent. Pas de fusion manuelle ni de suppression SQLite pour dépanner.
- **Retrait volontaire :** sauvegarder, supprimer l’entrée et retirer les cartes configurées. Désinstaller via le gestionnaire utilisé, ou mettre les fichiers manuels en quarantaine hors de `custom_components` pendant la maintenance, puis redémarrer. La base dédiée est conservée ; une nouvelle entrée ne l’adopte pas automatiquement. Pour une passerelle, révoquer séparément le consentement chez l’opérateur.

[English backup and restore guide](USER-GUIDE.md#backup-and-restore)
