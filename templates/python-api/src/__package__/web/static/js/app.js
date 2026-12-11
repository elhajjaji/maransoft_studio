/* Registre de suivi : interface interactive (JavaScript natif, aucune étape de build). */
import { initThemePicker } from "./theme.js";

const API = "/api";
const state = { meta: null, subjects: [], journal: [], stats: null, category: "all", q: "", feat: 0 };
const ui = {};
const FIELD_NAMES = { title: "Titre", category: "Catégorie", version: "Version", summary: "Résumé", tags: "Étiquettes" };

/* ---------- Utilitaires ---------- */

/* Construit un élément sans innerHTML : tout texte est inséré comme texte (pas d'injection). */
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

const $ = (selector) => document.querySelector(selector);
const rtf = new Intl.RelativeTimeFormat("fr", { numeric: "auto" });
const dateFmt = new Intl.DateTimeFormat("fr-CH", { day: "numeric", month: "long", year: "numeric" });
const UNITS = [["year", 31536000], ["month", 2592000], ["day", 86400], ["hour", 3600], ["minute", 60]];

function ago(iso) {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  }
  return "à l'instant";
}

const normalize = (text) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;

async function api(path, { method = "GET", body } = {}) {
  const response = await fetch(API + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(errorMessage(data, response.status));
  return data;
}

function errorMessage(data, status) {
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((d) => `${FIELD_NAMES[d.loc?.at(-1)] ?? d.loc?.at(-1) ?? "Champ"} : ${d.msg}`)
      .join(" · ");
  }
  return typeof data.detail === "string" ? data.detail : `Erreur ${status}`;
}

function toast(message, kind = "ok") {
  const el = h("div", { class: `toast ${kind}`, role: kind === "err" ? "alert" : "status" }, message);
  ui.toasts.append(el);
  setTimeout(() => el.classList.add("out"), 3200);
  setTimeout(() => el.remove(), 3600);
}

/* ---------- Catégories et statuts ---------- */

const category = (slug) =>
  state.meta.categories.find((c) => c.slug === slug) ?? { slug, label: slug, description: "" };

function catVars(slug) {
  const index = Math.max(0, state.meta.categories.findIndex((c) => c.slug === slug)) % 4 + 1;
  return { "--c": `var(--cat-${index})`, "--on": `var(--cat-${index}-on)` };
}

const statusLabel = (slug) => state.meta.statuses.find((s) => s.slug === slug)?.label ?? slug;
const statusIndex = (slug) => state.meta.statuses.findIndex((s) => s.slug === slug);
const nextStatus = (slug) => state.meta.statuses[statusIndex(slug) + 1]?.slug;

function visibleSubjects() {
  const needle = normalize(state.q.trim());
  return state.subjects.filter((s) => {
    if (state.category !== "all" && s.category !== state.category) return false;
    if (!needle) return true;
    const text = [s.title, s.summary, s.version, category(s.category).label, ...s.tags].join(" ");
    return normalize(text).includes(needle);
  });
}

/* Frise du cycle de vie : chaque étape est cliquable. */
function lifecycle(current, onPick) {
  const index = statusIndex(current);
  return h(
    "div",
    { class: "life", role: "group", "aria-label": `Cycle de vie : ${statusLabel(current)}` },
    state.meta.statuses.map((s, i) =>
      h(
        "button",
        {
          type: "button",
          class: i < index ? "done" : i === index ? "now" : "",
          "aria-pressed": String(i === index),
          title: i === index ? "Étape actuelle" : `Passer à « ${s.label} »`,
          onclick: () => i !== index && onPick(s.slug),
        },
        s.label,
      ),
    ),
  );
}

/* ---------- Rendu ---------- */

