# Eleconomy pour Home Assistant

Eleconomy suit les dépenses du foyer, les consommations et les relevés Enedis. La **préversion 0.2.0b5** permet de vérifier la mise à jour depuis 0.2.0b4. Elle requiert Home Assistant Core 2026.11.1 ou ultérieur.

## Mettre à jour depuis b4

1. Dans HACS, ouvrez Eleconomy et sélectionnez explicitement **0.2.0b5** dans les préversions.
2. Téléchargez puis redémarrez Home Assistant.
3. **Conservez l’entrée Eleconomy et le dossier `.storage`.** La mise à jour reprend les compteurs, les tarifs, le cycle, les identifiants MyElectricalData et l’historique existants.

## Relevés Enedis et dépenses

- Dans **Eleconomy → Paramètres → Historique**, cliquez sur **Récupérer les relevés Enedis maintenant**. Eleconomy utilise la connexion enregistrée pour lire la veille. Si la passerelle reporte la demande, le prochain essai possible s’affiche. Les états de renouvellement du consentement conservent leur action de reprise.
- L’accueil affiche quatre cartes fixes en euros, dont **Dépenses de l’année**. Les flèches utilisent les périodes ou les jours comparables disponibles. Les détails indiquent l’étendue de la comparaison ou la raison de son absence.
- Dans les entités Eleconomy, **Dépenses du mois en cours** suit le cycle de facturation et **Dépenses de l’année en cours** suit l’année civile en Europe/Paris. Ces montants connus incluent l’abonnement.

La mise à jour et la lecture Enedis ont été testées sur un banc séparé avec une passerelle simulée. La réception des relevés dépend de votre connexion MyElectricalData et des délais du fournisseur.
