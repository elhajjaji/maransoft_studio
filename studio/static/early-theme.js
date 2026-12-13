/* Applies the stored theme and language before the first render (classic script: the CSP forbids inline scripts). */
(function () {
  var root = document.documentElement;
  try {
    var theme = localStorage.getItem("theme");
    var accent = localStorage.getItem("accent");
    if (theme === "light" || theme === "dark") root.dataset.theme = theme;
    if (accent && accent !== "petrole") root.dataset.accent = accent;
    if (localStorage.getItem("nav") === "collapsed") root.dataset.nav = "collapsed"; /* sidebar collapsed to icons (Studio) */
  } catch (e) {
    /* storage unavailable */
  }
  /* Language: same choice as i18n.js. Until the page is translated it stays hidden, to avoid a flash of English. */
  var langs = ["en", "fr", "ar", "es", "it", "pt", "ru", "hi", "zh"];
  var lang = "";
  try {
    lang = localStorage.getItem("lang") || "";
  } catch (e) {
    /* storage unavailable */
  }
  var meta = function (name) {
    var el = document.querySelector('meta[name="' + name + '"]');
    return el ? el.getAttribute("content") || "" : "";
  };
  /* Organisation colour (Settings > Organisation): replaces the brand blue, unless an accent was chosen by hand. */
  var color = meta("org-color");
  if (/^#[0-9a-fA-F]{6}$/.test(color)) root.style.setProperty("--org", color);
  if (langs.indexOf(lang) < 0) lang = meta("org-lang");
  if (langs.indexOf(lang) < 0) {
    lang = "en";
    var tags = navigator.languages || [navigator.language];
    for (var i = 0; i < tags.length; i++) {
      var code = String(tags[i]).toLowerCase().split("-")[0];
      if (langs.indexOf(code) >= 0) {
        lang = code;
        break;
      }
    }
  }
  root.lang = lang;
  root.dir = lang === "ar" ? "rtl" : "ltr";
  if (lang !== "en") {
    root.dataset.i18n = "pending";
    setTimeout(function () {
      delete root.dataset.i18n; /* safety net: never leave the page hidden */
    }, 3000);
  }
})();
