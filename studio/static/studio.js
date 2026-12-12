/* MaranSoft Studio.
   Accueil, applications, administration et aide dans une barre latérale ; création et fiche d'une application
   dans un atelier plein écran (une seule application à l'écran) ; sablier et journaux des agents. */
import { ACCENTS, initThemePicker } from "/shared/theme.js";

const TOKEN = document.querySelector('meta[name="studio-token"]').content;
const $ = (id) => document.getElementById(id);

const STEPS = [
  ["L'idée", "Nom et description"],
  ["Le modèle", "Type d'application"],
  ["L'apparence", "Couleur et options"],
  ["Vérifier et créer", "Récapitulatif"],
];
const OPTIONS = [
  {
    key: "git",
    title: "Initialiser un dépôt Git",
    help: () => {
      const git = state.env?.git;
      if (git?.push) return `git init (branche ${git.branch}), origin ${git.remote}, puis commit initial et push en fin de création.`;
      if (git?.remote) return `git init (branche ${git.branch}) et dépôt distant ${git.remote}, sans commit.`;
      return "git init sur la branche main, sans commit.";
    },
  },
  { key: "install", title: "Installer les dépendances", help: "uv sync : prépare l'environnement .venv (1 à 2 min la première fois)." },
  {
    key: "develop",
    title: "Construire l'application (agent Développeur)",
    help: () =>
      "Claude Code lit la description et les documents, puis écrit l'application : données, stockage adapté " +
      "(SQLite ou PostgreSQL, ses propres conteneurs), API, écrans et tests, jusqu'à ce que les contrôles soient verts. " +
      `10 à 40 min ; ${state.env?.agent?.rounds ?? 3} tours au maximum.`,
  },
  {
    key: "diagnostic",
    title: "Diagnostic Claude : extraire les erreurs",
    help:
      "Relève les erreurs liées à Claude pendant la construction : refus de la politique Claude Code de l'organisation, " +
      "authentification, accès au modèle, quotas, réseau et proxy. Rapport téléchargeable, conservé même si l'application est supprimée.",
  },
  { key: "gates", title: "Lancer les contrôles qualité", help: "ruff, mypy et pytest : vérifie que tout est vert dès le départ." },
  {
    key: "deploy",
    title: "Déployer et tester (Docker)",
    help: "Construit l'image, démarre l'application dans Docker et vérifie qu'elle répond : santé, interface, API.",
  },
  {
    key: "publish",
    title: "Publier l'image (JFrog)",
    help: () => `Pousse l'image versionnée et « latest » vers ${state.env?.jfrog?.target || "le registre JFrog"}.`,
  },
  {
    key: "azure",
    title: "Publier le code dans Azure DevOps",
    help: () =>
      `Crée le dépôt dans ${state.env?.azure?.target || "le projet Azure DevOps"}` +
      (state.env?.azure?.pipeline ? ", avec son pipeline (azure-pipelines.yml)." : "."),
  },
  {
    key: "kube",
    title: "Déployer dans Kubernetes",
    help: () =>
      `Déploie l'image JFrog dans l'espace de noms ${state.env?.kube?.namespace || "du cluster"} : ` +
      `${state.env?.kube?.example_url || "https://<nom>.<domaine>"}`,
  },
];
const serverMode = () => state.env?.mode === "server";
const SERVER_OPTION = {
  git: {
    title: "Créer le dépôt dans Forgejo",
    help: () => `Dépôt ${state.env.server.org}/<nom> sur ${state.env.server.forgejo}, premier commit poussé sur main.`,
  },
  deploy: {
    title: "Publier l'image et lancer l'application",
    help: () =>
      `Image publiée dans ${state.env.server.registry}/${state.env.server.org}, application en ligne sur ${state.env.server.example_url}`,
  },
};
const optionTitle = (opt) => (serverMode() && SERVER_OPTION[opt.key]?.title) || opt.title;
const optionHelp = (opt) => {
  const help = (serverMode() && SERVER_OPTION[opt.key]?.help) || opt.help;
  return typeof help === "function" ? help() : help;
};
const SERVER_ONLY = new Set(["azure", "kube"]); // connexions Azure DevOps et Kubernetes : mode serveur
const visibleOptions = () => OPTIONS.filter((o) => serverMode() || !SERVER_ONLY.has(o.key));

/* Chaque étape d'une création est confiée à un « agent » : son nom et sa couleur dans le journal. */
const AGENTS = {
  scaffold: ["Architecte", "#5ea2ff"],
  sources: ["Analyste", "#c4a3ff"],
  git: ["Gardien Git", "#ff8a70"],
  forge: ["Gardien Git", "#ff8a70"],
  push: ["Gardien Git", "#ff8a70"],
  install: ["Installateur", "#a98bff"],
  develop: ["Développeur", "#ff6fae"],
  diagnostic: ["Diagnostiqueur Claude", "#e0a458"],  gates: ["Contrôleur qualité", "#ffc23d"],
  azure: ["Passeur Azure DevOps", "#6cc3ff"],
  deploy: ["Déployeur", "#3ccf8a"],
  publish: ["Publieur JFrog", "#7fd1c7"],
  kube: ["Pilote Kubernetes", "#b39dff"],
};
const agentOf = (key) => AGENTS[key] ?? ["MaranSoft Studio", "#a8a29a"];

const KIND_COLOR = { pdf: "#c4503a", docx: "#1666d8", doc: "#1666d8", xlsx: "#0f9d58", xls: "#0f9d58", pptx: "#d65f45", image: "#6b46c1" };
const STATUS_ICON = { ok: "✓", warn: "!", fail: "✕", skip: "–" };

const state = {
  step: 0,
  maxStep: 0,
  env: null,
  templates: [],
  template: "python-api",
  accent: "petrole",
  options: { git: true, install: true, develop: true, diagnostic: false, gates: true, deploy: true, publish: true, azure: true, kube: true },
  adminToken: null,
  docs: [],
  check: null,
  checkSeq: 0,
  job: null,
  runView: null,
  creating: false,
  apps: [],
  appsLoaded: false,
  tasks: [],
  taskTimer: 0,
  route: { name: "", arg: "" },
  filter: "all",
  search: "",
  appTab: "apercu",
  appTimer: 0,
};

/* ---------- utilitaires ---------- */

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "style") for (const [prop, v] of Object.entries(value)) el.style.setProperty(prop, v);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child != null && child !== false) el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

async function api(path, { method = "GET", body, admin = false } = {}) {
  const headers = { "X-Studio-Token": TOKEN };
  if (admin && state.adminToken) headers["X-Admin-Token"] = state.adminToken;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => null);
  if (res.status === 401 && data?.login) {
    window.location.href = data.login; // serveur : session expirée, retour à la connexion Forgejo
    return new Promise(() => {});
  }
  if (!res.ok) throw Object.assign(new Error(data?.detail || `Erreur ${res.status}`), { status: res.status });
  return data;
}

function toast(message, error = false) {
  const el = h("div", { class: error ? "toast err" : "toast", role: error ? "alert" : "status" }, message);
  $("toasts").append(el);
  setTimeout(() => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 300);
  }, error ? 6000 : 3600);
}

const store = {
  get: (key) => {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set: (key, value) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* stockage indisponible */
    }
  },
};

/* replaceChildren() écrirait « null » : on ignore les enfants absents. */
const setChildren = (el, ...children) => el.replaceChildren(...children.flat().filter((c) => c != null && c !== false));
const accentInfo = (value) => ACCENTS.find(([v]) => v === value) ?? ACCENTS[0];
const code = (text) => h("code", {}, text);
const debounce = (fn, ms) => {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
};
const initials = (name) =>
  (name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
const dateFormat = new Intl.DateTimeFormat("fr-CH", { day: "numeric", month: "long", year: "numeric" });
const dateTimeFormat = new Intl.DateTimeFormat("fr-CH", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const formatDate = (iso, withTime = false) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : (withTime ? dateTimeFormat : dateFormat).format(d);
};

/* Sablier animé (SVG) : signale une tâche en cours. */
function hourglass() {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "fs-hg");
  svg.setAttribute("aria-hidden", "true");
  for (const [cls, d] of [
    ["frame", "M6 3h12M6 21h12M7 3c0 5 5 6 5 9s-5 4-5 9M17 3c0 5-5 6-5 9s5 4 5 9"],
    ["sand-top", "M8.5 6h7c-.6 2-3.5 3.5-3.5 5.2C12 9.5 9.1 8 8.5 6z"],
    ["sand-bot", "M8 20c.4-2.6 4-3.6 4-6 0 2.4 3.6 3.4 4 6z"],
  ]) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    path.setAttribute("class", cls);
    svg.append(path);
  }
  return svg;
}

function pill(kind, text) {
  return h("span", { class: `fs-pill ${kind}` }, kind === "run" ? hourglass() : null, text);
}

/* ---------- Markdown (sous-ensemble sûr : construit le DOM, jamais de HTML brut) ---------- */

const INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_[^_\n]+_|\[[^\]\n]+\]\(https?:\/\/[^)\s]+\))/;

function inline(text) {
  const out = [];
  for (const part of text.split(INLINE)) {
    if (!part) continue;
    if (/^`.+`$/.test(part)) out.push(h("code", {}, part.slice(1, -1)));
    else if (/^(\*\*|__).+\1$/.test(part)) out.push(h("strong", {}, ...inline(part.slice(2, -2))));
    else if (/^([*_]).+\1$/.test(part)) out.push(h("em", {}, ...inline(part.slice(1, -1))));
    else if (/^\[.+\]\(https?:\/\/.+\)$/.test(part)) {
      const [, label, href] = part.match(/^\[(.+)\]\((.+)\)$/);
      out.push(h("a", { href, target: "_blank", rel: "noopener noreferrer" }, label));
    } else out.push(part);
  }
  return out;
}

function markdown(text) {
  const root = document.createDocumentFragment();
  const lines = (text || "").replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    if (line.startsWith("```")) {
      const body = [];
      for (i += 1; i < lines.length && !lines[i].startsWith("```"); i += 1) body.push(lines[i]);
      i += 1;
      root.append(h("pre", {}, h("code", {}, body.join("\n"))));
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      root.append(h(`h${Math.min(heading[1].length + 2, 6)}`, {}, ...inline(heading[2])));
      i += 1;
      continue;
    }
    const list = line.match(/^\s*([-*+]|\d+[.)])\s+/);
    if (list) {
      const ordered = /\d/.test(list[1]);
      const items = [];
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        const raw = lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
        const task = raw.match(/^\[( |x|X)\]\s+(.*)$/);
        items.push(
          task
            ? h("li", { class: "task" }, h("input", { type: "checkbox", disabled: true, checked: task[1] !== " " }), " ", ...inline(task[2]))
            : h("li", {}, ...inline(raw)),
        );
        i += 1;
      }
      root.append(h(ordered ? "ol" : "ul", {}, items));
      continue;
    }
    if (line.startsWith(">")) {
      const quote = [];
      while (i < lines.length && lines[i].startsWith(">")) quote.push(lines[i++].replace(/^>\s?/, ""));
      root.append(h("blockquote", {}, ...inline(quote.join(" "))));
      continue;
    }
    if (/^(-{3,}|\*{3,})$/.test(line.trim())) {
      root.append(h("hr"));
      i += 1;
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|>|\s*([-*+]|\d+[.)])\s)/.test(lines[i])) para.push(lines[i++].trim());
    root.append(h("p", {}, ...inline(para.join(" "))));
  }
  return root;
}

