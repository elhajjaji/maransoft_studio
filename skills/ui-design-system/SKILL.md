---
name: ui-design-system
description: Design system visuel UnFabric pour les interfaces web des applications : jetons de couleur, typographie Schibsted Grotesk, bandeau, barre de filtres, cartes, registre, frise de cycle de vie, sélecteur de thème clair/sombre, interactivité et accessibilité. À utiliser pour créer, modifier ou relire tout écran, page ou composant web d'une application du harnais.
---

# Design system UnFabric

Référence visuelle : l'interface générée par le template `python-api`. Toute interface doit lui correspondre.
Implémentation de référence, à copier plutôt qu'à réinventer :
`${CLAUDE_PLUGIN_ROOT}/templates/python-api/src/__package__/web/static/` (`css/tokens.css`, `css/app.css`, `js/theme.js`, `js/app.js`, `index.html`).

## Jetons (tokens.css), seule source des couleurs
| Jeton | Clair | Sombre | Usage |
|---|---|---|---|
| `--bg` | #efece7 | #141210 | fond de page (beige chaud) |
| `--panel` | #fff | #1f1c19 | cartes, champs |
| `--ink` / `--mu` | #111 / #5d5852 | #f1ede7 / #a8a29a | texte / texte secondaire |
| `--line` / `--soft` | #dcd7cf / #f3f1ed | #35302b / #2a2622 | bordures / fonds discrets |
| `--hdr` | #13808f | #0e5f6a | bandeau (pétrole) |
| `--brick` | #d65f45 | #ff8a70 | action principale, étape courante, focus |
| `--prus` / `--ochre` / `--green` | #1666d8 / #f2a900 / #0f9d58 | variantes claires | info, décor et ombres, validé |
| `--cat-1..4` (+ `-on`) | brique, prusse, ocre (texte #111), violet #7a4fd0 | — | couleur par catégorie |

Les couleurs s'écrivent en `light-dark()` dans `tokens.css` ; **aucune couleur en dur** dans les composants (sauf blanc sur bandeau).

## Thème (obligatoire)
- `color-scheme: light dark` ; sans attribut, le système décide (**Auto**). `html[data-theme="light|dark"]` force le mode.
- `html[data-accent="prusse|brique|prune|encre"]` change le bandeau ; « petrole » par défaut.
- Sélecteur en haut à droite du bandeau (`initThemePicker` de `theme.js`) : radiogroups accessibles, choix mémorisés dans `localStorage` (`theme`, `accent`) et appliqués **avant** le premier rendu par le script inline du `<head>`.

## Structure de page
1. **Bandeau** `.hero` : signature `.sig` (logo de l'organisation sur pastille blanche + « **{{organization}}** · nom de l'app », organisation réglable dans le Studio), `h1` 34–52 px, `.lead`, chiffres clés `.fig` (fond noir 18 %), deux cercles décoratifs (ocre en haut à droite, prusse en bas).
2. **Barre collante** `.bar` : recherche (raccourci `/`), pastilles `.tab` (point coloré, compteur, `aria-pressed`), action principale `.btn.main`.
3. **À la une** `.feat` : bordure haute brique 6 px, ombre ocre décalée (`0 10px 0 -4px`), panneau coloré + corps, frise `.life` (5 étapes, vert = fait, brique = courant).
4. **Registre** `.reg` : colonnes `.col` par catégorie (en-tête plein couleur, fond teinté 7 %), lignes `.row`, pastilles de statut `.pill`.
5. **Journal** `.tl` : frise verticale, puces de la couleur de catégorie ; encadré d'aide `details` (bord gauche prusse).
6. Pied de page avec la signature.

Typographie : `Schibsted Grotesk` 400/500/700 (repli Segoe UI), titres en `letter-spacing: -0.02em`. Rayons : 12 px pour les cartes, 8 px pour les champs et boutons, 999 px pour les pastilles.

## Interactivité attendue
- Filtrage et recherche instantanés (insensibles aux accents), sans rechargement.
- Création et modification dans un `<dialog>` modal teinté par la catégorie ; validation native et erreurs 422 de l'API affichées dans la fiche.
- Changement de statut par clic sur la frise ; suppression en deux clics (« Confirmer la suppression »).
- Retour immédiat : notifications `.toast`, compteurs animés, dates relatives (« il y a 6 jours ») rafraîchies.
- Raccourcis : `/` recherche, `N` nouveau, `←` `→` navigation, `Échap` ferme ou efface.

## Règles techniques
- JavaScript natif en modules ES, sans build ; DOM construit avec `h()` (jamais `innerHTML` avec des données).
- Accessibilité : vrais `<button>`, `aria-pressed` / `aria-checked` / `aria-current`, `:focus-visible` brique, contrastes AA, `prefers-reduced-motion` respecté, cibles de 40 px minimum.
- Responsive : registre sur 3, puis 2, puis 1 colonne (1100 et 900 px) ; « À la une » empilée sous 900 px.
- Vérifier chaque écran dans le navigateur, **en clair et en sombre**, et consulter la console (aucune erreur).
