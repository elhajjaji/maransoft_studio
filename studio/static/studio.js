/* UtilsParc Studio.
   Home, applications, administration and help in a sidebar; creating an application and its page
   in a full-screen workspace (one application on screen); hourglass and agent logs. */
import { ACCENTS, initThemePicker } from "/shared/theme.js";
import { LANG, LANGS, LOCALE, t, tMsg, tn, initLangPicker, translatePage } from "/static/i18n.js";

const TOKEN = document.querySelector('meta[name="studio-token"]').content;
const $ = (id) => document.getElementById(id);

const STEPS = [
  [t("The idea"), t("Name and description")],
  [t("The template"), t("Application type")],
  [t("The look"), t("Colour and options")],
  [t("Review and create"), t("Summary")],
];
const OPTIONS = [
  {
    key: "git",
    title: t("Initialise a Git repository"),
    help: () => {
      const git = state.env?.git;
      if (git?.push) return t("git init (branch {0}), origin {1}, then initial commit and push at the end of creation.", git.branch, git.remote);
      if (git?.remote) return t("git init (branch {0}) and remote repository {1}, without commit.", git.branch, git.remote);
      return t("git init on the main branch, without commit.");
    },
  },
  { key: "install", title: t("Install dependencies"), help: t("uv sync: prepares the .venv environment (1 to 2 min the first time).") },
  {
    key: "develop",
    title: t("Build the application (Developer agent)"),
    help: () =>
      t("Claude Code reads the description and the documents, then writes the application: data, suitable storage ") +
      t("(SQLite or PostgreSQL, in its own containers), API, screens and tests, until the checks are green. ") +
      t("10 to 40 min; {0} rounds at most.", state.env?.agent?.rounds ?? 3),
  },
  {
    key: "diagnostic",
    title: t("Claude diagnostic: extract errors"),
    help:
      t("Records Claude-related errors during the build: refusals by the organisation's Claude Code policy, ") +
      t("authentication, model access, quotas, network and proxy. Downloadable report, kept even if the application is deleted."),
  },
  { key: "gates", title: t("Run the quality checks"), help: t("ruff, mypy and pytest: checks that everything is green from the start.") },
  {
    key: "deploy",
    title: t("Deploy and test (Docker)"),
    help: t("Builds the image, starts the application in Docker and checks that it responds: health, interface, API."),
  },
  {
    key: "publish",
    title: t("Publish the image (JFrog)"),
    help: () => t("Pushes the versioned and “latest” image to {0}.", state.env?.jfrog?.target || t("the JFrog registry")),
  },
  {
    key: "azure",
    title: t("Publish the code to Azure DevOps"),
    help: () =>
      t("Creates the repository in {0}", state.env?.azure?.target || t("the Azure DevOps project")) +
      (state.env?.azure?.pipeline ? t(", with its pipeline (azure-pipelines.yml).") : "."),
  },
  {
    key: "kube",
    title: t("Deploy to Kubernetes"),
    help: () =>
      t("Deploys the JFrog image to the namespace {0}: ", state.env?.kube?.namespace || t("of the cluster")) +
      `${state.env?.kube?.example_url || t("https://<name>.<domain>")}`,
  },
];
const serverMode = () => state.env?.mode === "server";
const SERVER_OPTION = {
  git: {
    title: t("Create the repository in Forgejo"),
    help: () => t("Repository {0}/<name> on {1}, first commit pushed to main.", state.env.server.org, state.env.server.forgejo),
  },
  deploy: {
    title: t("Publish the image and start the application"),
    help: () =>
      t("Image published to {0}/{1}, application online at {2}", state.env.server.registry, state.env.server.org, state.env.server.example_url),
  },
};
const optionTitle = (opt) => (serverMode() && SERVER_OPTION[opt.key]?.title) || opt.title;
const optionHelp = (opt) => {
  const help = (serverMode() && SERVER_OPTION[opt.key]?.help) || opt.help;
  return typeof help === "function" ? help() : help;
};
const SERVER_ONLY = new Set(["azure", "kube"]); // Azure DevOps and Kubernetes connections: server mode
const visibleOptions = () => OPTIONS.filter((o) => serverMode() || !SERVER_ONLY.has(o.key));

/* Each step of a creation is entrusted to an “agent”: its name and its colour in the log. */
const AGENTS = {
  scaffold: [t("Architect"), "#5ea2ff"],
  sources: [t("Analyst"), "#c4a3ff"],
  git: [t("Git Keeper"), "#ff8a70"],
  forge: [t("Git Keeper"), "#ff8a70"],
  push: [t("Git Keeper"), "#ff8a70"],
  install: [t("Installer"), "#a98bff"],
  develop: [t("Developer"), "#ff6fae"],
  diagnostic: [t("Claude Diagnostician"), "#e0a458"],  gates: [t("Quality Controller"), "#ffc23d"],
  azure: [t("Azure DevOps Courier"), "#6cc3ff"],
  deploy: [t("Deployer"), "#3ccf8a"],
  publish: [t("JFrog Publisher"), "#7fd1c7"],
  kube: [t("Kubernetes Pilot"), "#b39dff"],
};
const agentOf = (key) => AGENTS[key] ?? ["UtilsParc Studio", "#a8a29a"];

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
    window.location.href = data.login; // server: session expired, back to the Forgejo sign-in
    return new Promise(() => {});
  }
  if (!res.ok) throw Object.assign(new Error(data?.detail ? tMsg(data.detail) : t("Error {0}", res.status)), { status: res.status });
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