/* Même règle que le serveur : première ligne utile, sans Markdown, 240 caractères au plus. */
function taglineFrom(text) {
  for (const line of (text || "").split("\n")) {
    const clean = line.replace(/^\s*(#{1,6}\s+|[-*+]\s+|>\s*|\d+[.)]\s+)/, "").replace(/[*_`]+/g, "").replace(/\s+/g, " ").trim();
    if (clean) return clean.length <= 240 ? clean : `${clean.slice(0, 239).replace(/\s+\S*$/, "")}…`;
  }
  return "";
}

/* Éditeur de description : bascule Écrire / Aperçu. */
function mdToggle(textarea, previewBox, writeBtn, showBtn) {
  const show = (preview) => {
    writeBtn.setAttribute("aria-pressed", String(!preview));
    showBtn.setAttribute("aria-pressed", String(preview));
    textarea.hidden = preview;
    previewBox.hidden = !preview;
    if (preview) {
      const text = textarea.value.trim();
      previewBox.replaceChildren(text ? markdown(text) : h("p", { class: "muted" }, "Rien à afficher pour l'instant."));
    } else textarea.focus();
  };
  writeBtn.addEventListener("click", () => show(false));
  showBtn.addEventListener("click", () => show(true));
  return show;
}

/* ---------- Agent Rédacteur (skill description-besoin) : propose, l'auteur décide ---------- */

const KIND_LABELS = { origine: "Version d'origine", ajout: "Ajout", suppression: "Suppression", correction: "Correction", amelioration: "Amélioration", revision: "Révision complète" };

function assistBox({ task, label, getText, getContext = () => "", getDocuments = () => ({}), onUse }) {
  const panel = h("div", { class: "fs-assist", hidden: true, "aria-live": "polite" });
  const button = h("button", { class: "btn fs-assist-btn", type: "button" }, "✦ ", label);
  const agent = state.env.agent || {};
  if (!agent.ready) {
    button.disabled = true;
    button.title = agent.why || "Agent Rédacteur indisponible.";
  }
  button.addEventListener("click", async () => {
    const text = getText().trim();
    const refs = getDocuments();
    if (!text && !refs.documents?.length && !refs.app) {
      toast("Écrivez quelques lignes ou joignez un document : l'agent Rédacteur part de là.", true);
      return;
    }
    button.disabled = true;
    panel.hidden = false;
    panel.replaceChildren(h("p", { class: "fs-assist-wait" }, hourglass(), " L'agent Rédacteur relit votre texte avec le skill « description-besoin »… (30 s à 2 min)"));
    try {
      const current = typeof task === "function" ? task() : task;
      const result = await api("/api/brief-assist", { method: "POST", body: { task: current, text, context: getContext(), ...refs } });
      const kind = result.kind && KIND_LABELS[result.kind] ? result.kind : "";
      panel.replaceChildren(
        h(
          "div",
          { class: "fs-assist-head" },
          h("b", {}, "Proposition de l'agent Rédacteur"),
          kind && current === "demande" ? h("span", { class: "fs-pill" }, `type suggéré : ${KIND_LABELS[kind]}`) : null,
        ),
        result.documents?.length || result.skipped?.length
          ? h(
              "p",
              { class: "hint" },
              result.documents?.length ? `Documents lus : ${result.documents.join(", ")}.` : "",
              result.skipped?.length ? ` Sans texte exploitable (image, PDF scanné) : ${result.skipped.join(", ")}.` : "",
            )
          : null,
        h("div", { class: "fs-md fs-assist-text" }, markdown(result.text)),
        result.notes ? h("div", { class: "fs-assist-notes" }, h("b", {}, "Notes et questions"), h("div", { class: "fs-md fs-md-sm" }, markdown(result.notes))) : null,
        h(
          "div",
          { class: "btns" },
          h("button", { class: "btn main", type: "button", onclick: () => { onUse(result.text, kind); panel.hidden = true; toast("Proposition reprise : relisez, ajustez puis enregistrez."); } }, "Utiliser cette proposition"),
          h("button", { class: "btn", type: "button", onclick: () => { panel.hidden = true; } }, "Ignorer"),
        ),
      );
    } catch (err) {
      panel.replaceChildren(h("p", { class: "form-error" }, err.message));
    } finally {
      button.disabled = !agent.ready;
    }
  });
  return { button, panel };
}

/* ---------- Journal des agents : vue réutilisée (création, fiche, tiroir) ---------- */

class RunView {
  constructor({ compact = false } = {}) {
    this.view = "all";
    this.follow = true;
    this.job = null;
    this.rendered = -1;
    this.headIco = h("span", { class: "fs-runico" });
    this.headText = h("b");
    this.headSub = h("small", { class: "muted" });
    this.pct = h("span", { class: "fs-pct" });
    this.bar = h("i");
    this.agents = h("div", { class: "fs-agents", role: "group", "aria-label": "Agents : cliquez pour filtrer le journal" });
    this.viewLabel = h("span", {}, "tous les agents");
    this.allBtn = h("button", { class: "fs-linkbtn", type: "button", hidden: true, onclick: () => this.setView("all") }, "tout afficher");
    this.followBox = h("input", {
      type: "checkbox",
      checked: true,
      onchange: (e) => {
        this.follow = e.target.checked;
        if (this.follow) this.pre.scrollTop = this.pre.scrollHeight;
      },
    });
    this.pre = h("pre", { class: "fs-log", tabindex: "0", "aria-label": "Journal" });
    this.el = h(
      "div",
      { class: compact ? "fs-run compact" : "fs-run" },
      compact ? null : h("div", { class: "fs-runhead" }, this.headIco, h("div", {}, this.headText, this.headSub), this.pct),
      h("div", { class: "fs-runbar" }, this.bar),
      this.agents,
      h(
        "div",
        { class: "fs-console" },
        h("div", { class: "fs-console-head" }, h("b", {}, "Journal"), " · ", this.viewLabel, this.allBtn, h("label", {}, this.followBox, " suivre")),
        this.pre,
      ),
    );
  }

  setView(view) {
    this.view = view;
    this.rendered = -1;
    if (this.job) this.update(this.job);
  }

  update(job) {
    this.job = job;
    const running = job.status === "running";
    const current = job.steps.find((s) => s.status === "running");
    this.bar.style.width = `${job.percent ?? 0}%`;
    this.bar.parentElement.classList.toggle("done", !running);
    this.pct.textContent = `${job.percent ?? 0} %`;
    if (running) {
      this.headIco.replaceChildren(hourglass());
      this.headText.textContent = current ? `${agentOf(current.key)[0]} : ${current.label.toLowerCase()}…` : "Préparation…";
      this.headSub.textContent = "Vous pouvez quitter cette page : la tâche continue et le sablier reste visible.";
    } else {
      this.headIco.replaceChildren(h("span", { class: `fs-endico ${job.status}` }, STATUS_ICON[job.status] ?? "✓"));
      this.headText.textContent = { ok: "Terminé", warn: "Terminé, avec des points à vérifier", fail: "Échec" }[job.status] ?? "Terminé";
      this.headSub.textContent = job.error || "";
    }
    this.agents.replaceChildren(
      ...job.steps.map((step) => {
        const [name, color] = agentOf(step.key);
        const cls = { pending: "wait", running: "active" }[step.status] ?? step.status;
        return h(
          "button",
          {
            type: "button",
            class: `fs-agent ${cls}`,
            "aria-pressed": String(this.view === step.key),
            title: step.detail || step.label,
            onclick: () => this.setView(this.view === step.key ? "all" : step.key),
          },
          h("b", {}, step.status === "running" ? hourglass() : h("i", { class: "fs-agent-dot", style: { background: color } }), name,
            STATUS_ICON[step.status] ? h("span", { class: "fs-agent-st" }, STATUS_ICON[step.status]) : null),
          h("span", {}, step.detail || step.label),
        );
      }),
    );
    const step = this.view === "all" ? null : job.steps.find((s) => s.key === this.view);
    this.viewLabel.textContent = step ? `${agentOf(step.key)[0]} (${step.label})` : "tous les agents";
    this.allBtn.hidden = !step;
    const entries = (job.entries ?? []).filter((e) => this.view === "all" || e.step === this.view);
    if (entries.length !== this.rendered || !running) {
      this.rendered = entries.length;
      this.pre.replaceChildren(
        ...entries.map((e, n) => {
          const [name, color] = agentOf(e.step);
          const kind = /^(Erreur|FAIL|✕)|\bFAIL\b/.test(e.text) ? "err" : /^\s*(OK\b|✓)/.test(e.text) ? "ok" : /^\$ /.test(e.text) ? "cmd" : "";
          return h(
            "span",
            { class: n === entries.length - 1 && running ? "fs-line cur" : "fs-line" },
            h("span", { class: "t" }, e.t),
            h("span", { class: "a", style: { color } }, name),
            h("span", { class: kind }, e.text),
            "\n",
          );
        }),
      );
      if (!entries.length) this.pre.append(h("span", { class: "t" }, running ? "En attente des premières lignes…" : "Aucune ligne pour cet agent."));
      if (this.follow) this.pre.scrollTop = this.pre.scrollHeight;
    }
  }
}

/* ---------- étapes de la création ---------- */

function renderSteps() {
  $("steps").replaceChildren(
    ...STEPS.map(([label, sub], index) => {
      const done = index < state.maxStep && index !== state.step;
      return h(
        "li",
        {},
        h(
          "button",
          {
            type: "button",
            class: done ? "done" : null,
            "aria-current": index === state.step ? "step" : null,
            disabled: index > state.maxStep || state.creating,
            onclick: () => goTo(index),
          },
          h("span", { class: "n", "aria-hidden": "true" }, done ? "✓" : index + 1),
          h("span", { class: "sr-only" }, `Étape ${index + 1} : `),
          h("span", { class: "t" }, label, h("small", {}, sub)),
        ),
      );
    }),
  );
}

function goTo(index, focus = true) {
  state.step = index;
  state.maxStep = Math.max(state.maxStep, index);
  for (const panel of document.querySelectorAll(".panel")) panel.hidden = Number(panel.dataset.step) !== index;
  showError("");
  if (index === 2) renderOptions(); // l'agent Développeur dépend de la description saisie à l'étape 1
  if (index === 3) renderRecap();
  renderSteps();
  renderFooter();
  renderStageTitle();
  if (!focus) return;
  const panel = document.querySelector(`.panel[data-step="${index}"]`);
  const target = index === 0 ? $("name") : panel.querySelector("input:not(:disabled), button:not(:disabled)") ?? $("next");
  target.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderStageTitle() {
  const job = state.job;
  if (job && state.step === 3) {
    $("wiz-title").textContent =
      job.status === "running" ? "Création en cours" : { ok: "Application créée", warn: "Application créée", fail: "La création a échoué", cancelled: "Génération interrompue" }[job.status];
    $("wiz-lead").textContent =
      job.status === "running"
        ? "Les agents travaillent l'un après l'autre ; cliquez sur un agent pour lire son journal. Vous pouvez lancer une autre application en parallèle."
        : "";
    return;
  }
  $("wiz-title").textContent = STEPS[state.step][0];
  $("wiz-lead").textContent = `Étape ${state.step + 1} sur ${STEPS.length} · ${STEPS[state.step][1]}`;
}

function renderFooter() {
  const done = Boolean(state.job) && state.job.status !== "running";
  const running = state.job?.status === "running"; // la tâche continue côté serveur : on peut en lancer une autre
  $("back").disabled = state.step === 0 || state.creating;
  $("back").hidden = done || state.creating;
  const next = $("next");
  next.disabled = state.creating && !running;
  if (state.step < 3) next.textContent = "Continuer →";
  else if (done) next.textContent = "＋ Créer une autre application";
  else if (running) next.textContent = "＋ Lancer une autre application en parallèle";
  else next.textContent = state.creating ? "Création en cours…" : "Créer l'application";
  $("foot-hint").hidden = state.step === 3;
  let stop = $("job-cancel");
  if (!stop) {
    stop = h("button", { class: "btn danger", type: "button", id: "job-cancel", onclick: () => cancelJob(state.job) }, "Interrompre et tout supprimer");
    next.before(stop);
  }
  stop.hidden = !(running && state.step === 3);
  stop.disabled = Boolean(state.job?.cancelling);
}

/* Rapport du diagnostic Claude (option de génération) : téléchargé en Markdown. */
async function downloadDiagnostic(job) {
  try {
    const resp = await fetch(`/api/jobs/${job.id}/diagnostic`, { headers: { "X-Studio-Token": TOKEN } });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const url = URL.createObjectURL(await resp.blob());
    const link = h("a", { href: url, download: `diagnostic-claude-${job.name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.md` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (err) {
    toast(`Rapport indisponible : ${err.message}`, true);
  }
}

function diagnosticBlock(job) {
  const diag = job.diagnostic;
  if (!diag) return null;
  const total = Object.values(diag.counts || {}).reduce((a, b) => a + b, 0);
  const text = !total
    ? "Diagnostic Claude : aucune erreur liée à Claude."
    : diag.blocking
      ? `Diagnostic Claude : ${diag.blocking} erreur(s) indiquent un blocage probable au niveau de l'institution.`
      : `Diagnostic Claude : ${total} erreur(s) relevée(s), sans blocage de l'institution.`;
  return h(
    "div",
    { class: "btns" },
    h("span", { class: diag.blocking ? "fs-purge-warn" : "muted" }, text),
    h("button", { class: "btn", type: "button", onclick: () => downloadDiagnostic(job) }, "Télécharger le rapport"),
  );
}

/* Interrompre une génération : le serveur arrête l'étape en cours puis supprime tout ce qui a été construit. */
async function cancelJob(job) {
  if (!job || job.status !== "running") return;
  const ok = window.confirm(
    `Interrompre la génération de « ${job.name} » ?\n\nTout ce qui a déjà été construit sera supprimé : code, dépôt git, conteneurs, image Docker et données.`,
  );
  if (!ok) return;
  job.cancelling = true;
  if (job === state.job) renderFooter();
  try {
    await api(`/api/jobs/${job.id}/cancel`, { method: "POST", body: {} });
    toast(`Interruption de « ${job.name} » : arrêt puis suppression en cours…`);
  } catch (err) {
    job.cancelling = false;
    toast(`Interruption impossible : ${err.message}`, true);
  }
  if (job === state.job) renderFooter();
  pollTasks();
}

function showError(message) {
  $("wizard-error").textContent = message;
  $("wizard-error").hidden = !message;
}

/* ---------- étape 1 : nom, description et dossier ---------- */

const runCheck = debounce(checkName, 220);

/* Dossier de l'application = <dossier de base>\<nom technique>. Le nom technique est recalculé à chaque
   changement du nom (ex. « Application de gestion des frais » → ael_gestion_frais) ; un chemin retouché à la
   main est vérifié tel quel, et son dossier de base devient la base des prochains calculs. */
const splitFolder = (path) => {
  const clean = path.trim().replace(/[\\/]+$/, "");
  const cut = Math.max(clean.lastIndexOf("\\"), clean.lastIndexOf("/"));
  if (cut < 0) return clean;
  return clean[cut - 1] === ":" ? clean.slice(0, cut + 1) : clean.slice(0, cut);
};

function folderBase() {
  return state.folderBase || store.get("studio-parent") || state.env?.default_parent || "";
}

async function checkName() {
  const seq = ++state.checkSeq;
  const name = $("name").value;
  const manual = state.folderManual && $("parent").value.trim();
  if (!name.trim()) {
    state.check = null;
    renderCheck();
    renderPreview();
    return null;
  }
  const query = manual ? { name, folder: $("parent").value } : { name, parent: folderBase() };
  let result;
  try {
    result = await api(`/api/check?${new URLSearchParams(query)}`);
  } catch (err) {
    result = { ok: false, field: "name", message: err.message };
  }
  if (seq !== state.checkSeq) return state.check;
  if (!manual && result.dest) $("parent").value = result.dest;
  state.check = result;
  renderCheck();
  renderPreview();
  return result;
}

function renderCheck() {
  const box = $("name-check");
  const check = state.check;
  $("name").removeAttribute("aria-invalid");
  $("parent").removeAttribute("aria-invalid");
  if (!check) {
    box.className = "check";
    box.replaceChildren(h("span", { class: "muted" }, "Le dossier et le package Python sont déduits du nom."));
    return;
  }
  if (check.ok) {
    box.className = "check ok";
    box.replaceChildren("✓ Nom technique ", code(check.tech), " · dossier ", code(check.dest),
      ...(check.message.includes("sera créé") ? [h("span", { class: "muted" }, ` · ${check.message.replace("Nom disponible. ", "")}`)] : []));
  } else {
    box.className = "check err";
    $(check.field === "parent" ? "parent" : "name").setAttribute("aria-invalid", "true");
    box.replaceChildren(`✕ ${check.message}`);
  }
}

/* ---------- documents de cadrage ---------- */

const STATUS_LABEL = { ok: "lu", partiel: "lu en partie", "a-lire": "pour l'agent", wait: "lecture…" };
const sizeFormat = new Intl.NumberFormat("fr-CH", { maximumFractionDigits: 1 });
const formatSize = (bytes) => (bytes < 1024 * 1024 ? `${sizeFormat.format(bytes / 1024)} Ko` : `${sizeFormat.format(bytes / 1048576)} Mo`);

function renderDocs() {
  $("docs").replaceChildren(
    ...state.docs.map((doc) => {
      const ext = doc.source.includes(".") ? doc.source.split(".").pop().slice(0, 4) : "?";
      const meta = doc.pending
        ? `${formatSize(doc.size)} · analyse du contenu…`
        : [formatSize(doc.size), doc.words ? `${doc.words.toLocaleString("fr-CH")} mots` : null, doc.note || doc.title]
            .filter(Boolean)
            .join(" · ");
      return h(
        "li",
        { class: "doc" },
        h("span", { class: "ext", style: { "--c": KIND_COLOR[doc.kind] ?? KIND_COLOR[ext.toLowerCase()] ?? "var(--prus)" }, "aria-hidden": "true" }, ext),
        h("strong", {}, doc.source),
        h("small", {}, h("span", { class: `badge ${doc.pending ? "wait" : doc.status}` }, STATUS_LABEL[doc.pending ? "wait" : doc.status]), meta),
        doc.pending
          ? null
          : h("button", { class: "round", type: "button", "aria-label": `Retirer ${doc.source}`, title: "Retirer", onclick: () => removeDoc(doc) }, "✕"),
      );
    }),
  );
  renderPreview();
}

async function postUpload(file) {
  const res = await fetch("/api/upload", {
    method: "POST",
    headers: { "X-Studio-Token": TOKEN, "X-File-Name": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" },
    body: file,
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.detail || `Erreur ${res.status}`);
  return data;
}

async function uploadFiles(files) {
  for (const file of files) {
    const local = { id: `local-${crypto.randomUUID()}`, source: file.name, size: file.size, pending: true, kind: "" };
    state.docs.push(local);
    renderDocs();
    try {
      const data = await postUpload(file);
      Object.assign(local, data, { pending: false });
      applySuggestion(data);
    } catch (err) {
      state.docs = state.docs.filter((d) => d !== local);
      toast(`« ${file.name} » : ${err.message}`, true);
    }
    renderDocs();
  }
}

function applySuggestion(doc) {
  const filled = [];
  if (!$("name").value.trim() && doc.suggest?.name) {
    $("name").value = doc.suggest.name;
    filled.push("le nom");
    runCheck();
  }
  if (!$("desc").value.trim() && doc.suggest?.description) {
    $("desc").value = doc.suggest.description.slice(0, 240);
    $("desc").dataset.auto = "1"; // provisoire : la description, dès qu'elle est saisie, donne l'accroche
    $("desc-count").textContent = String($("desc").value.length);
    filled.push("l'accroche");
  }
  if (filled.length) toast(`${filled.join(" et ")} proposé${filled.length > 1 ? "s" : ""} à partir de « ${doc.source} » : modifiable.`);
  renderWsTitle();
}

async function removeDoc(doc) {
  state.docs = state.docs.filter((d) => d !== doc);
  renderDocs();
  try {
    await api(`/api/uploads/${doc.id}/remove`, { method: "POST", body: {} });
  } catch {
    /* sans conséquence : le dépôt temporaire est supprimé à l'arrêt du Studio */
  }
}

$("files").addEventListener("change", (event) => {
  uploadFiles([...event.target.files]);
  event.target.value = "";
});
for (const type of ["dragenter", "dragover"]) {
  $("drop").addEventListener(type, (event) => {
    event.preventDefault();
    $("drop").classList.add("over");
  });
}
for (const type of ["dragleave", "drop"]) $("drop").addEventListener(type, () => $("drop").classList.remove("over"));
$("drop").addEventListener("drop", (event) => {
  event.preventDefault();
  uploadFiles([...event.dataTransfer.files]);
});

/* ---------- étape 2 : modèle ---------- */

function renderTemplates() {
  const cards = state.templates.map((tpl) =>
    h(
      "label",
      { class: "tpl" },
      h("input", {
        type: "radio",
        name: "template",
        value: tpl.id,
        checked: tpl.id === state.template,
        onchange: () => {
          state.template = tpl.id;
          renderPreview();
        },
      }),
      h("span", { class: "tick", "aria-hidden": "true" }, "✓"),
      tpl.recommended ? h("span", { class: "badge" }, "Recommandé") : null,
      h("strong", {}, tpl.title),
      h("p", {}, tpl.summary),
      tpl.features.length ? h("ul", {}, tpl.features.map((f) => h("li", {}, f))) : null,
    ),
  );
  const other = h(
    "div",
    { class: "tpl info" },
    h("strong", {}, "Autre stack ?"),
    h(
      "p",
      {},
      "Node, Go, .NET, outil en ligne de commande… Dans Claude Code, lancez ",
      code("/app-harness:new-app"),
      " en décrivant la stack voulue : hooks qualité, agents et cycle de développement s'adaptent.",
    ),
  );
  $("templates").replaceChildren(...cards, other);
}

/* ---------- étape 3 : couleur et options ---------- */

function renderAccents() {
  $("accents").replaceChildren(
    ...ACCENTS.map(([value, label, color]) =>
      h(
        "button",
        {
          type: "button",
          class: "accent",
          role: "radio",
          "aria-checked": String(value === state.accent),
          tabindex: value === state.accent ? 0 : -1,
          style: { "--sw": color },
          "data-value": value,
          onclick: () => selectAccent(value, true),
        },
        h("i", { "aria-hidden": "true" }),
        label,
      ),
    ),
  );
}

function selectAccent(value, focus) {
  state.accent = value;
  renderAccents();
  renderPreview();
  renderWsTitle();
  if (focus) $("accents").querySelector(`[data-value="${value}"]`).focus();
}

$("accents").addEventListener("keydown", (event) => {
  const delta = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!delta) return;
  event.preventDefault();
  const index = ACCENTS.findIndex(([v]) => v === state.accent);
  selectAccent(ACCENTS[(index + delta + ACCENTS.length) % ACCENTS.length][0], true);
});

function optionAvailability(key) {
  const tools = state.env?.tools;
  if (!tools) return { ok: true };
  if (key === "git" && !tools.git.ok) return { ok: false, why: "Git n'est pas installé sur ce poste." };
  if ((key === "install" || key === "gates") && !tools.uv.ok) return { ok: false, why: "uv n'est pas installé sur ce poste." };
  if (key === "gates" && !state.options.install) return { ok: false, why: "Nécessite l'installation des dépendances." };
  if (key === "develop") {
    if (!state.env.agent?.ready) return { ok: false, why: state.env.agent?.why || "Agent Développeur indisponible." };
    if (!$("brief").value.trim() && !state.docs.length) {
      return { ok: false, why: "Décrivez l'application à l'étape 1 (ou joignez un document) : c'est ce que l'agent construit." };
    }
  }
  if (key === "diagnostic" && !(optionAvailability("develop").ok && state.options.develop)) {
    return { ok: false, why: "Nécessite l'option « Construire l'application (agent Développeur) » : le diagnostic porte sur ses échanges avec Claude." };
  }
  if (key === "deploy" && !tools.docker.ok) return { ok: false, why: "Docker n'est pas installé sur ce poste." };
  if (key === "deploy" && !tools.docker.running) return { ok: false, why: "Docker Desktop est arrêté : démarrez-le puis « Actualiser »." };
  if (key === "deploy" && (!tools.uv.ok || !state.options.install)) return { ok: false, why: "Nécessite l'installation des dépendances." };
  if (key === "azure") {
    const azure = state.env.azure;
    if (!azure?.enabled) return { ok: false, why: "Azure DevOps n'est pas configuré : voir « Connexions »." };
    if (!azure.ready) return { ok: false, why: "Jeton Azure DevOps manquant : enregistrez-le dans « Connexions »." };
  }
  if (key === "kube") {
    const cluster = state.env.kube;
    if (!cluster?.enabled) return { ok: false, why: "Kubernetes n'est pas configuré : voir « Connexions »." };
    if (!cluster.ready) return { ok: false, why: "Jeton Kubernetes manquant : enregistrez-le dans « Connexions »." };
    if (!optionAvailability("publish").ok || !state.options.publish) {
      return { ok: false, why: "Nécessite l'option « Publier l'image (JFrog) » : le cluster télécharge l'image depuis JFrog." };
    }
  }
  if (key === "publish") {
    const jfrog = state.env.jfrog;
    if (!jfrog?.enabled) return { ok: false, why: "JFrog n'est pas configuré : voir « Connexions »." };
    if (!tools.docker.running) return { ok: false, why: "Docker Desktop est arrêté : démarrez-le puis « Actualiser »." };
    if (!tools.uv.ok || !state.options.install) return { ok: false, why: "Nécessite l'installation des dépendances." };
    if (!jfrog.ready) {
      return { ok: false, why: `Docker n'est pas connecté à ${jfrog.target.split("/")[0]} : enregistrez le jeton dans « Connexions ».` };
    }
  }
  return { ok: true };
}

function renderOptions() {
  $("options").replaceChildren(
    ...visibleOptions().map((opt) => {
      const avail = optionAvailability(opt.key);
      const id = `opt-${opt.key}`;
      return h(
        "label",
        { class: "opt", for: id, "aria-disabled": avail.ok ? null : "true" },
        h("input", {
          id,
          type: "checkbox",
          role: "switch",
          checked: avail.ok && state.options[opt.key],
          disabled: !avail.ok || state.creating,
          "aria-labelledby": `${id}-title`,
          "aria-describedby": `${id}-help`,
          onchange: (event) => {
            state.options[opt.key] = event.target.checked;
            renderOptions();
            $(id).focus();
          },
        }),
        h("strong", { id: `${id}-title` }, optionTitle(opt)),
        h("small", { id: `${id}-help` }, avail.ok ? optionHelp(opt) : avail.why),
      );
    }),
  );
}

function effectiveOptions() {
  return Object.fromEntries(OPTIONS.map(({ key }) => [key, optionAvailability(key).ok && state.options[key]]));
}

/* ---------- préfixe Docker ---------- */

const DOCKER_PREFIX = /^[a-z0-9](?:[a-z0-9-]{0,18}[a-z0-9])?$/;
const dockerPrefix = () => $("docker-prefix").value.trim().toLowerCase().replace(/^-+|-+$/g, "");

function dockerName() {
  const slug = state.check?.slug ?? "<nom>";
  const prefix = dockerPrefix();
  return !prefix || slug === prefix || slug.startsWith(`${prefix}-`) ? slug : `${prefix}-${slug}`;
}

function renderDocker() {
  const input = $("docker-prefix");
  const prefix = dockerPrefix();
  const valid = !prefix || DOCKER_PREFIX.test(prefix);
  input.setCustomValidity(valid ? "" : "invalide");
  input.setAttribute("aria-invalid", String(!valid));
  $("docker-hint").replaceChildren(
    valid
      ? h("span", {}, "Projet Compose, conteneurs et image : ", code(dockerName()), prefix ? "" : " (sans préfixe)")
      : "Lettres minuscules, chiffres et tirets uniquement, 20 caractères au maximum.",
  );
  return valid;
}

/* ---------- aperçu (atelier) ---------- */

/* Accroche saisie ; sinon celle de la description. Une accroche tirée d'un document cède la place à la description. */
const typedTagline = () => ($("desc").dataset.auto && $("brief").value.trim() ? "" : $("desc").value.trim());
const tagline = () => typedTagline() || taglineFrom($("brief").value);

function renderPreview() {
  if (state.route.name === "app") return; // l'aperçu montre alors l'application ouverte
  const name = $("name").value.trim();
  $("pv-name").textContent = name || "Mon application";
  $("pv-desc").textContent = tagline() || state.env?.default_description || "";
  $("preview").dataset.accent = state.accent;
  const tpl = state.templates.find((t) => t.id === state.template);
  const pending = () => h("span", { class: "muted" }, "à définir");
  const lines = $("brief").value.trim() ? $("brief").value.trim().split("\n").length : 0;
  const facts = [
    [serverMode() ? "Dépôt" : "Dossier", state.check?.dest ? code(serverMode() ? `${state.env.server.org}/${state.check.slug}` : state.check.dest) : pending()],
    ["Modèle", tpl ? tpl.title : state.template],
    ["Bandeau", accentInfo(state.accent)[1]],
    ["Docker", state.check?.slug ? code(dockerName()) : pending()],
    ["Description", lines ? `${lines} ligne${lines > 1 ? "s" : ""}` : h("span", { class: "muted" }, "à écrire")],
    ["Documents", state.docs.length ? `${state.docs.length} (lus par l'agent)` : h("span", { class: "muted" }, "aucun")],
  ];
  $("pv-facts").replaceChildren(...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  renderDocker();
}

function renderWsTitle() {
  if (state.route.name !== "nouvelle") return;
  $("ws-title").textContent = $("name").value.trim() || "Nouvelle application";
  $("ws-dot").dataset.accent = state.accent;
  $("ws-dot").textContent = initials($("name").value.trim() || "N A");
}

/* ---------- étape 4 : récapitulatif et création ---------- */

function renderRecap() {
  if (state.job) return;
  const opts = effectiveOptions();
  const chosen = visibleOptions().filter((o) => opts[o.key]).map((o) => optionTitle(o).toLowerCase());
  const [, label, color] = accentInfo(state.accent);
  const brief = $("brief").value.trim();
  const rows = [
    ["Nom", $("name").value.trim()],
    [serverMode() ? "Dépôt" : "Dossier", code(serverMode() ? `${state.env?.server?.org}/${state.check?.slug ?? ""}` : state.check?.dest ?? "")],
    ["Modèle", state.templates.find((t) => t.id === state.template)?.title ?? state.template],
    ["Accroche", tagline() || h("span", { class: "muted" }, "texte par défaut")],
    ["Description", brief ? h("div", { class: "fs-md fs-md-sm" }, markdown(brief)) : h("span", { class: "muted" }, "aucune (documents seuls)")],
    ["Documents", state.docs.length ? state.docs.map((d) => d.source).join(", ") : h("span", { class: "muted" }, "aucun")],
    ["Bandeau", h("span", {}, h("span", { class: "sw", style: { "--sw": color } }), label)],
    ["Docker", code(dockerName())],
    ["Ensuite", chosen.length ? chosen.join(", ") : h("span", { class: "muted" }, "génération des fichiers seulement")],
  ];
  $("recap").replaceChildren(...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}

function lockForm(locked) {
  for (const el of $("wizard").querySelectorAll(".panel input, .panel textarea, #accents button, #brief-write, #brief-show")) el.disabled = locked;
}

async function create() {
  showError("");
  state.creating = true;
  lockForm(true);
  renderSteps();
  renderFooter();
  try {
    state.job = await api("/api/create", {
      method: "POST",
      body: {
        name: $("name").value,
        folder: state.check?.dest ?? $("parent").value,
        description: typedTagline(),
        brief: $("brief").value,
        template: state.template,
        accent: state.accent,
        docker_prefix: dockerPrefix(),
        options: effectiveOptions(),
        documents: state.docs.filter((d) => !d.pending).map((d) => d.id),
      },
    });
  } catch (err) {
    state.creating = false;
    lockForm(false);
    renderOptions();
    renderSteps();
    renderFooter();
    showError(err.message);
    return;
  }
  if (state.check?.dest) store.set("studio-parent", splitFolder(state.check.dest));
  state.runView = new RunView();
  $("recap").hidden = true;
  $("run").hidden = false;
  $("run").replaceChildren(state.runView.el, h("div", { class: "result", id: "result", hidden: true }));
  renderJob();
  renderStageTitle();
  pollTasks();
  pollJob();
}

async function pollJob(id = state.job?.id) {
  if (!id || state.job?.id !== id) return; // l'assistant est passé à une autre application : le sablier suit celle-ci
  try {
    const job = await api(`/api/jobs/${id}`);
    if (state.job?.id !== id) return;
    state.job = { ...job, cancelling: state.job.cancelling };
  } catch (err) {
    toast(`Suivi momentanément interrompu : ${err.message}`, true);
  }
  renderJob();
  if (state.job.status === "running") {
    setTimeout(() => pollJob(id), 700);
    return;
  }
  state.creating = false;
  renderSteps();
  renderFooter();
  renderStageTitle();
  await refreshApps();
  renderResult();
  const message = {
    ok: "Application créée.",
    warn: "Application créée, avec des points à vérifier.",
    fail: "La création a échoué.",
    cancelled: "Génération interrompue : ce qui avait été construit est supprimé.",
  };
  toast(message[state.job.status], state.job.status === "fail");
}

function renderJob() {
  state.runView?.update(state.job);
  if (state.job?.app) renderWsTitle();
}

function renderResult() {
  const job = state.job;
  const box = $("result");
  if (!box) return;
  box.hidden = false;
  box.className = `result ${job.status}`;
  if (job.status === "cancelled") {
    box.replaceChildren(
      h("h3", {}, "Génération interrompue"),
      h("p", {}, job.error || "Ce qui avait été construit est supprimé."),
      diagnosticBlock(job),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: retry }, "← Reprendre la saisie et relancer")),
    );
    return;
  }
  if (job.status === "fail" || !job.app) {
    box.replaceChildren(
      h("h3", {}, "La création a échoué"),
      h("p", {}, job.error || "Voir le journal ci-dessus."),
      diagnosticBlock(job),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: retry }, "← Corriger et réessayer")),
    );
    return;
  }
  const app = state.apps.find((a) => a.id === job.app.id) ?? job.app;
  const issues = job.steps.filter((s) => s.status === "warn" || s.status === "fail");
  setChildren(
    box,
    h("h3", {}, job.status === "ok" ? `« ${app.name} » est prête` : `« ${app.name} » est créée, avec des points à vérifier`),
    serverMode() ? null : h("p", {}, "Dossier : ", code(app.path)),
    issues.length ? h("ul", {}, issues.map((s) => h("li", {}, `${s.label} : ${s.detail}`))) : null,
    diagnosticBlock(job),
    job.deployed
      ? h("p", {}, h("span", { class: "deployed" }, "En ligne : "), " ", h("a", { href: job.deployed, target: "_blank", rel: "noopener" }, job.deployed))
      : null,
    h("div", { class: "btns" }, h("a", { class: "btn main", href: `#/app/${app.id}` }, "Ouvrir la fiche de l'application →")),
    appActions(app),
    nextStepHint(
      job.steps.some((s) => s.key === "sources") || Boolean($("brief").value.trim()),
      job.steps.some((s) => s.key === "develop" && (s.status === "ok" || s.status === "warn")),
    ),
  );
}

function nextStepHint(analyze, built = false) {
  if (built)
    return h(
      "p",
      { class: "muted" },
      "L'agent Développeur a construit l'application. Pour la faire évoluer, ajoutez une demande (ajout, correction, amélioration…) dans l'onglet Description de sa fiche.",
    );
  return analyze
    ? h(
        "p",
        { class: "muted" },
        "Étape suivante : ouvrez le dossier dans Claude Code et lancez ",
        code("/app-harness:analyze"),
        " ; l'agent lit la description (",
        code(".harness/specs/besoin.md"),
        ", avec son historique) et les documents, puis propose exigences, questions et découpage.",
      )
    : h("p", { class: "muted" }, "Étape suivante : ouvrez le dossier dans Claude Code et lancez ", code("/app-harness:spec"), " pour décrire votre première fonctionnalité.");
}

function retry() {
  state.job = null;
  state.runView = null;
  $("run").hidden = true;
  $("recap").hidden = false;
  lockForm(false);
  renderOptions();
  goTo(0);
  checkName();
}

function reset() {
  state.job = null;
  state.runView = null;
  state.check = null;
  state.maxStep = 0;
  for (const id of ["name", "desc", "brief", "parent"]) $(id).value = "";
  state.folderManual = false;
  $("desc-count").textContent = "0";
  $("brief-count").textContent = "0";
  state.docs = [];
  renderDocs();
  $("run").hidden = true;
  $("recap").hidden = false;
  lockForm(false);
  renderOptions();
  renderCheck();
  renderPreview();
  renderWsTitle();
  goTo(0);
}

$("wizard").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.creating && state.job?.status !== "running") return;
  if (state.step === 3) {
    if (state.job?.status === "running") {
      toast(`« ${state.job.name} » continue en arrière-plan : suivez-la dans le sablier.`);
      state.creating = false;
      reset();
      renderSteps();
      renderFooter();
      renderStageTitle();
      return;
    }
    if (state.job) reset();
    else create();
    return;
  }
  if (state.step === 0) {
    if (state.docs.some((d) => d.pending)) {
      showError("Lecture des documents en cours : patientez un instant.");
      return;
    }
    const check = await checkName();
    if (!check?.ok) {
      showError(check?.message ?? "Donnez un nom à l'application.");
      $(check?.field === "parent" ? "parent" : "name").focus();
      return;
    }
  }
  if (state.step === 2 && !renderDocker()) {
    showError("Préfixe Docker invalide : lettres minuscules, chiffres et tirets, 20 caractères au maximum.");
    $("docker-prefix").focus();
    return;
  }
  goTo(state.step + 1);
});

