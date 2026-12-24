"""A partial change of the declared values, merged onto what cuprum.toml says.

The patch has the structure of the file, without [run] and [[accept]]. Only what it names changes: named tables
(nets, parts, heatsinks, the power tree) are merged by name, [[currents]] by their `name`, `copper_um` by layer. None
removes a key, or a whole entry. With `proposed`, what is written is marked as proposed and what a person declared is
never changed or removed. A value the person gave in a Cuprum_* symbol field (`given`) is theirs too: a proposed change
may not write over it from cuprum.toml."""
from .model.settings import (BarrierSettings, CurrentCase, Corners, Environment, FilterSettings, HeatsinkSettings,
                             InsulationSettings, MeasurementSettings, NetSettings, PartSettings, TREE_TABLES, EnclosureSettings, HoleSettings,
                             MountingSettings, proposable)

SINGLE = {"environment": Environment, "corners": Corners, "insulation": InsulationSettings, "mounting": MountingSettings}
NAMED = {"nets": NetSettings, "parts": PartSettings, "heatsinks": HeatsinkSettings, "barriers": BarrierSettings,
         "filters": FilterSettings, "measurements": MeasurementSettings, "enclosure": EnclosureSettings, "holes": HoleSettings, **TREE_TABLES}


class Refused(Exception):
    """A proposed change would overwrite what a person declared; `paths` names it. Nothing was written."""

    def __init__(self, paths):
        super().__init__("Declared by a person, not changed: " + ", ".join(paths))
        self.paths = paths


class _Merge:
    def __init__(self, proposed, given=None):
        self.proposed, self.given, self.refused, self.errors = proposed, given or set(), [], []

    def error(self, path, message):
        self.errors.append({"path": path, "message": message})

    def table(self, path, cls, old, patch, own=False, given=()):
        """The table `old` with the keys of `patch`. `own`: its keys that cannot be marked are the agent's too. `given`: the
        keys the person gave outside the file (symbol fields)."""
        new = dict(old)
        marks = list(new.pop("proposed", []))
        allowed = proposable(cls)
        for key, value in patch.items():
            where = f"{path}.{key}"
            if key == "proposed":
                self.error(where, "The marks are set by how the change is made, not by the change")
                continue
            if key == "copper_um" and isinstance(value, dict):
                value = {k: v for k, v in {**new.get(key, {}), **value}.items() if v is not None} or None
            theirs = key in old and key not in marks and not (own and key not in allowed)
            if value is None and key not in new:
                continue
            if key in new and value is not None and new[key] == value:
                if not self.proposed and key in marks:          # a person says the same: confirmed
                    marks.remove(key)
                continue
            if self.proposed and (theirs or (value is not None and key in given)):
                self.refused.append(where)
                continue
            if value is None:
                del new[key]
            else:
                new[key] = value
            if key != "cite" and key in (new.get("cite") or {}):          # the citation was of the old value
                new["cite"] = {k: v for k, v in new["cite"].items() if k != key}
                if not new["cite"]:
                    del new["cite"]
            if key in marks:
                marks.remove(key)
            if value is not None and self.proposed and key in allowed:
                marks.append(key)
        return new | ({"proposed": marks} if marks else {})

    def may_remove(self, path, old, own=False, cls=None):
        if not self.proposed:
            return True
        marks = old.get("proposed", [])
        theirs = [k for k in old if k != "proposed" and k not in marks and not (own and k not in proposable(cls))]
        self.refused += [f"{path}.{k}" for k in theirs]
        return not theirs

    def named(self, group, cls, old, patch):
        out = dict(old)
        for name, change in patch.items():
            path = f'nets."{name}"' if group == "nets" else f"{group}.{name}"
            if change is None:
                if name in out and self.may_remove(path, out[name]):
                    del out[name]
            elif not isinstance(change, dict):
                self.error(path, "Must be an object")
            else:
                out[name] = self.table(path, cls, out.get(name, {}), change,
                                       given={k for g, n, k in self.given if (g, n) == (group, name)})
        return out

    def currents(self, old, patch):
        out = [dict(c) for c in old]
        for n, change in enumerate(patch):
            name = change.get("name") if isinstance(change, dict) else None
            if not isinstance(name, str) or not name:
                self.error(f"currents[{n}].name", "Every case of the change needs its name")
                continue
            at = next((i for i, c in enumerate(out) if c.get("name") == name), None)
            if at is None:
                if not change.get("remove"):
                    out.append(self.table(f'currents."{name}"', CurrentCase, {}, change))
                continue
            case = dict(out[at])
            marks = case.get("proposed", [])
            case.setdefault("scenario", "main")
            if not case.get("fault_amps") and "fault_amps" not in marks:
                case.pop("fault_amps", None)                    # not written by anybody
            # a case is the agent's when all it could mark is marked
            own = bool(marks) and all(k in marks for k in proposable(CurrentCase) if k in case)
            path = f'currents."{name}"'
            if change.get("remove"):
                if self.may_remove(path, case, own, CurrentCase):
                    out[at] = None
                continue
            out[at] = self.table(path, CurrentCase, case, change, own)
        return [c for c in out if c is not None]


def merge(current, patch, proposed=False, given=None):
    """(the new declared values, [{path, message}]). `current` is Declared.to_dict(). A case of [[currents]] is removed
    with {name, remove: true}. `given` is {(table, name, key)} of the values the symbol fields hold. Raises Refused."""
    m = _Merge(proposed, given)
    out = dict(current)
    if not isinstance(patch, dict):
        return out, [{"path": "", "message": "The change must be an object"}]
    for key, change in patch.items():
        if key in SINGLE and isinstance(change, dict):
            out[key] = m.table(key, SINGLE[key], out.get(key, {}), change)
        elif key in NAMED and isinstance(change, dict):
            out[key] = m.named(key, NAMED[key], out.get(key, {}), change)
        elif key == "currents" and isinstance(change, list):
            out[key] = m.currents(out.get(key, []), change)
        elif key == "currents":
            m.error(key, "Must be a list")
        elif key in SINGLE or key in NAMED:
            m.error(key, "Must be an object")
        else:
            m.error(key, f"Unknown field: {key}")
    if m.refused:
        raise Refused(m.refused)
    return out, m.errors


def unknown_names(patch, nets, refs):
    """[{path, message}] of the nets and parts a change writes to that the board does not have: the form cannot name
    them, so validate() does not look."""
    errors = []
    for group, known, what, path in (("nets", nets, "Net '{}'", 'nets."{}"'), ("parts", refs, "Part {}", "parts.{}")):
        for name, change in (patch.get(group) or {}).items():
            if change is not None and name not in known:
                errors.append({"path": path.format(name), "message": what.format(name) + " does not exist on the board"})
    return errors
