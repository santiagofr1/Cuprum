import { Form } from "/static/form.js";
import { Picker } from "/static/picker.js";
import { resistanceTool } from "/static/resistance.js";
import { Results } from "/static/results.js";
import { Viewer } from "/static/viewer.js";

const STRINGS = {
  tabs: ["Environment", "Nets", "Currents", "Parts", "Run"],
  loading: "Loading…",
  reloading: "Reloading…",
  loadError: "Could not load the board",
  noProject: "No project open",
  stats: (b) => `${b.layers.length} layers · ${b.pads.length} pads · ${b.vias.length} vias`,
};

const $ = (id) => document.getElementById(id);
const viewer = new Viewer($("viewer"));
resistanceTool(viewer);
const form = new Form({ viewer, side: $("side"), body: $("tab-body") });
const results = new Results({ viewer, form, goTab: (i) => select(i),
  onBoardChanged: async () => show(await getBoard("/api/board", "GET"), true) });
const picker = new Picker({ onOpened: (data) => adopt(data) });
window.cuprum = { viewer, form, results, picker };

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
  form.render(i);
  if (i === 4) results.render($("tab-body"));
  else results.leave();
}

async function getBoard(url, method) {
  const r = await fetch(url, { method });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function setProject(p) {
  $("project-name").textContent = p ? p.name : "";
  $("project-name").title = p ? p.pro : "";
  document.title = p ? `Cuprum · ${p.name}` : "Cuprum";
}

async function show(board, keepView) {
  $("status").textContent = STRINGS.stats(board);
  viewer.setBoard(board, { keepView });
  if ((!form.config || !form.isDirty) && !(await form.load())) return;
  if (form.tab === 4) results.render($("tab-body"));          // the form drew the panel again: the Run tab is not its own
}

// a project was just opened through the picker: switch views without reloading the page
async function adopt(data) {
  setProject(data.project);
  form.reset();
  results.reset();
  select(0);
  await show(data.board, false);
  await results.init();
}

async function load() {
  const state = await fetch("/api/state");
  if (state.status === 401) {                 // opened without the token: the answer says what to do
    $("status").textContent = (await state.json()).error;
    return;
  }
  const { project, version, commit } = await state.json();
  $("version").textContent = version ? `v${version}` : "";
  $("version").title = commit ? `Cuprum ${version} (${commit})` : "";
  setProject(project);
  if (!project) {
    $("status").textContent = STRINGS.noProject;
    return picker.show(false);
  }
  $("status").textContent = STRINGS.loading;
  try {
    await show(await getBoard("/api/board", "GET"), false);
  } catch (e) {
    $("status").textContent = `${STRINGS.loadError}: ${e.message}`;
  }
  await results.init();
}

$("open-project").addEventListener("click", () => picker.show(!!viewer.board));

$("reload").addEventListener("click", async () => {
  const btn = $("reload");
  if (!viewer.board) return;
  btn.disabled = true;
  $("status").textContent = STRINGS.reloading;
  try {
    await show(await getBoard("/api/reload", "POST"), true);
  } catch (e) {
    $("status").textContent = `${STRINGS.loadError}: ${e.message}`;
  } finally {
    btn.disabled = false;
  }
});

$("bug-report").addEventListener("click", () => {
  $("bug-board").checked = false;
  $("bug-board").disabled = !viewer.board;
  $("bug-error").hidden = true;
  $("bug-dialog").showModal();
});
$("bug-cancel").addEventListener("click", () => $("bug-dialog").close());
$("bug-download").addEventListener("click", async () => {
  const button = $("bug-download");
  button.disabled = true;
  $("bug-error").hidden = true;
  try {
    const r = await fetch("/api/bug-report", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ board: $("bug-board").checked }) });
    if (!r.ok) throw new Error((await r.json()).error || r.statusText);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition"))[1];
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    $("bug-dialog").close();
  } catch (e) {
    $("bug-error").textContent = `Could not make the report: ${e.message}`;
    $("bug-error").hidden = false;
  } finally {
    button.disabled = false;
  }
});

renderTabs();
load();