$("wizard").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    $("wizard").requestSubmit();
  }
});
$("back").addEventListener("click", () => goTo(Math.max(0, state.step - 1)));
$("name").addEventListener("input", () => {
  state.maxStep = 0;
  // nouveau nom : le nom technique et le dossier sont recalculés (dans le dossier de base choisi)
  if (state.folderManual) state.folderBase = splitFolder($("parent").value) || state.folderBase;
  state.folderManual = false;
  renderSteps();
  renderPreview();
  renderWsTitle();
  runCheck();
});
$("parent").addEventListener("input", () => {
  state.maxStep = 0;
  state.folderManual = true;
  renderSteps();
  runCheck();
});
$("desc").addEventListener("input", () => {
  delete $("desc").dataset.auto; // retouchée à la main : c'est l'accroche voulue
  $("desc-count").textContent = String($("desc").value.length);
  renderPreview();
});
$("brief").addEventListener("input", () => {
  $("brief-count").textContent = $("brief").value.length.toLocaleString("fr-CH");
  renderPreview();
});
mdToggle($("brief"), $("brief-preview"), $("brief-write"), $("brief-show"));

/* ---------- accueil : l'idée s'écrit directement, puis l'assistant s'ouvre avec la description remplie ---------- */

function startFromIdea(text, name = "") {
  if (text.trim() && !state.job) {
    $("brief").value = text.trim();
    $("brief").dispatchEvent(new Event("input"));
    if (name && !$("name").value.trim()) {
      $("name").value = name;
      $("name").dispatchEvent(new Event("input"));
    }
  }
  location.hash = "#/nouvelle";
}
$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  startFromIdea($("ask-text").value, $("ask-text").dataset.name);
  $("ask-text").value = "";
  delete $("ask-text").dataset.name;
});
$("ask-text").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) $("ask").requestSubmit();
});
for (const idea of document.querySelectorAll(".fs-idea")) {
  idea.addEventListener("click", () => {
    $("ask-text").value = idea.dataset.idea;
    $("ask-text").dataset.name = idea.dataset.name;
    $("ask-text").focus();
    $("ask-text").setSelectionRange($("ask-text").value.length, $("ask-text").value.length);
  });
}
$("ask-text").addEventListener("input", () => delete $("ask-text").dataset.name);