/* Administrator session (workstation): kept for the browser tab, so Settings does not ask again at each visit. */
const ADMIN_KEY = "admin-token";
const session = {
  get: (key) => {
    try {
      return sessionStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set: (key, value) => {
    try {
      if (value) sessionStorage.setItem(key, value);
      else sessionStorage.removeItem(key);
    } catch {
      /* storage unavailable */
    }
  },
};
function forgetAdmin() {
  state.adminToken = null;
  session.set(ADMIN_KEY, null);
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

/* replaceChildren() would write “null”: missing children are skipped. */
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
const dateFormat = new Intl.DateTimeFormat(LOCALE, { day: "numeric", month: "long", year: "numeric" });
const dateTimeFormat = new Intl.DateTimeFormat(LOCALE, { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const formatDate = (iso, withTime = false) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : (withTime ? dateTimeFormat : dateFormat).format(d);
};

/* Animated hourglass (SVG): signals a running task. */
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

/* ---------- Markdown (safe subset: builds the DOM, never raw HTML) ---------- */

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

/* Same rule as the server: first useful line, without Markdown, 240 characters at most. */
function taglineFrom(text) {
  for (const line of (text || "").split("\n")) {
    const clean = line.replace(/^\s*(#{1,6}\s+|[-*+]\s+|>\s*|\d+[.)]\s+)/, "").replace(/[*_`]+/g, "").replace(/\s+/g, " ").trim();
    if (clean) return clean.length <= 240 ? clean : `${clean.slice(0, 239).replace(/\s+\S*$/, "")}…`;
  }
  return "";
}

/* Description editor: Write / Preview toggle. */
function mdToggle(textarea, previewBox, writeBtn, showBtn) {
  const show = (preview) => {
    writeBtn.setAttribute("aria-pressed", String(!preview));
    showBtn.setAttribute("aria-pressed", String(preview));
    textarea.hidden = preview;
    previewBox.hidden = !preview;
    if (preview) {
      const text = textarea.value.trim();
      previewBox.replaceChildren(text ? markdown(text) : h("p", { class: "muted" }, t("Nothing to show yet.")));
    } else textarea.focus();
  };
  writeBtn.addEventListener("click", () => show(false));
  showBtn.addEventListener("click", () => show(true));
  return show;
}

/* ---------- Writer agent (description-besoin skill): it proposes, the author decides ---------- */

const KIND_LABELS = { origine: t("Original version"), ajout: t("Addition"), suppression: t("Removal"), correction: t("Correction"), amelioration: t("Improvement"), revision: t("Full revision") };

function assistBox({ task, label, getText, getContext = () => "", getDocuments = () => ({}), onUse }) {
  const panel = h("div", { class: "fs-assist", hidden: true, "aria-live": "polite" });
  const button = h("button", { class: "btn fs-assist-btn", type: "button" }, "✦ ", label);
  const agent = state.env.agent || {};
  if (claudeNeedsAction()) {
    button.title = tMsg(agent.why); // workstation: the click opens the Claude Code dialog (install or sign in)
  } else if (!agent.ready) {
    button.disabled = true;
    button.title = tMsg(agent.why) || t("Writer agent unavailable.");
  }
  button.addEventListener("click", async () => {
    if (claudeNeedsAction()) {
      openClaudeDialog();
      return;
    }
    const text = getText().trim();
    const refs = getDocuments();
    if (!text && !refs.documents?.length && !refs.app) {
      toast(t("Write a few lines or attach a document: the Writer agent starts from there."), true);
      return;
    }
    button.disabled = true;
    panel.hidden = false;
    panel.replaceChildren(h("p", { class: "fs-assist-wait" }, hourglass(), t(" The Writer agent is reviewing your text with the “description-besoin” skill… (30 s to 2 min)")));
    try {
      const current = typeof task === "function" ? task() : task;
      const result = await api("/api/brief-assist", { method: "POST", body: { task: current, text, context: getContext(), ...refs } });
      const kind = result.kind && KIND_LABELS[result.kind] ? result.kind : "";
      panel.replaceChildren(
        h(
          "div",
          { class: "fs-assist-head" },
          h("b", {}, t("Writer agent's proposal")),
          kind && current === "demande" ? h("span", { class: "fs-pill" }, t("suggested type: {0}", KIND_LABELS[kind])) : null,
        ),
        result.documents?.length || result.skipped?.length
          ? h(
              "p",
              { class: "hint" },
              result.documents?.length ? t("Documents read: {0}.", result.documents.join(", ")) : "",
              result.skipped?.length ? t(" No usable text (image, scanned PDF): {0}.", result.skipped.join(", ")) : "",
            )
          : null,
        h("div", { class: "fs-md fs-assist-text" }, markdown(result.text)),
        result.notes ? h("div", { class: "fs-assist-notes" }, h("b", {}, t("Notes and questions")), h("div", { class: "fs-md fs-md-sm" }, markdown(result.notes))) : null,
        h(
          "div",
          { class: "btns" },
          h("button", { class: "btn main", type: "button", onclick: () => { onUse(result.text, kind); panel.hidden = true; toast(t("Proposal applied: review, adjust, then save.")); } }, t("Use this proposal")),
          h("button", { class: "btn", type: "button", onclick: () => { panel.hidden = true; } }, t("Dismiss")),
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

/* ---------- Agent log: reusable view (creation, application page, drawer) ---------- */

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
    this.agents = h("div", { class: "fs-agents", role: "group", "aria-label": t("Agents: click to filter the log") });
    this.viewLabel = h("span", {}, t("all agents"));
    this.allBtn = h("button", { class: "fs-linkbtn", type: "button", hidden: true, onclick: () => this.setView("all") }, t("show all"));
    this.followBox = h("input", {
      type: "checkbox",
      checked: true,
      onchange: (e) => {
        this.follow = e.target.checked;
        if (this.follow) this.pre.scrollTop = this.pre.scrollHeight;
      },
    });
    this.pre = h("pre", { class: "fs-log", tabindex: "0", "aria-label": t("Log") });
    this.el = h(
      "div",
      { class: compact ? "fs-run compact" : "fs-run" },
      compact ? null : h("div", { class: "fs-runhead" }, this.headIco, h("div", {}, this.headText, this.headSub), this.pct),
      h("div", { class: "fs-runbar" }, this.bar),
      this.agents,
      h(
        "div",
        { class: "fs-console" },
        h("div", { class: "fs-console-head" }, h("b", {}, t("Log")), " · ", this.viewLabel, this.allBtn, h("label", {}, this.followBox, t(" follow"))),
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
      this.headText.textContent = current ? `${agentOf(current.key)[0]}: ${tMsg(current.label).toLowerCase()}…` : t("Preparing…");
      this.headSub.textContent = t("You can leave this page: the task continues and the hourglass stays visible.");
    } else {
      this.headIco.replaceChildren(h("span", { class: `fs-endico ${job.status}` }, STATUS_ICON[job.status] ?? "✓"));
      this.headText.textContent = { ok: t("Done"), warn: t("Done, with points to check"), fail: t("Failed") }[job.status] ?? t("Done");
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
            title: tMsg(step.detail || step.label),
            onclick: () => this.setView(this.view === step.key ? "all" : step.key),
          },
          h("b", {}, step.status === "running" ? hourglass() : h("i", { class: "fs-agent-dot", style: { background: color } }), name,
            STATUS_ICON[step.status] ? h("span", { class: "fs-agent-st" }, STATUS_ICON[step.status]) : null),
          h("span", {}, tMsg(step.detail || step.label)),
        );
      }),
    );
    const step = this.view === "all" ? null : job.steps.find((s) => s.key === this.view);
    this.viewLabel.textContent = step ? `${agentOf(step.key)[0]} (${tMsg(step.label)})` : t("all agents");
    this.allBtn.hidden = !step;
    const entries = (job.entries ?? []).filter((e) => this.view === "all" || e.step === this.view);
    if (entries.length !== this.rendered || !running) {
      this.rendered = entries.length;
      this.pre.replaceChildren(
        ...entries.map((e, n) => {
          const [name, color] = agentOf(e.step);
          const kind = /^(Error|Erreur|FAIL|✕)|\bFAIL\b/.test(e.text) ? "err" : /^\s*(OK\b|✓)/.test(e.text) ? "ok" : /^\$ /.test(e.text) ? "cmd" : "";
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
      if (!entries.length) this.pre.append(h("span", { class: "t" }, running ? t("Waiting for the first lines…") : t("No lines for this agent.")));
      if (this.follow) this.pre.scrollTop = this.pre.scrollHeight;
    }
  }
}

/* ---------- creation steps ---------- */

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
          h("span", { class: "sr-only" }, t("Step {0}: ", index + 1)),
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
  if (index === 2) renderOptions(); // the Developer agent depends on the description entered in step 1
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
      job.status === "running" ? t("Creating") : { ok: t("Application created"), warn: t("Application created"), fail: t("Creation failed"), cancelled: t("Generation stopped") }[job.status];
    $("wiz-lead").textContent =
      job.status === "running"
        ? t("The agents work one after the other; click an agent to read its log. You can start another application in parallel.")
        : "";
    return;
  }
  $("wiz-title").textContent = STEPS[state.step][0];
  $("wiz-lead").textContent = t("Step {0} of {1} · {2}", state.step + 1, STEPS.length, STEPS[state.step][1]);
}

function renderFooter() {
  const done = Boolean(state.job) && state.job.status !== "running";
  const running = state.job?.status === "running"; // the task continues on the server: another one can be started
  $("back").disabled = state.step === 0 || state.creating;
  $("back").hidden = done || state.creating;
  const next = $("next");
  next.disabled = state.creating && !running;
  if (state.step < 3) next.textContent = t("Continue →");
  else if (done) next.textContent = t("＋ Create another application");
  else if (running) next.textContent = t("＋ Start another application in parallel");
  else next.textContent = state.creating ? t("Creating…") : t("Create the application");
  $("foot-hint").hidden = state.step === 3;
  let stop = $("job-cancel");
  if (!stop) {
    stop = h("button", { class: "btn danger", type: "button", id: "job-cancel", onclick: () => cancelJob(state.job) }, t("Stop and delete everything"));
    next.before(stop);
  }
  stop.hidden = !(running && state.step === 3);
  stop.disabled = Boolean(state.job?.cancelling);
}

/* Claude diagnostic report (generation option): downloaded as Markdown. */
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
    toast(t("Report unavailable: {0}", err.message), true);
  }
}

function diagnosticBlock(job) {
  const diag = job.diagnostic;
  if (!diag) return null;
  const total = Object.values(diag.counts || {}).reduce((a, b) => a + b, 0);
  const text = !total
    ? t("Claude diagnostic: no Claude-related errors.")
    : diag.blocking
      ? t("Claude diagnostic: {0} error(s) point to a probable block at the organisation level.", diag.blocking)
      : t("Claude diagnostic: {0} error(s) found, with no block at the organisation level.", total);
  return h(
    "div",
    { class: "btns" },
    h("span", { class: diag.blocking ? "fs-purge-warn" : "muted" }, text),
    h("button", { class: "btn", type: "button", onclick: () => downloadDiagnostic(job) }, t("Download the report")),
  );
}

/* Stopping a generation: the server stops the current step, then deletes everything that was built. */
async function cancelJob(job) {
  if (!job || job.status !== "running") return;
  const ok = window.confirm(
    t("Stop generating “{0}”?\n\nEverything already built will be deleted: code, git repository, containers, Docker image and data.", job.name),
  );
  if (!ok) return;
  job.cancelling = true;
  if (job === state.job) renderFooter();
  try {
    await api(`/api/jobs/${job.id}/cancel`, { method: "POST", body: {} });
    toast(t("Stopping “{0}”: stopping, then deleting…", job.name));
  } catch (err) {
    job.cancelling = false;
    toast(t("Cannot stop: {0}", err.message), true);
  }
  if (job === state.job) renderFooter();
  pollTasks();
}

function showError(message) {
  $("wizard-error").textContent = message;
  $("wizard-error").hidden = !message;
}

/* ---------- step 1: name, description and folder ---------- */

const runCheck = debounce(checkName, 220);

/* Application folder = <base folder>\<technical name>. The technical name is recomputed on every
   name change (e.g. “Expense management application” → ael_expense_management); a path edited by
   hand is checked as is, and its base folder becomes the base for later computations. */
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
  const tech = $("tech").value.trim();
  const query = manual ? { name, folder: $("parent").value } : { name, parent: folderBase(), ...(tech ? { tech } : {}) };
  let result;
  try {
    result = await api(`/api/check?${new URLSearchParams(query)}`);
  } catch (err) {
    result = { ok: false, field: "name", message: err.message };
  }
  if (seq !== state.checkSeq) return state.check;
  if (!manual && result.dest) $("parent").value = result.dest;
  // the computed technical name is offered as the field's example; the folder chosen by hand gives its own
  $("tech").placeholder = result.computed || "";
  if (manual && result.tech && !$("tech").matches(":focus")) $("tech").value = result.tech;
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
  $("tech").removeAttribute("aria-invalid");
  if (!check) {
    box.className = "check";
    box.replaceChildren(h("span", { class: "muted" }, t("The folder and the Python package are derived from the name.")));
    return;
  }
  if (check.ok) {
    box.className = "check ok";
    box.replaceChildren(t("✓ Technical name "), code(check.tech), ...(serverMode() ? [] : [t(" · folder "), code(check.dest)]),
      ...(check.message.includes("will be created") ? [h("span", { class: "muted" }, ` · ${tMsg(check.message.replace("Name available. ", ""))}`)] : []),
      check.generated ? h("span", { class: "warn" }, " · ", t("Name without Latin letters: enter a readable technical name below.")) : "");
    if (check.generated) $("tech").setAttribute("aria-invalid", "true");
  } else {
    box.className = "check err";
    $(check.field === "parent" ? "parent" : check.field === "tech" ? "tech" : "name").setAttribute("aria-invalid", "true");
    box.replaceChildren(`✕ ${tMsg(check.message)}`);
  }
}

/* ---------- reference documents ---------- */

const STATUS_LABEL = { ok: t("read"), partiel: t("partly read"), "a-lire": t("for the agent"), wait: t("reading…") };
const sizeFormat = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 1 });
const formatSize = (bytes) => (bytes < 1024 * 1024 ? t("{0} KB", sizeFormat.format(bytes / 1024)) : t("{0} MB", sizeFormat.format(bytes / 1048576)));

function renderDocs() {
  $("docs").replaceChildren(
    ...state.docs.map((doc) => {
      const ext = doc.source.includes(".") ? doc.source.split(".").pop().slice(0, 4) : "?";
      const meta = doc.pending
        ? t("{0} · analysing the content…", formatSize(doc.size))
        : [formatSize(doc.size), doc.words ? t("{0} words", doc.words.toLocaleString(LOCALE)) : null, doc.note || doc.title]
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
          : h("button", { class: "round", type: "button", "aria-label": t("Remove {0}", doc.source), title: t("Remove"), onclick: () => removeDoc(doc) }, "✕"),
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
  if (!res.ok) throw new Error(data?.detail ? tMsg(data.detail) : t("Error {0}", res.status));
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
      toast(t("“{0}”: {1}", file.name, err.message), true);
    }
    renderDocs();
  }
}

function applySuggestion(doc) {
  const filled = [];
  if (!$("name").value.trim() && doc.suggest?.name) {
    $("name").value = doc.suggest.name;
    filled.push(t("the name"));
    runCheck();
  }
  if (!$("desc").value.trim() && doc.suggest?.description) {
    $("desc").value = doc.suggest.description.slice(0, 240);
    $("desc").dataset.auto = "1"; // provisional: once the description is entered, it provides the tagline
    $("desc-count").textContent = String($("desc").value.length);
    filled.push(t("the tagline"));
  }
  if (filled.length) toast(tn(filled.length, "{0} suggested from “{1}”: editable.", "{0} suggested from “{1}”: editable.", filled.join(t(" and ")), doc.source));
  renderWsTitle();
}

async function removeDoc(doc) {
  state.docs = state.docs.filter((d) => d !== doc);
  renderDocs();
  try {
    await api(`/api/uploads/${doc.id}/remove`, { method: "POST", body: {} });
  } catch {
    /* harmless: the temporary upload is deleted when the Studio stops */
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

/* ---------- step 2: template ---------- */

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
      tpl.recommended ? h("span", { class: "badge" }, t("Recommended")) : null,
      h("strong", {}, tMsg(tpl.title)),
      h("p", {}, tMsg(tpl.summary)),
      tpl.features.length ? h("ul", {}, tpl.features.map((f) => h("li", {}, tMsg(f)))) : null,
    ),
  );
  const other = h(
    "div",
    { class: "tpl info" },
    h("strong", {}, t("Another stack?")),
    h(
      "p",
      {},
      t("Node, Go, .NET, command-line tool… In Claude Code, run "),
      code("/app-harness:new-app"),
      t(" describing the stack you want: quality hooks, agents and the development cycle adapt."),
    ),
  );
  $("templates").replaceChildren(...cards, other);
}

/* ---------- step 3: colour and options ---------- */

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
        t(label),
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
  if (key === "git" && !tools.git.ok) return { ok: false, why: t("Git is not installed on this computer.") };
  if ((key === "install" || key === "gates") && !tools.uv.ok) return { ok: false, why: t("uv is not installed on this computer.") };
  if (key === "gates" && !state.options.install) return { ok: false, why: t("Requires installing the dependencies.") };
  if (key === "develop") {
    if (!state.env.agent?.ready) return { ok: false, why: tMsg(state.env.agent?.why) || t("Developer agent unavailable.") };
    if (!$("brief").value.trim() && !state.docs.length) {
      return { ok: false, why: t("Describe the application in step 1 (or attach a document): that is what the agent builds.") };
    }
  }
  if (key === "diagnostic" && !(optionAvailability("develop").ok && state.options.develop)) {
    return { ok: false, why: t("Requires the “Build the application (Developer agent)” option: the diagnostic covers its exchanges with Claude.") };
  }
  if (key === "deploy" && !tools.docker.ok) return { ok: false, why: t("Docker is not installed on this computer.") };
  if (key === "deploy" && !tools.docker.running) return { ok: false, why: t("Docker Desktop is stopped: start it, then “Refresh”.") };
  if (key === "deploy" && (!tools.uv.ok || !state.options.install)) return { ok: false, why: t("Requires installing the dependencies.") };
  if (key === "azure") {
    const azure = state.env.azure;
    if (!azure?.enabled) return { ok: false, why: t("Azure DevOps is not configured: see “Connections”.") };
    if (!azure.ready) return { ok: false, why: t("Azure DevOps token missing: save it in “Connections”.") };
  }
  if (key === "kube") {
    const cluster = state.env.kube;
    if (!cluster?.enabled) return { ok: false, why: t("Kubernetes is not configured: see “Connections”.") };
    if (!cluster.ready) return { ok: false, why: t("Kubernetes token missing: save it in “Connections”.") };
    if (!optionAvailability("publish").ok || !state.options.publish) {
      return { ok: false, why: t("Requires the “Publish the image (JFrog)” option: the cluster pulls the image from JFrog.") };
    }
  }
  if (key === "publish") {
    const jfrog = state.env.jfrog;
    if (!jfrog?.enabled) return { ok: false, why: t("JFrog is not configured: see “Connections”.") };
    if (!tools.docker.running) return { ok: false, why: t("Docker Desktop is stopped: start it, then “Refresh”.") };
    if (!tools.uv.ok || !state.options.install) return { ok: false, why: t("Requires installing the dependencies.") };
    if (!jfrog.ready) {
      return { ok: false, why: t("Docker is not signed in to {0}: save the token in “Connections”.", jfrog.target.split("/")[0]) };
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

/* ---------- Docker prefix ---------- */

const DOCKER_PREFIX = /^[a-z0-9](?:[a-z0-9-]{0,18}[a-z0-9])?$/;
const dockerPrefix = () => $("docker-prefix").value.trim().toLowerCase().replace(/^-+|-+$/g, "");

function dockerName() {
  const slug = state.check?.slug ?? t("<name>");
  const prefix = dockerPrefix();
  return !prefix || slug === prefix || slug.startsWith(`${prefix}-`) ? slug : `${prefix}-${slug}`;
}

function renderDocker() {
  const input = $("docker-prefix");
  const prefix = dockerPrefix();
  const valid = !prefix || DOCKER_PREFIX.test(prefix);
  input.setCustomValidity(valid ? "" : t("invalid"));
  input.setAttribute("aria-invalid", String(!valid));
  $("docker-hint").replaceChildren(
    valid
      ? h("span", {}, t("Compose project, containers and image: "), code(dockerName()), prefix ? "" : t(" (no prefix)"))
      : t("Lowercase letters, digits and hyphens only, 20 characters at most."),
  );
  return valid;
}

/* ---------- preview (workspace) ---------- */

/* Tagline entered; otherwise the description's. A tagline taken from a document gives way to the description. */
const typedTagline = () => ($("desc").dataset.auto && $("brief").value.trim() ? "" : $("desc").value.trim());
const tagline = () => typedTagline() || taglineFrom($("brief").value);

function renderPreview() {
  if (state.route.name === "app") return; // the preview then shows the open application
  const name = $("name").value.trim();
  $("pv-name").textContent = name || t("My application");
  $("pv-desc").textContent = tagline() || state.env?.default_description || "";
  $("preview").dataset.accent = state.accent;
  const tpl = state.templates.find((x) => x.id === state.template);
  const pending = () => h("span", { class: "muted" }, t("to be defined"));
  const lines = $("brief").value.trim() ? $("brief").value.trim().split("\n").length : 0;
  const facts = [
    [serverMode() ? t("Repository") : t("Folder"), state.check?.dest ? code(serverMode() ? `${state.env.server.org}/${state.check.slug}` : state.check.dest) : pending()],
    [t("Template"), tpl ? tMsg(tpl.title) : state.template],
    [t("Banner"), t(accentInfo(state.accent)[1])],
    ["Docker", state.check?.slug ? code(dockerName()) : pending()],
    [t("Description"), lines ? tn(lines, "{0} line", "{0} lines", lines) : h("span", { class: "muted" }, t("to be written"))],
    [t("Documents"), state.docs.length ? t("{0} (read by the agent)", state.docs.length) : h("span", { class: "muted" }, t("none"))],
  ];
  $("pv-facts").replaceChildren(...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  renderDocker();
}

function renderWsTitle() {
  if (state.route.name !== "new") return;
  $("ws-title").textContent = $("name").value.trim() || t("New application");
  $("ws-dot").dataset.accent = state.accent;
  $("ws-dot").textContent = initials($("name").value.trim() || "N A");
}

/* ---------- step 4: summary and creation ---------- */

function renderRecap() {
  if (state.job) return;
  const opts = effectiveOptions();
  const chosen = visibleOptions().filter((o) => opts[o.key]).map((o) => optionTitle(o).toLowerCase());
  const [, label, color] = accentInfo(state.accent);
  const brief = $("brief").value.trim();
  const rows = [
    [t("Name"), $("name").value.trim()],
    [serverMode() ? t("Repository") : t("Folder"), code(serverMode() ? `${state.env?.server?.org}/${state.check?.slug ?? ""}` : state.check?.dest ?? "")],
    [t("Template"), tMsg(state.templates.find((x) => x.id === state.template)?.title ?? state.template)],
    [t("Tagline"), tagline() || h("span", { class: "muted" }, t("default text"))],
    [t("Description"), brief ? h("div", { class: "fs-md fs-md-sm" }, markdown(brief)) : h("span", { class: "muted" }, t("none (documents only)"))],
    [t("Documents"), state.docs.length ? state.docs.map((d) => d.source).join(", ") : h("span", { class: "muted" }, t("none"))],
    [t("Banner"), h("span", {}, h("span", { class: "sw", style: { "--sw": color } }), label)],
    ["Docker", code(dockerName())],
    [t("Then"), chosen.length ? chosen.join(", ") : h("span", { class: "muted" }, t("file generation only"))],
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
        tech: state.check?.tech ?? $("tech").value.trim(),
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
  if (!id || state.job?.id !== id) return; // the wizard has moved on to another application: the hourglass follows that one
  try {
    const job = await api(`/api/jobs/${id}`);
    if (state.job?.id !== id) return;
    state.job = { ...job, cancelling: state.job.cancelling };
  } catch (err) {
    toast(t("Tracking temporarily interrupted: {0}", err.message), true);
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
    ok: t("Application created."),
    warn: t("Application created, with points to check."),
    fail: t("Creation failed."),
    cancelled: t("Generation stopped: what had been built is deleted."),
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
      h("h3", {}, t("Generation stopped")),
      h("p", {}, job.error || t("What had been built is deleted.")),
      diagnosticBlock(job),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: retry }, t("← Resume editing and restart"))),
    );
    return;
  }
  if (job.status === "fail" || !job.app) {
    box.replaceChildren(
      h("h3", {}, t("Creation failed")),
      h("p", {}, job.error || t("See the log above.")),
      diagnosticBlock(job),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: retry }, t("← Fix and try again"))),
    );
    return;
  }
  const app = state.apps.find((a) => a.id === job.app.id) ?? job.app;
  const issues = job.steps.filter((s) => s.status === "warn" || s.status === "fail");
  setChildren(
    box,
    h("h3", {}, job.status === "ok" ? t("“{0}” is ready", app.name) : t("“{0}” is created, with points to check", app.name)),
    serverMode() ? null : h("p", {}, t("Folder: "), code(app.path)),
    issues.length ? h("ul", {}, issues.map((s) => h("li", {}, `${tMsg(s.label)}: ${tMsg(s.detail)}`))) : null,
    diagnosticBlock(job),
    job.deployed
      ? h("p", {}, h("span", { class: "deployed" }, t("Online: ")), " ", h("a", { href: job.deployed, target: "_blank", rel: "noopener" }, job.deployed))
      : null,
    h("div", { class: "btns" }, h("a", { class: "btn main", href: `#/app/${app.id}` }, t("Open the application page →"))),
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
      t("The Developer agent built the application. To evolve it, add a request (addition, correction, improvement…) in the Description tab of its page."),
    );
  return analyze
    ? h(
        "p",
        { class: "muted" },
        t("Next step: open the folder in Claude Code and run "),
        code("/app-harness:analyze"),
        t("; the agent reads the description ("),
        code(".harness/specs/besoin.md"),
        t(", with its history) and the documents, then proposes requirements, questions and a breakdown."),
      )
    : h("p", { class: "muted" }, t("Next step: open the folder in Claude Code and run "), code("/app-harness:spec"), t(" to describe your first feature."));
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
  for (const id of ["name", "tech", "desc", "brief", "parent"]) $(id).value = "";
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
      toast(t("“{0}” continues in the background: follow it in the hourglass.", state.job.name));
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
      showError(t("Documents are being read: please wait a moment."));
      return;
    }
    const check = await checkName();
    if (!check?.ok) {
      showError(check?.message ? tMsg(check.message) : t("Give the application a name."));
      $(check?.field === "parent" ? "parent" : "name").focus();
      return;
    }
  }
  if (state.step === 2 && !renderDocker()) {
    showError(t("Invalid Docker prefix: lowercase letters, digits and hyphens, 20 characters at most."));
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
  // new name: the technical name and the folder are recomputed (in the chosen base folder)
  if (state.folderManual) state.folderBase = splitFolder($("parent").value) || state.folderBase;
  state.folderManual = false;
  renderSteps();
  renderPreview();
  renderWsTitle();
  runCheck();
});
$("tech").addEventListener("input", () => {
  state.maxStep = 0;
  // chosen technical name: the folder becomes <base folder>\<technical name>
  if (state.folderManual) state.folderBase = splitFolder($("parent").value) || state.folderBase;
  state.folderManual = false;
  renderSteps();
  renderPreview();
  runCheck();
});
$("parent").addEventListener("input", () => {
  state.maxStep = 0;
  state.folderManual = true;
  renderSteps();
  runCheck();
});
$("desc").addEventListener("input", () => {
  delete $("desc").dataset.auto; // edited by hand: this is the intended tagline
  $("desc-count").textContent = String($("desc").value.length);
  renderPreview();
});
$("brief").addEventListener("input", () => {
  $("brief-count").textContent = $("brief").value.length.toLocaleString(LOCALE);
  renderPreview();
});
mdToggle($("brief"), $("brief-preview"), $("brief-write"), $("brief-show"));

/* ---------- home: the idea is typed directly, then the wizard opens with the description filled in ---------- */

function startFromIdea(text, name = "") {
  if (text.trim() && !state.job) {
    $("brief").value = text.trim();
    $("brief").dispatchEvent(new Event("input"));
    if (name && !$("name").value.trim()) {
      $("name").value = name;
      $("name").dispatchEvent(new Event("input"));
    }
  }
  location.hash = "#/new";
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
  $("home-title").textContent = `${hour >= 18 || hour < 5 ? t("Good evening") : t("Hello")}${first ? ` ${first}` : ""}`;
  const day = now.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" });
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
        h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, t("Open the application ↗")),
        actionButton(t("■ Stop"), t("Stopping…"), async () => {
          await post("stop");
          toast(t("“{0}” is stopped.", app.name));
          await refreshApps();
        }),
      ]
    : actionButton(
        t("▶ Start"),
        t("Starting…"),
        async () => {
          const { url } = await post("run");
          toast(t("“{0}” is running at {1}", app.name, url));
          window.open(url, "_blank", "noopener");
          await refreshApps();
        },
        { class: "btn main", disabled: missing },
      );
  if (serverMode() && app.can_manage === false) {
    const open = app.url ? h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, t("Open the application ↗")) : null;
    return h("div", { class: "btns" }, open, ...serverLinks(app));
  }
  if (serverMode()) return h("div", { class: "btns" }, launch, ...serverLinks(app));
  return h(
    "div",
    { class: "btns" },
    launch,
    actionButton(t("Folder"), t("Opening…"), () => post("open", { target: "folder" }), { disabled: missing }),
    state.env?.tools.vscode.ok ? actionButton("VS Code", t("Opening…"), () => post("open", { target: "code" }), { disabled: missing }) : null,
    copyButton(t("Copy the command"), command, t("Start command copied.")),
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
          toast(t("Cannot copy: the text is shown in the button's tooltip."), true);
        }
      },
    },
    label,
  );
}

