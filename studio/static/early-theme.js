/* Applique le thème mémorisé avant le premier rendu (script classique : la CSP interdit l'inline). */
(function () {
  try {
    var root = document.documentElement;
    var theme = localStorage.getItem("theme");
    var accent = localStorage.getItem("accent");
    if (theme === "light" || theme === "dark") root.dataset.theme = theme;
    if (accent && accent !== "petrole") root.dataset.accent = accent;
    if (localStorage.getItem("nav") === "collapsed") root.dataset.nav = "collapsed"; /* menu réduit aux icônes (Studio) */
  } catch (e) {
    /* stockage indisponible */
  }
})();