function renderGreeting() {
  const now = new Date();
  const hour = now.getHours();
  const first = (state.env?.user?.name ?? "").trim().split(/\s+/)[0];
  $("home-title").textContent = `${hour >= 18 || hour < 5 ? "Bonsoir" : "Bonjour"}${first ? ` ${first}` : ""}`;
  const day = now.toLocaleDateString("fr-CH", { weekday: "long", day: "numeric", month: "long" });
  $("home-date").textContent = day.charAt(0).toUpperCase() + day.slice(1);
}

/* ---------- applications : actions ---------- */

function actionButton(label, busyLabel, onRun, attrs = {}) {
  return h(
    "button",
    {
      class: "btn",
      type: "button",
      ...attrs,
      onclick: async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        button.textContent = busyLabel;
        try {
          await onRun();
        } catch (err) {
          toast(err.message, true);
        } finally {
          button.disabled = false;
          button.textContent = label;
        }
      },
    },
    label,
  );
}

function appActions(app) {
  const missing = app.exists === false;
  const post = (action, body = {}) => api(`/api/apps/${app.id}/${action}`, { method: "POST", body });
  const command = `cd "${app.path}"\nuv run uvicorn ${app.package}.main:app --reload`;
  const launch = app.url
    ? [
        h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, "Ouvrir l'application ↗"),
        actionButton("■ Arrêter", "Arrêt…", async () => {
          await post("stop");
          toast(`« ${app.name} » est arrêtée.`);
          await refreshApps();
        }),
      ]
    : actionButton(
        "▶ Lancer",
        "Démarrage…",
        async () => {
          const { url } = await post("run");
          toast(`« ${app.name} » tourne sur ${url}`);
          window.open(url, "_blank", "noopener");
          await refreshApps();
        },
        { class: "btn main", disabled: missing },
      );
  if (serverMode() && app.can_manage === false) {
    const open = app.url ? h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, "Ouvrir l'application ↗") : null;
    return h("div", { class: "btns" }, open, ...serverLinks(app));
  }
  if (serverMode()) return h("div", { class: "btns" }, launch, ...serverLinks(app));
  return h(
    "div",
    { class: "btns" },
    launch,
    actionButton("Dossier", "Ouverture…", () => post("open", { target: "folder" }), { disabled: missing }),
    state.env?.tools.vscode.ok ? actionButton("VS Code", "Ouverture…", () => post("open", { target: "code" }), { disabled: missing }) : null,
    copyButton("Copier la commande", command, "Commande de lancement copiée."),
  );
}

function copyButton(label, text, done) {
  return h(
    "button",
    {
      class: "btn",
      type: "button",
      title: text,
      onclick: async () => {
        try {
          await navigator.clipboard.writeText(text);
          toast(done);
        } catch {
          toast("Copie impossible : le texte est affiché dans l'infobulle du bouton.", true);
        }
      },
    },
    label,
  );
}

function serverLinks(app) {
  if (!app.repo) return [];
  return [
    h("a", { class: "btn", href: app.repo, target: "_blank", rel: "noopener" }, "Dépôt ↗"),
    copyButton("Copier git clone", `git clone ${app.clone}`, "Commande git clone copiée."),
    app.azure_repo ? h("a", { class: "btn", href: app.azure_repo, target: "_blank", rel: "noopener" }, "Azure DevOps ↗") : null,
    app.azure_pipeline ? h("a", { class: "btn", href: app.azure_pipeline, target: "_blank", rel: "noopener" }, "Pipeline ↗") : null,
    app.kube_url ? h("a", { class: "btn", href: app.kube_url, target: "_blank", rel: "noopener", title: `Espace de noms ${app.kube_namespace}` }, "Kubernetes ↗") : null,
  ];
}

function forgetButton(app) {
  return h(
    "button",
    {
      class: "btn danger",
      type: "button",
      title: "Retire l'application de la liste (le dossier et le dépôt sont conservés)",
      onclick: async (event) => {
        const button = event.currentTarget;
        if (!button.hasAttribute("data-armed")) {
          button.setAttribute("data-armed", "");
          button.textContent = "Confirmer le retrait ?";
          setTimeout(() => {
            button.removeAttribute("data-armed");
            button.textContent = "Retirer de la liste";
          }, 3500);
          return;
        }
        try {
          await api(`/api/apps/${app.id}/forget`, { method: "POST", body: {} });
          toast(`« ${app.name} » retirée de la liste (dossier conservé).`);
          location.hash = "#/apps";
          await refreshApps();
        } catch (err) {
          toast(err.message, true);
        }
      },
    },
    "Retirer de la liste",
  );
}

const PURGE_MARKS = { todo: "•", ok: "✓", fail: "✗", skip: "–", manual: "↗" };

function purgeList(items) {
  return h("ul", { class: "fs-purge" }, items.map((i) =>
    h("li", { class: `fs-purge-${i.status}` }, h("span", { "aria-hidden": "true" }, PURGE_MARKS[i.status] || "•"), " ", i.label, i.detail ? h("small", {}, ` : ${i.detail}`) : null)));
}

