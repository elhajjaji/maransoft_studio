# Suivi de demandes avec validation

Je veux une application qui permet de déposer des demandes, de les faire valider et d'en suivre l'avancement.

## Pour qui ?
- **Demandeurs** : déposent une demande et suivent où elle en est.
- **Valideurs** : acceptent ou refusent, avec un commentaire.
- **Gestionnaires** : traitent les demandes acceptées et les clôturent.

## Ce qu'elle doit faire
- Déposer une demande : objet, catégorie, urgence, description, pièce jointe facultative.
- Circuit : brouillon → soumise → acceptée ou refusée → en traitement → clôturée.
- Liste des demandes avec filtres (statut, catégorie, demandeur, période) et recherche.
- Historique de chaque demande : qui a fait quoi, quand.
- Tableau de bord : demandes en attente, délais moyens, demandes en retard.

## Données et règles importantes
- Un refus exige un commentaire.
- Une demande soumise ne se modifie plus, sauf si elle revient en brouillon.
- Une demande urgente non traitée après 2 jours ouvrés est signalée en retard.

## Visuel souhaité
- Sobre et lisible, pensé pour un usage de bureau quotidien.
- Statuts bien distincts (couleur et libellé), la file des demandes en attente mise en avant.

## Hors périmètre (pour l'instant)
- Notifications par e-mail.
- Connexion à l'annuaire de l'entreprise.