function serverLinks(app) {
  if (!app.repo) return [];
  return [
    h("a", { class: "btn", href: app.repo, target: "_blank", rel: "noopener" }, t("Repository ↗")),
    copyButton(t("Copy git clone"), `git clone ${app.clone}`, t("git clone command copied.")),
    app.azure_repo ? h("a", { class: "btn", href: app.azure_repo, target: "_blank", rel: "noopener" }, t("Azure DevOps ↗")) : null,
    app.azure_pipeline ? h("a", { class: "btn", href: app.azure_pipeline, target: "_blank", rel: "noopener" }, t("Pipeline ↗")) : null,
    app.kube_url ? h("a", { class: "btn", href: app.kube_url, target: "_blank", rel: "noopener", title: t("Namespace {0}", app.kube_namespace) }, t("Kubernetes ↗")) : null,
  ];
}

function forgetButton(app) {
  return h(
    "button",
    {
      class: "btn danger",
      type: "button",
      title: t("Removes the application from the list (the folder and the repository are kept)"),
      onclick: async (event) => {
        const button = event.currentTarget;
        if (!button.hasAttribute("data-armed")) {
          button.setAttribute("data-armed", "");
          button.textContent = t("Confirm removal?");
          setTimeout(() => {
            button.removeAttribute("data-armed");
            button.textContent = t("Remove from the list");
          }, 3500);
          return;
        }
        try {
          await api(`/api/apps/${app.id}/forget`, { method: "POST", body: {} });
          toast(t("“{0}” removed from the list (folder kept).", app.name));
          location.hash = "#/apps";
          await refreshApps();
        } catch (err) {
          toast(err.message, true);
        }
      },
    },
    t("Remove from the list"),
  );
}

const PURGE_MARKS = { todo: "•", ok: "✓", fail: "✗", skip: "–", manual: "↗" };

function purgeList(items) {
  return h("ul", { class: "fs-purge" }, items.map((i) =>
    h("li", { class: `fs-purge-${i.status}` }, h("span", { "aria-hidden": "true" }, PURGE_MARKS[i.status] || "•"), " ", tMsg(i.label), i.detail ? h("small", {}, `: ${tMsg(i.detail)}`) : null)));
}

/* Permanent deletion: list of what goes, name to retype, then a step-by-step report. */
async function openDeleteDialog(app, { after } = {}) {
  let plan;
  try {
    plan = (await api(`/api/apps/${app.id}/delete`, { method: "POST", body: { dry_run: true } })).items;
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const input = h("input", { id: "purge-name", type: "text", autocomplete: "off", spellcheck: "false" });
  const go = h("button", { class: "btn danger", type: "submit", disabled: true }, t("Delete permanently"));
  const body = h("div", { class: "fs-purge-body" },
    h("p", {}, t("Deleted:")),
    purgeList(plan.filter((i) => i.status === "todo")),
    plan.some((i) => i.status === "skip")
      ? [h("p", {}, t("Kept:")), purgeList(plan.filter((i) => i.status === "skip"))]
      : null,
    plan.some((i) => i.status === "manual")
      ? [h("p", {}, t("Still to delete by hand (external services):")), purgeList(plan.filter((i) => i.status === "manual"))]
      : null,
    h("p", { class: "fs-purge-warn" }, t("Irreversible: the application's code, git history and data are lost.")),
    h("label", { for: "purge-name" }, t("To confirm, type the application's name: "), h("strong", {}, app.name)),
    input,
  );
  const cancel = h("button", { class: "btn", type: "button", onclick: () => dialog.close() }, t("Cancel"));
  const form = h("form", { method: "dialog", class: "fs-purge-form" },
    h("h2", { class: "h3", id: "purge-title" }, t("Delete “{0}”", app.name)), body, h("div", { class: "btns" }, cancel, go));
  const dialog = h("dialog", { class: "fs-purge-dialog", "aria-labelledby": "purge-title" }, form);
  input.addEventListener("input", () => { go.disabled = input.value.trim() !== app.name; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (go.disabled) return;
    go.disabled = true;
    input.disabled = true;
    go.textContent = t("Deleting…");
    try {
      const res = await api(`/api/apps/${app.id}/delete`, { method: "POST", body: { confirm: input.value.trim() } });
      body.replaceChildren(h("p", {}, res.ok ? t("Application deleted:") : t("Deletion incomplete:")), purgeList(res.items));
      go.remove();
      cancel.textContent = t("Close");
      toast(res.ok ? t("“{0}” deleted.", app.name) : t("“{0}”: deletion incomplete, see the details.", app.name), !res.ok);
      if (res.ok) dialog.addEventListener("close", () => (after ? after() : (location.hash = "#/apps")));
      await refreshApps();
    } catch (err) {
      toast(err.message, true);
      go.disabled = false;
      input.disabled = false;
      go.textContent = t("Delete permanently");
    }
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  input.focus();
}

function deleteButton(app) {
  return h("button", { class: "btn danger", type: "button", onclick: () => openDeleteDialog(app) }, t("Delete the application…"));
}

/* ---------- applications: cards and list ---------- */

const taskFor = (app) => state.tasks.find((x) => x.status === "running" && x.app?.id === app.id);
const isMine = (app) => serverMode() && app.owner && app.owner === state.env?.user?.login;
const appStatus = (app) => (taskFor(app) ? "run" : app.url ? "on" : "off");
const STATUS_TEXT = { run: t("Running"), on: t("Online"), off: t("Stopped") };

function appCard(app) {
  const task = taskFor(app);
  const status = appStatus(app);
  const owner = isMine(app) ? t("you") : app.owner_name;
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
        t("Created on {0}{1}", formatDate(app.created), owner ? t(" by {0}", owner) : ""),
        app.brief_versions ? t(" · description v{0}", app.brief_versions) : "",
      ),
      app.exists === false ? h("p", { class: "form-error" }, t("Folder not found (moved or deleted).")) : null,
    ),
    app.direct ? h("p", { class: "fs-app-direct" }, t("Direct access: "), h("a", { href: app.direct, target: "_blank", rel: "noopener" }, app.direct.replace(/^https?:\/\//, "").replace(/\/$/, ""))) : null,
    h(
      "div",
      { class: "fs-app-foot" },
      task ? h("button", { class: "btn", type: "button", onclick: () => openTasks(task.id) }, t("See the agent log")) : cardActions(app),
      h("span", { class: "spacer" }),
      app.exists === false ? null : h("a", { class: "btn ghost", href: `#/app/${app.id}/code`, title: t("See the generated code and its history") }, t("</> Code")),
      app.repo ? h("a", { class: "btn ghost", href: app.repo, target: "_blank", rel: "noopener", title: t("Repository in Forgejo") }, t("Forgejo ↗")) : null,
      h("a", { class: "btn ghost", href: `#/app/${app.id}` }, t("Details →")),
    ),
  );
}

/** Start / Open / Stop straight from the card (the application page keeps the other actions). */
function cardActions(app) {
  const canManage = !(serverMode() && app.can_manage === false);
  const post = (action) => api(`/api/apps/${app.id}/${action}`, { method: "POST", body: {} });
  if (app.url) {
    return [
      h("a", { class: "btn main", href: app.url, target: "_blank", rel: "noopener" }, t("Open ↗")),
      canManage
        ? actionButton(t("■ Stop"), t("Stopping…"), async () => {
            await post("stop");
            toast(t("“{0}” is stopped.", app.name));
            await refreshApps();
          }, { class: "btn ghost", title: t("Stop the application") })
        : null,
    ];
  }
  if (!canManage || app.exists === false) return null;
  return actionButton(t("▶ Start"), t("Starting…"), async () => {
    const { url } = await post("run");
    toast(t("“{0}” is running at {1}", app.name, url));
    window.open(url, "_blank", "noopener");
    await refreshApps();
  }, { class: "btn main" });
}

const FILTERS = [
  ["all", t("All"), () => true],
  ["mine", t("Mine"), (a) => isMine(a)],
  ["on", t("Online"), (a) => appStatus(a) === "on"],
  ["off", t("Stopped"), (a) => appStatus(a) === "off"],
  ["run", t("Running"), (a) => appStatus(a) === "run"],
];

function renderApps() {
  $("apps-count").textContent = state.appsLoaded ? String(state.apps.length) : "…";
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
  const empty = (text) => h("div", { class: "fs-empty" }, text, " ", h("a", { href: "#/new" }, t("Create an application")));
  if (!state.appsLoaded) {
    const ghost = () => h("div", { class: "fs-app ghost", "aria-hidden": "true" }, h("div", { class: "fs-app-band" }), h("div", { class: "fs-app-body" }, h("i"), h("i"), h("i")));
    $("apps").replaceChildren(ghost(), ghost(), ghost());
    $("recent").replaceChildren(ghost(), ghost(), ghost());
    $("apps").setAttribute("aria-busy", "true");
    return;
  }
  $("apps").removeAttribute("aria-busy");
  $("apps").replaceChildren(...(list.length ? list.map(appCard) : [empty(state.apps.length ? t("No application matches.") : t("No applications yet."))]));
  $("recent").replaceChildren(...(state.apps.length ? state.apps.slice(0, 3).map(appCard) : [empty(t("No applications yet: the first one takes a few minutes to create."))]));
  state.appsKey = runningKey();
}

async function refreshApps() {
  try {
    state.apps = await api("/api/apps");
    state.appsLoaded = true;
  } catch (err) {
    toast(t("Application list unavailable: {0}", err.message), true);
  }
  renderApps();
  renderFigs();
  if (state.job && state.job.status !== "running") renderResult();
  if (state.route.name === "app") renderAppView();
}

$("refresh").addEventListener("click", async () => {
  await loadEnv(); // the mode (computer or server) decides the card buttons
  await refreshApps();
  toast(t("Information refreshed."));
});
$("apps-search").addEventListener("input", (e) => {
  state.search = e.target.value;
  renderApps();
});

/* ---------- application page (workspace) ---------- */

const APP_TABS = [
  ["apercu", t("Overview"), "◎"],
  ["update", t("Update"), "✎"],
  ["versions", t("Versions"), "⟲"],
  ["journal", t("Agent log"), "≡"],
  ["code", t("Code"), "</>"],
];

function renderAppView() {
  clearTimeout(state.appTimer);
  const id = state.route.arg;
  const app = state.apps.find((a) => a.id === id);
  const body = $("app-body");
  if (!app) {
    $("ws-title").textContent = state.appsLoaded ? t("Application not found") : t("Loading…");
    $("app-title").textContent = state.appsLoaded ? t("Application not found") : t("Loading…");
    $("app-lead").textContent = "";
    $("app-tabs").replaceChildren();
    $("ws-tools").replaceChildren();
    body.replaceChildren(state.appsLoaded ? h("p", {}, t("It may have been removed from the list. "), h("a", { href: "#/apps" }, t("See the applications"))) : "");
    return;
  }
  const task = taskFor(app);
  const status = appStatus(app);
  $("ws-title").textContent = app.name;
  $("ws-dot").dataset.accent = app.accent;
  $("ws-dot").textContent = initials(app.name);
  $("ws-tools").replaceChildren(pill(status, STATUS_TEXT[status]), app.url ? h("a", { class: "btn", href: app.url, target: "_blank", rel: "noopener" }, t("Open ↗")) : "");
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
          h("span", { class: "t" }, label, key === "versions" && app.brief_versions ? h("small", {}, tn(app.brief_versions, "{0} request", "{0} requests", app.brief_versions)) : null),
        ),
      ),
    ),
  );
  $("app-title").textContent = APP_TABS.find(([k]) => k === state.appTab)[1];
  $("app-lead").textContent = t("Created on {0}{1} · template {2}", formatDate(app.created), app.owner_name ? t(" by {0}", isMine(app) ? t("you") : app.owner_name) : "", tMsg(state.templates.find((x) => x.id === app.template)?.title ?? app.template));
  renderAppPreview(app);
  if (state.appTab === "update") renderAppUpdate(app, body);
  else if (state.appTab === "versions") renderAppVersions(app, body);
  else if (state.appTab === "journal") renderAppJournal(app, body);
  else if (state.appTab === "code") renderAppCode(app, body);
  else renderAppOverview(app, body, task);
}