/* Suppression définitive : liste de ce qui part, nom à retaper, puis bilan étape par étape. */
async function openDeleteDialog(app, { after } = {}) {
  let plan;
  try {
    plan = (await api(`/api/apps/${app.id}/delete`, { method: "POST", body: { dry_run: true } })).items;
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const input = h("input", { id: "purge-name", type: "text", autocomplete: "off", spellcheck: "false" });
  const go = h("button", { class: "btn danger", type: "submit", disabled: true }, "Supprimer définitivement");
  const body = h("div", { class: "fs-purge-body" },
    h("p", {}, "Sont supprimés :"),
    purgeList(plan.filter((i) => i.status === "todo")),
    plan.some((i) => i.status === "skip")
      ? [h("p", {}, "Conservés :"), purgeList(plan.filter((i) => i.status === "skip"))]
      : null,
    plan.some((i) => i.status === "manual")
      ? [h("p", {}, "Restent à supprimer à la main (services externes) :"), purgeList(plan.filter((i) => i.status === "manual"))]
      : null,
    h("p", { class: "fs-purge-warn" }, "Irréversible : le code, l'historique git et les données de l'application sont perdus."),
    h("label", { for: "purge-name" }, "Pour confirmer, tapez le nom de l'application : ", h("strong", {}, app.name)),
    input,
  );
  const cancel = h("button", { class: "btn", type: "button", onclick: () => dialog.close() }, "Annuler");
  const form = h("form", { method: "dialog", class: "fs-purge-form" },
    h("h2", { class: "h3", id: "purge-title" }, `Supprimer « ${app.name} »`), body, h("div", { class: "btns" }, cancel, go));
  const dialog = h("dialog", { class: "fs-purge-dialog", "aria-labelledby": "purge-title" }, form);
  input.addEventListener("input", () => { go.disabled = input.value.trim() !== app.name; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (go.disabled) return;
    go.disabled = true;
    input.disabled = true;
    go.textContent = "Suppression…";
    try {
      const res = await api(`/api/apps/${app.id}/delete`, { method: "POST", body: { confirm: input.value.trim() } });
      body.replaceChildren(h("p", {}, res.ok ? "Application supprimée :" : "Suppression incomplète :"), purgeList(res.items));
      go.remove();
      cancel.textContent = "Fermer";
      toast(res.ok ? `« ${app.name} » supprimée.` : `« ${app.name} » : suppression incomplète, voir le détail.`, !res.ok);
      if (res.ok) dialog.addEventListener("close", () => (after ? after() : (location.hash = "#/apps")));
      await refreshApps();
    } catch (err) {
      toast(err.message, true);
      go.disabled = false;
      input.disabled = false;
      go.textContent = "Supprimer définitivement";
    }
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  input.focus();
}

function deleteButton(app) {
  return h("button", { class: "btn danger", type: "button", onclick: () => openDeleteDialog(app) }, "Supprimer l'application…");
}

/* ---------- applications : cartes et liste ---------- */

const taskFor = (app) => state.tasks.find((t) => t.status === "running" && t.app?.id === app.id);
const isMine = (app) => serverMode() && app.owner && app.owner === state.env?.user?.login;
const appStatus = (app) => (taskFor(app) ? "run" : app.url ? "on" : "off");
const STATUS_TEXT = { run: "En cours", on: "En ligne", off: "Arrêtée" };

function appCard(app) {
  const task = taskFor(app);
  const status = appStatus(app);
  const owner = isMine(app) ? "vous" : app.owner_name;
  return h(
    "article",
    { class: app.exists === false ? "fs-app missing" : "fs-app", "data-accent": app.accent },
    h("div", { class: "fs-app-band" }, h("span", { class: "fs-app-badge", "aria-hidden": "true" }, initials(app.name))),
    h(
      "div",
      { class: "fs-app-body" },
      h("h3", {}, h("a", { href: `#/app/${app.id}` }, app.name), pill(status, STATUS_TEXT[status])),
      h("p", { class: "fs-app-tag" }, app.description || ""),
      h(
        "p",
        { class: "fs-app-meta" },
        `Créée le ${formatDate(app.created)}${owner ? ` par ${owner}` : ""}`,
        app.brief_versions ? ` · description v${app.brief_versions}` : "",
      ),
      app.exists === false ? h("p", { class: "form-error" }, "Dossier introuvable (déplacé ou supprimé).") : null,
    ),
    h(
      "div",
      { class: "fs-app-foot" },
      task
        ? h("button", { class: "btn", type: "button", onclick: () => openTasks(task.id) }, "Voir le journal des agents")
        : app.url
          ? h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, "Ouvrir ↗")
          : null,
      h("a", { class: "btn", href: `#/app/${app.id}` }, "Fiche →"),
    ),
  );
}

const FILTERS = [
  ["all", "Toutes", () => true],
  ["mine", "Les miennes", (a) => isMine(a)],
  ["on", "En ligne", (a) => appStatus(a) === "on"],
  ["off", "Arrêtées", (a) => appStatus(a) === "off"],
  ["run", "En cours", (a) => appStatus(a) === "run"],
];

function renderApps() {
  $("apps-count").textContent = String(state.apps.length);
  const filters = FILTERS.filter(([key]) => key !== "mine" || serverMode());
  $("apps-filter").replaceChildren(
    ...filters.map(([key, label, test]) =>
      h(
        "button",
        {
          type: "button",
          "aria-pressed": String(state.filter === key),
          onclick: () => {
            state.filter = key;
            renderApps();
          },
        },
        label,
        h("span", { class: "n" }, state.apps.filter(test).length),
      ),
    ),
  );
  const test = (filters.find(([key]) => key === state.filter) ?? filters[0])[2];
  const q = state.search.trim().toLowerCase();
  const list = state.apps.filter((a) => test(a) && (!q || `${a.name} ${a.description}`.toLowerCase().includes(q)));
  const empty = (text) => h("div", { class: "fs-empty" }, text, " ", h("a", { href: "#/nouvelle" }, "Créer une application"));
  $("apps").replaceChildren(...(list.length ? list.map(appCard) : [empty(state.apps.length ? "Aucune application ne correspond." : "Aucune application pour l'instant.")]));
  $("recent").replaceChildren(...(state.apps.length ? state.apps.slice(0, 3).map(appCard) : [empty("Aucune application pour l'instant : la première se crée en quelques minutes.")]));
  state.appsKey = runningKey();
}

async function refreshApps() {
  try {
    state.apps = await api("/api/apps");
    state.appsLoaded = true;
  } catch (err) {
    toast(`Liste des applications indisponible : ${err.message}`, true);
  }
  renderApps();
  renderFigs();
  if (state.job && state.job.status !== "running") renderResult();
  if (state.route.name === "app") renderAppView();
}

$("refresh").addEventListener("click", async () => {
  await loadEnv(); // le mode (poste ou serveur) décide des boutons des cartes
  await refreshApps();
  toast("Informations actualisées.");
});
$("apps-search").addEventListener("input", (e) => {
  state.search = e.target.value;
  renderApps();
});

/* ---------- fiche d'une application (atelier) ---------- */

const APP_TABS = [
  ["apercu", "Vue d'ensemble", "◎"],
  ["description", "Description", "✎"],
  ["journal", "Journal des agents", "≡"],
];

function renderAppView() {
  clearTimeout(state.appTimer);
  const id = state.route.arg;
  const app = state.apps.find((a) => a.id === id);
  const body = $("app-body");
  if (!app) {
    $("ws-title").textContent = state.appsLoaded ? "Application introuvable" : "Chargement…";
    $("app-title").textContent = state.appsLoaded ? "Application introuvable" : "Chargement…";
    $("app-lead").textContent = "";
    $("app-tabs").replaceChildren();
    $("ws-tools").replaceChildren();
    body.replaceChildren(state.appsLoaded ? h("p", {}, "Elle a peut-être été retirée de la liste. ", h("a", { href: "#/apps" }, "Voir les applications")) : "");
    return;
  }
  const task = taskFor(app);
  const status = appStatus(app);
  $("ws-title").textContent = app.name;
  $("ws-dot").dataset.accent = app.accent;
  $("ws-dot").textContent = initials(app.name);
  $("ws-tools").replaceChildren(pill(status, STATUS_TEXT[status]), app.url ? h("a", { class: "btn", href: app.url, target: "_blank", rel: "noopener" }, "Ouvrir ↗") : "");
  $("app-rail-title").textContent = app.name;
  $("app-tabs").replaceChildren(
    ...APP_TABS.map(([key, label, ico]) =>
      h(
        "li",
        {},
        h(
          "button",
          {
            type: "button",
            "aria-current": state.appTab === key ? "step" : null,
            onclick: () => {
              state.appTab = key;
              renderAppView();
            },
          },
          h("span", { class: "n", "aria-hidden": "true" }, key === "journal" && task ? hourglass() : ico),
          h("span", { class: "t" }, label, key === "description" && app.brief_versions ? h("small", {}, `${app.brief_versions} version${app.brief_versions > 1 ? "s" : ""}`) : null),
        ),
      ),
    ),
  );
  $("app-title").textContent = APP_TABS.find(([k]) => k === state.appTab)[1];
  $("app-lead").textContent = `Créée le ${formatDate(app.created)}${app.owner_name ? ` par ${isMine(app) ? "vous" : app.owner_name}` : ""} · modèle ${state.templates.find((t) => t.id === app.template)?.title ?? app.template}`;
  renderAppPreview(app);
  if (state.appTab === "description") renderAppBrief(app, body);
  else if (state.appTab === "journal") renderAppJournal(app, body);
  else renderAppOverview(app, body, task);
}

function renderAppPreview(app) {
  $("pv-name").textContent = app.name;
  $("pv-desc").textContent = app.description || "";
  $("preview").dataset.accent = app.accent;
  const facts = [
    [serverMode() ? "Dépôt" : "Dossier", serverMode() ? (app.repo ? h("a", { href: app.repo, target: "_blank", rel: "noopener" }, `${state.env.server.org}/${app.slug}`) : "—") : code(app.path)],
    ["Package", code(app.package)],
    ["Bandeau", accentInfo(app.accent)[1]],
    ["Description", app.brief_versions ? `version ${app.brief_versions}` : h("span", { class: "muted" }, "aucune")],
    ["En ligne", app.url ? h("a", { href: app.url, target: "_blank", rel: "noopener" }, app.url.replace(/^https?:\/\//, "")) : h("span", { class: "muted" }, "non")],
  ];
  $("pv-facts").replaceChildren(...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}

/* Export : image(s) Docker + scripts Windows/Linux (push vers un registre, Docker Compose + .env, Kubernetes). */
async function downloadExport(href, filename) {
  const resp = await fetch(href, { headers: { "X-Studio-Token": TOKEN } });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  const url = URL.createObjectURL(await resp.blob());
  const link = h("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function exportCard(app) {
  const done = state.exports?.[app.id];
  const withImage = h("input", { type: "checkbox", id: `export-image-${app.id}` });
  withImage.checked = state.env?.export?.include_image !== false; // Réglages > Export et déploiement
  const result = done
    ? h(
        "div",
        { class: "fs-export-done" },
        h("p", {}, "✓ Export prêt", done.size ? ` (${bytesText(done.size)})` : "", " : ", code(done.folder)),
        done.notes?.length ? h("p", { class: "muted" }, done.notes.join(" ")) : null,
        h(
          "div",
          { class: "btns" },
          done.download
            ? actionButton("Télécharger le .zip", "Téléchargement…", () => downloadExport(done.download, done.archive.split(/[\\/]/).pop()))
            : null,
          serverMode() ? null : actionButton("Ouvrir le dossier", "Ouverture…", () => api(`/api/apps/${app.id}/open`, { method: "POST", body: { target: "export", folder: done.folder } })),
          copyButton("Copier le chemin", done.folder, "Chemin de l'export copié."),
        ),
      )
    : null;
  return h(
    "div",
    { class: "fs-card fs-stack" },
    h("h2", { class: "h3" }, "Exporter pour déployer ailleurs"),
    h(
      "p",
      { class: "muted" },
      "Image Docker et scripts Windows (.ps1) et Linux (.sh) : pousser l'image vers un registre, déployer avec Docker Compose (docker-compose.yml + .env) ou sur Kubernetes (kubectl). Le mot de passe administrateur est à choisir dans .env.",
    ),
    h("label", { class: "fs-check", for: withImage.id }, withImage, " Inclure l'image (fichier .tar, plusieurs centaines de Mo)"),
    h(
      "div",
      { class: "btns" },
      actionButton("⇪ Exporter l'image et les scripts", "Export en cours…", async () => {
        const data = await api(`/api/apps/${app.id}/export`, { method: "POST", body: { include_image: withImage.checked } });
        state.exports = { ...(state.exports ?? {}), [app.id]: data };
        toast("Export prêt.");
        renderAppView();
      }),
    ),
    result,
  );
}

function renderAppOverview(app, body, task) {
  const manage = !(serverMode() && app.can_manage === false);
  setChildren(
    body,
    task
      ? h(
          "div",
          { class: "fs-banner" },
          hourglass(),
          h("div", {}, h("b", {}, "Création en cours"), h("span", { class: "muted" }, ` · ${task.percent} %`)),
          h("button", { class: "btn", type: "button", onclick: () => { state.appTab = "journal"; renderAppView(); } }, "Voir le journal des agents"),
        )
      : null,
    h(
      "div",
      { class: "fs-card fs-stack" },
      app.description ? h("p", { class: "fs-tagline" }, app.description) : null,
      appActions(app),
      app.deployed && app.deployed !== app.url ? h("p", {}, h("span", { class: "deployed" }, "Déployée : "), h("a", { href: app.deployed, target: "_blank", rel: "noopener" }, app.deployed)) : null,
      app.published ? h("p", { class: "published" }, "Publiée dans JFrog : ", code(app.published)) : null,
      app.exists === false ? h("p", { class: "form-error" }, "Dossier introuvable (déplacé ou supprimé).") : null,
    ),
    h(
      "div",
      { class: "fs-card fs-stack" },
      h("h2", { class: "h3" }, "Description"),
      app.brief
        ? h("div", { class: "fs-md fs-md-clip" }, markdown(app.brief))
        : h("p", { class: "muted" }, "Pas encore de description : décrivez ce que l'application doit faire."),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: () => { state.appTab = "description"; renderAppView(); } }, app.brief ? "Lire, compléter et voir l'historique" : "Écrire la description")),
    ),
    serverMode() ? null : h("div", { class: "fs-card" }, nextStepHint(Boolean(app.brief), Boolean(app.agent?.ok))),
    manage && app.exists !== false && !task ? exportCard(app) : null,
    manage
      ? h("div", { class: "fs-danger" },
          h("p", {}, "« Retirer de la liste » garde le dossier et le dépôt. « Supprimer » efface aussi le code, git, les conteneurs et les données."),
          h("div", { class: "btns" }, forgetButton(app), deleteButton(app)))
      : null,
  );
}

const KIND_HINTS = {
  ajout: "Ajouter … (fonction, donnée, rôle, écran) et les règles associées.",
  suppression: "Retirer … et ce qui devient inutile.",
  correction: "Corriger : … au lieu de …",
  amelioration: "Améliorer … : plus simple, plus rapide, plus clair…",
  revision: "Texte complet qui remplace la base et intègre les demandes précédentes.",
};

async function renderAppBrief(app, body) {
  const manage = !(serverMode() && app.can_manage === false);
  const first = !app.brief_versions;
  const kinds = first ? ["revision"] : ["ajout", "suppression", "correction", "amelioration", "revision"];
  let kind = kinds[0];
  const textarea = h("textarea", { id: "app-brief", rows: 8, maxlength: 12000, spellcheck: "true", "aria-label": "Texte de la demande (Markdown)" });
  const preview = h("div", { class: "fs-md", hidden: true });
  const writeBtn = h("button", { type: "button", "aria-pressed": "true" }, "Écrire");
  const showBtn = h("button", { type: "button", "aria-pressed": "false" }, "Aperçu");
  const count = h("span", {}, "0");
  const hint = h("span", {});
  const save = h("button", { class: "btn main", type: "button", disabled: true }, "Enregistrer");
  const kindButtons = kinds.map((k) =>
    h("button", { type: "button", "aria-pressed": String(k === kind), onclick: () => setKind(k) }, first ? "Version d'origine" : KIND_LABELS[k]),
  );
  const refresh = () => {
    count.textContent = textarea.value.length.toLocaleString("fr-CH");
    save.disabled = !textarea.value.trim() || (kind === "revision" && textarea.value.trim() === (app.brief || "").trim());
  };
  const setKind = (k, text) => {
    const wasRevision = kind === "revision";
    kind = k;
    kindButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(kinds[i] === k)));
    hint.textContent = first ? "La première description de l'application." : KIND_HINTS[k];
    if (text !== undefined) textarea.value = text;
    else if (k === "revision" && !textarea.value.trim()) textarea.value = app.brief || "";
    else if (wasRevision && k !== "revision" && textarea.value.trim() === (app.brief || "").trim()) textarea.value = "";
    textarea.placeholder = first ? "Je veux une application qui permet de…" : KIND_HINTS[k];
    save.textContent = k === "revision" && !first ? "Enregistrer la révision" : first ? "Enregistrer la description" : "Ajouter la demande";
    refresh();
  };
  textarea.addEventListener("input", refresh);
  const showMode = mdToggle(textarea, preview, writeBtn, showBtn);
  // Documents de référence du Rédacteur : sources de l'application et documents joints pour l'occasion.
  const refs = [];
  const useSources = h("input", { type: "checkbox", id: "brief-use-sources", checked: true });
  const sourcesLabel = h("label", { class: "fs-ref-app", for: "brief-use-sources", hidden: true }, useSources, h("span", {}, ""));
  const refList = h("span", { class: "fs-ref-list" });
  const fileInput = h("input", { type: "file", multiple: true, hidden: true, "aria-label": "Joindre un document de référence" });
  const drawRefs = () =>
    refList.replaceChildren(
      ...refs.map((r) =>
        h(
          "span",
          { class: "fs-ref" },
          r.pending ? hourglass() : null,
          r.source,
          r.pending
            ? null
            : h("button", { type: "button", class: "round", "aria-label": `Retirer ${r.source}`, onclick: () => { refs.splice(refs.indexOf(r), 1); drawRefs(); api(`/api/uploads/${r.id}/remove`, { method: "POST", body: {} }).catch(() => {}); } }, "✕"),
        ),
      ),
    );
  fileInput.addEventListener("change", async () => {
    for (const file of [...fileInput.files]) {
      const r = { id: "", source: file.name, pending: true };
      refs.push(r);
      drawRefs();
      try {
        Object.assign(r, await postUpload(file), { pending: false });
      } catch (err) {
        refs.splice(refs.indexOf(r), 1);
        toast(`« ${file.name} » : ${err.message}`, true);
      }
      drawRefs();
    }
    fileInput.value = "";
  });
  const refsBox = h(
    "div",
    { class: "fs-refs" },
    h("span", { class: "muted" }, "Contexte du Rédacteur :"),
    sourcesLabel,
    refList,
    fileInput,
    h("button", { class: "btn fs-btn-sm", type: "button", onclick: () => fileInput.click(), title: "Spécification, cahier des charges, compte rendu… (PDF, Word, Excel, PowerPoint, texte)" }, "＋ Joindre un document"),
  );
  const assist = assistBox({
    task: () => (kind === "revision" ? "rediger" : "demande"), // texte complet ou demande seule
    label: "Reformuler avec l'agent Rédacteur",
    getText: () => textarea.value,
    getContext: () => (kind === "revision" ? "" : app.brief || ""),
    getDocuments: () => ({
      documents: refs.filter((r) => !r.pending).map((r) => r.id),
      ...(useSources.checked && !sourcesLabel.hidden ? { app: app.id } : {}),
    }),
    onUse: (text, suggested) => setKind(kind !== "revision" && suggested && kinds.includes(suggested) ? suggested : kind, text),
  });
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      const result = await api(`/api/apps/${app.id}/brief`, { method: "POST", body: { kind, text: textarea.value } });
      toast(result.changed ? `Version ${result.version} enregistrée${result.pushed ? " et poussée dans le dépôt" : ""}.` : "Aucun changement.");
      await refreshApps();
    } catch (err) {
      toast(err.message, true);
      refresh();
    }
  });
  const historyBox = h("div", { class: "fs-history" }, h("p", { class: "muted" }, "Chargement de l'historique…"));
  const currentBox = h("div", { class: "fs-card fs-md" }, app.brief ? markdown(app.brief) : h("p", { class: "muted" }, "Pas de description."));
  setChildren(
    body,
    h("h2", { class: "fs-h2" }, "Description adaptée"),
    h("p", { class: "hint" }, "Texte de base puis demandes d'évolution, dans l'ordre : c'est ce que lisent les agents (", code(".harness/specs/besoin.md"), ")."),
    currentBox,
    manage
      ? h(
          "div",
          { class: "fs-card fs-stack" },
          h(
            "div",
            { class: "fs-md-head" },
            h("label", { for: "app-brief" }, first ? "Décrire l'application" : "Nouvelle demande"),
            h("div", { class: "fs-seg fs-seg-sm", role: "group", "aria-label": "Mode d'édition" }, writeBtn, showBtn),
          ),
          h("div", { class: "fs-seg fs-seg-sm fs-kinds", role: "group", "aria-label": "Type de demande" }, ...kindButtons),
          textarea,
          preview,
          refsBox,
          assist.panel,
          h("p", { class: "hint" }, hint, " Markdown accepté. ", count, " / 12 000"),
          h("div", { class: "btns" }, save, assist.button),
        )
      : null,
    h("h2", { class: "fs-h2" }, "Historique"),
    historyBox,
  );
  setKind(kind);
  try {
    const data = await api(`/api/apps/${app.id}/brief`);
    if (state.route.arg !== app.id || state.appTab !== "description") return;
    const { history } = data;
    if (data.sources?.length) {
      sourcesLabel.hidden = false;
      sourcesLabel.lastChild.textContent = ` documents de l'application (${data.sources.length})`;
      sourcesLabel.title = data.sources.join(", ");
    }
    historyBox.replaceChildren(
      ...(history.length
        ? history.map((entry, index) => {
            const base = entry.kind === "origine" || entry.kind === "revision";
            return h(
              "details",
              { class: `fs-version${base ? " fs-version-base" : ""}`, open: index === 0 ? true : null },
              h(
                "summary",
                {},
                h("b", {}, `Version ${entry.version}`),
                h("span", { class: `fs-pill fs-kind-${entry.kind}` }, KIND_LABELS[entry.kind] || entry.kind),
                data.built ? h("span", { class: `fs-pill${entry.built ? " on" : ""}` }, entry.built ? "intégrée" : "à intégrer") : null,
                h("span", { class: "muted" }, ` ${formatDate(entry.at, true)}${entry.author ? ` · ${entry.author}` : ""}`),
              ),
              h("div", { class: "fs-md" }, markdown(entry.text)),
              manage && base && !first
                ? h(
                    "div",
                    { class: "btns" },
                    h(
                      "button",
                      {
                        class: "btn",
                        type: "button",
                        onclick: () => {
                          setKind("revision", entry.text);
                          showMode(false);
                          textarea.scrollIntoView({ behavior: "smooth", block: "center" });
                          toast(`Texte de la version ${entry.version} repris en révision complète : relisez puis enregistrez.`);
                        },
                      },
                      "Repartir de ce texte",
                    ),
                  )
                : null,
            );
          })
        : [h("p", { class: "muted" }, "Aucune version enregistrée pour l'instant.")]),
    );
  } catch (err) {
    historyBox.replaceChildren(h("p", { class: "form-error" }, err.message));
  }
}

