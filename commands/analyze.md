---
description: Analyse un cahier des charges ou tout document de cadrage (PDF, Word, Excel, PowerPoint, e-mail, image…) et en tire exigences, questions et découpage
argument-hint: "[fichiers ou dossier ; défaut : .harness/specs/sources/]"
allowed-tools: Bash, Read, Write, Glob, Grep, AskUserQuestion, Agent
---

# Analyse des documents de cadrage

Documents : $ARGUMENTS

1. **Importer** : si des fichiers ou un dossier sont fournis, importe-les (copie, extraction Markdown, index) :
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/extract_doc.py" <fichiers…> --root .`
   Sans argument, utilise ce qui est déjà dans `.harness/specs/sources/` (par exemple déposé via le Studio).
   Lis aussi la **description de l'application** écrite dans UnFabric Studio, si elle existe :
   `.harness/specs/besoin.md` (version en cours) et `.harness/specs/besoin-historique.md` (versions précédentes, contexte).
   Ni description ni document : demande-les, ou propose `/app-harness:spec <description>`.
2. **Analyser** : délègue à l'agent `requirements-analyst` en lui donnant la description (si présente), la liste des
   documents et l'état de chacun (lu dans `INDEX.md`). Il écrit `.harness/specs/analyse-cdc.md`.
3. **Contrôler** toi-même : chaque exigence a une source ; les annexes (tableaux, grilles) sont reprises ;
   aucune exigence « Must » n'est absente du découpage.
4. **Questions ouvertes** : si des questions changent le périmètre ou une règle métier, pose les plus importantes
   (3 au maximum, groupées). Les autres gardent leur hypothèse par défaut ; reporte les réponses dans l'analyse.
5. **Phase** : `python "${CLAUDE_PLUGIN_ROOT}/scripts/harness_state.py" set --phase spec --note "analyse du CDC"`.
6. **Restituer** : synthèse, exigences par priorité, questions, découpage proposé. Suite :
   `/app-harness:spec <slug de la première fonctionnalité>` ; la spec reprend les EX concernés.