function renderAppPreview(app) {
  $("pv-name").textContent = app.name;
  $("pv-desc").textContent = app.description || "";
  $("preview").dataset.accent = app.accent;
  const facts = [
    [serverMode() ? t("Repository") : t("Folder"), serverMode() ? (app.repo ? h("a", { href: app.repo, target: "_blank", rel: "noopener" }, `${state.env.server.org}/${app.slug}`) : "—") : code(app.path)],
    ["Package", code(app.package)],
    [t("Banner"), t(accentInfo(app.accent)[1])],
    [t("Description"), app.brief_versions ? t("version {0}", app.brief_versions) : h("span", { class: "muted" }, t("none"))],
    [t("Online"), app.url ? h("a", { href: app.url, target: "_blank", rel: "noopener" }, app.url.replace(/^https?:\/\//, "")) : h("span", { class: "muted" }, t("no"))],
  ];
  $("pv-facts").replaceChildren(...facts.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}

/* ---------- Code tab: files, content and Git history of the application (read only) ---------- */
const codeApi = (app, what, query = "") => api(`/api/apps/${app.id}/code/${what}${query}`);
const bytes = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${sizeFormat.format(n / 1024)} KB` : `${sizeFormat.format(n / 1048576)} MB`);

async function renderAppCode(app, body) {
  if (state.code?.appId !== app.id) state.code = { appId: app.id, view: "files", filter: "", file: null, commit: null };
  const view = state.code;
  const bar = h("div", { class: "code-bar" });
  const main = h("div", { class: "code-main", "aria-live": "polite" }, h("p", { class: "muted" }, t("Loading…")));
  body.replaceChildren(bar, main);
  let tree;
  let hist;
  try {
    [tree, hist] = await Promise.all([view.tree ?? codeApi(app, "tree"), view.history ?? codeApi(app, "history")]);
  } catch (err) {
    main.replaceChildren(h("p", { class: "form-error" }, err.message));
    return;
  }
  view.tree = tree;
  view.history = hist;
  if (state.route.arg !== app.id || state.appTab !== "code") return;
  const seg = (key, label, n) =>
    h("button", { type: "button", "aria-pressed": String(view.view === key), onclick: () => { view.view = key; renderAppCode(app, body); } }, label, h("span", { class: "n" }, n));
  setChildren(
    bar,
    h("div", { class: "fs-seg", role: "group", "aria-label": t("Code view") }, seg("files", t("Files"), tree.files.length), seg("history", t("History"), hist.commits.length)),
    hist.branch ? h("span", { class: "code-branch", title: t("Current branch") }, "⎇ ", hist.branch) : null,
    h("span", { class: "spacer" }),
    hist.forgejo ? h("a", { class: "btn", href: hist.forgejo, target: "_blank", rel: "noopener" }, t("Open in Forgejo ↗")) : null,
    hist.remote && hist.remote !== hist.forgejo ? h("a", { class: "btn", href: hist.remote, target: "_blank", rel: "noopener" }, t("Remote repository ↗")) : null,
    !serverMode() && app.path ? actionButton(t("Open the folder"), t("Opening…"), () => api(`/api/apps/${app.id}/open`, { method: "POST", body: { target: "folder" } })) : null,
  );
  if (view.view === "history") return renderCodeHistory(app, main, hist);
  renderCodeFiles(app, main, tree);
}

function renderCodeFiles(app, main, tree) {
  const view = state.code;
  const search = h("input", { class: "fs-search", type: "search", placeholder: t("Filter the files…"), "aria-label": t("Filter the files"), value: view.filter });
  const list = h("ul", { class: "code-files", role: "list" });
  const pane = h("div", { class: "code-pane" });
  const fill = () => {
    const q = view.filter.trim().toLowerCase();
    const files = tree.files.filter((f) => !q || f.path.toLowerCase().includes(q));
    list.replaceChildren(
      ...files.map((f) => {
        const cut = f.path.lastIndexOf("/");
        return h("li", {},
          h("button", { type: "button", "aria-current": view.file === f.path ? "true" : null, title: f.path, onclick: () => { view.file = f.path; fill(); openFile(); } },
            h("span", { class: "dir" }, cut >= 0 ? f.path.slice(0, cut + 1) : ""), h("b", {}, f.path.slice(cut + 1))));
      }),
    );
    if (!files.length) list.append(h("li", { class: "muted" }, t("No file matches.")));
  };
  const openFile = async () => {
    if (!view.file) {
      pane.replaceChildren(h("p", { class: "muted" }, t("Choose a file on the left to read it.")));
      return;
    }
    pane.replaceChildren(h("p", { class: "muted" }, t("Loading…")));
    try {
      const file = await codeApi(app, "file", `?path=${encodeURIComponent(view.file)}`);
      const head = h("div", { class: "code-head" }, h("code", {}, file.path), h("span", { class: "muted" }, bytes(file.size)),
        file.text != null ? copyButton(t("Copy"), file.text, t("File copied.")) : null);
      if (file.text == null) {
        pane.replaceChildren(head, h("p", { class: "muted" }, file.reason === "binary" ? t("Binary file: not shown.") : t("File too large to be shown.")));
        return;
      }
      const lines = file.text.split("\n");
      pane.replaceChildren(head, h("pre", { class: "code-text", dir: "ltr", tabindex: "0" },
        h("code", {}, ...lines.map((line, i) => h("span", { class: "ln", "data-n": String(i + 1) }, line || " ")))));
    } catch (err) {
      pane.replaceChildren(h("p", { class: "form-error" }, err.message));
    }
  };
  search.addEventListener("input", () => {
    view.filter = search.value;
    fill();
  });
  if (!view.file) view.file = tree.files.find((f) => /(^|\/)README\.md$/i.test(f.path))?.path ?? tree.files[0]?.path ?? null;
  fill();
  openFile();
  main.replaceChildren(
    h("div", { class: "code-grid" }, h("div", { class: "code-side" }, search, list,
      tree.truncated ? h("p", { class: "hint" }, t("Only the first {0} files are listed.", tree.files.length)) : null,
      tree.source === "folder" ? h("p", { class: "hint" }, t("No Git repository: files of the folder.")) : null), pane),
  );
}

function renderCodeHistory(app, main, hist) {
  const view = state.code;
  if (!hist.git) {
    main.replaceChildren(h("p", { class: "muted" }, t("This application has no Git repository (the “Git repository” option was not chosen).")));
    return;
  }
  if (!hist.commits.length) {
    main.replaceChildren(h("p", { class: "muted" }, t("No change recorded yet: the Git repository has no commit (the “Git repository” option commits at the end of the creation).")));
    return;
  }
  const pane = h("div", { class: "code-pane" });
  const list = h("ol", { class: "code-commits" },
    ...hist.commits.map((c) =>
      h("li", {}, h("button", { type: "button", "aria-current": view.commit === c.hash ? "true" : null, onclick: () => { view.commit = c.hash; renderCodeHistory(app, main, hist); } },
        h("b", {}, c.subject), h("small", {}, `${c.hash.slice(0, 8)} · ${c.author} · ${dateTimeFormat.format(new Date(c.date))}`)))));
  main.replaceChildren(h("div", { class: "code-grid" }, h("div", { class: "code-side" }, list), pane));
  if (!view.commit) {
    pane.replaceChildren(h("p", { class: "muted" }, t("Choose a change on the left to see what it modified.")));
    return;
  }
  pane.replaceChildren(h("p", { class: "muted" }, t("Loading…")));
  codeApi(app, "commit", `?hash=${view.commit}`)
    .then((c) => {
      const lines = c.text.split("\n");
      const kind = (l) => (l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : l.startsWith("@@") ? "hunk" : l.startsWith("diff ") ? "file" : null);
      pane.replaceChildren(h("pre", { class: "code-text diff", dir: "ltr", tabindex: "0" },
        h("code", {}, ...lines.map((l) => h("span", { class: kind(l) }, l || " ")))),
        c.truncated ? h("p", { class: "hint" }, t("Change cut: too long to be shown entirely.")) : null);
    })
    .catch((err) => pane.replaceChildren(h("p", { class: "form-error" }, err.message)));
}

/* Export: Docker image(s) + Windows/Linux scripts (push to a registry, Docker Compose + .env, Kubernetes). */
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
  withImage.checked = state.env?.export?.include_image !== false; // Settings > Export and deployment
  const result = done
    ? h(
        "div",
        { class: "fs-export-done" },
        h("p", {}, t("✓ Export ready"), done.size ? ` (${bytesText(done.size)})` : "", " : ", code(done.folder)),
        done.notes?.length ? h("p", { class: "muted" }, done.notes.join(" ")) : null,
        h(
          "div",
          { class: "btns" },
          done.download
            ? actionButton(t("Download the .zip"), t("Downloading…"), () => downloadExport(done.download, done.archive.split(/[\\/]/).pop()))
            : null,
          serverMode() ? null : actionButton(t("Open the folder"), t("Opening…"), () => api(`/api/apps/${app.id}/open`, { method: "POST", body: { target: "export", folder: done.folder } })),
          copyButton(t("Copy the path"), done.folder, t("Export path copied.")),
        ),
      )
    : null;
  return h(
    "div",
    { class: "fs-card fs-stack" },
    h("h2", { class: "h3" }, t("Export to deploy elsewhere")),
    h(
      "p",
      { class: "muted" },
      t("Docker image and Windows (.ps1) and Linux (.sh) scripts: push the image to a registry, deploy with Docker Compose (docker-compose.yml + .env) or to Kubernetes (kubectl). The administrator password is set in .env."),
    ),
    h("label", { class: "fs-check", for: withImage.id }, withImage, t(" Include the image (.tar file, several hundred MB)")),
    h(
      "div",
      { class: "btns" },
      actionButton(t("⇪ Export the image and the scripts"), t("Exporting…"), async () => {
        const data = await api(`/api/apps/${app.id}/export`, { method: "POST", body: { include_image: withImage.checked } });
        state.exports = { ...(state.exports ?? {}), [app.id]: data };
        toast(t("Export ready."));
        renderAppView();
      }),
    ),
    result,
  );
}

/* Change requests saved but not yet built: the Developer agent integrates them into the existing code, the checks
   run, then the new version is committed and redeployed (the code is put back if anything fails). */
function integrateCard(app) {
  const count = app.brief_pending || 0;
  if (!count || app.exists === false) return null;
  const button = h("button", { class: "btn main", type: "button" }, t("Integrate the requests"));
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await api(`/api/apps/${app.id}/integrate`, { method: "POST", body: {} });
      toast(t("Integration started: follow the Developer agent in the agent log."));
      state.appTab = "journal";
      await pollTasks();
      await refreshApps();
    } catch (err) {
      toast(err.message, true);
      button.disabled = false;
    }
  });
  return h(
    "div",
    { class: "fs-card fs-stack" },
    h("h2", { class: "h3" }, tn(count, "{0} request to integrate", "{0} requests to integrate", count)),
    h(
      "p",
      { class: "hint" },
      serverMode()
        ? t("The Developer agent changes the existing code, then the checks run. If they pass, the new version is pushed to the repository and redeployed; the application's data is kept. Otherwise nothing changes in the application in service.")
        : t("The Developer agent changes the existing code, then the checks run. If they pass, the new version is committed; otherwise the code is put back as it was."),
    ),
    h("div", { class: "btns" }, button),
  );
}

/* ---------- changes: one place to ask for a change, see the versions, go back, purge ---------- */

async function renderAppVersions(app, body) {
  const manage = !(serverMode() && app.can_manage === false);
  const task = taskFor(app);
  const box = h("div", { class: "fs-stack" }, h("p", { class: "muted" }, t("Loading the versions…")));
  body.replaceChildren(box);
  let data;
  try {
    data = await api(`/api/apps/${app.id}/versions`);
  } catch (err) {
    box.replaceChildren(h("p", { class: "form-error" }, err.message));
    return;
  }
  if (state.route.arg !== app.id || state.appTab !== "versions") return;
  const live = data.versions.find((v) => v.live);
  const started = async (message) => {
    toast(message);
    state.appTab = "journal";
    await pollTasks();
    await refreshApps();
  };

  // 2. the versions
  const act = async (path, payload, done) => {
    try {
      const result = await api(`/api/apps/${app.id}/${path}`, { method: "POST", body: payload });
      if (done) await done(result);
    } catch (err) {
      toast(err.message, true);
    }
  };
  const purge = (list, dataOnly, force = false) =>
    act("purge-versions", { versions: list, data_only: dataOnly, force }, async (result) => {
      toast(tn(result.purged.length, "{0} version purged.", "{0} versions purged.", result.purged.length) + (result.skipped.length ? ` ${t("Skipped: {0}", result.skipped.map((x) => `${x.version} (${x.why})`).join(", "))}` : ""), result.skipped.length > 0);
      renderAppVersions(app, body);
    });
  const lines = data.versions.map((v, index) => {
    const asked = v.requests.length ? v.requests : [];
    const buttons = [];
    if (manage && v.can_restore) {
      buttons.push(h("button", { class: "btn", type: "button", onclick: () => {
        if (!window.confirm(t("Go back to version {0}? The application restarts with the code of that version; the changes made since stay in the history but are undone.", v.version))) return;
        const withData = v.data > 0 && window.confirm(t("Also put back the data this version had ({0})? OK replaces the data entered since; Cancel keeps the current data.", bytesText(v.data)));
        act("rollback", { version: v.version, restore_data: withData }, () => started(t("Going back to version {0}: follow the progress in the agent log.", v.version)));
      } }, t("Go back to this version")));
    }
    if (manage && v.commit) {
      buttons.push(h("button", { class: "btn", type: "button", onclick: () => {
        const name = window.prompt(t("Tag for version {0} (letters, digits, . _ -; empty to remove it):", v.version), v.tag || "");
        if (name === null) return;
        act("tag-version", { version: v.version, tag: name.trim() }, () => { toast(name.trim() ? t("Version {0} tagged “{1}”.", v.version, name.trim()) : t("Tag removed.")); renderAppVersions(app, body); });
      } }, v.tag ? t("Change the tag") : t("Tag this version")));
    }
    if (manage && data.server && !v.live && !v.purged) {
      buttons.push(h("button", { class: "btn", type: "button", onclick: () => {
        if (v.tag && !window.confirm(t("Version {0} is tagged “{1}”: tagged versions are meant to be kept. Purge it anyway?", v.version, v.tag))) return;
        if (window.confirm(t("Purge version {0}? Its image and its data copy are deleted and it can no longer be put back. Its line stays in the history.", v.version))) purge([v.version], false, Boolean(v.tag));
      } }, t("Purge")));
    } else if (manage && data.server && !v.live && v.data > 0) {
      buttons.push(h("button", { class: "btn", type: "button", onclick: () => purge([v.version], true) }, t("Free its data copy")));
    }
    return h(
      "details",
      { class: "fs-version", open: index === 0 ? true : null },
      h(
        "summary",
        {},
        h("b", {}, `v${v.version}`),
        v.tag ? h("span", { class: "fs-pill" }, `🏷 ${v.tag}`) : null,
        v.live ? h("span", { class: "fs-pill on" }, t("in service")) : null,
        v.purged ? h("span", { class: "fs-pill" }, t("purged")) : null,
        h("span", { class: "muted" }, ` ${v.initial ? t("Creation of the application") : (asked[0]?.text || "").split("\n")[0].slice(0, 90)}`),
        h("span", { class: "muted" }, ` · ${formatDate(v.at, true)}`),
      ),
      ...(asked.length
        ? asked.map((r) => h("div", { class: "fs-md" }, h("span", { class: `fs-pill fs-kind-${r.kind}` }, KIND_LABELS[r.kind] || r.kind), r.dropped ? h("span", { class: "fs-pill" }, t("undone")) : null, markdown(r.text)))
        : []),
      h("p", { class: "hint" }, [v.author, v.commit ? `commit ${v.commit}` : ""].filter(Boolean).join(" · "), v.data > 0 ? ` · ${t("data copy: {0}", bytesText(v.data))}` : ""),
      buttons.length ? h("div", { class: "btns" }, ...buttons) : null,
    );
  });

  // 3. purge the old ones in one go
  const purgeable = data.versions.filter((v) => !v.live && !v.purged && !v.tag);
  let purgeBox = null;
  if (manage && data.server && purgeable.length) {
    const keep = h("select", { id: "keep-versions" }, ...[1, 2, 3, 5].map((n) => h("option", { value: String(n), selected: n === 2 ? true : null }, String(n))));
    purgeBox = h(
      "div",
      { class: "fs-card fs-stack" },
      h("h2", { class: "h3" }, t("Free space: purge old versions")),
      h("p", { class: "hint" }, t("Each version keeps its image and a copy of the data taken just before the update. Purging deletes them; the version stays in the history but can no longer be put back. The version in service and the tagged versions are never purged here.")),
      h("div", { class: "btns" }, h("label", { for: "keep-versions" }, t("Keep the last")), keep, h("span", {}, t("previous versions")), h("button", { class: "btn", type: "button", onclick: () => {
        const older = purgeable.slice(Number(keep.value));
        if (!older.length) { toast(t("Nothing to purge.")); return; }
        if (window.confirm(tn(older.length, "Purge {0} version ({1})? Its image and data copy are deleted.", "Purge {0} versions ({1})? Their images and data copies are deleted.", older.length, older.map((v) => v.version).join(", ")))) purge(older.map((v) => v.version), false);
      } }, t("Purge the others"))),
    );
  }

  setChildren(
    box,
    task
      ? h("div", { class: "fs-banner" }, hourglass(), h("div", {}, h("b", {}, task.kind === "rollback" ? t("Going back to an earlier version") : t("Integrating the requests")), h("span", { class: "muted" }, ` · ${task.percent} %`)), h("button", { class: "btn", type: "button", onclick: () => { state.appTab = "journal"; renderAppView(); } }, t("See the agent log")))
      : null,
    live ? h("p", {}, h("b", {}, t("In service: version {0}", live.version))) : null,
    h("h2", { class: "fs-h2" }, t("Versions")),
    ...(lines.length ? lines : [h("p", { class: "muted" }, t("No version yet."))]),
    purgeBox,
    data.server ? null : h("p", { class: "hint" }, t("Going back to an earlier version and purging are available in server mode.")),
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
          h("div", {}, h("b", {}, task.kind === "evolve" ? t("Integrating the requests") : task.kind === "rollback" ? t("Going back to an earlier version") : t("Creating")), h("span", { class: "muted" }, ` · ${task.percent} %`)),
          h("button", { class: "btn", type: "button", onclick: () => { state.appTab = "journal"; renderAppView(); } }, t("See the agent log")),
        )
      : null,
    h(
      "div",
      { class: "fs-card fs-stack" },
      app.description ? h("p", { class: "fs-tagline" }, app.description) : null,
      appActions(app),
      app.deployed && app.deployed !== app.url ? h("p", {}, h("span", { class: "deployed" }, t("Deployed: ")), h("a", { href: app.deployed, target: "_blank", rel: "noopener" }, app.deployed)) : null,
      app.published ? h("p", { class: "published" }, t("Published to JFrog: "), code(app.published)) : null,
      app.exists === false ? h("p", { class: "form-error" }, t("Folder not found (moved or deleted).")) : null,
    ),
    h(
      "div",
      { class: "fs-card fs-stack" },
      h("h2", { class: "h3" }, t("Description")),
      app.brief
        ? h("div", { class: "fs-md fs-md-clip" }, markdown(app.brief))
        : h("p", { class: "muted" }, t("No description yet: describe what the application must do.")),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", onclick: () => { state.appTab = "update"; renderAppView(); } }, app.brief ? t("Read the description and prepare an update") : t("Write the description"))),
    ),
    manage && !task ? integrateCard(app) : null,
    serverMode() ? null : h("div", { class: "fs-card" }, nextStepHint(Boolean(app.brief), Boolean(app.agent?.ok))),
    manage && app.exists !== false && !task ? exportCard(app) : null,
    manage
      ? h("div", { class: "fs-danger" },
          h("p", {}, t("“Remove from the list” keeps the folder and the repository. “Delete” also erases the code, git, the containers and the data.")),
          h("div", { class: "btns" }, forgetButton(app), deleteButton(app)))
      : null,
  );
}

const KIND_HINTS = {
  ajout: t("Add … (feature, data, role, screen) and the related rules."),
  suppression: t("Remove … and what becomes unnecessary."),
  correction: t("Fix: … instead of …"),
  amelioration: t("Improve …: simpler, faster, clearer…"),
  revision: t("Full text that replaces the base and includes the previous requests."),
};

async function renderAppUpdate(app, body) {
  const manage = !(serverMode() && app.can_manage === false);
  const first = !app.brief_versions;
  const kinds = first ? ["revision"] : ["ajout", "suppression", "correction", "amelioration", "revision"];
  let kind = kinds[0];
  const textarea = h("textarea", { id: "app-brief", rows: 8, maxlength: 12000, spellcheck: "true", "aria-label": t("Request text (Markdown)") });
  const preview = h("div", { class: "fs-md", hidden: true });
  const writeBtn = h("button", { type: "button", "aria-pressed": "true" }, t("Write"));
  const showBtn = h("button", { type: "button", "aria-pressed": "false" }, t("Preview"));
  const count = h("span", {}, "0");
  const hint = h("span", {});
  const generate = Boolean(!first && app.agent && manage); // a described, built application: saving = generating the new version
  const save = h("button", { class: "btn main", type: "button", disabled: true }, t("Save"));
  const tagOn = h("input", { type: "checkbox", id: "update-tag-on" });
  const tagName = h("input", { type: "text", id: "update-tag", maxlength: 40, placeholder: t("e.g. stable-2026-12"), disabled: true, "aria-label": t("Tag name") });
  tagOn.addEventListener("change", () => { tagName.disabled = !tagOn.checked; if (tagOn.checked) tagName.focus(); });
  const kindButtons = kinds.map((k) =>
    h("button", { type: "button", "aria-pressed": String(k === kind), onclick: () => setKind(k) }, first ? t("Original version") : KIND_LABELS[k]),
  );
  const refresh = () => {
    count.textContent = textarea.value.length.toLocaleString(LOCALE);
    save.disabled = !textarea.value.trim() || (kind === "revision" && textarea.value.trim() === (app.brief || "").trim());
  };
  const setKind = (k, text) => {
    const wasRevision = kind === "revision";
    kind = k;
    kindButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(kinds[i] === k)));
    hint.textContent = first ? t("The application's first description.") : KIND_HINTS[k];
    if (text !== undefined) textarea.value = text;
    else if (k === "revision" && !textarea.value.trim()) textarea.value = app.brief || "";
    else if (wasRevision && k !== "revision" && textarea.value.trim() === (app.brief || "").trim()) textarea.value = "";
    textarea.placeholder = first ? t("I want an application that lets…") : KIND_HINTS[k];
    save.textContent = generate ? t("Validate and generate the new version") : k === "revision" && !first ? t("Save the revision") : first ? t("Save the description") : t("Add the request");
    refresh();
  };
  textarea.addEventListener("input", refresh);
  const showMode = mdToggle(textarea, preview, writeBtn, showBtn);
  // Writer's reference documents: the application's sources and documents attached for the occasion.
  const refs = [];
  const useSources = h("input", { type: "checkbox", id: "brief-use-sources", checked: true });
  const sourcesLabel = h("label", { class: "fs-ref-app", for: "brief-use-sources", hidden: true }, useSources, h("span", {}, ""));
  const refList = h("span", { class: "fs-ref-list" });
  const fileInput = h("input", { type: "file", multiple: true, hidden: true, "aria-label": t("Attach a reference document") });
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
            : h("button", { type: "button", class: "round", "aria-label": t("Remove {0}", r.source), onclick: () => { refs.splice(refs.indexOf(r), 1); drawRefs(); api(`/api/uploads/${r.id}/remove`, { method: "POST", body: {} }).catch(() => {}); } }, "✕"),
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
        toast(t("“{0}”: {1}", file.name, err.message), true);
      }
      drawRefs();
    }
    fileInput.value = "";
  });
  const refsBox = h(
    "div",
    { class: "fs-refs" },
    h("span", { class: "muted" }, generate ? t("Documents of this update:") : t("Writer's context:")),
    sourcesLabel,
    refList,
    fileInput,
    h("button", { class: "btn fs-btn-sm", type: "button", onclick: () => fileInput.click(), title: t("Specification, requirements, meeting notes… (PDF, Word, Excel, PowerPoint, text)") }, t("＋ Attach a document")),
  );
  const assist = assistBox({
    task: () => (kind === "revision" ? "rediger" : "demande"), // full text or the request alone
    label: t("Rephrase with the Writer agent"),
    getText: () => textarea.value,
    getContext: () => (kind === "revision" ? "" : app.brief || ""),
    getDocuments: () => ({
      documents: refs.filter((r) => !r.pending).map((r) => r.id),
      ...(useSources.checked && !sourcesLabel.hidden ? { app: app.id } : {}),
    }),
    onUse: (text, suggested) => setKind(kind !== "revision" && suggested && kinds.includes(suggested) ? suggested : kind, text),
  });
  let sinceBase = []; // requests made since the current base text (newest first), filled with the history
  const confirmRevision = () => {
    if (kind !== "revision" || first || !sinceBase.length) return true;
    const list = sinceBase.map((e) => t("version {0} ({1})", e.version, KIND_LABELS[e.kind] || e.kind)).reverse().join(", ");
    const waiting = sinceBase.filter((e) => e.built === false).map((e) => e.version).reverse();
    return window.confirm(
      waiting.length
        ? t("This full revision replaces the base text AND the requests made since: {0}. Everything this text does not repeat will be dropped, including requests not integrated yet (versions {1}): they will never be built. Save the revision anyway?", list, waiting.join(", "))
        : t("This full revision replaces the base text AND the requests made since: {0}. Everything this text does not repeat will be dropped. Save the revision anyway?", list),
    );
  };
  save.addEventListener("click", async () => {
    if (!confirmRevision()) return;
    save.disabled = true;
    try {
      const body = { kind, text: textarea.value, ...(kind === "revision" ? { confirm: true } : {}) };
      if (generate) {
        if (tagOn.checked && !tagName.value.trim()) throw new Error(t("Give a name to the tag, or untick the option."));
        await api(`/api/apps/${app.id}/change`, { method: "POST", body: { ...body, documents: refs.filter((r) => !r.pending).map((r) => r.id), tag: tagOn.checked ? tagName.value.trim() : "" } });
        toast(t("New version requested: follow the Developer agent in the agent log."));
        state.appTab = "journal";
        await pollTasks();
        await refreshApps();
        return;
      }
      const result = await api(`/api/apps/${app.id}/brief`, { method: "POST", body });
      toast(result.changed ? t("Version {0} saved{1}.", result.version, result.pushed ? t(" and pushed to the repository") : "") : t("No changes."));
      await refreshApps();
    } catch (err) {
      toast(err.message, true);
      refresh();
    }
  });
  const currentBox = h("details", { class: "fs-card" }, h("summary", {}, t("Current description (read by the agents)")), h("div", { class: "fs-md" }, app.brief ? markdown(app.brief) : h("p", { class: "muted" }, t("No description."))));
  const waiting = app.brief_pending || 0;
  setChildren(
    body,
    h("h2", { class: "fs-h2" }, first ? t("Description") : t("New version")),
    first ? null : h("p", { class: "hint" }, t("Describe what changes, attach documents if needed, rephrase it with the Writer agent, then validate: the Developer agent builds the new version. Earlier versions are in the Versions tab.")),
    currentBox,
    waiting && generate ? h("p", { class: "hint" }, tn(waiting, "{0} request saved earlier is also integrated.", "{0} requests saved earlier are also integrated.", waiting)) : null,
    manage
      ? h(
          "div",
          { class: "fs-card fs-stack" },
          h(
            "div",
            { class: "fs-md-head" },
            h("label", { for: "app-brief" }, first ? t("Describe the application") : t("What changes in this version?")),
            h("div", { class: "fs-seg fs-seg-sm", role: "group", "aria-label": t("Editing mode") }, writeBtn, showBtn),
          ),
          h("div", { class: "fs-seg fs-seg-sm fs-kinds", role: "group", "aria-label": t("Request type") }, ...kindButtons),
          textarea,
          preview,
          refsBox,
          assist.panel,
          h("p", { class: "hint" }, hint, t(" Markdown accepted. "), count, " / 12 000"),
          generate ? h("div", { class: "fs-refs" }, h("label", { for: "update-tag-on" }, tagOn, " ", t("Tag the version in service first")), tagName) : null,
          generate ? h("p", { class: "hint" }, t("The application is stopped for a moment: its data is copied, then the new version starts. If anything fails, the application in service does not change.")) : null,
          h("div", { class: "btns" }, save, assist.button),
        )
      : null,
  );
  setKind(kind);
  try {
    const data = await api(`/api/apps/${app.id}/brief`);
    if (state.route.arg !== app.id || state.appTab !== "update") return;
    const { history } = data;
    const baseAt = history.findIndex((e) => e.kind === "origine" || e.kind === "revision");
    sinceBase = (baseAt < 0 ? [...history] : history.slice(0, baseAt)).map((e) => ({ ...e, built: data.built ? e.built : null }));
    if (data.sources?.length) {
      sourcesLabel.hidden = false;
      sourcesLabel.lastChild.textContent = t(" application documents ({0})", data.sources.length);
      sourcesLabel.title = data.sources.join(", ");
    }
  } catch {
    /* the editor works without the history: only the full-revision warning needs it */
  }
}

async function renderAppJournal(app, body) {
  if (!app.job) {
    body.replaceChildren(h("div", { class: "fs-card" }, h("p", { class: "muted" }, t("No log: this application was created before agent tracking."))));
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
        h("div", { class: "fs-card" }, h("p", { class: "muted" }, err.status === 404 ? t("The creation log is no longer available: the Studio has restarted since the creation (logs stay in memory for one hour).") : err.message)),
      );
      return;
    }
    if (state.route.name !== "app" || state.route.arg !== app.id || state.appTab !== "journal") return;
    view.update(job);
    if (job.status === "running") state.appTimer = setTimeout(tick, 900);
  };
  tick();
}

/* ---------- running tasks: hourglass and log drawer ---------- */

const runningTasks = () => state.tasks.filter((x) => x.status === "running");
const runningKey = () => runningTasks().map((x) => x.app?.id ?? x.id).join(",");

function renderChips() {
  const running = runningTasks();
  for (const id of ["tasks-chip", "ws-chip"]) {
    const chip = $(id);
    chip.hidden = !running.length;
    if (!running.length) continue;
    const percent = Math.round(running.reduce((s, x) => s + x.percent, 0) / running.length);
    const first = running[0];
    const label = running.length === 1 ? `${first.name} · ${agentOf(first.current)[0]}` : t("{0} running tasks", running.length);
    chip.title = t("See the agent logs");
    chip.setAttribute("aria-label", t("{0}, {1} %: see the agent logs", label, percent));
    chip.replaceChildren(hourglass(), h("span", { class: "fs-chip-t" }, label), h("span", { class: "fs-chip-bar" }, h("i", { style: { width: `${percent}%` } })), h("span", {}, `${percent} %`));
  }
}

async function pollTasks() {
  clearTimeout(state.taskTimer);
  const before = new Map(state.tasks.map((x) => [x.id, x.status]));
  try {
    state.tasks = await api("/api/jobs");
  } catch {
    /* retry on the next pass */
  }
  let finished = false;
  for (const task of state.tasks) {
    if (before.get(task.id) === "running" && task.status !== "running") {
      finished = true;
      if (task.kind === "evolve") {
        const text = {
          ok: t("requests integrated: new version ready."),
          warn: t("integration incomplete: see the agent log."),
          fail: t("integration failed: the application has not changed."),
          cancelled: t("integration stopped: the application has not changed."),
        }[task.status];
        toast(t("“{0}”: {1}", task.name, text), task.status !== "ok");
      } else if (task.kind === "rollback") {
        const text = { ok: t("earlier version back in service."), warn: t("going back incomplete: see the agent log."), fail: t("going back failed: the application has not changed."), cancelled: t("going back stopped.") }[task.status];
        toast(t("“{0}”: {1}", task.name, text), task.status !== "ok");
      } else if (task.id !== state.job?.id) {
        const text = { fail: t("creation failed."), cancelled: t("generation stopped, everything is deleted.") }[task.status];
        toast(text ? t("“{0}”: {1}", task.name, text) : t("“{0}” is ready.", task.name), task.status === "fail");
      }
    }
  }
  renderChips();
  renderFigs();
  if (finished) refreshApps();
  else if (runningKey() !== state.appsKey) {
    renderApps();
    if (state.route.name === "app" && state.appTab !== "update") renderAppView();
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
  $("tasks-title").textContent = running.length ? t("Running tasks ({0})", running.length) : list.length ? t("Recent tasks") : t("No tasks");
  const body = $("tasks-body");
  if (!list.length) {
    drawer.views.clear();
    body.replaceChildren(h("p", { class: "muted" }, t("No running or recent tasks. Creation logs also stay on each application's page.")));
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
    entry.head.replaceChildren(...[
      pill(
        task.status === "running" ? "run" : task.status === "fail" || task.status === "cancelled" ? "fail" : "on",
        { running: t("Running"), fail: t("Failed"), cancelled: t("Interrupted") }[task.status] ?? t("Finished"),
      ),
      h("span", {}, task.name),
      task.app ? h("a", { href: `#/app/${task.app.id}`, onclick: () => $("tasks").close() }, t("Details →")) : null,
      task.status === "running"
        ? h("button", { class: "btn danger sm", type: "button", onclick: () => cancelJob(task) }, t("Stop"))
        : null,
      task.has_diagnostic && task.status !== "running"
        ? h("button", { class: "btn sm", type: "button", onclick: () => downloadDiagnostic(task) }, t("Claude diagnostic"))
        : null,
    ].filter(Boolean)); // replaceChildren would show null as the text "null"
    cards.push(entry.card);
    if (task.status === "running" || !entry.loaded) {
      try {
        entry.view.update(await api(`/api/jobs/${task.id}`));
        entry.loaded = true;
      } catch {
        /* task forgotten by the server */
      }
    }
  }
  for (const id of [...drawer.views.keys()]) if (!list.some((x) => x.id === id)) drawer.views.delete(id);
  body.replaceChildren(...cards);
  for (const { view } of drawer.views.values()) if (view.follow) view.pre.scrollTop = view.pre.scrollHeight; // rendered off-page: scroll after insertion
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
  if (e.target === $("tasks")) $("tasks").close(); // click on the backdrop
});
$("tasks").addEventListener("close", () => {
  clearTimeout(drawer.timer);
  drawer.views.clear();
});

