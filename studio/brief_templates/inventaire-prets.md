# Inventaire et prêts de matériel

Je veux une application qui tient l'inventaire du matériel et suit les prêts et les retours.

## Pour qui ?
- **Gestionnaires du matériel** : tiennent l'inventaire, enregistrent les prêts et les retours.
- **Emprunteurs** : consultent le matériel disponible et leurs prêts en cours.

## Ce qu'elle doit faire
- Inventaire : numéro, type, modèle, état (neuf, bon, usé, hors service), emplacement.
- Enregistrer un prêt (matériel, emprunteur, date de retour prévue) et son retour (état constaté).
- Liste des prêts en cours et des prêts en retard, bien visibles.
- Historique par matériel et par emprunteur.
- Statistiques simples : matériel le plus prêté, taux de disponibilité.

## Données et règles importantes
- Un matériel déjà prêté ou hors service ne peut pas être prêté.
- Un prêt dure 30 jours au maximum.
- Au retour, un état dégradé est noté avec un commentaire.

## Visuel souhaité
- Efficace pour un guichet : recherche rapide, grandes actions « Prêter » et « Retour ».
- Retards signalés sans ambiguïté.

## Hors périmètre (pour l'instant)
- Lecture de codes-barres.
- Commandes de matériel neuf.