function renderFigs() {
  const { total, by_status: byStatus, last_update: last } = state.stats;
  const done = (byStatus.valide ?? 0) + (byStatus.archive ?? 0);
  const figures = [
    [total, total > 1 ? "sujets" : "sujet"],
    [total - done, "en cours"],
    [last ? ago(last) : "—", "dernière mise à jour"],
  ];
  const previous = [...ui.figs.querySelectorAll("b")].map((b) => b.textContent);
  ui.figs.replaceChildren(
    ...figures.map(([value, label], i) =>
      h("div", { class: `fig${previous.length && previous[i] !== String(value) ? " bump" : ""}` },
        h("b", {}, value), h("span", {}, label)),
    ),
  );
}

function renderTabs() {
  const count = (slug) => state.subjects.filter((s) => s.category === slug).length;
  const tab = (slug, label, n, vars = {}) =>
    h(
      "button",
      {
        type: "button",
        class: "tab",
        "data-slug": slug,
        "aria-pressed": String(state.category === slug),
        style: vars,
        onclick: () => {
          state.category = slug;
          state.feat = 0;
          render();
          ui.tabs.querySelector(`[data-slug="${slug}"]`)?.focus();
        },
      },
      label,
      h("i", {}, n),
    );
  ui.tabs.replaceChildren(
    tab("all", "Tous", state.subjects.length),
    ...state.meta.categories.map((c) => tab(c.slug, c.label, count(c.slug), catVars(c.slug))),
  );
}

function renderFeature() {
  const recent = visibleSubjects().slice(0, 5);
  ui.featTitle.textContent = recent.length ? `À la une · mis à jour ${ago(recent[0].updated_at)}` : "À la une";
  ui.featNav.hidden = recent.length < 2;
  if (!recent.length) {
    ui.feat.replaceChildren(
      h("div", { class: "none" }, "Aucun sujet ne correspond. ",
        h("button", { type: "button", class: "link", onclick: resetFilters }, "Réinitialiser les filtres")),
    );
    return;
  }
  state.feat = (state.feat + recent.length) % recent.length;
  const s = recent[state.feat];
  const next = nextStatus(s.status);
  ui.dots.replaceChildren(
    ...recent.map((r, i) =>
      h("button", {
        type: "button",
        "aria-label": `Sujet ${i + 1} : ${r.title}`,
        "aria-current": String(i === state.feat),
        onclick: () => {
          state.feat = i;
          renderFeature();
        },
      }),
    ),
  );
  ui.feat.replaceChildren(
    h(
      "article",
      { class: "feat", style: catVars(s.category) },
      h(
        "div",
        { class: "poster", "aria-hidden": "true" },
        h("span", { class: "poster-cat" }, category(s.category).label),
        h("span", { class: "big" }, s.version),
        h("div", { class: "tags" }, s.tags.map((t) => h("span", { class: "tag" }, t))),
      ),
      h(
        "div",
        { class: "fbody" },
        h("span", { class: "cat" }, `${category(s.category).label} · ${s.version} · ${dateFmt.format(new Date(s.updated_at))}`),
        h("h3", {}, s.title),
        h("p", {}, s.summary || "Pas encore de résumé."),
        lifecycle(s.status, (status) => setStatus(s, status)),
        h(
          "div",
          { class: "btns" },
          h("button", { type: "button", class: "btn main", onclick: () => openEditor(s) }, "Ouvrir la fiche"),
          next && h("button", { type: "button", class: "btn", onclick: () => setStatus(s, next) }, `Passer à « ${statusLabel(next)} »`),
        ),
        h("p", {}, `Créé ${ago(s.created_at)}${s.tags.length ? ` · ${s.tags.join(", ")}` : ""}`),
      ),
    ),
  );
}

function subjectRow(s) {
  return h(
    "button",
    { type: "button", class: "row", onclick: () => openEditor(s) },
    h("strong", {}, s.title),
    h(
      "small",
      {},
      h("span", { class: `pill ${s.status}` }, statusLabel(s.status)),
      h("span", {}, s.version),
      h("span", {}, ago(s.updated_at)),
      s.tags.length ? h("span", {}, s.tags.join(", ")) : null,
    ),
  );
}