/* ---------- workstation, figures, signed-in person ---------- */

function renderEnv() {
  const tools = state.env.tools;
  const docker = !tools.docker.ok ? t("Optional: no Docker deployment") : tools.docker.running ? tools.docker.version : t("Docker Desktop stopped");
  const rows = [
    ["Python", "ok", tools.python.version],
    ["uv", tools.uv.ok ? "ok" : "ko", tools.uv.ok ? tools.uv.version : t("To install (docs.astral.sh/uv): required")],
    ["Git", tools.git.ok ? "ok" : "warn", tools.git.ok ? tools.git.version : t("Optional: repository not initialised")],
    ["Docker", tools.docker.ok && tools.docker.running ? "ok" : "warn", docker],
    ["VS Code", tools.vscode.ok ? "ok" : "warn", tools.vscode.ok ? t("“code” command available") : t("Optional")],
  ].filter(([name]) => !(serverMode() && name === "VS Code"));
  if (serverMode()) rows.push(["Forgejo", "ok", t("{0} · organisation {1}", state.env.server.forgejo, state.env.server.org)]);
  rows.push(claudeRow());
  const icon = { ok: "✓", warn: "!", ko: "✕" };
  $("env").replaceChildren(
    ...rows.map(([name, level, detail, action]) =>
      h(
        "li",
        { class: level },
        h("span", { class: "ico", "aria-hidden": "true" }, icon[level]),
        h("strong", {}, name, action ? " " : null, action || null),
        h("small", {}, detail),
      ),
    ),
  );
}

/* ---------- Claude Code: the agents' sign-in on the workstation ---------- */

function claudeAccountLabel(method, plan) {
  if (method === "api-key") return t("API key");
  if (method === "claude.ai") return plan ? `Claude ${plan.charAt(0).toUpperCase()}${plan.slice(1)}` : t("Claude subscription");
  return method ? t("Anthropic Console") : "";
}

/** Workstation: the person's own Claude Code. Server: the Studio's Claude Code, signed in by an administrator. */
const canManageClaude = () => !serverMode() || state.env?.user?.role === "admin";

/** Workstation card row: Claude Code installed? signed in? with the button that opens its dialog. */
function claudeRow() {
  const claude = state.env.agent?.claude || {};
  const button = (label) => (canManageClaude() ? h("button", { class: "link", type: "button", onclick: () => openClaudeDialog() }, label) : null);
  if (!claude.installed) return ["Claude Code", "warn", t("Not installed: the agents are unavailable"), serverMode() ? null : button(t("Install"))];
  if (claude.signed_in === false) return ["Claude Code", "warn", t("Not signed in: the agents are unavailable"), button(t("Sign in"))];
  const who = claudeAccountLabel(claude.method, claude.plan);
  return ["Claude Code", "ok", who ? t("Signed in · {0}", who) : t("Installed"), button(t("Manage"))];
}

/** Claude Code needs a sign-in (or an installation) that the current person can do, before the agents can run. */
const claudeNeedsAction = () => canManageClaude() && Boolean(state.env?.agent?.claude) && !state.env.agent.ready;

/* Sign-in missing or expired: the dialog opens by itself, once per browser session (the row stays available). */
function promptClaudeSignIn() {
  const claude = state.env?.agent?.claude;
  if (!claude?.installed || claude.signed_in !== false || !canManageClaude() || claudeDialog) return;
  try {
    if (sessionStorage.getItem("claude-asked")) return;
    sessionStorage.setItem("claude-asked", "1");
  } catch {
    /* storage unavailable: ask anyway */
  }
  openClaudeDialog();
}

let claudeDialog = null;

/* Install Claude Code, sign in (Claude subscription or Anthropic Console), sign out. Claude Code itself keeps
   the sign-in on this computer; the Studio only starts its commands and shows the Anthropic page's address. */
async function openClaudeDialog() {
  if (claudeDialog) return;
  const body = h("div", { class: "fs-claude-body", "aria-live": "polite" }, h("p", { class: "muted" }, t("Checking…")));
  const close = h("button", { class: "btn", type: "button" }, t("Close"));
  const dialog = h(
    "dialog",
    { class: "fs-purge-dialog fs-claude-dialog", "aria-labelledby": "claude-title" },
    h(
      "div",
      { class: "fs-purge-form" },
      h("h2", { id: "claude-title", class: "h3" }, "Claude Code"),
      h(
        "p",
        { class: "muted" },
        serverMode()
          ? t("The Writer and Developer agents of the whole team run the Studio's Claude Code. An administrator signs it in with a Claude account, in the browser; the sign-in stays in the Studio's data. When it expires, the Studio asks again.")
          : t("The Writer and Developer agents run Claude Code with your own Claude account. The sign-in stays with Claude Code on this computer: the Studio never sees your password."),
      ),
      body,
      h("div", { class: "fs-claude-foot" }, close),
    ),
  );
  claudeDialog = dialog;
  let timer = null;
  let wasSignedIn = null;
  const log = (lines) => (lines?.length ? h("pre", { class: "fs-claude-log" }, lines.join("\n")) : null);
  const act = async (path, payload, button) => {
    if (button) button.disabled = true;
    try {
      const info = await api(path, { method: "POST", body: payload || {} });
      // server: Claude Code runs in the container and cannot open this browser; the page opens it (new tab)
      if (path === "/api/claude/login" && serverMode() && info.login?.url) window.open(info.login.url, "_blank", "noopener");
      render(info);
    } catch (err) {
      toast(err.message, true);
      if (button) button.disabled = false;
    }
  };
  const render = (info) => {
    const { auth, login, install } = info;
    const signedIn = Boolean(auth?.logged_in);
    if (wasSignedIn === false && signedIn) toast(t("Claude Code is signed in: the agents are available."));
    wasSignedIn = signedIn;
    const parts = [];
    if (!info.installed && serverMode()) {
      parts.push(h("p", {}, t("Claude Code is not installed on this computer.")));
    } else if (!info.installed) {
      if (install.running) {
        parts.push(h("p", { class: "fs-claude-wait" }, hourglass(), t("Installing Claude Code…")), log(install.output));
      } else {
        const go = h("button", { class: "btn main", type: "button" }, t("Install Claude Code"));
        go.addEventListener("click", () => act("/api/claude/install", {}, go));
        parts.push(h("p", {}, t("Claude Code is not installed on this computer.")));
        if (install.exit != null && install.exit !== 0) {
          parts.push(h("p", { class: "fs-purge-warn" }, t("The installation failed: see the log, or run the command in a terminal.")), log(install.output));
        }
        parts.push(go, h("p", { class: "muted" }, t("Runs Anthropic's official installer:"), " ", h("code", {}, install.command)));
      }
    } else if (signedIn) {
      const out = h("button", { class: "btn", type: "button" }, t("Sign out"));
      if (auth.method === "api-key") out.hidden = true;
      out.addEventListener("click", () => {
        if (window.confirm(t("Sign Claude Code out on this computer? The agents will be unavailable until the next sign-in."))) act("/api/claude/logout", {}, out);
      });
      parts.push(
        h("p", { class: "fs-claude-ok" }, "✓ ", t("Signed in · {0}", claudeAccountLabel(auth.method, auth.plan) || auth.method)),
        auth.email ? h("p", { class: "muted" }, auth.email) : null,
        h("p", { class: "muted" }, info.version),
        out,
      );
    } else if (login.running) {
      const code = h("input", { type: "text", id: "claude-code", autocomplete: "off", spellcheck: "false", dir: "ltr" });
      const send = h("button", { class: "btn main", type: "submit" }, t("Validate"));
      const form = h("form", { class: "fs-claude-code" }, h("label", { for: "claude-code" }, t("If the page shows a code, paste it here:")), h("div", { class: "fs-claude-row" }, code, send));
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (code.value.trim()) act("/api/claude/code", { code: code.value.trim() }, send);
      });
      const cancel = h("button", { class: "btn", type: "button" }, t("Cancel the sign-in"));
      cancel.addEventListener("click", () => act("/api/claude/cancel", {}, cancel));
      parts.push(
        h(
          "p",
          { class: "fs-claude-wait" },
          hourglass(),
          serverMode()
            ? t("Sign in on the Anthropic page (new tab), authorise Claude Code, then paste here the code that the page shows.")
            : t("The Anthropic sign-in page has opened in your browser: sign in, then authorise Claude Code."),
        ),
        login.url
          ? h("p", {}, h("a", { class: serverMode() ? "btn main" : null, href: login.url, target: "_blank", rel: "noopener noreferrer" }, t("Open the sign-in page")))
          : null,
        form,
        cancel,
      );
    } else {
      const choice = (value, label, checked) =>
        h("label", { class: "fs-claude-choice" }, h("input", { type: "radio", name: "claude-method", value, checked }), " ", label);
      const go = h("button", { class: "btn main", type: "button" }, t("Sign in"));
      go.addEventListener("click", () => {
        const method = dialog.querySelector('input[name="claude-method"]:checked')?.value || "claudeai";
        act("/api/claude/login", { method }, go);
      });
      parts.push(
        h(
          "p",
          {},
          serverMode()
            ? t("The Studio's Claude sign-in has expired or has not been done yet: sign in again to give the agents back to the team.")
            : auth
              ? t("Claude Code is installed but not signed in.")
              : t("Claude Code is installed; its sign-in could not be checked."),
        ),
        h(
          "fieldset",
          { class: "fs-claude-methods" },
          h("legend", {}, t("Account to use")),
          choice("claudeai", t("Claude subscription (Pro, Max, Team or Enterprise)"), true),
          choice("console", t("Anthropic Console account (billed per API use)"), false),
        ),
        login.exit != null && login.exit !== 0 && login.output.length
          ? h("p", { class: "fs-purge-warn" }, t("The sign-in did not succeed:"), " ", login.output.at(-1))
          : null,
        go,
      );
    }
    body.replaceChildren(...parts.filter(Boolean));
    clearTimeout(timer);
    if (login.running || install.running) timer = setTimeout(refresh, 2500);
  };
  const refresh = async (fresh = false) => {
    try {
      render(await api(`/api/claude${fresh ? "?fresh=1" : ""}`));
    } catch (err) {
      body.replaceChildren(h("p", { class: "fs-purge-warn" }, err.message));
    }
  };
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    clearTimeout(timer);
    dialog.remove();
    claudeDialog = null;
    loadEnv(); // the agents' availability follows
  });
  document.body.append(dialog);
  dialog.showModal();
  await refresh(true);
}

