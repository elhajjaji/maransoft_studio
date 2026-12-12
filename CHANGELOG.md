# Changelog

## 1.0.2 (2026-12-12): the code is named MaranSoft Studio too

- Every remaining "UnFabric" name is now "MaranSoft": `deploy/maransoft.py` (was `deploy/unfabric.py`), the
  `MARANSOFT_*` environment variables (were `UNFABRIC_*`), the Compose project, volumes, network, OAuth secret,
  application label and technical account (`maransoft-admin`), the session cookies and the design-system name.
- Upgrading a server: `python deploy/maransoft.py up` stops the old project, copies its volumes and OAuth secret,
  reconnects the deployed applications and creates the new technical account and token. The old volumes stay
  until you delete them. Set any `UNFABRIC_*` variable you had customised under its `MARANSOFT_*` name.
- People signed in to a server Studio sign in again once (renamed session cookie).

## 1.0.1 (2026-12-12): new demo video, user guide in nine languages

### Help
- New demo video (2 min 37): the goal of the Studio, three use cases built by the agents and their results
  (contractor hours, quick notes, homework help), then the architecture. One video, nine voices and nine
  subtitle tracks; eight chapters, transcript translated.
- The user guide and its architecture diagram are translated into the nine interface languages and follow the
  interface language; code in the guide reads left to right in Arabic.

### Fixes
- The running-tasks drawer no longer shows the text "null" next to each Stop button.
- Agents' UI guidance: `replaceChildren()` and `append()` must only receive nodes and strings.

## 1.0.0 (2026-12-12): first stable version

MaranSoft Studio: describe an application in your own words; agents write it, build it and test it, and the
Studio deploys it.

### Studio
- Modern interface with a collapsible menu, MaranSoft Studio branding and a redesigned home page.
- Interface in nine languages: English, French, Arabic (right to left), Spanish, Italian, Portuguese, Russian,
  Hindi and Chinese. Code base and documentation in English (Apache 2.0 licence).
- Application names in any script (Arabic, Cyrillic, Devanagari, Chinese…): stable technical name.
- Docker deployment picks a free port even when another container publishes the default one.
- Description editor shapes every script correctly (Arabic letters joined).

### Help
- New demo video, filmed in the nine interface languages, with a male voice and subtitles in each language
  (fully vowelled Arabic). Voice and subtitles follow the interface language and can be changed under the video;
  chapters and full transcript are translated.

### Claude Code (Writer and Developer agents)
- Workstation: the "Claude Code" row of the Workstation card shows the real sign-in state and opens a dialog to
  install Claude Code or sign in (Claude subscription or Anthropic Console), in the browser.
- Server: `python deploy/unfabric.py up` signs the Studio container's Claude Code in, in the browser
  (`unfabric.py claude login` to do it again). When the sign-in expires, the Studio asks its administrators to sign
  in again, in the browser. An Anthropic API key in `deploy/secrets/anthropic-api-key` still replaces the sign-in.
