"""Which nets the routing checks cover (reference plane, stubs, differential pairs) and why, and how their findings are
grouped."""
import re

from ..infer import HIGHSPEED, SIGNAL_BUS, last_component

FAST_NAME = re.compile(r"CLK|CLOCK|SPI|USB|XTAL", re.I)
# the two ends of the name of a differential pair: (positive, negative)
SUFFIXES = (("_P", "_N"), ("_DP", "_DM"), ("+", "-"))
NOT_PAIRED = ("ground", "power", "analog")      # a pair by name of one of these is not a signal whose timing matters
MAX_NAMED = 6


def _declared(ctx, net):
    """The kind of `net` when cuprum.toml gives it, else None."""
    n = ctx.net(net)
    return n["kind"]["value"] if n and n["kind"]["source"] in ("declared", "proposed") else None


def _name_pairs(names):
    """[(positive, negative)] of the nets whose names differ in the suffix only."""
    out = []
    for name in sorted(names):
        for p, n in SUFFIXES:
            if name.upper().endswith(p) and len(last_component(name)) > len(p):
                base = name[:-len(p)]
                other = next((o for o in names if o[:len(base)] == base and o[len(base):].upper() == n), None)
                if other:
                    out.append((name, other))
                    break
    return out


def pairs(ctx):
    """([(net, net, how)], [(net, net, why it is left out)]) of the differential pairs: declared with `pair` in
    cuprum.toml, or by name."""
    if "pairs" not in ctx.cache:
        names = set(ctx.facts["nets"])
        found, left, taken = [], [], set()
        for name in sorted(names):
            other = (ctx.net(name) or {}).get("pair")
            if other in names and other != name and not {name, other} & taken:
                found.append((name, other, "declared pair"))
                taken |= {name, other}
        for a, b in _name_pairs(names):
            if {a, b} & taken:
                continue
            why = next((f"{n} is {ctx.kind(n)}" for n in (a, b) if ctx.kind(n) in NOT_PAIRED), None)
            if why:
                left.append((a, b, why))
            else:
                found.append((a, b, "pair by name"))
        ctx.cache["pairs"] = (found, left)
    return ctx.cache["pairs"]


def _why(ctx, net):
    if net.startswith("unconnected-"):
        return None                                 # a pin left open, whatever it is called
    kind, declared = ctx.kind(net), _declared(ctx, net)
    if declared and declared not in ("highspeed", "switching"):
        return None                                 # the user said what it is
    if kind == "switching":
        return "switching node"
    if kind == "highspeed":
        return "declared high speed" if declared else "high speed by name"
    last = last_component(net)
    if kind == "signal" and (SIGNAL_BUS.match(last) or HIGHSPEED.search(last) or FAST_NAME.search(last)):
        return "bus or clock by name"
    return None


def covered(ctx):
    """{net: why} of the nets whose routing is checked."""
    if "covered_nets" not in ctx.cache:
        out = {n: why for n in ctx.facts["nets"] if (why := _why(ctx, n))}
        for a, b, how in pairs(ctx)[0]:
            for n in (a, b):
                declared = _declared(ctx, n)
                if how == "declared pair" or not declared or declared == "highspeed":
                    out.setdefault(n, "differential " + how.replace("declared pair", "pair, declared"))
        ctx.cache["covered_nets"] = dict(sorted(out.items()))
    return ctx.cache["covered_nets"]


def covered_text(nets):
    """'SCL, SDA (bus or clock by name); /SW (switching node)' for the summary of a check."""
    by = {}
    for net, why in nets.items():
        by.setdefault(why, []).append(net)
    parts = []
    for why, names in sorted(by.items()):
        more = f" and {len(names) - MAX_NAMED} more" if len(names) > MAX_NAMED else ""
        parts.append(f"{', '.join(names[:MAX_NAMED])}{more} ({why})")
    return "; ".join(parts)


def kind_prov(ctx, net):
    return ctx.prov(f"kind of {net}", ctx.net(net)["kind"]["source"])


NONE_TEXT = "no high speed, switching, bus, clock or differential pair net to check (declare the kind of a net in cuprum.toml)"
