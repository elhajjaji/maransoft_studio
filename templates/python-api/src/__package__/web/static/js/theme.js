/* Sélecteur de thème : mode (auto / clair / sombre) et ambiance du bandeau, mémorisés localement. */

const MODES = [
  ["auto", "Auto"],
  ["light", "Clair"],
  ["dark", "Sombre"],
];

export const ACCENTS = [
  ["petrole", "Pétrole", "#13808f"],
  ["prusse", "Prusse", "#1666d8"],
  ["brique", "Brique", "#c4503a"],
  ["prune", "Prune", "#6b46c1"],
  ["encre", "Encre", "#26231f"],
];

const store = {
  get(key, fallback) {
    try {
      return localStorage.getItem(key) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* stockage indisponible (navigation privée) : le choix vaut pour la session */
    }
  },
};

export function applyTheme(mode, accent) {
  const root = document.documentElement;
  if (mode === "light" || mode === "dark") root.dataset.theme = mode;
  else delete root.dataset.theme;
  if (accent && accent !== "petrole") root.dataset.accent = accent;
  else delete root.dataset.accent;
}

/* Groupe de boutons radio accessible : clic, flèches, un seul arrêt de tabulation. */
function radioGroup(label, className, options, current, onChange, decorate) {
  const group = document.createElement("div");
  group.className = className;
  group.setAttribute("role", "radiogroup");
  group.setAttribute("aria-label", label);

  const buttons = options.map(([value, text, color]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.value = value;
    button.setAttribute("role", "radio");
    decorate(button, text, color);
    button.addEventListener("click", () => select(value, true));
    return button;
  });

  function select(value, focus) {
    for (const button of buttons) {
      const on = button.dataset.value === value;
      button.setAttribute("aria-checked", String(on));
      button.tabIndex = on ? 0 : -1;
      if (on && focus) button.focus();
    }
    onChange(value);
  }

  const STEP = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
  group.addEventListener("keydown", (event) => {
    if (!(event.key in STEP)) return;
    event.preventDefault();
    event.stopPropagation();
    const index = buttons.findIndex((b) => b.getAttribute("aria-checked") === "true");
    const next = buttons[(index + STEP[event.key] + buttons.length) % buttons.length];
    select(next.dataset.value, true);
  });

  group.append(...buttons);
  select(current, false);
  return group;
}

export function initThemePicker(container) {
  let mode = store.get("theme", "auto");
  let accent = store.get("accent", document.documentElement.dataset.defaultAccent || "petrole");

  const modes = radioGroup("Thème", "seg", MODES, mode, (value) => {
    mode = value;
    store.set("theme", value);
    applyTheme(mode, accent);
  }, (button, text) => {
    button.className = "seg-btn";
    button.textContent = text;
  });

  const accents = radioGroup("Couleur du bandeau", "swatches", ACCENTS, accent, (value) => {
    accent = value;
    store.set("accent", value);
    applyTheme(mode, accent);
  }, (button, text, color) => {
    button.className = "swatch";
    button.style.setProperty("--sw", color);
    button.title = text;
    button.setAttribute("aria-label", text);
  });

  container.replaceChildren(modes, accents);
}