function renderFigs() {
  const tools = state.env?.tools;
  const ready = tools ? [true, tools.uv.ok, tools.git.ok, tools.docker.ok && tools.docker.running].filter(Boolean).length : "…";
  renderGreeting();
  const wait = !state.appsLoaded; // the list arrives after a few seconds: no misleading "0"
  const n = (value) => (wait ? "…" : value);
  const online = state.apps.filter((a) => a.url).length;
  const tasks = runningTasks().length;
  const figs = [
    [n(state.apps.length), state.apps.length > 1 ? t("applications") : t("application"), "c-blue", ICONS.apps, "#/apps"],
    [n(online), t("online"), online ? "c-green ok" : "c-green", ICONS.online, "#/apps"],
    serverMode() ? [n(state.apps.filter(isMine).length), t("created by you"), "c-violet", ICONS.user, "#/apps"] : [`${ready}/4`, t("tools ready"), "c-violet", ICONS.tools, "#/space"],
    [tasks, t("running tasks"), tasks ? "c-amber run" : "c-amber", ICONS.tasks, null],
  ];
  $("figs").replaceChildren(
    ...figs.map(([value, label, kind, paths, href]) =>
      h(href ? "a" : "div", { class: `fs-kpi ${kind}${wait && value === "…" ? " wait" : ""}`, href }, h("span", { class: "k-ico" }, icon(paths)), h("b", {}, value), h("span", {}, label)),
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

/** Line icon (fixed SVG paths, written in this file). */
function icon(paths) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "fs-ico");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = paths;
  return svg;
}

/* Organisation (Settings > Organisation): name, team, logo, colour, contact and legal notice. */
const DEFAULT_ORG = "My organisation";
const DEFAULT_TEAM = "My team";

function renderOrganization() {
  const env = state.env;
  const org = env.org ?? {};
  // the server sends the English defaults when nothing is set: they are translated here
  const name = !env.organization || env.organization === DEFAULT_ORG ? t(DEFAULT_ORG) : env.organization;
  const team = !env.team || env.team === DEFAULT_TEAM ? t(DEFAULT_TEAM) : env.team;
  for (const el of document.querySelectorAll(".org-name")) el.textContent = name;
  for (const el of document.querySelectorAll(".team-name")) el.textContent = team;
  $("org-logo").replaceChildren(org.logo_url ? h("img", { src: org.logo_url, alt: "" }) : initials(name));
  $("org-logo").classList.toggle("has-img", Boolean(org.logo_url));
  const contact = org.contact || "";
  $("org-contact").replaceChildren(
    contact
      ? h("a", { href: contact.includes("@") && !contact.startsWith("https://") ? `mailto:${contact}` : contact, target: "_blank", rel: "noopener" }, t("Support"))
      : "",
  );
  $("org-legal").textContent = org.legal || "";
  $("org-legal").hidden = !org.legal;
  if (state.route?.name !== "settings") applyOrgColor(org.color);
}

/* ---------- popovers of the top bar (appearance, AI usage) ---------- */
function initPopover(button, panel, onOpen) {
  const close = () => {
    panel.hidden = true;
    button.setAttribute("aria-expanded", "false");
  };
  button.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = panel.hidden;
    for (const other of document.querySelectorAll(".fs-pop-panel")) if (other !== panel) other.hidden = true;
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) onOpen?.();
  });
  panel.addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", close);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) {
      close();
      button.focus();
    }
  });
}

/* ---------- AI usage: share of the Claude subscription's limits used (5-hour session, 7 days) ---------- */
const USAGE_WINDOWS = [
  ["five_hour", t("Current session (5 h)")],
  ["seven_day", t("Week (7 days)")],
  ["seven_day_opus", t("Week, Opus")],
  ["seven_day_sonnet", t("Week, Sonnet")],
];

const usageLevel = (p) => (p >= 90 ? "high" : p >= 70 ? "mid" : "low");

function untilText(epoch) {
  if (!epoch) return "";
  const min = Math.max(0, Math.round((epoch * 1000 - Date.now()) / 60000));
  if (min < 60) return t("resets in {0} min", min);
  if (min < 48 * 60) return t("resets in {0} h {1} min", Math.floor(min / 60), min % 60);
  return t("resets on {0}", new Date(epoch * 1000).toLocaleString(LOCALE, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));
}

function renderUsage(data) {
  state.usage = data;
  const chip = $("ai-usage");
  const session = data.windows?.five_hour ?? Object.values(data.windows ?? {})[0];
  chip.hidden = !data.available && !data.can_refresh;
  const pct = session ? session.percent : null;
  $("ai-usage-value").textContent = pct == null ? "—" : `${pct} %`;
  chip.dataset.level = pct == null ? "" : usageLevel(pct);
  chip.style.setProperty("--p", String(pct ?? 0));
  chip.title = pct == null ? t("Claude usage unknown") : t("Claude: {0} % of the current session (5 h) used", pct);
  const rows = USAGE_WINDOWS.filter(([key]) => data.windows?.[key]).map(([key, label]) => {
    const w = data.windows[key];
    return h("div", { class: "fs-meter", "data-level": usageLevel(w.percent) },
      h("div", { class: "fs-meter-head" }, h("span", {}, label), h("b", {}, `${w.percent} %`)),
      h("div", { class: "fs-meter-bar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(w.percent), "aria-label": label },
        h("span", { style: { width: `${w.percent}%` } })),
      h("small", {}, untilText(w.resets_at)));
  });
  $("ai-usage-rows").replaceChildren(...(rows.length ? rows : [h("p", { class: "muted" }, data.error ? tMsg(data.error) : t("No value yet: refresh, or create an application."))]));
  const when = data.available ? t("Measured {0}.", data.age < 90 ? t("just now") : t("{0} min ago", Math.round(data.age / 60))) : "";
  $("ai-usage-when").textContent = data.probing ? t("Measuring…") : when;
  $("ai-usage-refresh").hidden = !data.can_refresh;
  $("ai-usage-refresh").disabled = Boolean(data.probing);
}

async function loadUsage() {
  try {
    renderUsage(await api("/api/ai-usage"));
  } catch {
    /* the indicator stays as it is */
  }
  clearTimeout(state.usageTimer);
  state.usageTimer = setTimeout(loadUsage, state.usage?.probing ? 4000 : 120000);
}

async function refreshUsage() {
  try {
    renderUsage(await api("/api/ai-usage/refresh", { method: "POST", body: {} }));
  } catch (err) {
    toast(err.message, true);
  }
  clearTimeout(state.usageTimer);
  state.usageTimer = setTimeout(loadUsage, 4000);
}

function initTopbar() {
  initPopover($("appearance-btn"), $("appearance-panel"));
  initPopover($("ai-usage"), $("ai-usage-panel"), loadUsage);
  $("ai-usage-refresh").addEventListener("click", refreshUsage);
  // visible names under the colour swatches (the picker only gives them as tooltips)
  for (const sw of $("theme").querySelectorAll(".swatch")) {
    sw.classList.add("named");
    sw.append(h("span", { class: "sw-name" }, sw.getAttribute("aria-label") || ""));
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) loadUsage();
  });
}

/* Server: signed-in person (Forgejo account), sign-out, administration reserved for the “admin” role. */
function renderUser() {
  const user = serverMode() ? state.env.user : null;
  $("who").hidden = !user;
  $("logout").hidden = !user;
  document.body.dataset.admin = String(!serverMode() || user?.role === "admin");
  const first = user?.name?.split(/\s+/)[0];
  $("home-title").textContent = first ? t("Hello {0}", first) : t("Hello");
  if (!user) return;
  $("who").replaceChildren(
    h("span", { class: "fs-avatar", "aria-hidden": "true" }, initials(user.name || user.login)),
    h("span", {}, h("strong", {}, user.name), h("small", {}, user.role === "admin" ? t("Administrator") : t("User"))),
  );
  $("who").title = t("Forgejo account: {0}", user.login);
}

async function logout() {
  try {
    const { next } = await api("/auth/logout", { method: "POST", body: {} });
    window.location.href = next;
  } catch (err) {
    toast(t("Cannot sign out: {0}", err.message), true);
  }
}

async function loadEnv() {
  try {
    state.env = await api("/api/env");
  } catch (err) {
    toast(t("Workstation status unavailable: {0}", err.message), true);
    return;
  }
  document.body.dataset.mode = state.env.mode;
  // adjustable signature (Settings > General): organisation and team
  renderOrganization();
  renderUser();
  $("where").textContent = serverMode() ? t("the team's shared service") : t("runs only on this computer (127.0.0.1)");
  $("apps-lead").textContent = serverMode()
    ? t("All the team's applications. You manage yours; administrators manage all applications.")
    : t("The applications created on this computer.");
  $("parent-field").hidden = serverMode();
  // the field shows the full path: <base folder>\<technical name>, computed as soon as the name is entered
  const sep = folderBase().includes("/") && !folderBase().includes("\\") ? "/" : "\\";
  $("parent").placeholder = t("{0}{1}{2}technical_name", folderBase().replace(/[\\/]+$/, ""), sep, state.env.trigram ? `${state.env.trigram.toLowerCase()}_` : "");
  $("parent-hint").textContent = t("Computed from the name{0} (e.g. “Expense management application” → {1}expense_management). Editable: the last folder is the technical name (Python package, Docker, address).", state.env.trigram ? t(", prefixed with your trigram {0}", state.env.trigram) : "", state.env.trigram ? `${state.env.trigram.toLowerCase()}_` : "");
  if ($("name").value.trim()) runCheck();
  if (!$("docker-prefix").dataset.touched) $("docker-prefix").value = state.env.docker_prefix ?? "";
  renderEnv();
  promptClaudeSignIn();
  renderOptions();
  renderFigs();
  renderPreview();
  setupBriefTools();
}

/* Creation form: description templates and Writer agent. */
async function setupBriefTools() {
  const brief = $("brief");
  const setBrief = (text) => {
    brief.value = text;
    brief.dispatchEvent(new Event("input"));
  };
  const { button, panel } = assistBox({
    task: "rediger",
    label: t("Improve with the Writer agent"),
    getText: () => brief.value,
    getDocuments: () => ({ documents: state.docs.filter((d) => !d.pending).map((d) => d.id) }), // documents dropped further down
    onUse: (text) => setBrief(text),
  });
  $("brief-assist-slot").replaceChildren(button);
  $("brief-assist-panel").replaceChildren(panel);
  const select = $("brief-template");
  if (select.dataset.ready) return;
  select.dataset.ready = "1";
  try {
    const templates = await api("/api/brief-templates");
    for (const tpl of templates) select.append(h("option", { value: tpl.id }, tMsg(tpl.title)));
    select.addEventListener("change", () => {
      const tpl = templates.find((x) => x.id === select.value);
      select.value = "";
      if (!tpl) return;
      if (brief.value.trim() && !window.confirm(t("Replace the current description with the “{0}” template?", tMsg(tpl.title)))) return;
      setBrief(tpl.text);
      brief.focus();
      toast(t("“{0}” template applied: adapt it to your application.", tMsg(tpl.title)));
    });
  } catch (err) {
    select.disabled = true;
    select.title = err.message;
  }
}

/* ---------- help: demo chapters ---------- */

/* The video file carries a silent track; the voice of each language is a separate audio file kept in step
   with the video, so one video serves the nine languages. Voice and subtitles default to the interface language. */
function initDemoLanguages(video) {
  const select = $("demo-lang");
  const voice = new Audio();
  voice.preload = "auto";
  for (const [code, name] of LANGS) {
    select.append(new Option(name, code, code === LANG, code === LANG));
    const track = document.createElement("track");
    Object.assign(track, { kind: "subtitles", srclang: code, label: name, src: `/static/help/demo.${code}.vtt`, default: code === LANG });
    video.append(track);
  }
  const showSubtitles = (code) => {
    for (const track of video.textTracks) {
      if (track.mode === "showing" || track.language === code) track.mode = track.language === code ? "showing" : "disabled";
    }
  };
  const resync = () => {
    if (Math.abs(voice.currentTime - video.currentTime) > 0.25) voice.currentTime = video.currentTime;
  };
  const play = () => {
    if (video.paused || video.ended) return;
    resync();
    voice.play().catch(() => {});
  };
  const choose = (code) => {
    voice.src = `/static/help/demo.${code}.m4a`;
    voice.currentTime = video.currentTime;
    voice.playbackRate = video.playbackRate;
    play();
  };
  video.addEventListener("play", play);
  video.addEventListener("playing", play);
  video.addEventListener("pause", () => voice.pause());
  video.addEventListener("waiting", () => voice.pause());
  video.addEventListener("ended", () => voice.pause());
  video.addEventListener("seeked", () => {
    voice.currentTime = video.currentTime;
    play();
  });
  video.addEventListener("timeupdate", () => {
    if (!video.paused) resync();
  });
  video.addEventListener("ratechange", () => (voice.playbackRate = video.playbackRate));
  video.addEventListener("volumechange", () => {
    voice.volume = video.volume;
    voice.muted = video.muted;
  });
  select.addEventListener("change", () => {
    choose(select.value);
    showSubtitles(select.value);
  });
  choose(LANG);
}

