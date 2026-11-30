import { Viewer } from "/static/viewer.js";

const STRINGS = {
  tabs: ["Entorno", "Redes", "Corrientes", "Componentes", "Correr"],
  soon: "Próximamente",
  loading: "Cargando…",
  reloading: "Recargando…",
  loadError: "No se pudo cargar la placa",
  stats: (b) => `${b.layers.length} capas · ${b.pads.length} pads · ${b.vias.length} vías`,
};

const $ = (id) => document.getElementById(id);
const viewer = new Viewer($("viewer"));

function renderTabs() {
  const tabs = $("tabs");
  STRINGS.tabs.forEach((name, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.setAttribute("role", "tab");
    b.addEventListener("click", () => select(i));
    tabs.appendChild(b);
  });
  select(0);
}

function select(i) {
  [...$("tabs").children].forEach((b, k) => b.classList.toggle("active", k === i));
  const body = $("tab-body");
  body.replaceChildren();
  const p = document.createElement("p");
  p.className = "placeholder";
  p.textContent = `${STRINGS.tabs[i]}: ${STRINGS.soon}`;
  body.appendChild(p);
}

async function getBoard(url, method) {
  const r = await fetch(url, { method });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function show(board, keepView) {
  $("project-name").textContent = board.project;
  document.title = `Cuprum · ${board.project}`;
  $("status").textContent = STRINGS.stats(board);
  viewer.setBoard(board, { keepView });
}

async function load() {
  $("status").textContent = STRINGS.loading;
  try {
    show(await getBoard("/api/board", "GET"), false);
  } catch (e) {
    $("status").textContent = `${STRINGS.loadError}: ${e.message}`;
  }
}

$("reload").addEventListener("click", async () => {
  const btn = $("reload");
  btn.disabled = true;
  $("status").textContent = STRINGS.reloading;
  try {
    show(await getBoard("/api/reload", "POST"), true);
  } catch (e) {
    $("status").textContent = `${STRINGS.loadError}: ${e.message}`;
  } finally {
    btn.disabled = false;
  }
});

renderTabs();
load();