function renderRegistry() {
  const items = visibleSubjects();
  const columns = state.meta.categories.filter((c) => state.category === "all" || c.slug === state.category);
  ui.reg.replaceChildren(
    ...columns.map((c, i) => {
      const rows = items.filter((s) => s.category === c.slug);
      return h(
        "section",
        { class: "col", style: { ...catVars(c.slug), "animation-delay": `${i * 40}ms` } },
        h("header", {}, h("h3", {}, c.label), h("span", {}, plural(rows.length, "sujet"))),
        h("p", {}, c.description),
        rows.length
          ? rows.map(subjectRow)
          : h("div", { class: "empty" },
              state.q ? "Aucun sujet ne correspond à la recherche." : "Aucun sujet pour l'instant. ",
              !state.q && h("button", { type: "button", class: "link", onclick: () => openEditor(null, c.slug) }, "Créer le premier")),
      );
    }),
  );
}

function renderJournal() {
  if (!state.journal.length) {
    ui.tl.replaceChildren(h("li", { class: "muted" }, "Aucune activité pour l'instant."));
    return;
  }
  ui.tl.replaceChildren(
    ...state.journal.slice(0, 8).map((e) => {
      const subject = state.subjects.find((s) => s.id === e.subject_id);
      const title = subject
        ? h("button", { type: "button", class: "link", onclick: () => openEditor(subject) }, e.subject_title)
        : h("s", {}, e.subject_title);
      return h(
        "li",
        { style: catVars(e.category) },
        h("time", { datetime: e.at }, `${dateFmt.format(new Date(e.at))} · ${ago(e.at)}`),
        h("p", {}, title, ` : ${e.message}.`),
      );
    }),
  );
}

function render() {
  renderFigs();
  renderTabs();
  renderFeature();
  renderRegistry();
  renderJournal();
}

/* ---------- Actions ---------- */

async function refresh() {
  const [subjects, journal, stats] = await Promise.all([api("/sujets"), api("/journal?limit=20"), api("/stats")]);
  Object.assign(state, { subjects, journal, stats });
  render();
}

async function setStatus(subject, status) {
  try {
    await api(`/sujets/${subject.id}`, { method: "PATCH", body: { status } });
    toast(`« ${subject.title} » : ${statusLabel(status)}.`);
    await refresh();
  } catch (error) {
    toast(error.message, "err");
  }
}

function resetFilters() {
  state.category = "all";
  state.q = "";
  state.feat = 0;
  ui.search.value = "";
  render();
}

function stepFeature(delta) {
  state.feat += delta;
  renderFeature();
}

/* ---------- Fiche (création / modification) ---------- */

const field = (name) => ui.form.elements.namedItem(name);

function paintEditor() {
  ui.editor.style.setProperty("--c", catVars(field("category").value)["--c"]);
  ui.editorLife.replaceChildren(
    lifecycle(field("status").value, (status) => {
      field("status").value = status;
      paintEditor();
    }),
  );
}

function openEditor(subject, presetCategory) {
  ui.form.reset();
  ui.editor.dataset.id = subject?.id ?? "";
  ui.editorTitle.textContent = subject ? "Fiche du sujet" : "Nouveau sujet";
  ui.editorMeta.textContent = subject ? `Créé ${ago(subject.created_at)} · modifié ${ago(subject.updated_at)}` : "";
  ui.editorMeta.hidden = !subject;
  field("title").value = subject?.title ?? "";
  field("category").value =
    subject?.category ?? presetCategory ?? (state.category !== "all" ? state.category : state.meta.categories[0].slug);
  field("version").value = subject?.version ?? "v0.1";
  field("summary").value = subject?.summary ?? "";
  field("tags").value = subject?.tags.join(", ") ?? "";
  field("status").value = subject?.status ?? state.meta.statuses[0].slug;
  ui.formError.hidden = true;
  ui.remove.hidden = !subject;
  disarmDelete();
  paintEditor();
  ui.editor.showModal();
  field("title").focus();
}

