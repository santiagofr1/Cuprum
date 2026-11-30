// Shared helpers for the form tabs: DOM builder, provenance ring, editable fields, paths.
export const SOURCES = ["declared", "field", "inferred", "default", "missing"];

export function h(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "value") n.value = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) n.append(c);
  return n;
}

// canonical string of a JSON value (sorted keys) to compare drafts
export function canon(o) {
  if (Array.isArray(o)) return `[${o.map(canon).join(",")}]`;
  if (o && typeof o === "object") {
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${canon(o[k])}`).join(",")}}`;
  }
  return JSON.stringify(o);
}

export const P = {
  env: (k) => `environment.${k}`,
  net: (n, k) => `nets."${n}".${k}`,
  part: (r, k) => `parts.${r}.${k}`,
  cur: (i, rest = "") => `currents[${i}]${rest}`,
  inj: (i, j, rest = "") => `currents[${i}].injections[${j}]${rest}`,
};

// ---- tooltip with the `why` of a value ----
let tip = null;
function tipEl() {
  if (!tip) {
    tip = h("div", { class: "why-tip" });
    document.body.appendChild(tip);
  }
  return tip;
}

export function attachWhy(node, getText) {
  node.addEventListener("mouseenter", () => {
    const t = getText();
    if (!t) return;
    const el = tipEl();
    el.textContent = t;
    el.style.display = "block";
    const r = node.getBoundingClientRect();
    const w = el.offsetWidth;
    el.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - w - 8))}px`;
    el.style.top = `${r.bottom + 6}px`;
  });
  node.addEventListener("mouseleave", () => { if (tip) tip.style.display = "none"; });
}

export function ring(control, state, path) {
  const w = h("span", { class: `ring src-${state.source}`, "data-path": path || null }, control);
  w.dataset.source = state.source;
  w._why = state.why;
  attachWhy(w, () => `${SOURCE_LABEL[w.dataset.source] || ""}${w._why ? ": " + w._why : ""}`);
  return w;
}

export function setSource(w, source, why) {
  w.className = `ring src-${source}`;
  w.dataset.source = source;
  w._why = why;
}

const SOURCE_LABEL = { declared: "declarado", field: "campo del esquemático", inferred: "inferido",
  default: "por defecto", missing: "sin dato" };

// ---- editable field bound to the declared draft ----
// opts: {type: number|select|bool, path: [..], state: {value, source, why}, options, min, step, disabled}
export function field(form, opts) {
  const { type, path, state } = opts;
  const dv = form.getDeclared(path);
  const cur = dv !== undefined ? dv : state.value;
  const source = dv !== undefined ? "declared" : state.source;
  let control;
  const commit = (val) => {
    if (val === undefined) {
      form.unsetDeclared(path);
      setSource(w, "missing", "");
    } else {
      form.setDeclared(path, val);
      setSource(w, "declared", "editado");
    }
  };
  if (type === "number") {
    control = h("input", { type: "number", class: "num", min: opts.min, step: opts.step || "any",
      value: cur === null || cur === undefined ? "" : String(cur), disabled: opts.disabled, placeholder: "—" });
    control.addEventListener("input", () => {
      const t = control.value.trim();
      commit(t === "" ? undefined : Number(t));
    });
  } else if (type === "select") {
    control = h("select", { disabled: opts.disabled }, opts.options.map((o) => {
      const [v, label] = Array.isArray(o) ? o : [o, o];
      return h("option", { value: v, selected: v === cur }, label);
    }));
    if (cur === null || cur === undefined) control.selectedIndex = -1;
    control.addEventListener("change", () => commit(control.value));
  } else {
    control = h("input", { type: "checkbox", checked: cur === true, disabled: opts.disabled });
    control.addEventListener("change", () => commit(control.checked));
  }
  const w = ring(control, { source: cur === null || cur === undefined ? "missing" : source, why: state.why },
    opts.errorPath || null);
  w.addEventListener("click", (e) => e.stopPropagation());
  form.onConfirm(() => {
    if (form.getDeclared(path) === undefined && state.value !== null && state.value !== undefined) {
      form.setDeclared(path, state.value);
    }
  });
  return w;
}
