# Your own rules

A rule is a check you write in Python. It lives next to the project and shows up in the Run list, the report, the history,
the exports and the filters like the built-in checks, in the group **Rules**.

```
my_board/
  my_board.kicad_pro
  my_board.kicad_pcb
  cuprum_rules/
    power_width.py        # the check "user.power_width"
    _shared.py            # a helper: names starting with "_" are not checks
```

## Trust comes first

A rule file is a program. Trusted, it can do anything you can do on your computer, and KiCad projects are downloaded and
passed around. So Cuprum runs no rule until **you** trust the files of that project on this computer:

- In the web page: **Rules not trusted** in the top bar shows every file; **Trust these files** trusts what is on screen.
- In a terminal: `cuprum trust my_board` prints every file and asks. `--yes` answers for a script of yours (CI) and
  `--revoke` takes it back. With Docker: `./cuprum.sh --docker trust my_board` (its own trust, in `~/.config/cuprum-docker`;
  the `cuprum` service of `compose.yaml` forgets it when the container is made again).

Until then each rule is listed as **not run, not trusted**, which is never a pass. Trust belongs to the folder of the project
and to the exact content of its `.py` files: change one byte and it asks again. It is kept in Cuprum's data folder of your
user (`~/.local/share/cuprum/trusted_rules.json` on Linux), never in the project. Agents using the MCP server cannot give it.

What trust does not cover: it is not a sandbox, and the hash is only of the `.py` files of `cuprum_rules/`. Do not trust a
rule that opens or imports other files you have not read. And if you start Cuprum with `python -m cuprum` from inside a
downloaded folder, Python itself looks for modules there, rules or not: use `cuprum` or `./cuprum.sh`.

## The file

```python
"""Power and ground tracks are wide enough."""
from cuprum import rules

API = 1
TITLE = "Power track width"
OBJECTS = "nets"

MIN_MM = 0.5


def check(board):
    power = [net for net in board.nets if net.kind in ("power", "ground")]
    if not power:
        raise rules.Skip("no power or ground net to look at")
    found = []
    for net in power:
        for track in board.tracks(net.name):
            if track.width < MIN_MM:
                x, y = track.points[0]
                found.append(rules.error(f"{net.name}: a track of {track.width:g} mm, at least {MIN_MM:g} mm wanted",
                                         net=net.name, layer=track.layer, x=x, y=y))
    return found
```

Save it as `cuprum_rules/power_width.py`. The file name (letters, digits, `_` and `-`, starting with a letter) makes the id
`user.power_width`, which cannot be the id of a built-in check.

These names are read without running the file, so write them as plain values at the top level:

| Name | Value | Meaning |
| --- | --- | --- |
| `API` (required) | `1` | The version of this API the rule was written for. |
| `TITLE` | text | Shown in the lists; absent: the file name. |
| `OBJECTS` | `"nets"` or `"parts"` | What the rule judges. It makes `[filters."user.…"]` work. |
| `QUICK` | `True` | It is fast enough for the quick run (and for run on save in quick mode). Absent: only the full run. |
| `TIMEOUT_S` | number up to 600 | Seconds it may take before it is stopped; 30 when absent. |

`check(board)` returns the list of its findings (or yields them). An empty list is a pass. A rule with nothing to judge must
`raise rules.Skip("why")`: the result is "not evaluated", not a pass.

To share code between rules, put it in a file starting with `_` and import it with `from . import _shared`. Only the files
directly in `cuprum_rules/` can be imported this way (at most 50 files, 256 KiB, no symbolic links).

## The API (version 1)

Only what is listed here is public: `from cuprum import rules`. Anything else inside Cuprum may change at any time. A change
that would break a rule raises `API`. Lengths are in mm, y grows down, geometry is [shapely](https://shapely.readthedocs.io).

`rules.error(message, ...)`, `rules.warning(...)`, `rules.info(...)` make a `Finding`; all take `net`, `ref`, `x`, `y`
(both or neither) and `layer`. They say where the board view points, what "Show in KiCad" selects and what `[[accept]]` and
the filters look at.

| `board` | What it is |
| --- | --- |
| `layers` | Copper layer names, in stack order. |
| `bbox`, `outline` | `(x0, y0, x1, y1)` and the board polygon. |
| `nets`, `net(name)` | `Net(name, kind, kind_source, v_max, v_max_source, v_min, v_min_source, classes)`. |
| `parts`, `part(ref)` | `Part(ref, value, side, x, y, pads, fields)`; a pad is `Pad(ref, number, net, x, y, layers)`, `pad.id` is `REF.NUM`. |
| `copper(net, layer)` | All the copper of a net on a layer (zones, tracks, pads, via rings), one geometry. |
| `tracks(net=None, layer=None)` | `Track(net, layer, width, points)` with `length`; more than two points is an arc. |
| `vias(net=None)` | `Via(net, x, y, drill, diameter, layers)`. |

`kind`, `v_max` and `v_min` are what the checks of Cuprum use, and each has its source (`declared`, `field`, `proposed`,
`inferred`, `default`, `missing`): a `None` value means nobody knows it, so do not guess. A finding on a net shows the kind
and `v_max` of that net with their sources.

With `OBJECTS` and a filter, `board.nets` (or `board.parts`) holds only what is judged, and findings about the rest are
dropped. `net()`, `part()`, copper, tracks and vias still see the whole board.

## When a rule runs

- Each rule runs in a process of its own, one at a time, on a copy of the data. A rule that raises, crashes or takes longer
  than `TIMEOUT_S` is an **error** in its row; the other checks go on. Cancelling the run stops it. What it prints is thrown
  away: say things with findings.
- A result is kept and used again while the board, the schematic, the net settings, the rule files and Cuprum are the same.
  So a rule must depend only on `board` and its own files, not on the time or on other files.
- A rule is not run in the worst case of `[corners]`.
- Saving a rule file does not start a run by itself under "Run on save"; the next run sees it (and asks for trust again).
- Trusted rules need Linux, macOS or the Docker image, like the rest of Cuprum's external tools.

## Thresholds of the built-in heuristics

No fab or standard publishes these; they are Cuprum's choices. They are fixed (no `cuprum.toml` key): to judge a board by
other figures, write a rule, or leave nets out with `[filters."CHECK.ID"]`.

| Check | Threshold |
| --- | --- |
| `integrity.acid_traps` | A wedge of bare board sharper than 80 degrees, where a track meets a pad, a via or a track of its net, is a trap. It is a warning below about 45 degrees (44 in the code, so that the common 45 degree entry does not warn) and an info from there up to 80. |
| `emc.returnpath` | A gap is 0.5 mm or more of track without plane under it. When the reference plane covers less than half of the tracks of a net on a layer, the finding says that there is no reference plane. |