function disarmDelete() {
  delete ui.remove.dataset.armed;
  ui.remove.textContent = "Supprimer";
}

async function onSubmit(event) {
  event.preventDefault();
  const id = ui.editor.dataset.id;
  const payload = {
    title: field("title").value,
    category: field("category").value,
    version: field("version").value.trim(),
    summary: field("summary").value,
    tags: field("tags").value.split(",").map((t) => t.trim()).filter(Boolean),
    status: field("status").value,
  };
  ui.save.disabled = true;
  try {
    if (id) await api(`/sujets/${id}`, { method: "PATCH", body: payload });
    else await api("/sujets", { method: "POST", body: payload });
    ui.editor.close();
    toast(id ? "Sujet mis à jour." : "Sujet créé.");
    if (!id) state.feat = 0;
    await refresh();
  } catch (error) {
    ui.formError.textContent = error.message;
    ui.formError.hidden = false;
  } finally {
    ui.save.disabled = false;
  }
}

async function onDelete() {
  if (!ui.remove.dataset.armed) {
    ui.remove.dataset.armed = "";
    ui.remove.textContent = "Confirmer la suppression";
    return;
  }
  try {
    await api(`/sujets/${ui.editor.dataset.id}`, { method: "DELETE" });
    ui.editor.close();
    toast("Sujet supprimé.");
    await refresh();
  } catch (error) {
    ui.formError.textContent = error.message;
    ui.formError.hidden = false;
  }
}

/* ---------- Démarrage ---------- */

function bindEvents() {
  let timer;
  ui.search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.q = ui.search.value;
      state.feat = 0;
      render();
    }, 120);
  });
  $("#new").addEventListener("click", () => openEditor(null));
  $("#prev").addEventListener("click", () => stepFeature(-1));
  $("#next").addEventListener("click", () => stepFeature(1));
  ui.form.addEventListener("submit", onSubmit);
  field("category").addEventListener("change", paintEditor);
  ui.remove.addEventListener("click", onDelete);
  for (const button of document.querySelectorAll("[data-close]")) button.addEventListener("click", () => ui.editor.close());
  ui.editor.addEventListener("click", (event) => event.target === ui.editor && ui.editor.close());
  ui.editor.addEventListener("close", disarmDelete);

  document.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || ui.editor.open) return;
    const target = event.target;
    if (target.closest?.("input, textarea, select, [role=radiogroup]")) {
      if (event.key === "Escape" && target === ui.search && ui.search.value) {
        ui.search.value = "";
        state.q = "";
        render();
      }
      return;
    }
    if (event.key === "/") {
      event.preventDefault();
      ui.search.focus();
    } else if (event.key === "n" || event.key === "N") {
      event.preventDefault();
      openEditor(null);
    } else if (event.key === "ArrowRight") stepFeature(1);
    else if (event.key === "ArrowLeft") stepFeature(-1);
  });
}

async function boot() {
  Object.assign(ui, {
    figs: $("#figs"), tabs: $("#tabs"), search: $("#q"), feat: $("#feat"), featTitle: $("#feat-title"),
    featNav: $("#feat-nav"), dots: $("#dots"), reg: $("#reg"), tl: $("#tl"), toasts: $("#toasts"),
    editor: $("#editor"), form: $("#form"), editorTitle: $("#editor-title"), editorMeta: $("#editor-meta"),
    editorLife: $("#f-life"), formError: $("#form-error"), remove: $("#delete"), save: $("#save"),
  });
  initThemePicker($("#theme"));
  bindEvents();
  try {
    state.meta = await api("/meta");
    field("category").replaceChildren(...state.meta.categories.map((c) => h("option", { value: c.slug }, c.label)));
    await refresh();
    setInterval(render, 60_000); // garde les « il y a … » à jour
  } catch (error) {
    ui.feat.replaceChildren(h("div", { class: "none", role: "alert" }, `Impossible de joindre l'API : ${error.message}`));
  }
}

boot();