async function renderAppJournal(app, body) {
  if (!app.job) {
    body.replaceChildren(h("div", { class: "fs-card" }, h("p", { class: "muted" }, "Pas de journal : cette application a été créée avant le suivi des agents.")));
    return;
  }
  const view = new RunView();
  body.replaceChildren(h("div", { class: "fs-card" }, view.el));
  const tick = async () => {
    let job;
    try {
      job = await api(`/api/jobs/${app.job}`);
    } catch (err) {
      body.replaceChildren(
        h("div", { class: "fs-card" }, h("p", { class: "muted" }, err.status === 404 ? "Le journal de création n'est plus disponible : le Studio a redémarré depuis la création (les journaux restent une heure en mémoire)." : err.message)),
      );
      return;
    }
    if (state.route.name !== "app" || state.route.arg !== app.id || state.appTab !== "journal") return;
    view.update(job);
    if (job.status === "running") state.appTimer = setTimeout(tick, 900);
  };
  tick();
}

/* ---------- tâches en cours : sablier et tiroir des journaux ---------- */

const runningTasks = () => state.tasks.filter((t) => t.status === "running");
const runningKey = () => runningTasks().map((t) => t.app?.id ?? t.id).join(",");

function renderChips() {
  const running = runningTasks();
  for (const id of ["tasks-chip", "ws-chip"]) {
    const chip = $(id);
    chip.hidden = !running.length;
    if (!running.length) continue;
    const percent = Math.round(running.reduce((s, t) => s + t.percent, 0) / running.length);
    const first = running[0];
    const label = running.length === 1 ? `${first.name} · ${agentOf(first.current)[0]}` : `${running.length} tâches en cours`;
    chip.title = "Voir les journaux des agents";
    chip.setAttribute("aria-label", `${label}, ${percent} % : voir les journaux des agents`);
    chip.replaceChildren(hourglass(), h("span", { class: "fs-chip-t" }, label), h("span", { class: "fs-chip-bar" }, h("i", { style: { width: `${percent}%` } })), h("span", {}, `${percent} %`));
  }
}

async function pollTasks() {
  clearTimeout(state.taskTimer);
  const before = new Map(state.tasks.map((t) => [t.id, t.status]));
  try {
    state.tasks = await api("/api/jobs");
  } catch {
    /* réessai au prochain passage */
  }
  let finished = false;
  for (const task of state.tasks) {
    if (before.get(task.id) === "running" && task.status !== "running") {
      finished = true;
      if (task.id !== state.job?.id) {
        const text = { fail: "la création a échoué.", cancelled: "génération interrompue, tout est supprimé." }[task.status];
        toast(text ? `« ${task.name} » : ${text}` : `« ${task.name} » est prête.`, task.status === "fail");
      }
    }
  }
  renderChips();
  renderFigs();
  if (finished) refreshApps();
  else if (runningKey() !== state.appsKey) {
    renderApps();
    if (state.route.name === "app" && state.appTab !== "description") renderAppView();
  }
  if ($("tasks").open) drawTasks();
  state.taskTimer = setTimeout(pollTasks, runningTasks().length ? 1500 : 10000);
}

const drawer = { views: new Map(), timer: 0 };

async function drawTasks(focus) {
  clearTimeout(drawer.timer);
  const list = state.tasks;
  const running = runningTasks();
  $("tasks-ico").replaceChildren(running.length ? hourglass() : "✓");
  $("tasks-title").textContent = running.length ? `Tâches en cours (${running.length})` : list.length ? "Tâches récentes" : "Aucune tâche";
  const body = $("tasks-body");
  if (!list.length) {
    drawer.views.clear();
    body.replaceChildren(h("p", { class: "muted" }, "Aucune tâche en cours ni récente. Les journaux de création restent aussi dans la fiche de chaque application."));
    return;
  }
  const cards = [];
  for (const task of list) {
    let entry = drawer.views.get(task.id);
    if (!entry) {
      const view = new RunView({ compact: true });
      const head = h("h3");
      entry = { view, head, card: h("section", { class: "fs-jobcard", "data-job": task.id }, head, view.el), loaded: false };
      drawer.views.set(task.id, entry);
    }
    entry.head.replaceChildren(
      pill(
        task.status === "running" ? "run" : task.status === "fail" || task.status === "cancelled" ? "fail" : "on",
        { running: "En cours", fail: "Échec", cancelled: "Interrompue" }[task.status] ?? "Terminée",
      ),
      h("span", {}, task.name),
      task.app ? h("a", { href: `#/app/${task.app.id}`, onclick: () => $("tasks").close() }, "Fiche →") : null,
      task.status === "running"
        ? h("button", { class: "btn danger sm", type: "button", onclick: () => cancelJob(task) }, "Interrompre")
        : null,
      task.has_diagnostic && task.status !== "running"
        ? h("button", { class: "btn sm", type: "button", onclick: () => downloadDiagnostic(task) }, "Diagnostic Claude")
        : null,
    );
    cards.push(entry.card);
    if (task.status === "running" || !entry.loaded) {
      try {
        entry.view.update(await api(`/api/jobs/${task.id}`));
        entry.loaded = true;
      } catch {
        /* tâche oubliée par le serveur */
      }
    }
  }
  for (const id of [...drawer.views.keys()]) if (!list.some((t) => t.id === id)) drawer.views.delete(id);
  body.replaceChildren(...cards);
  for (const { view } of drawer.views.values()) if (view.follow) view.pre.scrollTop = view.pre.scrollHeight; // rendu hors page : défilement après insertion
  if (focus) body.querySelector(`[data-job="${focus}"]`)?.scrollIntoView({ block: "start" });
  if ($("tasks").open && running.length) drawer.timer = setTimeout(() => drawTasks(), 1200);
}

async function openTasks(focus) {
  if (!$("tasks").open) $("tasks").showModal();
  await pollTasks();
  drawTasks(focus);
}

$("tasks-chip").addEventListener("click", () => openTasks());
$("ws-chip").addEventListener("click", () => openTasks());
$("tasks-close").addEventListener("click", () => $("tasks").close());
$("tasks").addEventListener("click", (e) => {
  if (e.target === $("tasks")) $("tasks").close(); // clic sur le fond
});
$("tasks").addEventListener("close", () => {
  clearTimeout(drawer.timer);
  drawer.views.clear();
});

/* ---------- poste de travail, chiffres, personne connectée ---------- */

function renderEnv() {
  const t = state.env.tools;
  const docker = !t.docker.ok ? "Facultatif : pas de déploiement Docker" : t.docker.running ? t.docker.version : "Docker Desktop arrêté";
  const rows = [
    ["Python", "ok", t.python.version],
    ["uv", t.uv.ok ? "ok" : "ko", t.uv.ok ? t.uv.version : "À installer (docs.astral.sh/uv) : indispensable"],
    ["Git", t.git.ok ? "ok" : "warn", t.git.ok ? t.git.version : "Facultatif : dépôt non initialisé"],
    ["Docker", t.docker.ok && t.docker.running ? "ok" : "warn", docker],
    ["VS Code", t.vscode.ok ? "ok" : "warn", t.vscode.ok ? "Commande « code » disponible" : "Facultatif"],
  ].filter(([name]) => !(serverMode() && name === "VS Code"));
  if (serverMode()) rows.push(["Forgejo", "ok", `${state.env.server.forgejo} · organisation ${state.env.server.org}`]);
  const icon = { ok: "✓", warn: "!", ko: "✕" };
  $("env").replaceChildren(
    ...rows.map(([name, level, detail]) =>
      h("li", { class: level }, h("span", { class: "ico", "aria-hidden": "true" }, icon[level]), h("strong", {}, name), h("small", {}, detail)),
    ),
  );
}

function renderFigs() {
  const t = state.env?.tools;
  const ready = t ? [true, t.uv.ok, t.git.ok, t.docker.ok && t.docker.running].filter(Boolean).length : "…";
  renderGreeting();
  const online = state.apps.filter((a) => a.url).length;
  const tasks = runningTasks().length;
  const figs = [
    [state.apps.length, state.apps.length > 1 ? "applications" : "application", "c-blue", ICONS.apps, "#/apps"],
    [online, "en ligne", online ? "c-green ok" : "c-green", ICONS.online, "#/apps"],
    serverMode() ? [state.apps.filter(isMine).length, "créées par vous", "c-violet", ICONS.user, "#/apps"] : [`${ready}/4`, "outils prêts", "c-violet", ICONS.tools, "#/espace"],
    [tasks, "tâches en cours", tasks ? "c-amber run" : "c-amber", ICONS.tasks, null],
  ];
  $("figs").replaceChildren(
    ...figs.map(([value, label, kind, paths, href]) =>
      h(href ? "a" : "div", { class: `fs-kpi ${kind}`, href }, h("span", { class: "k-ico" }, icon(paths)), h("b", {}, value), h("span", {}, label)),
    ),
  );
}

const ICONS = {
  apps: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  online: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  tools: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  tasks: '<path d="M12 3v3M12 18v3M4.6 4.6l2.1 2.1M17.3 17.3l2.1 2.1M3 12h3M18 12h3M4.6 19.4l2.1-2.1M17.3 6.7l2.1-2.1"/>',
};

/** Icône au trait (chemins SVG fixes, écrits dans ce fichier). */
function icon(paths) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "fs-ico");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = paths;
  return svg;
}

/* Serveur : personne connectée (compte Forgejo), déconnexion, administration réservée au rôle « admin ». */
function renderUser() {
  const user = serverMode() ? state.env.user : null;
  $("who").hidden = !user;
  $("logout").hidden = !user;
  document.body.dataset.admin = String(!serverMode() || user?.role === "admin");
  const first = user?.name?.split(/\s+/)[0];
  $("home-title").textContent = first ? `Bonjour ${first}` : "Bonjour";
  if (!user) return;
  $("who").replaceChildren(
    h("span", { class: "fs-avatar", "aria-hidden": "true" }, initials(user.name || user.login)),
    h("span", {}, h("strong", {}, user.name), h("small", {}, user.role === "admin" ? "Administrateur" : "Utilisateur")),
  );
  $("who").title = `Compte Forgejo : ${user.login}`;
}

async function logout() {
  try {
    const { next } = await api("/auth/logout", { method: "POST", body: {} });
    window.location.href = next;
  } catch (err) {
    toast(`Déconnexion impossible : ${err.message}`, true);
  }
}

async function loadEnv() {
  try {
    state.env = await api("/api/env");
  } catch (err) {
    toast(`État du poste indisponible : ${err.message}`, true);
    return;
  }
  document.body.dataset.mode = state.env.mode;
  // signature réglable (Réglages > Général) : organisation et équipe
  for (const el of document.querySelectorAll(".org-name")) el.textContent = state.env.organization || "Mon organisation";
  for (const el of document.querySelectorAll(".team-name")) el.textContent = state.env.team || "Mon équipe";
  renderUser();
  $("where").textContent = serverMode() ? "service partagé de l'équipe" : "fonctionne uniquement sur ce poste (127.0.0.1)";
  $("apps-lead").textContent = serverMode()
    ? "Toutes les applications de l'équipe. Vous pilotez les vôtres ; les administrateurs pilotent toutes les applications."
    : "Les applications créées sur ce poste.";
  $("parent-field").hidden = serverMode();
  // le champ montre le chemin complet : <dossier de base>\<nom technique>, calculé dès que le nom est saisi
  const sep = folderBase().includes("/") && !folderBase().includes("\\") ? "/" : "\\";
  $("parent").placeholder = `${folderBase().replace(/[\\/]+$/, "")}${sep}${state.env.trigram ? `${state.env.trigram.toLowerCase()}_` : ""}nom_technique`;
  $("parent-hint").textContent = `Calculé à partir du nom${state.env.trigram ? `, préfixé par votre trigramme ${state.env.trigram}` : ""} (ex. « Application de gestion des frais » → ${state.env.trigram ? `${state.env.trigram.toLowerCase()}_` : ""}gestion_frais). Modifiable : le dernier dossier est le nom technique (package Python, Docker, adresse).`;
  if ($("name").value.trim()) runCheck();
  if (!$("docker-prefix").dataset.touched) $("docker-prefix").value = state.env.docker_prefix ?? "";
  renderEnv();
  renderOptions();
  renderFigs();
  renderPreview();
  setupBriefTools();
}

/* Formulaire de création : modèles de description et agent Rédacteur. */
async function setupBriefTools() {
  const brief = $("brief");
  const setBrief = (text) => {
    brief.value = text;
    brief.dispatchEvent(new Event("input"));
  };
  const { button, panel } = assistBox({
    task: "rediger",
    label: "Améliorer avec l'agent Rédacteur",
    getText: () => brief.value,
    getDocuments: () => ({ documents: state.docs.filter((d) => !d.pending).map((d) => d.id) }), // documents déposés plus bas
    onUse: (text) => setBrief(text),
  });
  $("brief-assist-slot").replaceChildren(button);
  $("brief-assist-panel").replaceChildren(panel);
  const select = $("brief-template");
  if (select.dataset.ready) return;
  select.dataset.ready = "1";
  try {
    const templates = await api("/api/brief-templates");
    for (const t of templates) select.append(h("option", { value: t.id }, t.title));
    select.addEventListener("change", () => {
      const t = templates.find((x) => x.id === select.value);
      select.value = "";
      if (!t) return;
      if (brief.value.trim() && !window.confirm(`Remplacer la description en cours par le modèle « ${t.title} » ?`)) return;
      setBrief(t.text);
      brief.focus();
      toast(`Modèle « ${t.title} » repris : adaptez-le à votre application.`);
    });
  } catch (err) {
    select.disabled = true;
    select.title = err.message;
  }
}

