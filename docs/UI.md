# Cuprum — interface

How the new interface (phase F5) looks and behaves. It follows the mockup approved on 2026-12-17
(a private design canvas: https://claude.ai/artifact/D43g7Tr5XGBw8476TjP2Nd, screens Setup, Review and
Compare over one demo board). Components and technology are in [ARCHITECTURE.md](ARCHITECTURE.md) §10.

## Principles

1. **Nothing guessed silently.** Every value shows where it comes from, next to it.
2. **The board is the centre.** Everything can be located on it and everything on it can be clicked.
3. **Summary first, detail on request.** A finding is one sentence in words; numbers and inputs come
   in the inspector.
4. **Round trip with KiCad.** Saving in KiCad runs the quick checks; "Show in KiCad" selects there.
5. **The keyboard is enough** for the whole review.
6. **Empty and error states say what to do next.**

## Layout

```
┌──────────────────────────── top bar ─────────────────────────────┐
│ Cuprum · project · board state         Quick|Full   Run / Report │
├────────┬─────────────────────────────────────────┬───────────────┤
│ Steps  │  Main area (board + step content)       │  Inspector    │
│ 1 Setup│                                         │  (selection)  │
│ 2 Review                                         │               │
│ 3 Compare                                        │               │
└────────┴─────────────────────────────────────────┴───────────────┘
```

- **Top bar**: project name, board state ("Board saved 2 min ago · changed since the last run", or
  "Full run · 15:02 · up to date"), run mode Quick | Full with the estimated time, Run, Report.
- **Steps** (190 px): Setup, Review, Compare, each with a status ring.
- **Main area**: fluid; the board is always visible in Setup, Review and Compare.
- **Inspector** (300–380 px): whatever is selected (a power tree block, a part, a finding).
- Narrow windows: the row wraps; the inspector drops below the main area, the steps become a row.

## Screens

### 1 · Setup

- Tabs: **Power tree** (default), **Environment**, **Nets**, **Parts**, **Loads**, **Heatsinks**, **Currents**, **Stackup**, **Isolation**, **Checks**, **Mechanics**.
- **Power tree**: four columns, Sources → Regulators → Series links → Loads. A block shows its name,
  one line of values and its provenance chip. Clicking it rings its pins on the board and fills the
  inspector with every field (value, chip, why) and the actions **Confirm values** and
  **Show in KiCad**. Regulators show their computed input current.
- **What is missing**: in the inspector under the selection, each missing value with the checks it
  unlocks ("Fan current (J2): unlocks Thermal map and DC drop on +12V"). The step nav shows the count.
