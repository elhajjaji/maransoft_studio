# Réservation de ressources

Je veux une application qui permet de réserver des ressources partagées (salles, véhicules, équipements) sans conflit.

## Pour qui ?
- **Collaborateurs** : cherchent une ressource libre et la réservent.
- **Responsables des ressources** : gèrent le catalogue, les indisponibilités et les réservations.

## Ce qu'elle doit faire
- Catalogue des ressources : nom, type, lieu, capacité, équipements, photo facultative.
- Vue calendrier par jour et par semaine, avec les créneaux libres et occupés.
- Réserver un créneau, modifier ou annuler sa réservation.
- Bloquer une ressource (maintenance, fermeture) sur une période.
- Mes réservations : à venir et passées.

## Données et règles importantes
- Deux réservations d'une même ressource ne peuvent pas se chevaucher.
- Une réservation dure au plus une journée ; au-delà, validation du responsable.
- On ne réserve pas dans le passé ; on annule au plus tard 1 heure avant le début.

## Visuel souhaité
- Le calendrier est l'écran principal : clair, compact, utilisable sur tablette.
- Une couleur par type de ressource.

## Hors périmètre (pour l'instant)
- Synchronisation avec les agendas personnels.
- Facturation interne.