/* ---------- aide : chapitres de la démo ---------- */

function initHelp() {
  const video = $("demo");
  if (!video) return;
  const buttons = [...document.querySelectorAll(".aide [data-t]")];
  const marks = [...$("chapters").querySelectorAll("button")];
  for (const button of buttons) {
    button.addEventListener("click", () => {
      video.currentTime = Number(button.dataset.t);
      video.play().catch(() => {});
      video.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }
  video.addEventListener("timeupdate", () => {
    let current = 0;
    marks.forEach((mark, i) => {
      if (video.currentTime >= Number(mark.dataset.t)) current = i;
    });
    marks.forEach((mark, i) => {
      if (i === current) mark.setAttribute("aria-current", "true");
      else mark.removeAttribute("aria-current");
    });
  });
}

/* ---------- administration : réglages, connexions, comptes ---------- */

const ADMIN_FIELDS = {
  general: { docker_prefix: "adm-prefix", default_parent: "adm-parent", trigram: "adm-trigram", organization: "adm-org", team: "adm-team" },
  export: {
    registry: "adm-exp-registry",
    include_image: "adm-exp-image",
    host_port: "adm-exp-port",
    environment: "adm-exp-env",
    admin_login: "adm-exp-admin",
    namespace: "adm-exp-ns",
    domain: "adm-exp-domain",
    ingress_class: "adm-exp-ingress",
    tls_certificate: "adm-exp-tls",
    image_auth: "adm-exp-pull",
    replicas: "adm-exp-replicas",
    memory_limit: "adm-exp-memory",
  },
  git: {
    enabled: "adm-git-enabled",
    user_name: "adm-git-name",
    user_email: "adm-git-email",
    remote_template: "adm-git-remote",
    default_branch: "adm-git-branch",
    username: "adm-git-user",
    token: "adm-git-token",
    push: "adm-git-push",
  },
  jfrog: {
    enabled: "adm-jfrog-enabled",
    registry: "adm-jfrog-registry",
    repository: "adm-jfrog-repo",
    username: "adm-jfrog-user",
    token: "adm-jfrog-token",
  },
  azure: {
    enabled: "adm-azure-enabled",
    url: "adm-azure-url",
    project: "adm-azure-project",
    token: "adm-azure-token",
    pipeline: "adm-azure-pipeline",
  },
  kube: {
    enabled: "adm-kube-enabled",
    url: "adm-kube-url",
    namespace: "adm-kube-namespace",
    domain: "adm-kube-domain",
    ingress_class: "adm-kube-ingress",
    image_auth: "adm-kube-pull",
    tls_certificate: "adm-kube-tls",
    token: "adm-kube-token",
    ca: "adm-kube-ca",
  },
};
const WRITE_ONLY = new Set(["token", "ca"]); // jamais réaffichés : vide = conserver la valeur enregistrée
const savedOn = (iso) => (iso ? dateFormat.format(new Date(iso)) : null);
const ADMIN_PAGES = {
  reglages: ["Réglages", "Valeurs proposées aux nouvelles applications."],
  connexions: ["Connexions", "Outils externes, tous facultatifs : désactivés, MaranSoft Studio fonctionne seul."],
  comptes: ["Comptes", "Les personnes qui peuvent se connecter à MaranSoft Studio, et leur rôle."],
};

function adminError(id, message) {
  $(id).textContent = message;
  $(id).hidden = !message;
}

function showAdminAuth(message = "") {
  const setup = !state.env?.admin_configured;
  $("admin-form").hidden = true;
  $("admin-auth").hidden = false;
  $("admin-confirm-field").hidden = !setup;
  $("admin-password").autocomplete = setup ? "new-password" : "current-password";
  $("admin-password").value = "";
  $("admin-confirm").value = "";
  $("admin-auth-text").textContent = setup
    ? "Premier accès : définissez le mot de passe administrateur de ce poste. Il protège les réglages Git et JFrog."
    : "Réservé à l'administrateur du poste.";
  $("admin-auth-submit").textContent = setup ? "Définir et ouvrir" : "Se connecter";
  adminError("admin-auth-error", message);
  $("admin-password").focus();
}

function syncAdminSections() {
  for (const section of ["git", "jfrog", "azure", "kube"]) {
    const on = $(`adm-${section}-enabled`).checked;
    const grid = document.querySelector(`.adm-grid[data-section="${section}"]`);
    grid.setAttribute("aria-disabled", String(!on));
    for (const el of grid.querySelectorAll("input, textarea")) el.disabled = !on;
  }
  const prefix = $("adm-prefix").value.trim().toLowerCase();
  const target = [$("adm-jfrog-registry").value.trim() || "registre", $("adm-jfrog-repo").value.trim() || "dépôt"].join("/");
  $("adm-jfrog-example").textContent = `${target}/${prefix ? `${prefix}-` : ""}mon-application:0.1.0`;
}

function fillAdmin(data) {
  for (const [section, fields] of Object.entries(ADMIN_FIELDS)) {
    for (const [key, id] of Object.entries(fields)) {
      const el = $(id);
      if (el.type === "checkbox") el.checked = Boolean(data[section][key]);
      else el.value = WRITE_ONLY.has(key) ? "" : (data[section][key] ?? "");
    }
  }
  if (data.general.docker_prefix === null) $("adm-prefix").value = data.effective_prefix;
  const { git, jfrog, status } = data;
  $("adm-git-status").replaceChildren(
    git.token_saved ? h("span", { class: "ok" }, `Jeton confié le ${savedOn(git.token_saved)}. `) : "Aucun jeton confié par le Studio. ",
    status.git_helper
      ? `Gestionnaire d'identifiants Git : ${status.git_helper}.`
      : h("span", { class: "ko" }, "Aucun gestionnaire d'identifiants Git détecté (credential.helper)."),
  );
  let jfrogStatus = "Aucun registre renseigné.";
  if (jfrog.registry) {
    jfrogStatus = status.jfrog_logged_in
      ? h("span", { class: "ok" }, `Docker est connecté à ${jfrog.registry}.`)
      : h("span", { class: "ko" }, `Docker n'est pas connecté à ${jfrog.registry} : renseignez le jeton.`);
  }
  $("adm-jfrog-status").replaceChildren(jfrogStatus);
  const { azure } = data;
  $("adm-azure-status").replaceChildren(
    azure.token_saved ? h("span", { class: "ok" }, `Jeton vérifié et enregistré le ${savedOn(azure.token_saved)}.`) : "Aucun jeton enregistré.",
  );
  const cluster = data.kube;
  $("adm-kube-status").replaceChildren(
    cluster.token_saved ? h("span", { class: "ok" }, `Jeton vérifié et enregistré le ${savedOn(cluster.token_saved)}.`) : "Aucun jeton enregistré.",
    cluster.ca_saved ? ` Certificat de l'autorité enregistré le ${savedOn(cluster.ca_saved)}.` : "",
  );
  syncAdminSections();
}

function adminPayload() {
  const out = {};
  for (const [section, fields] of Object.entries(ADMIN_FIELDS)) {
    out[section] = {};
    for (const [key, id] of Object.entries(fields)) {
      const el = $(id);
      out[section][key] = el.type === "checkbox" ? el.checked : el.value.trim();
    }
  }
  return out;
}

async function loadAdmin() {
  try {
    const data = await api("/api/admin/settings", { admin: true });
    $("admin-auth").hidden = true;
    $("admin-form").hidden = state.route.name === "comptes";
    $("adm-notes").replaceChildren();
    adminError("admin-error", "");
    fillAdmin(data);
  } catch (err) {
    state.adminToken = null;
    if (serverMode()) {
      toast(err.message, true);
      location.hash = "#/accueil";
      return;
    }
    showAdminAuth(err.status === 401 ? "Session expirée : reconnectez-vous." : err.message);
  }
}

function openAdmin(page) {
  const [title, lead] = ADMIN_PAGES[page];
  $("admin-title").textContent = title;
  $("admin-lead").textContent = lead;
  // seulement les blocs de la page Administration : <body data-admin> est un autre indicateur (droits)
  for (const part of document.querySelectorAll(".fs-page [data-admin]")) part.hidden = part.dataset.admin !== page;
  $("admin-form").hidden = true;
  $("admin-auth").hidden = true;
  if (page === "comptes") {
    loadAccounts();
    return;
  }
  if (serverMode() || state.adminToken) loadAdmin(); // serveur : le rôle Forgejo remplace le mot de passe
  else showAdminAuth();
}

async function submitAdminAuth(event) {
  event.preventDefault();
  const setup = !state.env?.admin_configured;
  const password = $("admin-password").value;
  if (password.length < 10) return adminError("admin-auth-error", "10 caractères au minimum.");
  if (setup && password !== $("admin-confirm").value) return adminError("admin-auth-error", "Les deux mots de passe diffèrent.");
  $("admin-auth-submit").disabled = true;
  try {
    const path = setup ? "/api/admin/setup" : "/api/admin/login";
    const { admin_token: token } = await api(path, { method: "POST", body: { password } });
    state.adminToken = token;
    if (state.env) state.env.admin_configured = true;
    await loadAdmin();
  } catch (err) {
    adminError("admin-auth-error", err.message);
    $("admin-password").select();
  } finally {
    $("admin-auth-submit").disabled = false;
  }
}

async function saveAdmin(event) {
  event.preventDefault();
  adminError("admin-error", "");
  $("admin-save").disabled = true;
  try {
    const data = await api("/api/admin/settings", { method: "POST", body: adminPayload(), admin: true });
    fillAdmin(data);
    $("adm-notes").replaceChildren(...data.notes.map((n) => h("li", { class: n.ok ? null : "ko" }, n.message)));
    toast("Réglages enregistrés.");
    await loadEnv();
    renderRecap();
  } catch (err) {
    if (err.status === 401) {
      state.adminToken = null;
      showAdminAuth("Session expirée : reconnectez-vous.");
    } else adminError("admin-error", err.message);
  } finally {
    $("admin-save").disabled = false;
  }
}

async function changeAdminPassword() {
  const current = $("adm-pw-current").value;
  const next = $("adm-pw-new").value;
  if (next.length < 10) return adminError("admin-error", "Nouveau mot de passe : 10 caractères au minimum.");
  try {
    await api("/api/admin/password", { method: "POST", body: { current, new: next }, admin: true });
    state.adminToken = null;
    $("adm-pw-current").value = "";
    $("adm-pw-new").value = "";
    toast("Mot de passe changé : reconnectez-vous.");
    showAdminAuth();
  } catch (err) {
    adminError("admin-error", err.message);
  }
}

async function logoutAdmin() {
  await api("/api/admin/logout", { method: "POST", body: {}, admin: true }).catch(() => {});
  state.adminToken = null;
  showAdminAuth();
}

/* ---------- comptes Forgejo (serveur, administrateurs) ---------- */
const ROLE_LABEL = { admin: "Administrateur", user: "Utilisateur", none: "Aucun accès" };

function showSecret(login, password) {
  $("acc-secret-login").textContent = login;
  $("acc-secret-value").textContent = password;
  $("acc-secret").hidden = false;
}

async function accountAction(user, action, body, done) {
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(user.login)}/${action}`, { method: "POST", body });
    if (result.password) showSecret(user.login, result.password);
    toast(done + (result.sessions_closed ? " Sa session a été fermée." : ""));
  } catch (err) {
    toast(err.message, true);
  }
  await loadAccounts();
}

function accountRow(user) {
  const me = user.login.toLowerCase() === state.env?.user?.login?.toLowerCase();
  const role = h(
    "select",
    { "aria-label": `Rôle de ${user.name || user.login}`, disabled: me || user.site_admin },
    Object.entries(ROLE_LABEL).map(([value, label]) => h("option", { value, selected: value === user.role }, label)),
  );
  role.addEventListener("change", () => accountAction(user, "role", { role: role.value }, `Rôle de ${user.login} : ${ROLE_LABEL[role.value]}.`));
  const reset = h("button", { class: "btn", type: "button", disabled: me }, "Nouveau mot de passe");
  reset.addEventListener("click", () => {
    if (confirm(`Générer un nouveau mot de passe provisoire pour ${user.login} ?`)) {
      accountAction(user, "password", {}, `Nouveau mot de passe pour ${user.login}.`);
    }
  });
  const toggle = h("button", { class: user.active ? "btn danger" : "btn", type: "button", disabled: me }, user.active ? "Désactiver" : "Réactiver");
  toggle.addEventListener("click", () => {
    if (!user.active || confirm(`Désactiver le compte ${user.login} ? La personne ne pourra plus se connecter.`)) {
      accountAction(user, "active", { active: !user.active }, `${user.login} : compte ${user.active ? "désactivé" : "réactivé"}.`);
    }
  });
  return h(
    "tr",
    { class: user.active ? "" : "off" },
    h(
      "td",
      {},
      h("div", { class: "fs-person" }, h("span", { class: "fs-avatar", "aria-hidden": "true" }, initials(user.name || user.login)),
        h("span", {}, h("strong", {}, user.name || user.login), h("small", {}, `${user.login} · ${user.email}${me ? " · vous" : ""}`))),
    ),
    h("td", {}, user.site_admin ? h("span", { title: "Administrateur Forgejo" }, "Administrateur") : role),
    h("td", {}, h("span", { class: `acc-state ${user.active ? "on" : "off"}` }, user.active ? "Actif" : "Désactivé")),
    h("td", { class: "acc-actions" }, reset, toggle),
  );
}

async function loadAccounts() {
  if (!serverMode()) return;
  try {
    const users = await api("/api/admin/users");
    $("acc-rows").replaceChildren(...(users.length ? users.map(accountRow) : [h("tr", {}, h("td", { colspan: "4" }, "Aucun compte."))]));
  } catch (err) {
    $("acc-rows").replaceChildren(h("tr", {}, h("td", { colspan: "4", class: "form-error" }, err.message)));
  }
}

async function createAccount() {
  const body = {
    login: $("acc-login").value.trim(),
    name: $("acc-name").value.trim(),
    email: $("acc-email").value.trim(),
    role: $("acc-role").value,
  };
  if (!body.login || !body.email) return toast("Identifiant et e-mail sont obligatoires.", true);
  $("acc-create").disabled = true;
  try {
    const { password } = await api("/api/admin/users", { method: "POST", body });
    showSecret(body.login, password);
    for (const id of ["acc-login", "acc-name", "acc-email"]) $(id).value = "";
    toast(`Compte ${body.login} créé (${ROLE_LABEL[body.role]}).`);
    await loadAccounts();
  } catch (err) {
    toast(err.message, true);
  } finally {
    $("acc-create").disabled = false;
  }
}

function initAccounts() {
  $("acc-create").addEventListener("click", createAccount);
  $("acc-new").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      createAccount();
    }
  });
  $("acc-secret-copy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("acc-secret-value").textContent);
      toast("Mot de passe copié.");
    } catch {
      toast("Copie impossible : sélectionnez le mot de passe à la main.", true);
    }
  });
  // Quitter l'administration : le mot de passe provisoire ne reste pas affiché.
  $("admin").addEventListener("close", () => {
    $("acc-secret").hidden = true;
    $("acc-secret-value").textContent = "";
  });
}

function initAdmin() {
  $("logout").addEventListener("click", logout);
  initAccounts();
  $("admin-auth").addEventListener("submit", submitAdminAuth);
  $("admin-form").addEventListener("submit", saveAdmin);
  $("admin-form").addEventListener("input", syncAdminSections);
  $("adm-pw-save").addEventListener("click", changeAdminPassword);
  $("admin-logout").addEventListener("click", logoutAdmin);
  // Quitter l'administration : les secrets saisis ne restent pas dans la page.
  $("admin").addEventListener("close", () => {
    for (const id of ["adm-git-token", "adm-jfrog-token", "adm-azure-token", "adm-kube-token", "adm-kube-ca", "adm-pw-current", "adm-pw-new", "admin-password", "admin-confirm"]) {
      $(id).value = "";
    }
  });
}

/* ---------- guide d'utilisateur (studio/static/guide/guide-utilisateur.md, rendu sans HTML brut) ---------- */

async function loadGuide() {
  if (state.guideLoaded) return;
  const body = $("guide-body");
  try {
    const resp = await fetch("/static/guide/guide-utilisateur.md", { headers: { "X-Studio-Token": TOKEN } });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const text = (await resp.text()).replace(/^# .*\n+/, ""); // le titre est celui de la page
    body.replaceChildren(markdown(text));
    state.guideLoaded = true;
  } catch (err) {
    body.replaceChildren(h("p", { class: "form-error" }, `Guide indisponible : ${err.message}`));
  }
}

/* ---------- espace disque et usage : accès au code, taille de chaque élément, utilisations, suppression ---------- */

const bytesFormat = new Intl.NumberFormat("fr-CH", { maximumFractionDigits: 1 });
function bytesText(n) {
  if (!n) return "0 o";
  const units = [["To", 1e12], ["Go", 1e9], ["Mo", 1e6], ["Ko", 1e3]];
  const [unit, size] = units.find(([, s]) => n >= s) ?? ["o", 1];
  return `${bytesFormat.format(n / size)} ${unit}`;
}
const SPACE_PARTS = [
  ["code", "Code source", "#4c8dff"],
  ["git", "Historique git", "#ff8a70"],
  ["venv", "Environnement Python (.venv)", "#a98bff"],
  ["deps", "Caches et dépendances", "#c9b28a"],
  ["images", "Images Docker", "#3ccf8a"],
  ["volumes", "Données (volumes Docker)", "#ffc23d"],
];
const SPACE_SORTS = [["total", "Les plus lourdes"], ["runs", "Les plus utilisées"], ["last", "Les moins récemment utilisées"]];

function spaceParts(app) {
  const images = app.docker.images.reduce((s, i) => s + (i.own || i.size), 0);
  const volumes = app.docker.volumes.reduce((s, v) => s + v.size, 0);
  return { ...app.folder, images, volumes };
}

async function loadSpace() {
  $("space-list").replaceChildren(h("p", { class: "muted" }, "Mesure de l'espace en cours…"));
  $("space-refresh").disabled = true;
  try {
    state.space = await api("/api/storage");
  } catch (err) {
    $("space-list").replaceChildren(h("p", { class: "fs-purge-fail" }, `Mesure impossible : ${err.message}`));
    return;
  } finally {
    $("space-refresh").disabled = false;
  }
  renderSpace();
}

function renderSpace() {
  const data = state.space;
  if (!data) return;
  state.spaceSort ??= "total";
  const apps = [...data.apps].sort((a, b) =>
    state.spaceSort === "runs"
      ? b.runs + b.opens - (a.runs + a.opens)
      : state.spaceSort === "last"
        ? (a.last_used || a.created).localeCompare(b.last_used || b.created)
        : b.total - a.total,
  );
  const totals = Object.fromEntries(SPACE_PARTS.map(([key]) => [key, data.apps.reduce((s, a) => s + spaceParts(a)[key], 0)]));
  $("space-figs").replaceChildren(
    ...[
      [bytesText(data.total), "utilisés par les applications", ""],
      [data.apps.length, data.apps.length > 1 ? "applications mesurées" : "application mesurée", ""],
      [bytesText(totals.images + totals.volumes), data.docker ? "dans Docker" : "Docker ne répond pas", data.docker ? "" : "fail"],
      [data.apps.reduce((s, a) => s + a.runs, 0), "lancements depuis le Studio", "ok"],
    ].map(([value, label, kind]) => h("div", { class: `fs-kpi ${kind}` }, h("b", {}, value), h("span", {}, label))),
  );
  $("space-sort").replaceChildren(
    ...SPACE_SORTS.map(([key, label]) =>
      h("button", { type: "button", "aria-pressed": String(state.spaceSort === key), onclick: () => { state.spaceSort = key; renderSpace(); } }, label),
    ),
  );
  $("space-when").textContent = `Mesuré le ${dateTimeFormat.format(new Date(data.measured))}`;
  if (!apps.length) {
    $("space-list").replaceChildren(h("p", { class: "muted" }, "Aucune application pour l'instant."));
    return;
  }
  const biggest = Math.max(...apps.map((a) => a.total), 1);
  $("space-list").replaceChildren(...apps.map((app) => spaceCard(app, biggest)));
}

function spaceCard(app, biggest) {
  const parts = spaceParts(app);
  const full = state.apps.find((a) => a.id === app.id) ?? { id: app.id, name: app.name, path: app.path };
  const post = (action, body = {}) => api(`/api/apps/${app.id}/${action}`, { method: "POST", body });
  const reopen = async (action, body) => {
    await post(action, body);
    app.opens += 1;
    renderSpace();
  };
  const bar = h(
    "div",
    { class: "fs-space-bar", style: { width: `${Math.max(4, (app.total / biggest) * 100)}%` }, role: "img", "aria-label": `Répartition : ${bytesText(app.total)}` },
    ...SPACE_PARTS.filter(([key]) => parts[key]).map(([key, label, color]) =>
      h("i", { style: { "flex-grow": String(parts[key]), background: color }, title: `${label} : ${bytesText(parts[key])}` }),
    ),
  );
  const canManage = !(serverMode() && full.can_manage === false);
  const access = [
    h("a", { class: "btn", href: `#/app/${app.id}` }, "Fiche"),
    !serverMode() && app.path ? actionButton("Ouvrir le dossier", "Ouverture…", () => reopen("open", { target: "folder" })) : null,
    !serverMode() && app.path && state.env?.tools.vscode.ok ? actionButton("Code source (VS Code)", "Ouverture…", () => reopen("open", { target: "code" })) : null,
    app.path ? copyButton("Copier le chemin", app.path, "Chemin du code copié.") : null,
  ];
  const lastUsed = app.last_used ? dateTimeFormat.format(new Date(app.last_used)) : "jamais depuis le Studio";
  return h(
    "article",
    { class: "fs-card fs-space-card" },
    h(
      "header",
      {},
      h("h2", { class: "h3" }, app.name),
      app.running ? pill("on", "En ligne") : pill("off", "Arrêtée"),
      h("span", { class: "spacer" }),
      h("strong", { class: "fs-space-total" }, bytesText(app.total)),
    ),
    bar,
    h(
      "dl",
      { class: "fs-space-parts" },
      ...SPACE_PARTS.flatMap(([key, label, color]) => [
        h("dt", {}, h("span", { class: "sw", style: { "--sw": color } }), label),
        h("dd", {}, parts[key] ? bytesText(parts[key]) : h("span", { class: "muted" }, "—")),
      ]),
    ),
    app.docker.images.length || app.docker.volumes.length
      ? h(
          "ul",
          { class: "fs-space-docker" },
          ...app.docker.images.map((i) =>
            h("li", {}, "Image ", code(i.name), ` : ${bytesText(i.size)}`, i.own && i.own < i.size ? h("span", { class: "muted" }, ` (dont ${bytesText(i.own)} propres à cette application, le reste est partagé)`) : null),
          ),
          ...app.docker.volumes.map((v) => h("li", {}, "Volume ", code(v.name), ` : ${bytesText(v.size)}`)),
          ...app.docker.containers.map((c) => h("li", {}, "Conteneur ", code(c.name), ` : ${c.state === "running" ? "en marche" : "arrêté"}`)),
        )
      : h("p", { class: "muted" }, app.project ? `Rien dans Docker pour ${app.project} (pas encore déployée, ou Docker arrêté).` : "Pas de projet Docker."),
    h(
      "p",
      { class: "fs-space-uses" },
      h("b", {}, `${app.runs} lancement${app.runs > 1 ? "s" : ""}`),
      ` · ${app.opens} ouverture${app.opens > 1 ? "s" : ""} du code · dernière utilisation : ${lastUsed}`,
    ),
    app.path ? h("p", { class: "muted fs-space-path" }, "Code : ", code(app.path)) : app.repo ? h("p", { class: "muted" }, "Dépôt : ", code(app.repo)) : null,
    h(
      "div",
      { class: "btns" },
      ...access,
      h("span", { class: "spacer" }),
      canManage
        ? h(
            "button",
            { class: "btn danger", type: "button", onclick: () => openDeleteDialog(full, { after: loadSpace }) },
            `Supprimer et libérer ${bytesText(app.freeable)}`,
          )
        : null,
    ),
  );
}