- **Parts, Nets, Loads, Heatsinks**: spreadsheet-style tables (#91), one row per item, a chip per value;
  pasting a range from a spreadsheet fills cells.
- **Parts** also has **Import from datasheets** (#88) and, per part, a **Rating** row: rated voltage and power with
  their chips and the citation of each imported value.
- **Stackup**: cross-section to scale, copper exaggerated, every layer with thickness, material, εr,
  conductivity and provenance; "Use the board's stackup" unticked turns it into a what-if (#44, #94).
- **Isolation**: the board and equipment values of `[insulation]`, and one box per barrier of
  `[barriers]` (the nets of each side, kind of insulation, voltages), added and removed there (#49).
- **Checks**: one box per filtered check of `[filters]` (#48): include and exclude patterns, one per
  line, the patterns that check takes, and how many objects it covers as saved. A filter is added by
  choosing among the checks that can be filtered. The **Checks** picker of the run bar shows the coverage
  of every such check ("covers 12 of 40 nets").
- **Mechanics**: the enclosure zones (face, height, area as `x1, y1, x2, y2`), the screws, one screw head
  per mounting hole, the area under each heatsink and a table of part heights (#85).

### Run (top bar)

- **Quick** runs the fast checks, also automatically on every save of the board; **Full** runs
  everything. The button shows the estimate ("Run full · 28 s").
- While running: progress in the top bar, Cancel next to it, results filling the step rings live.

### 2 · Review

- Left column: the check **groups** with a status ring and label (Pass, 1 warn, 2 fail, 3 info),
  then the **findings** of the selected group, numbered.
- Centre: the board with the group's map and numbered markers. Above it: map selector, colour scale
  min and max, palette (Inferno, Viridis, Cividis), **Probe** and **Split view** (any two maps, synchronized;
  nominal against worst case is not offered: a run keeps only the worse of the two). Under it: the legend with the scale and the limit.
- Inspector: severity, check name, the finding as a title and one paragraph in plain words,
  **Inputs used** with their chips, **Accept with reason** (a text box; saved in `cuprum.toml` with the
  finding's stable id), **Show in KiCad**, Previous / Next.
- A group with nothing to review says so in words ("Every check of this group passed with the data
  it had").

### 3 · Compare

- Two run selectors (Before → Now) and filters **All, New, Fixed, Still** with counts.
- The board with findings coloured by state: new orange, fixed blue (a check mark), still grey.
- A list of the same findings under the board.
- Inspector: what changed in words, the three counts and a table of key values (max drop per net,
  copper temperature per part, hot loop areas, failing clearance pairs) with the change; blue is
  better, orange worse.

### Report

The Review screen as one HTML file (#78): the same components, read-only, data embedded.

## Visual language

| Item | Value |
|---|---|
| Theme | Dark: background `#121418`, panels `#15181d` / `#171a1f`, lines `#2a2f38` |
| Text | `#e6e8eb`; secondary `#a7b0ba` (≥ 4.5:1 on every panel) |
| Accent | Copper amber `#e8b04f` (primary actions, selection, current step) |
| Status | fail `#f07a70`, warn `#e8b04f`, pass `#3fb27f`, info `#7fb0e8`; always with a text label |
| Provenance chips | declared `#8fd19e`, inferred `#e8b04f`, proposed `#c4b5f0` dashed, field `#9fc6ef`, default `#a7b0ba`, missing `#f2a39c` |
| Compare | new `#f0954a`, fixed `#6fa8f5`, still `#c3cad2` (blue and orange, not red and green) |
| Copper | F.Cu `#c83434`, B.Cu `#4d7fc4`, inner layers as today; pads `#d4a017`, vias `#b0b0b0` |
| Type | Inter for the interface, JetBrains Mono for numbers and units |
| Icons | Inline stroke SVG; status by rings and colour, never emoji or faces |

## Interaction

- Board: wheel zoom around the cursor, drag to pan, Fit; click a pad to select its net; Esc clears.
- Review keys: J / K next and previous finding, Enter zooms to it, A accept, S show in KiCad, P probe,
  1–8 switch group.
- Probe: click a point for voltage, current density, temperature, layer and net; pinned probes stay
  and compare.
- Selection is shared: picking on the board selects in the inspector and the lists, and back.

## Accessibility

- Real buttons, links and inputs with labels; focus always visible.
- Text contrast at least 4.5:1; status never by colour alone.
- Colour-blind safe palettes available for every map.
- Targets at least 44 px high in lists and toolbars.
- Reduced motion respected (no animated transitions when it is on).

## Open questions

- Below what window width the inspector folds into a drawer.
- When the board drawing switches from SVG to WebGL (board size or element count).
- Whether a first-run guided tour is worth it or empty states are enough.

## Issues

| Part | Issue |
|---|---|
| Base, board view | #73 |
| Settings forms from the schema | #74 |
| Power tree editor | #75 |
| Review in three panes | #76 |
| Compare | #77 |
| Report | #78 |
| Spreadsheet tables | #91 |
| Probe | #92 |
| Colour scale | #93 |
| Stackup cross-section | #94 |
| Side by side | #95 |
| Current arrows, vias by current | #43 |
| Stackup what-if | #44 |
| CSV export, thumbnails | #59 |