function initHelp() {
  const video = $("demo");
  if (!video) return;
  initDemoLanguages(video);
  const buttons = [...document.querySelectorAll(".help [data-t]")];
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

/* ---------- administration: settings, connections, accounts ---------- */

const ADMIN_FIELDS = {
  general: { docker_prefix: "adm-prefix", default_parent: "adm-parent", trigram: "adm-trigram", organization: "adm-org", team: "adm-team" },
  organization: { color: "adm-org-color", contact: "adm-org-contact", legal: "adm-org-legal", language: "adm-org-lang", forgejo_org: "adm-org-forgejo" },
  publication: {
    studio_host: "adm-pub-studio",
    forgejo_host: "adm-pub-forgejo",
    apps_domain: "adm-pub-domain",
    https: "adm-pub-https",
    acme_email: "adm-pub-email",
    direct_ports: "adm-pub-direct",
    port_range: "adm-pub-range",
    bind: "adm-pub-bind",
  },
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
const WRITE_ONLY = new Set(["token", "ca"]); // never shown again: empty = keep the saved value
const savedOn = (iso) => (iso ? dateFormat.format(new Date(iso)) : null);
const ADMIN_PAGES = {
  settings: [t("Settings"), t("Values offered to new applications.")],
  connections: [t("Connections"), t("External tools, all optional: when disabled, UtilsParc Studio works on its own.")],
  accounts: [t("Accounts"), t("The people who can sign in to UtilsParc Studio, and their role.")],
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
    ? t("First access: set this computer's administrator password. It protects the Git and JFrog settings.")
    : t("Reserved for this computer's administrator.");
  $("admin-auth-submit").textContent = setup ? t("Set and open") : t("Sign in");
  adminError("admin-auth-error", message);
  $("admin-password").focus();
}

function syncAdminSections() {
  const direct = document.querySelector('.adm-grid[data-section="pub-direct"]');
  const directOn = $("adm-pub-direct").checked;
  direct.setAttribute("aria-disabled", String(!directOn));
  for (const el of direct.querySelectorAll("input")) el.disabled = !directOn;
  for (const section of ["git", "jfrog", "azure", "kube"]) {
    const on = $(`adm-${section}-enabled`).checked;
    const grid = document.querySelector(`.adm-grid[data-section="${section}"]`);
    grid.setAttribute("aria-disabled", String(!on));
    for (const el of grid.querySelectorAll("input, textarea")) el.disabled = !on;
  }
  $("adm-pub-cmd").value = serverCommand();
  const prefix = $("adm-prefix").value.trim().toLowerCase();
  const target = [$("adm-jfrog-registry").value.trim() || t("registry"), $("adm-jfrog-repo").value.trim() || t("repository")].join("/");
  $("adm-jfrog-example").textContent = t("{0}/{1}my-application:0.1.0", target, prefix ? `${prefix}-` : "");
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
  if (!data.organization.forgejo_org && state.env?.server) $("adm-org-forgejo").value = state.env.server.org;
  showLogo(data.organization.logo);
  syncColor("text");
  const { git, jfrog, status } = data;
  $("adm-git-status").replaceChildren(
    git.token_saved ? h("span", { class: "ok" }, t("Token entrusted on {0}. ", savedOn(git.token_saved))) : t("No token entrusted by the Studio. "),
    status.git_helper
      ? t("Git credential manager: {0}.", status.git_helper)
      : h("span", { class: "ko" }, t("No Git credential manager detected (credential.helper).")),
  );
  let jfrogStatus = t("No registry entered.");
  if (jfrog.registry) {
    jfrogStatus = status.jfrog_logged_in
      ? h("span", { class: "ok" }, t("Docker is signed in to {0}.", jfrog.registry))
      : h("span", { class: "ko" }, t("Docker is not signed in to {0}: enter the token.", jfrog.registry));
  }
  $("adm-jfrog-status").replaceChildren(jfrogStatus);
  const { azure } = data;
  $("adm-azure-status").replaceChildren(
    azure.token_saved ? h("span", { class: "ok" }, t("Token checked and saved on {0}.", savedOn(azure.token_saved))) : t("No token saved."),
  );
  const cluster = data.kube;
  $("adm-kube-status").replaceChildren(
    cluster.token_saved ? h("span", { class: "ok" }, t("Token checked and saved on {0}.", savedOn(cluster.token_saved))) : t("No token saved."),
    cluster.ca_saved ? t(" Certificate authority saved on {0}.", savedOn(cluster.ca_saved)) : "",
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

/* ---------- Settings tabs, organisation logo and colour, DNS check ---------- */
const ADMIN_TAB_KEY = "settings-tab";

function showAdminTab(name) {
  const tabs = [...document.querySelectorAll(".adm-tabs [role=tab]")].filter((b) => getComputedStyle(b).display !== "none");
  const wanted = tabs.find((b) => b.dataset.tab === name) ?? tabs[0];
  for (const b of tabs) {
    const on = b === wanted;
    b.setAttribute("aria-selected", String(on));
    b.tabIndex = on ? 0 : -1;
  }
  for (const part of document.querySelectorAll('[data-admin="settings"] > [data-tab]')) part.hidden = part.dataset.tab !== wanted?.dataset.tab;
  if (wanted) store.set(ADMIN_TAB_KEY, wanted.dataset.tab);
}

function showLogo(name) {
  const box = $("adm-logo-preview");
  box.replaceChildren(name ? h("img", { src: `/org/${name}`, alt: t("Organisation logo") }) : h("span", { class: "org-logo-empty" }, t("No logo")));
  $("adm-logo-remove").hidden = !name;
}

async function sendLogo(file) {
  if (!file) return;
  if (file.size > 300 * 1024) return toast(t("Logo: an image of {0} KB at most.", 300), true);
  const headers = { "X-Studio-Token": TOKEN, "Content-Type": file.type || "application/octet-stream" };
  if (state.adminToken) headers["X-Admin-Token"] = state.adminToken;
  try {
    const res = await fetch("/api/admin/logo", { method: "POST", headers, body: file });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error(data?.detail ? tMsg(data.detail) : t("Error {0}", res.status));
    showLogo(data.organization.logo);
    toast(t("Logo saved."));
    await loadEnv();
  } catch (err) {
    toast(err.message, true);
  } finally {
    $("adm-logo-file").value = "";
  }
}

async function removeLogo() {
  try {
    const data = await api("/api/admin/logo/remove", { method: "POST", admin: true });
    showLogo(data.organization.logo);
    toast(t("Logo removed."));
    await loadEnv();
  } catch (err) {
    toast(err.message, true);
  }
}

/** Keeps the colour picker and the text field in step, and previews the colour in the whole Studio. */
function syncColor(from) {
  const text = $("adm-org-color");
  const pick = $("adm-org-color-pick");
  if (from === "pick") text.value = pick.value;
  const value = text.value.trim();
  const ok = /^#[0-9a-fA-F]{6}$/.test(value);
  if (ok) pick.value = value.toLowerCase();
  applyOrgColor(ok ? value : state.env?.org?.color || "");
}

function applyOrgColor(color) {
  const root = document.documentElement;
  if (/^#[0-9a-fA-F]{6}$/.test(color || "")) root.style.setProperty("--org", color);
  else root.style.removeProperty("--org");
}

/** Workstation: the deployment command that starts the shared Studio with the addresses entered here. */
function serverCommand() {
  const v = (id) => $(id).value.trim().toLowerCase().replace(/\.+$/, "");
  const studio = v("adm-pub-studio"), forgejo = v("adm-pub-forgejo"), domain = v("adm-pub-domain");
  const args = ["python deploy/utilsparc.py up"];
  if (studio && domain === studio && (!forgejo || forgejo === `git.${studio}`)) args.push(`--domain ${studio}`);
  else {
    if (studio) args.push(`--studio-host ${studio}`);
    if (forgejo) args.push(`--forgejo-host ${forgejo}`);
    if (domain) args.push(`--apps-domain ${domain}`);
  }
  if ($("adm-pub-https").checked) args.push("--https");
  if ($("adm-pub-email").value.trim()) args.push(`--acme-email ${$("adm-pub-email").value.trim()}`);
  if ($("adm-pub-direct").checked) {
    args.push("--direct-ports");
    if ($("adm-pub-range").value.trim()) args.push(`--port-range ${$("adm-pub-range").value.trim()}`);
    if ($("adm-pub-bind").value.trim()) args.push(`--bind ${$("adm-pub-bind").value.trim()}`);
  }
  return args.join(" ");
}

async function copyServerCommand() {
  const btn = $("adm-pub-copy");
  try {
    await navigator.clipboard.writeText($("adm-pub-cmd").value);
    btn.textContent = t("Copied");
  } catch {
    $("adm-pub-cmd").select();
    btn.textContent = t("Select and copy");
  }
  setTimeout(() => { btn.textContent = t("Copy"); }, 2000);
}

async function checkDns() {
  const btn = $("adm-pub-check");
  btn.disabled = true;
  $("adm-pub-rows").replaceChildren(h("li", {}, t("Checking…")));
  try {
    const { rows } = await api("/api/admin/publication/check", { method: "POST", admin: true });
    $("adm-pub-rows").replaceChildren(
      ...rows.map((r) =>
        h("li", { class: r.ok ? "ok" : "ko" },
          h("strong", {}, tMsg(r.role)), " ", code(r.host), " → ",
          r.addresses.length ? r.addresses.join(", ") : "—",
          r.note ? h("small", {}, tMsg(r.note)) : null),
      ),
    );
  } catch (err) {
    $("adm-pub-rows").replaceChildren(h("li", { class: "ko" }, err.message));
  } finally {
    btn.disabled = false;
  }
}

async function loadAdmin() {
  try {
    const data = await api("/api/admin/settings", { admin: true });
    $("admin-auth").hidden = true;
    $("admin-form").hidden = state.route.name === "accounts";
    $("adm-notes").replaceChildren();
    adminError("admin-error", "");
    fillAdmin(data);
  } catch (err) {
    forgetAdmin();
    if (serverMode()) {
      toast(err.message, true);
      location.hash = "#/home";
      return;
    }
    showAdminAuth(err.status === 401 ? t("Session expired: sign in again.") : err.message);
  }
}

function openAdmin(page) {
  const [title, lead] = ADMIN_PAGES[page];
  $("admin-title").textContent = title;
  $("admin-lead").textContent = lead;
  // only the Administration page blocks: <body data-admin> is another flag (rights)
  for (const part of document.querySelectorAll(".fs-page [data-admin]")) part.hidden = part.dataset.admin !== page;
  $("admin-form").hidden = true;
  $("admin-auth").hidden = true;
  if (page === "accounts") {
    loadAccounts();
    return;
  }
  if (page === "settings") showAdminTab(store.get(ADMIN_TAB_KEY));
  state.adminToken ||= session.get(ADMIN_KEY);
  if (serverMode() || state.adminToken) loadAdmin(); // server: the Forgejo role replaces the password
  else showAdminAuth();
}

async function submitAdminAuth(event) {
  event.preventDefault();
  const setup = !state.env?.admin_configured;
  const password = $("admin-password").value;
  if (password.length < 10) return adminError("admin-auth-error", t("10 characters minimum."));
  if (setup && password !== $("admin-confirm").value) return adminError("admin-auth-error", t("The two passwords differ."));
  $("admin-auth-submit").disabled = true;
  try {
    const path = setup ? "/api/admin/setup" : "/api/admin/login";
    const { admin_token: token } = await api(path, { method: "POST", body: { password } });
    state.adminToken = token;
    session.set(ADMIN_KEY, token);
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
    toast(t("Settings saved."));
    await loadEnv();
    renderRecap();
  } catch (err) {
    if (err.status === 401) {
      forgetAdmin();
      showAdminAuth(t("Session expired: sign in again."));
    } else adminError("admin-error", err.message);
  } finally {
    $("admin-save").disabled = false;
  }
}

async function changeAdminPassword() {
  const current = $("adm-pw-current").value;
  const next = $("adm-pw-new").value;
  if (next.length < 10) return adminError("admin-error", t("New password: 10 characters minimum."));
  try {
    await api("/api/admin/password", { method: "POST", body: { current, new: next }, admin: true });
    forgetAdmin();
    $("adm-pw-current").value = "";
    $("adm-pw-new").value = "";
    toast(t("Password changed: sign in again."));
    showAdminAuth();
  } catch (err) {
    adminError("admin-error", err.message);
  }
}

async function logoutAdmin() {
  await api("/api/admin/logout", { method: "POST", body: {}, admin: true }).catch(() => {});
  forgetAdmin();
  showAdminAuth();
}

/* ---------- Forgejo accounts (server, administrators) ---------- */
const ROLE_LABEL = { admin: t("Administrator"), user: t("User"), none: t("No access") };

function showSecret(login, password) {
  $("acc-secret-login").textContent = login;
  $("acc-secret-value").textContent = password;
  $("acc-secret").hidden = false;
}

async function accountAction(user, action, body, done) {
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(user.login)}/${action}`, { method: "POST", body });
    if (result.password) showSecret(user.login, result.password);
    toast(done + (result.sessions_closed ? t(" Their session has been closed.") : ""));
  } catch (err) {
    toast(err.message, true);
  }
  await loadAccounts();
}

function accountRow(user) {
  const me = user.login.toLowerCase() === state.env?.user?.login?.toLowerCase();
  const role = h(
    "select",
    { "aria-label": t("Role of {0}", user.name || user.login), disabled: me || user.site_admin },
    Object.entries(ROLE_LABEL).map(([value, label]) => h("option", { value, selected: value === user.role }, label)),
  );
  role.addEventListener("change", () => accountAction(user, "role", { role: role.value }, t("Role of {0}: {1}.", user.login, ROLE_LABEL[role.value])));
  const reset = h("button", { class: "btn", type: "button", disabled: me }, t("New password"));
  reset.addEventListener("click", () => {
    if (confirm(t("Generate a new temporary password for {0}?", user.login))) {
      accountAction(user, "password", {}, t("New password for {0}.", user.login));
    }
  });
  const toggle = h("button", { class: user.active ? "btn danger" : "btn", type: "button", disabled: me }, user.active ? t("Deactivate") : t("Reactivate"));
  toggle.addEventListener("click", () => {
    if (!user.active || confirm(t("Deactivate the account {0}? The person will no longer be able to sign in.", user.login))) {
      accountAction(user, "active", { active: !user.active }, t("{0}: account {1}.", user.login, user.active ? t("deactivated") : t("reactivated")));
    }
  });
  return h(
    "tr",
    { class: user.active ? "" : "off" },
    h(
      "td",
      {},
      h("div", { class: "fs-person" }, h("span", { class: "fs-avatar", "aria-hidden": "true" }, initials(user.name || user.login)),
        h("span", {}, h("strong", {}, user.name || user.login), h("small", {}, `${user.login} · ${user.email}${me ? t(" · you") : ""}`))),
    ),
    h("td", {}, user.site_admin ? h("span", { title: t("Forgejo administrator") }, t("Administrator")) : role),
    h("td", {}, h("span", { class: `acc-state ${user.active ? "on" : "off"}` }, user.active ? t("Active") : t("Deactivated"))),
    h("td", { class: "acc-actions" }, reset, toggle),
  );
}

async function loadAccounts() {
  if (!serverMode()) return;
  try {
    const users = await api("/api/admin/users");
    $("acc-rows").replaceChildren(...(users.length ? users.map(accountRow) : [h("tr", {}, h("td", { colspan: "4" }, t("No accounts.")))]));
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
  if (!body.login || !body.email) return toast(t("Username and e-mail are required."), true);
  $("acc-create").disabled = true;
  try {
    const { password } = await api("/api/admin/users", { method: "POST", body });
    showSecret(body.login, password);
    for (const id of ["acc-login", "acc-name", "acc-email"]) $(id).value = "";
    toast(t("Account {0} created ({1}).", body.login, ROLE_LABEL[body.role]));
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
      toast(t("Password copied."));
    } catch {
      toast(t("Cannot copy: select the password by hand."), true);
    }
  });
  // Leaving the administration: the temporary password does not stay on screen.
  $("admin").addEventListener("close", () => {
    $("acc-secret").hidden = true;
    $("acc-secret-value").textContent = "";
  });
}

function initAdmin() {
  $("logout").addEventListener("click", logout);
  for (const tab of document.querySelectorAll(".adm-tabs [role=tab]")) tab.addEventListener("click", () => showAdminTab(tab.dataset.tab));
  document.querySelector(".adm-tabs").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    const tabs = [...document.querySelectorAll(".adm-tabs [role=tab]")].filter((b) => getComputedStyle(b).display !== "none");
    const i = tabs.indexOf(document.activeElement);
    const rtl = document.documentElement.dir === "rtl";
    const step = (e.key === "ArrowRight") !== rtl ? 1 : -1;
    const next = e.key === "Home" ? tabs[0] : e.key === "End" ? tabs.at(-1) : tabs[(i + step + tabs.length) % tabs.length];
    e.preventDefault();
    next.focus();
    showAdminTab(next.dataset.tab);
  });
  $("adm-logo-file").addEventListener("change", (e) => sendLogo(e.target.files[0]));
  $("adm-logo-remove").addEventListener("click", removeLogo);
  $("adm-org-color-pick").addEventListener("input", () => syncColor("pick"));
  $("adm-org-color").addEventListener("input", () => syncColor("text"));
  $("adm-pub-check").addEventListener("click", checkDns);
  $("adm-pub-copy").addEventListener("click", copyServerCommand);
  initAccounts();
  $("admin-auth").addEventListener("submit", submitAdminAuth);
  $("admin-form").addEventListener("submit", saveAdmin);
  $("admin-form").addEventListener("input", syncAdminSections);
  $("adm-pw-save").addEventListener("click", changeAdminPassword);
  $("admin-logout").addEventListener("click", logoutAdmin);
  // Leaving the administration: the secrets entered do not stay in the page.
  $("admin").addEventListener("close", () => {
    for (const id of ["adm-git-token", "adm-jfrog-token", "adm-azure-token", "adm-kube-token", "adm-kube-ca", "adm-pw-current", "adm-pw-new", "admin-password", "admin-confirm"]) {
      $(id).value = "";
    }
  });
}

/* ---------- user guide (studio/static/guide/user-guide[.<lang>].md, rendered without raw HTML) ---------- */

// The guide and its diagram exist in every interface language; English has no suffix.
const guideFile = (name, ext) => `/static/guide/${name}${LANG === "en" ? "" : `.${LANG}`}.${ext}`;

async function loadGuide() {
  if (state.guideLoaded) return;
  const page = document.querySelector('[data-page="guide"]');
  page.querySelector(".guide-archi img").src = guideFile("architecture", "svg");
  page.querySelector('a[href$=".svg"]').href = guideFile("architecture", "svg");
  page.querySelector('a[href$=".md"]').href = guideFile("user-guide", "md");
  const body = $("guide-body");
  try {
    let resp = await fetch(guideFile("user-guide", "md"), { headers: { "X-Studio-Token": TOKEN } });
    if (resp.status === 404 && LANG !== "en") {
      resp = await fetch("/static/guide/user-guide.md", { headers: { "X-Studio-Token": TOKEN } });
    }
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const text = (await resp.text()).replace(/^# .*\n+/, ""); // the title is the page's
    body.replaceChildren(markdown(text));
    state.guideLoaded = true;
  } catch (err) {
    body.replaceChildren(h("p", { class: "form-error" }, t("Guide unavailable: {0}", err.message)));
  }
}

/* ---------- disk space and usage: code access, size of each item, uses, deletion ---------- */

const bytesFormat = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 1 });
function bytesText(n) {
  if (!n) return "0 o";
  const units = [[t("TB"), 1e12], [t("GB"), 1e9], [t("MB"), 1e6], [t("KB"), 1e3]];
  const [unit, size] = units.find(([, s]) => n >= s) ?? ["o", 1];
  return `${bytesFormat.format(n / size)} ${unit}`;
}
const SPACE_PARTS = [
  ["code", t("Source code"), "#4c8dff"],
  ["git", t("Git history"), "#ff8a70"],
  ["venv", t("Python environment (.venv)"), "#a98bff"],
  ["deps", t("Caches and dependencies"), "#c9b28a"],
  ["images", t("Docker images"), "#3ccf8a"],
  ["volumes", t("Data (Docker volumes)"), "#ffc23d"],
];
const SPACE_SORTS = [["total", t("Largest")], ["runs", t("Most used")], ["last", t("Least recently used")]];

function spaceParts(app) {
  const images = app.docker.images.reduce((s, i) => s + (i.own || i.size), 0);
  const volumes = app.docker.volumes.reduce((s, v) => s + v.size, 0);
  return { ...app.folder, images, volumes };
}

async function loadSpace() {
  $("space-list").replaceChildren(h("p", { class: "muted" }, t("Measuring the space…")));
  $("space-refresh").disabled = true;
  try {
    state.space = await api("/api/storage");
  } catch (err) {
    $("space-list").replaceChildren(h("p", { class: "fs-purge-fail" }, t("Cannot measure: {0}", err.message)));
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
      [bytesText(data.total), t("used by the applications"), ""],
      [data.apps.length, data.apps.length > 1 ? t("applications measured") : t("application measured"), ""],
      [bytesText(totals.images + totals.volumes), data.docker ? t("in Docker") : t("Docker is not responding"), data.docker ? "" : "fail"],
      [data.apps.reduce((s, a) => s + a.runs, 0), t("launches from the Studio"), "ok"],
    ].map(([value, label, kind]) => h("div", { class: `fs-kpi ${kind}` }, h("b", {}, value), h("span", {}, label))),
  );
  $("space-sort").replaceChildren(
    ...SPACE_SORTS.map(([key, label]) =>
      h("button", { type: "button", "aria-pressed": String(state.spaceSort === key), onclick: () => { state.spaceSort = key; renderSpace(); } }, label),
    ),
  );
  $("space-when").textContent = t("Measured on {0}", dateTimeFormat.format(new Date(data.measured)));
  if (!apps.length) {
    $("space-list").replaceChildren(h("p", { class: "muted" }, t("No applications yet.")));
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
    { class: "fs-space-bar", style: { width: `${Math.max(4, (app.total / biggest) * 100)}%` }, role: "img", "aria-label": t("Breakdown: {0}", bytesText(app.total)) },
    ...SPACE_PARTS.filter(([key]) => parts[key]).map(([key, label, color]) =>
      h("i", { style: { "flex-grow": String(parts[key]), background: color }, title: `${label}: ${bytesText(parts[key])}` }),
    ),
  );
  const canManage = !(serverMode() && full.can_manage === false);
  const access = [
    h("a", { class: "btn", href: `#/app/${app.id}` }, t("Details")),
    !serverMode() && app.path ? actionButton(t("Open the folder"), t("Opening…"), () => reopen("open", { target: "folder" })) : null,
    !serverMode() && app.path && state.env?.tools.vscode.ok ? actionButton(t("Source code (VS Code)"), t("Opening…"), () => reopen("open", { target: "code" })) : null,
    app.path ? copyButton(t("Copy the path"), app.path, t("Code path copied.")) : null,
  ];
  const lastUsed = app.last_used ? dateTimeFormat.format(new Date(app.last_used)) : t("never from the Studio");
  return h(
    "article",
    { class: "fs-card fs-space-card" },
    h(
      "header",
      {},
      h("h2", { class: "h3" }, app.name),
      app.running ? pill("on", t("Online")) : pill("off", t("Stopped")),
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
            h("li", {}, t("Image "), code(i.name), `: ${bytesText(i.size)}`, i.own && i.own < i.size ? h("span", { class: "muted" }, t(" (of which {0} belong to this application, the rest is shared)", bytesText(i.own))) : null),
          ),
          ...app.docker.volumes.map((v) => h("li", {}, t("Volume "), code(v.name), `: ${bytesText(v.size)}`)),
          ...app.docker.containers.map((c) => h("li", {}, t("Container "), code(c.name), `: ${c.state === "running" ? t("running") : t("stopped")}`)),
        )
      : h("p", { class: "muted" }, app.project ? t("Nothing in Docker for {0} (not deployed yet, or Docker stopped).", app.project) : t("No Docker project.")),
    h(
      "p",
      { class: "fs-space-uses" },
      h("b", {}, tn(app.runs, "{0} launch", "{0} launches", app.runs)),
      tn(app.opens, " · {0} code opening · last used: {1}", " · {0} code openings · last used: {1}", app.opens, lastUsed),
    ),
    app.path ? h("p", { class: "muted fs-space-path" }, t("Code: "), code(app.path)) : app.repo ? h("p", { class: "muted" }, t("Repository: "), code(app.repo)) : null,
    h(
      "div",
      { class: "btns" },
      ...access,
      h("span", { class: "spacer" }),
      canManage
        ? h(
            "button",
            { class: "btn danger", type: "button", onclick: () => openDeleteDialog(full, { after: loadSpace }) },
            t("Delete and free {0}", bytesText(app.freeable)),
          )
        : null,
    ),
  );
}

$("space-refresh").addEventListener("click", loadSpace);

/* ---------- Git repositories and registry images (server, administrators) ---------- */

const REPOS_TABS = [["repos", t("Git repositories")], ["images", t("Docker images")]];
const shortSha = (sha) => (sha || "").slice(0, 7);
const extLink = (href, text, cls = "") => h("a", { href, target: "_blank", rel: "noopener", class: cls }, text);

async function loadRepos() {
  $("repos-list").replaceChildren(h("p", { class: "muted" }, t("Reading Forgejo…")));
  $("repos-refresh").disabled = true;
  try {
    state.forge = await api("/api/admin/forge");
  } catch (err) {
    $("repos-list").replaceChildren(h("p", { class: "fs-purge-fail" }, t("Cannot read Forgejo: {0}", err.message)));
    return;
  } finally {
    $("repos-refresh").disabled = false;
  }
  renderRepos();
}

function renderRepos() {
  const data = state.forge;
  if (!data) return;
  state.reposTab ??= "repos";
  const query = $("repos-search").value.trim().toLowerCase();
  const versions = data.images.reduce((s, i) => s + i.versions.length, 0);
  $("repos-figs").replaceChildren(
    ...[
      [data.repos.length, data.repos.length > 1 ? t("Git repositories") : t("Git repository")],
      [data.repos.reduce((s, r) => s + r.tags.length, 0), t("Git tags")],
      [data.images.length, data.images.length > 1 ? t("Docker images") : t("Docker image")],
      [versions, t("image versions in the registry")],
    ].map(([value, label]) => h("div", { class: "fs-kpi" }, h("b", {}, value), h("span", {}, label))),
  );
  $("repos-tabs").replaceChildren(
    ...REPOS_TABS.map(([key, label]) =>
      h("button", { type: "button", "aria-pressed": String(state.reposTab === key), onclick: () => { state.reposTab = key; renderRepos(); } }, label),
    ),
  );
  $("repos-forgejo").href = data.forgejo;
  $("repos-when").textContent = t("Read on {0}", dateTimeFormat.format(new Date(data.measured)));
  const match = (...texts) => !query || texts.some((x) => (x || "").toLowerCase().includes(query));
  const cards =
    state.reposTab === "images"
      ? data.images.filter((i) => match(i.name, i.owner, i.app?.name, ...i.versions.map((v) => v.version))).map(imageCard)
      : data.repos.filter((r) => match(r.full_name, r.description, r.app?.name)).map(repoCard);
  const empty = state.reposTab === "images" ? t("No images in the registry.") : t("No Git repositories.");
  $("repos-list").replaceChildren(...(cards.length ? cards : [h("p", { class: "muted" }, query ? t("Nothing matches this search.") : empty)]));
}

function appLink(app) {
  return app ? h("a", { class: "btn", href: `#/app/${app.id}` }, t("Application: {0}", app.name)) : null;
}

function repoCard(repo) {
  const updated = formatDate(repo.updated, true);
  return h(
    "article",
    { class: "fs-card fs-space-card fs-repo" },
    h(
      "header",
      {},
      h("h2", { class: "h3" }, repo.full_name),
      repo.private ? pill("off", t("Private")) : pill("on", t("Public")),
      repo.archived ? pill("off", t("Archived")) : null,
      repo.empty ? pill("off", t("Empty")) : null,
      h("span", { class: "spacer" }),
      h("span", { class: "muted" }, updated ? t("Updated on {0}", updated) : ""),
    ),
    repo.description ? h("p", { class: "muted fs-repo-desc" }, repo.description) : null,
    h("p", { class: "muted" }, t("Clone: "), code(repo.clone)),
    repo.branches.length
      ? h(
          "details",
          { class: "fs-repo-part", open: true },
          h("summary", {}, tn(repo.branches.length, "{0} branch", "{0} branches", repo.branches.length)),
          h(
            "ul",
            {},
            ...repo.branches.map((b) =>
              h(
                "li",
                {},
                extLink(b.url, b.name),
                b.name === repo.default_branch ? h("span", { class: "muted" }, t(" (default)")) : null,
                " · ",
                code(shortSha(b.sha)),
                ` ${b.message}`,
                b.date ? h("span", { class: "muted" }, ` · ${formatDate(b.date, true)}`) : null,
              ),
            ),
          ),
        )
      : null,
    h(
      "details",
      { class: "fs-repo-part" },
      h("summary", {}, repo.tags.length ? tn(repo.tags.length, "{0} tag (version)", "{0} tags (versions)", repo.tags.length) : t("No tags (versions)")),
      repo.tags.length
        ? h("ul", {}, ...repo.tags.map((tag) => h("li", {}, extLink(tag.url, tag.name), " · ", code(shortSha(tag.sha)), tag.date ? h("span", { class: "muted" }, ` · ${formatDate(tag.date, true)}`) : null)))
        : h("p", { class: "muted" }, t("The versions of the applications are those of their images (Docker images tab).")),
    ),
    repo.commits.length
      ? h(
          "details",
          { class: "fs-repo-part" },
          h("summary", {}, t("Recent commits ({0})", repo.commits.length)),
          h(
            "ul",
            {},
            ...repo.commits.map((c) =>
              h("li", {}, extLink(c.url, shortSha(c.sha), "mono"), ` ${c.message}`, h("span", { class: "muted" }, ` · ${c.author} · ${formatDate(c.date, true)}`)),
            ),
          ),
        )
      : null,
    h(
      "div",
      { class: "btns" },
      extLink(repo.url, t("Open in Forgejo"), "btn"),
      repo.empty ? null : extLink(`${repo.url}/commits/branch/${encodeURIComponent(repo.default_branch)}`, t("Full history"), "btn"),
      copyButton(t("Copy the clone command"), `git clone ${repo.clone}`, t("Clone command copied.")),
      appLink(repo.app),
    ),
  );
}

function imageCard(image) {
  const reload = () => loadRepos();
  const rows = image.versions.map((v) => {
    const running = v.containers.filter((c) => c.state === "running");
    const inUse = v.current || v.containers.length > 0;
    return h(
      "tr",
      {},
      h("td", {}, extLink(v.url, v.version, "mono"), v.current ? h("span", { class: "acc-state on" }, t("In service")) : null),
      h("td", {}, formatDate(v.created, true)),
      h(
        "td",
        {},
        v.local_size ? t("On the server ({0})", v.local_size) : h("span", { class: "muted" }, t("Registry only")),
        running.length ? h("small", {}, t("Containers: {0}", running.map((c) => c.name).join(", "))) : null,
      ),
      h(
        "td",
        {},
        h(
          "div",
          { class: "acc-actions" },
          copyButton(t("docker pull"), `docker pull ${v.pull}`, t("Pull command copied.")),
          v.version === "latest" || inUse
            ? null
            : actionButton(t("Delete"), t("Deleting…"), async () => {
                if (!window.confirm(t("Delete version {0} of the image {1} from the registry? This cannot be undone.", v.version, image.name))) return;
                try {
                  await api("/api/admin/forge/delete-image", { method: "POST", body: { owner: image.owner, name: image.name, version: v.version } });
                  toast(t("Version {0} deleted.", v.version));
                } catch (err) {
                  toast(err.message, true);
                }
                await reload();
              }, { class: "btn danger" }),
        ),
      ),
    );
  });
  return h(
    "article",
    { class: "fs-card fs-space-card fs-repo" },
    h(
      "header",
      {},
      h("h2", { class: "h3" }, `${image.owner}/${image.name}`),
      h("span", { class: "spacer" }),
      h("span", { class: "muted" }, tn(image.versions.length, "{0} version", "{0} versions", image.versions.length)),
    ),
    h("p", { class: "muted" }, t("Reference: "), code(image.ref)),
    h(
      "div",
      { class: "acc-table-wrap" },
      h(
        "table",
        { class: "acc-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, t("Version")), h("th", { scope: "col" }, t("Published")), h("th", { scope: "col" }, t("Where")), h("th", { scope: "col" }, h("span", { class: "sr-only" }, t("Actions"))))),
        h("tbody", {}, ...(rows.length ? rows : [h("tr", {}, h("td", { colspan: "4" }, t("No tagged versions.")))])),
      ),
    ),
    h("div", { class: "btns" }, extLink(image.url, t("Open in Forgejo"), "btn"), appLink(image.app)),
  );
}

$("repos-refresh").addEventListener("click", loadRepos);
$("repos-search").addEventListener("input", debounce(renderRepos, 150));

/* ---------- navigation: UtilsParc Studio pages and an application's workspace ---------- */

const SHELL_PAGES = { home: "home", apps: "apps", space: "space", repos: "repos", settings: "admin", connections: "admin", accounts: "admin", help: "help", guide: "guide" };
const ADMIN_ROUTES = new Set(["settings", "connections", "accounts"]);

function route() {
  const [rawName = "", arg = "", sub = ""] = location.hash.replace(/^#\/?/, "").split("/");
  let name = rawName === "new" || rawName === "app" || SHELL_PAGES[rawName] ? rawName : "home";
  const allowed = !serverMode() || state.env?.user?.role === "admin";
  if ((ADMIN_ROUTES.has(name) || name === "repos") && state.env && (!allowed || ((name === "accounts" || name === "repos") && !serverMode()))) {
    name = "home";
    history.replaceState(null, "", "#/home");
  }
  const previous = state.route;
  if (ADMIN_ROUTES.has(previous.name) && !ADMIN_ROUTES.has(name)) $("admin").dispatchEvent(new Event("close"));
  if (previous.name === "app" && (name !== "app" || previous.arg !== arg)) {
    clearTimeout(state.appTimer);
    state.appTab = "apercu";
  }
  state.route = { name, arg };
  if (name === "app" && APP_TABS.some(([key]) => key === sub)) state.appTab = sub; // e.g. #/app/<id>/code

  const workspace = name === "new" || name === "app";
  $("shell").hidden = workspace;
  $("ws").hidden = !workspace;
  for (const link of document.querySelectorAll(".fs-nav a")) {
    if (link.dataset.route === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (workspace) {
    const wizard = name === "new";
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
      document.title = t("New application · UtilsParc Studio");
      if (!state.job) $("name").focus({ preventScroll: true });
    } else {
      renderAppView();
      document.title = `${state.apps.find((a) => a.id === arg)?.name ?? t("Application")} · UtilsParc Studio`;
    }
  } else {
    for (const page of document.querySelectorAll(".fs-page")) page.hidden = page.dataset.page !== SHELL_PAGES[name];
    if (ADMIN_ROUTES.has(name)) openAdmin(name);
    if (name === "space") loadSpace();
    if (name === "repos") loadRepos();
    if (name === "guide") loadGuide();
    const titles = { home: "", apps: t("Applications · "), space: t("Space and usage · "), repos: t("Repositories and images · "), help: t("Help · "), guide: t("User guide · "), settings: t("Settings · "), connections: t("Connections · "), accounts: t("Accounts · ") };
    document.title = `${titles[name] ?? ""}UtilsParc Studio`;
  }
  window.scrollTo(0, 0);
}

/* ---------- sidebar: expanded or collapsed to icons (remembered); drawer on small screens ---------- */

const narrow = window.matchMedia("(max-width: 900px)");
const isCollapsed = () => document.documentElement.dataset.nav === "collapsed";
const drawerOpen = () => document.documentElement.classList.contains("nav-open");

function syncNav() {
  const collapsed = !narrow.matches && isCollapsed();
  const label = collapsed ? t("Expand the menu") : t("Collapse the menu");
  const button = $("nav-collapse");
  button.setAttribute("aria-expanded", String(!collapsed));
  button.title = `${label} (Ctrl+B)`;
  $("nav-collapse-t").textContent = label;
  // collapsed menu: each icon's label shows as a tooltip
  for (const link of document.querySelectorAll(".fs-side .fs-new, .fs-nav a")) {
    const text = link.querySelector(".fs-txt")?.textContent ?? "";
    if (collapsed) link.title = text;
    else link.removeAttribute("title");
  }
  const open = drawerOpen();
  $("nav-toggle").setAttribute("aria-expanded", String(narrow.matches && open));
  $("side").inert = narrow.matches && !open; // closed drawer: no clicks or tabbing inside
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
    if (narrow.matches && event.target.closest("a")) setDrawer(false); // drawer: closes after a choice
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
  location.hash = "#/home";
});

/* ---------- startup ---------- */

async function init() {
  initThemePicker($("theme"));
  translatePage($("theme"));
  initTopbar();
  initLangPicker($("lang"));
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
    loadEnv().then(refreshApps), // the mode (computer or server) decides the card buttons
  ]);
  state.templates = templates;
  if (templates.length && !templates.some((x) => x.id === state.template)) state.template = templates[0].id;
  renderTemplates();
  route(); // known rights: the requested page can now be checked
  pollTasks();
  loadUsage();
  if ($("name").value) checkName();
}

init();