$("space-refresh").addEventListener("click", loadSpace);

/* ---------- navigation : pages de MaranSoft Studio et atelier d'une application ---------- */

const SHELL_PAGES = { accueil: "accueil", apps: "apps", espace: "espace", reglages: "admin", connexions: "admin", comptes: "admin", aide: "aide", guide: "guide" };
const ADMIN_ROUTES = new Set(["reglages", "connexions", "comptes"]);

function route() {
  const [rawName = "", arg = ""] = location.hash.replace(/^#\/?/, "").split("/");
  let name = rawName === "nouvelle" || rawName === "app" || SHELL_PAGES[rawName] ? rawName : "accueil";
  const allowed = !serverMode() || state.env?.user?.role === "admin";
  if (ADMIN_ROUTES.has(name) && state.env && (!allowed || (name === "comptes" && !serverMode()))) {
    name = "accueil";
    history.replaceState(null, "", "#/accueil");
  }
  const previous = state.route;
  if (ADMIN_ROUTES.has(previous.name) && !ADMIN_ROUTES.has(name)) $("admin").dispatchEvent(new Event("close"));
  if (previous.name === "app" && (name !== "app" || previous.arg !== arg)) {
    clearTimeout(state.appTimer);
    state.appTab = "apercu";
  }
  state.route = { name, arg };

  const workspace = name === "nouvelle" || name === "app";
  $("shell").hidden = workspace;
  $("ws").hidden = !workspace;
  for (const link of document.querySelectorAll(".fs-nav a")) {
    if (link.dataset.route === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (workspace) {
    const wizard = name === "nouvelle";
    $("wiz-rail").hidden = !wizard;
    $("wiz-stage").hidden = !wizard;
    $("app-rail").hidden = wizard;
    $("app-stage").hidden = wizard;
    $("env-card").hidden = !wizard;
    if (wizard) {
      $("ws-tools").replaceChildren();
      renderWsTitle();
      renderPreview();
      renderStageTitle();
      document.title = "Nouvelle application · MaranSoft Studio";
      if (!state.job) $("name").focus({ preventScroll: true });
    } else {
      renderAppView();
      document.title = `${state.apps.find((a) => a.id === arg)?.name ?? "Application"} · MaranSoft Studio`;
    }
  } else {
    for (const page of document.querySelectorAll(".fs-page")) page.hidden = page.dataset.page !== SHELL_PAGES[name];
    if (ADMIN_ROUTES.has(name)) openAdmin(name);
    if (name === "espace") loadSpace();
    if (name === "guide") loadGuide();
    const titles = { accueil: "", apps: "Applications · ", espace: "Espace et usage · ", aide: "Aide · ", guide: "Guide d'utilisateur · ", reglages: "Réglages · ", connexions: "Connexions · ", comptes: "Comptes · " };
    document.title = `${titles[name] ?? ""}MaranSoft Studio`;
  }
  window.scrollTo(0, 0);
}

/* ---------- menu latéral : déplié ou réduit aux icônes (mémorisé) ; tiroir sur petit écran ---------- */

const narrow = window.matchMedia("(max-width: 900px)");
const isCollapsed = () => document.documentElement.dataset.nav === "collapsed";
const drawerOpen = () => document.documentElement.classList.contains("nav-open");

function syncNav() {
  const collapsed = !narrow.matches && isCollapsed();
  const label = collapsed ? "Déplier le menu" : "Réduire le menu";
  const button = $("nav-collapse");
  button.setAttribute("aria-expanded", String(!collapsed));
  button.title = `${label} (Ctrl+B)`;
  $("nav-collapse-t").textContent = label;
  // menu réduit : le libellé de chaque icône s'affiche en infobulle
  for (const link of document.querySelectorAll(".fs-side .fs-new, .fs-nav a")) {
    const text = link.querySelector(".fs-txt")?.textContent ?? "";
    if (collapsed) link.title = text;
    else link.removeAttribute("title");
  }
  const open = drawerOpen();
  $("nav-toggle").setAttribute("aria-expanded", String(narrow.matches && open));
  $("side").inert = narrow.matches && !open; // tiroir fermé : ni clic ni tabulation à l'intérieur
  $("nav-backdrop").hidden = !(narrow.matches && open);
}

function setCollapsed(collapsed) {
  const root = document.documentElement;
  if (collapsed) root.dataset.nav = "collapsed";
  else delete root.dataset.nav;
  store.set("nav", collapsed ? "collapsed" : "expanded");
  syncNav();
}

function setDrawer(open) {
  document.documentElement.classList.toggle("nav-open", open);
  syncNav();
}

function initNav() {
  $("nav-collapse").addEventListener("click", () => (narrow.matches ? setDrawer(false) : setCollapsed(!isCollapsed())));
  $("nav-toggle").addEventListener("click", () => setDrawer(!drawerOpen()));
  $("nav-backdrop").addEventListener("click", () => setDrawer(false));
  $("side").addEventListener("click", (event) => {
    if (narrow.matches && event.target.closest("a")) setDrawer(false); // tiroir : se referme après le choix
  });
  narrow.addEventListener("change", () => setDrawer(false));
  document.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "b" || event.altKey || event.shiftKey) return;
    if (!$("ws").hidden || event.target.closest?.("input, textarea, select, [contenteditable]")) return;
    event.preventDefault();
    if (narrow.matches) setDrawer(!drawerOpen());
    else setCollapsed(!isCollapsed());
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && narrow.matches && drawerOpen()) {
      setDrawer(false);
      $("nav-toggle").focus();
    }
  });
  syncNav();
}

window.addEventListener("hashchange", route);
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || $("ws").hidden || document.querySelector("dialog[open]")) return;
  if (event.target.closest?.("input, textarea, select")) return;
  location.hash = "#/accueil";
});

/* ---------- démarrage ---------- */

async function init() {
  initThemePicker($("theme"));
  initNav();
  renderSteps();
  renderFooter();
  renderAccents();
  renderOptions();
  renderPreview();
  renderFigs();
  initHelp();
  initAdmin();
  $("docker-prefix").addEventListener("input", (event) => {
    event.target.dataset.touched = "1";
    renderPreview();
  });
  route();
  const [templates] = await Promise.all([
    api("/api/templates").catch(() => []),
    loadEnv().then(refreshApps), // le mode (poste ou serveur) décide des boutons des cartes
  ]);
  state.templates = templates;
  if (templates.length && !templates.some((t) => t.id === state.template)) state.template = templates[0].id;
  renderTemplates();
  route(); // droits connus : la page demandée peut maintenant être vérifiée
  pollTasks();
  if ($("name").value) checkName();
}

init();
