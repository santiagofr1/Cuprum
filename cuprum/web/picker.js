// Project picker: search, recent projects and a folder browser. Opens a project through POST /api/open.
const STRINGS = {
  noResults: "No projects found",
  searching: "Searching…",
  truncated: "Showing the first results; narrow the search",
  noRecent: "No recent projects",
  empty: "Empty folder",
  remove: "Remove",
  missing: "missing",
  kicad: "KiCad",
  loadError: "Could not open the project",
  unit: [[60, "now"], [3600, "min", 60], [86400, "h", 3600], [Infinity, "d", 86400]],
};
const $ = (id) => document.getElementById(id);

function el(tag, cls, ...kids) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  n.append(...kids.filter((k) => k !== null && k !== undefined));
  return n;
}

export function ago(epochSeconds, now = Date.now() / 1000) {
  const s = Math.max(0, now - epochSeconds);
  if (s < 60) return "just now";
  for (const [limit, label, div] of STRINGS.unit.slice(1)) if (s < limit) return `${Math.floor(s / div)} ${label} ago`;
  return "";
}

async function api(url, opts) {
  const r = await fetch(url, opts);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

export class Picker {
  constructor({ onOpened }) {
    this.onOpened = onOpened;
    this.root = null;       // search root (null = server default, the home folder)
    this.dir = null;        // folder being browsed
    this.results = [];
    this.active = -1;
    this.timer = null;
    this.seq = 0;
    this.hasProject = false;
    this.el = $("picker");
    $("pk-search").addEventListener("input", () => this.schedule());
    $("pk-search").addEventListener("keydown", (e) => this.key(e));
    $("pk-up").addEventListener("click", () => this.parent && this.browse(this.parent));
    $("pk-hidden").addEventListener("change", () => this.browse(this.dir));
    $("pk-close").addEventListener("click", () => this.hide());
    $("pk-root-change").addEventListener("click", (e) => {
      e.preventDefault();
      this.root = this.dir;
      this.showRoot();
      this.search();
    });
    window.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.visible && this.hasProject) this.hide(); });
  }

  get visible() { return !this.el.hidden; }

  async show(hasProject) {
    this.hasProject = hasProject;
    $("pk-close").hidden = !hasProject;
    this.el.hidden = false;
    this.error("");
    this.progress(false);
    $("pk-search").focus();
    await Promise.all([this.loadRecent(), this.browse(this.dir)]);
    if (this.root === null) this.root = this.home;
    this.showRoot();
  }

  hide() { this.el.hidden = true; }

  showRoot() { $("pk-root").textContent = this.root || ""; }

  error(msg) {
    $("pk-error").hidden = !msg;
    $("pk-error").textContent = msg || "";
  }

  progress(on) {
    $("pk-progress").hidden = !on;
    this.el.querySelector(".pk-col").classList.toggle("busy", on);
  }

  // ---- opening ----
  async open(path) {
    this.error("");
    this.progress(true);
    try {
      const data = await api("/api/open", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }) });
      this.hide();
      await this.onOpened(data);
    } catch (e) {
      this.error(`${STRINGS.loadError}: ${e.message}`);
    } finally {
      this.progress(false);
    }
  }

  // ---- search ----
  schedule() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.search(), 300);
  }

  async search() {
    clearTimeout(this.timer);
    this.timer = null;
    const q = $("pk-search").value.trim();
    const box = $("pk-results");
    const seq = ++this.seq;
    this.results = [];
    this.active = -1;
    if (!q) { box.hidden = true; return; }
    box.hidden = false;
    box.replaceChildren(el("div", "pk-empty", STRINGS.searching));
    try {
      const params = new URLSearchParams({ q });
      if (this.root) params.set("root", this.root);
      const data = await api(`/api/search?${params}`);
      if (seq !== this.seq) return;
      this.results = data.results;
      this.active = data.results.length ? 0 : -1;
      this.drawResults(data.truncated);
    } catch (e) {
      if (seq === this.seq) box.replaceChildren(el("div", "pk-empty", e.message));
    }
  }

  drawResults(truncated) {
    const box = $("pk-results");
    box.replaceChildren(...(this.results.length ? this.results.map((r, i) => {
      const row = el("div", "pk-row" + (i === this.active ? " active" : ""), el("span", "pk-ico proj"),
        el("div", "pk-main", el("div", "pk-name", r.name), el("div", "pk-path", r.dir)));
      row.dataset.pro = r.pro;
      row.addEventListener("click", () => this.open(r.pro));
      return row;
    }) : [el("div", "pk-empty", STRINGS.noResults)]), ...(truncated ? [el("div", "pk-empty", STRINGS.truncated)] : []));
  }

  async key(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!this.results.length) return;
      e.preventDefault();
      const n = this.results.length;
      this.active = (this.active + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
      [...$("pk-results").querySelectorAll(".pk-row")].forEach((r, i) => r.classList.toggle("active", i === this.active));
      $("pk-results").querySelector(".pk-row.active")?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (this.timer) await this.search();  // a pending debounce: search first
      const r = this.results[Math.max(this.active, 0)];
      if (r) this.open(r.pro);
    }
  }

  // ---- recent ----
  async loadRecent() {
    const box = $("pk-recent");
    let items = [];
    try { items = await api("/api/recent"); } catch (e) { /* shown empty */ }
    if (!items.length) return box.replaceChildren(el("div", "pk-empty", STRINGS.noRecent));
    box.replaceChildren(...items.map((r) => {
      const row = el("div", "pk-row" + (r.exists ? "" : " gone"), el("span", "pk-ico proj"),
        el("div", "pk-main", el("div", "pk-name", r.name), el("div", "pk-path", r.pro)),
        el("span", "pk-time", r.exists ? ago(r.opened_at) : STRINGS.missing));
      row.dataset.pro = r.pro;
      if (r.exists) row.addEventListener("click", () => this.open(r.pro));
      if (!r.exists) {
        const b = el("button", "", STRINGS.remove);
        b.type = "button";
        b.addEventListener("click", async (e) => {
          e.stopPropagation();
          await api(`/api/recent?${new URLSearchParams({ pro: r.pro })}`, { method: "DELETE" });
          this.loadRecent();
        });
        row.append(b);
      }
      return row;
    }));
  }

  // ---- browse ----
  async browse(dir) {
    const box = $("pk-browse");
    const params = new URLSearchParams();
    if (dir) params.set("dir", dir);
    if ($("pk-hidden").checked) params.set("hidden", "1");
    let data;
    try {
      data = await api(`/api/browse?${params}`);
    } catch (e) {
      this.error(e.message);
      return;
    }
    this.error("");
    this.dir = data.dir;
    this.parent = data.parent;
    if (!this.home) this.home = data.dir;
    $("pk-up").disabled = !data.parent;
    this.crumbs(data.dir);
    box.replaceChildren(...(data.entries.length ? data.entries.map((x) => this.entry(x)) : [el("div", "pk-empty", STRINGS.empty)]));
  }

  entry(x) {
    const isDir = x.kind === "dir";
    const ico = el("span", "pk-ico" + (isDir ? (x.has_project ? " kicad" : "") : " proj"));
    const row = el("div", "pk-row", ico, el("div", "pk-main", el("div", isDir ? "" : "pk-name", x.name)),
      isDir && x.has_project ? el("span", "pk-tag", STRINGS.kicad) : null);
    row.dataset.path = x.path;
    row.addEventListener("click", () => (isDir ? this.browse(x.path) : this.open(x.path)));
    return row;
  }

  crumbs(dir) {
    const parts = dir.split("/").filter(Boolean);
    const box = $("pk-crumbs");
    box.replaceChildren();
    const add = (label, path) => {
      const a = el("a", "", label);
      a.addEventListener("click", () => this.browse(path));
      box.append(a);
    };
    add("/", "/");
    parts.forEach((p, i) => {
      if (i > 0) box.append(el("span", "sep", "/"));
      add(p, "/" + parts.slice(0, i + 1).join("/"));
    });
  }
}
