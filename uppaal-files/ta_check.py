"""Explicit-state model checker for the timed automata of the charging protocol (Fig. 4).

The checker explores the network of drone, station, and home-base automata under discrete-time
semantics (integer clocks). Since all guards and invariants are closed and use integer constants,
discrete time preserves the reachability of the checked properties.

Default scenario: three stations in a row (S1, S2, S3, where S2 is a neighbor of both others), the
home-base cluster H, and two or more drones (drones 0 and 1 start on S1 and S3, all
further drones on H). Time constants are scaled down as in the UPPAAL
model (see make_variant.py).

Three variants are checked:
  initial sketch   first version of the automata, before the three corrections described in the paper
  implementation   automata as shown in Fig. 4
  variant          implementation plus the measures proposed for P6 (granted maneuvers succeed,
                   fallback to the home-base cluster after a failed landing attempt, and
                   first-come-first-served access at the home-base cluster)

Further topologies with four stations (square, full) can be selected with --topology.

Usage: python3 ta_check.py [number_of_drones] [variant] [--symmetry] [--topology=row|square|full]
  default:     3 drones, all variants, row
  variant:     initial, implementation, or variant
  --symmetry:  symmetry reduction, only valid for the variant (first-come-first-served access).
               P6 is checked for the observed drones 0, 1, and 2. All further drones start in the
               same state as drone 2 and are therefore covered by symmetry.
"""
import sys
from collections import deque

# ---------------- scaled time constants ----------------
T_WTO, T_TO, T_WAIT, T_LAND = 3, 2, 3, 2   # bounds for takeoff wait, takeoff, landing wait, landing
B_MIN, B_MAX = 1, 2                         # random waiting time between two locking attempts
MIN_MAN = 1                                 # minimal duration of a maneuver

# ---------------- scenario ----------------
TOPOLOGIES = {
    # three stations in a row, S2 is a neighbor of both others
    "row": {"S1": ["S2"], "S2": ["S1", "S3"], "S3": ["S2"]},
    # four stations on the corners of a square, each a neighbor of the two adjacent corners
    "square": {"S1": ["S2", "S4"], "S2": ["S1", "S3"], "S3": ["S2", "S4"], "S4": ["S3", "S1"]},
    # four stations that are all neighbors of each other (square including the diagonals)
    "full": {s: [n for n in ("S1", "S2", "S3", "S4") if n != s] for s in ("S1", "S2", "S3", "S4")},
}
NEIGH = TOPOLOGIES["row"]
STATIONS = list(NEIGH)


def set_topology(name):
    global NEIGH, STATIONS
    NEIGH = TOPOLOGIES[name]
    STATIONS = list(NEIGH)

HOME = "H"
INIT_SITE = {0: "S1", 1: "S3"}       # all further drones start at the home-base cluster

# ---------------- modeling options ----------------
OPTIONS = dict(
    corrected=False,          # the three corrections of Fig. 4: occupancy from the reported outcome,
                              # waiting drones may withdraw at the home base, grants are forced
    maneuvers_succeed=False,  # granted maneuvers always complete before their bound
    fallback=False,           # after a failed landing attempt only the home base is selected (no timeout there)
    fifo_home=False,          # home base serves in request order instead of smallest ID first
)
VARIANTS = {
    "initial sketch": dict(),
    "implementation (Fig. 4)": dict(corrected=True),
    "variant (Table 4)": dict(corrected=True, maneuvers_succeed=True, fallback=True, fifo_home=True),
}

# drone locations
ONSITE, WTO, TO, FLY, SEL, WL, WH, LAND = (
    "OnSite", "WaitTakeoff", "TakingOff", "Flying", "Select", "WaitLand", "WaitHome", "Landing")
# station locations
IDLE, PEND, MAN = "Idle", "Pending", "Maneuver"


# ---------------- state helpers ----------------
# drone:   (location, site, x)
# station: (location, holder, action, occ, lk, y, z, b)
# home:    (holder, queue in request order)

def initial(drones):
    ds = tuple((ONSITE, INIT_SITE.get(d, HOME), 0) for d in drones)
    st = tuple((IDLE, None, None, any(INIT_SITE.get(d, HOME) == s for d in drones), 0, 0, 0, 0) for s in STATIONS)
    return (ds, st, (None, ()))


def sidx(s):
    return STATIONS.index(s)


def put(tup, i, v):
    lst = list(tup)
    lst[i] = v
    return tuple(lst)


def add_lk(st, s, delta):
    for n in NEIGH[s]:
        j = sidx(n)
        st = put(st, j, put(st[j], 4, st[j][4] + delta))
    return st


def available(state):
    _, st, _ = state
    res = [HOME]
    for i, s in enumerate(STATIONS):
        loc, _, act, occ, *_ = st[i]
        if not occ and not (loc in (PEND, MAN) and act == "land"):
            res.append(s)
    return res


def committed(state):
    return any(d[0] == SEL for d in state[0])


def request(state, d, site, act):
    """Synchronize req[site][d]. Returns the new (stations, home) or None if not receivable."""
    _, st, home = state
    if site == HOME:
        return st, (home[0], home[1] + (d,))
    i = sidx(site)
    if st[i][0] != IDLE:
        return None
    occ, lk = st[i][3], st[i][4]
    return put(st, i, (PEND, d, act, occ, lk, 0, 0, 0)), home


def release(state, d, site, on_pad):
    """Synchronize release[site][d] with the reported outcome on_pad."""
    ds, st, home = state
    if site == HOME:
        return (ds, st, (None, home[1])) if home[0] == d else None
    i = sidx(site)
    loc, h, act, occ, lk, *_ = st[i]
    if loc != MAN or h != d:
        return None
    new_occ = on_pad if OPTIONS["corrected"] else (act == "land")
    st = add_lk(put(st, i, (IDLE, None, None, new_occ, lk, 0, 0, 0)), site, -1)
    return (ds, st, home)


def cancel(state, d, site):
    """Synchronize cancel[site][d]."""
    ds, st, home = state
    if site == HOME:
        holder, q = home
        if holder == d:
            return (ds, st, (None, q))
        if d in q and OPTIONS["corrected"]:
            return (ds, st, (holder, tuple(x for x in q if x != d)))
        return None
    i = sidx(site)
    loc, h, act, occ, lk, *_ = st[i]
    if loc == PEND and h == d:
        return (ds, put(st, i, (IDLE, None, None, occ, lk, 0, 0, 0)), home)
    return None


def after_failure(state, d):
    """Next drone state after a failed landing attempt: select anew, or fall back to the home base."""
    ds, st, home = state
    if OPTIONS["fallback"]:
        return (put(ds, d, (WH, HOME, 0)), st, (home[0], home[1] + (d,)))
    return (put(ds, d, (SEL, None, 0)), st, home)


# ---------------- transitions ----------------
def successors(state):
    ds, st, home = state
    com = committed(state)
    out = []
    for d, (loc, site, x) in enumerate(ds):
        if com and loc != SEL:
            continue
        if loc == ONSITE:
            r = request(state, d, site, "takeoff")
            if r:
                out.append((f"D{d} deploy", (put(ds, d, (WTO, site, 0)), *r)))
        elif loc == WTO and x == T_WTO:
            r = cancel(state, d, site)
            if r:
                out.append((f"D{d} takeoff wait timeout", (put(r[0], d, (ONSITE, site, 0)), r[1], r[2])))
        elif loc == TO:
            if x >= MIN_MAN:
                r = release(state, d, site, on_pad=False)
                if r:
                    out.append((f"D{d} airborne", (put(r[0], d, (FLY, None, 0)), r[1], r[2])))
            if x == T_TO and not OPTIONS["maneuvers_succeed"]:
                r = release(state, d, site, on_pad=True)
                if r:
                    out.append((f"D{d} takeoff timeout", (put(r[0], d, (ONSITE, site, 0)), r[1], r[2])))
        elif loc == FLY:
            out.append((f"D{d} return", (put(ds, d, (SEL, None, 0)), st, home)))
        elif loc == SEL:
            for s in available(state):
                r = request(state, d, s, "land")
                if r:
                    out.append((f"D{d} select {s}", (put(ds, d, (WL, s, 0)), *r)))
        elif loc == WL and x == T_WAIT:
            r = cancel(state, d, site)
            if r:
                out.append((f"D{d} landing wait timeout", after_failure(r, d)))
        elif loc == LAND:
            if x >= MIN_MAN:
                r = release(state, d, site, on_pad=True)
                if r:
                    out.append((f"D{d} touchdown {site}", (put(r[0], d, (ONSITE, site, 0)), r[1], r[2])))
            if x == T_LAND and not OPTIONS["maneuvers_succeed"]:
                r = release(state, d, site, on_pad=False)
                if r:
                    out.append((f"D{d} landing timeout", after_failure(r, d)))
    if com:
        return out

    for i, s in enumerate(STATIONS):
        loc, h, act, occ, lk, y, z, b = st[i]
        if loc != PEND:
            continue
        if y == T_WAIT:
            dl = ds[h][0]
            if ds[h][1] == s and dl in (WTO, WL):
                nxt = (put(ds, h, (ONSITE, s, 0)), st, home) if dl == WTO else after_failure((ds, st, home), h)
                out.append((f"{s} reject D{h}", (nxt[0], put(nxt[1], i, (IDLE, None, None, occ, lk, 0, 0, 0)), nxt[2])))
        if OPTIONS["corrected"] and lk > 0 and z == b:
            for nb in range(B_MIN, B_MAX + 1):
                out.append((f"{s} recheck", (ds, put(st, i, (PEND, h, act, occ, lk, y, 0, nb)), home)))
        if lk == 0 and (z == b if OPTIONS["corrected"] else z >= b):
            if any(st[sidx(n)][0] == MAN for n in NEIGH[s]):
                for nb in range(B_MIN, B_MAX + 1):
                    out.append((f"{s} lock fails", (ds, put(st, i, (PEND, h, act, occ, lk, y, 0, nb)), home)))
            elif ds[h][1] == s and ds[h][0] in (WTO, WL):
                st2 = add_lk(put(st, i, (MAN, h, act, occ, lk, y, z, b)), s, +1)
                nxt = (TO, s, 0) if ds[h][0] == WTO else (LAND, s, 0)
                out.append((f"{s} grant D{h}", (put(ds, h, nxt), st2, home)))

    holder, q = home
    if holder is None and q:
        i = q[0] if OPTIONS["fifo_home"] else min(q)
        if ds[i][1] == HOME and ds[i][0] in (WTO, WL, WH):
            nxt = (TO, HOME, 0) if ds[i][0] == WTO else (LAND, HOME, 0)
            out.append((f"H grant D{i}", (put(ds, i, nxt), st, (i, tuple(x for x in q if x != i)))))
    return out


def tick(state):
    """One time unit, if no committed location, no forced grant, and all invariants allow it."""
    if committed(state):
        return None
    ds, st, home = state
    if OPTIONS["corrected"] and home[0] is None and home[1]:
        return None  # grant is an urgent channel
    nd = []
    for loc, site, x in ds:
        bound = {WTO: T_WTO, TO: T_TO, WL: T_WAIT, LAND: T_LAND}.get(loc)
        if bound is None:
            nd.append((loc, site, 0))
        elif x + 1 > bound:
            return None
        else:
            nd.append((loc, site, x + 1))
    ns = []
    for loc, h, act, occ, lk, y, z, b in st:
        if loc != PEND:
            ns.append((loc, h, act, occ, lk, 0, 0, 0))
            continue
        if y + 1 > T_WAIT or (OPTIONS["corrected"] and z + 1 > b):
            return None
        ns.append((loc, h, act, occ, lk, y + 1, min(z + 1, B_MAX), b))
    return (tuple(nd), tuple(ns), home)


# ---------------- symmetry reduction ----------------
# Without identifier-based priorities (fifo_home), drones are interchangeable. A state is then
# replaced by a canonical representative in which all drones except the observed one are sorted.
# The observed drone keeps its index, so liveness for this drone is preserved.
def canon(state, observed):
    ds, st, home = state
    holder, q = home

    def key(d):
        roles = tuple(i for i, s in enumerate(st) if s[1] == d)
        return (str(ds[d]), roles, holder == d, q.index(d) if d in q else -1)

    others = sorted((d for d in range(len(ds)) if d != observed), key=key)
    order = others[:observed] + [observed] + others[observed:] if observed is not None else others
    new = {old: i for i, old in enumerate(order)}
    nds = tuple(ds[old] for old in order)
    nst = tuple(s if s[1] is None else s[:1] + (new[s[1]],) + s[2:] for s in st)
    nhome = (None if holder is None else new[holder], tuple(new[x] for x in q))
    return (nds, nst, nhome)


# ---------------- exploration and checks ----------------
def explore(drones, observed=None, symmetry=False):
    norm = (lambda s: canon(s, observed)) if symmetry else (lambda s: s)
    init = norm(initial(drones))
    parent = {init: None}
    edges = {}
    queue = deque([init])
    while queue:
        s = queue.popleft()
        succ = successors(s)
        t = tick(s)
        if t is not None:
            succ.append(("tick", t))
        succ = [(lab, norm(n)) for lab, n in succ]
        edges[s] = succ
        for lab, n in succ:
            if n not in parent:
                parent[n] = (s, lab)
                queue.append(n)
    return parent, edges


def trace(parent, s):
    path = []
    while parent[s] is not None:
        s, lab = parent[s]
        path.append(lab)
    return [lab for lab in reversed(path) if lab != "tick"]


def sccs(nodes, adj):
    """Strongly connected components (iterative Tarjan)."""
    index, low, on_stack, stack, comps, counter = {}, {}, set(), [], [], 0
    for v0 in nodes:
        if v0 in index:
            continue
        index[v0] = low[v0] = counter
        counter += 1
        stack.append(v0)
        on_stack.add(v0)
        work = [(v0, iter(adj(v0)))]
        while work:
            v, it = work[-1]
            advanced = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    work.append((w, iter(adj(w))))
                    advanced = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                comps.append(comp)
    return comps


def on_station(ds, s):
    return [d for d, (loc, site, _) in enumerate(ds) if site == s and loc in (ONSITE, WTO, TO)]


def check(drones, observed=None, symmetry=False):
    parent, edges = explore(drones, observed, symmetry)
    found = {}

    def report(key, s):
        found.setdefault(key, trace(parent, s))

    for s, succ in edges.items():
        ds, st, _ = s
        if not succ:
            report("deadlock or timelock", s)
        for x in STATIONS:
            rights = [d for d, (loc, site, _) in enumerate(ds) if site == x and loc in (TO, LAND)]
            if len(rights) > 1:
                report("P1 violated (two rights for one station)", s)
            landing = [d for d, (loc, site, _) in enumerate(ds) if site == x and loc == LAND]
            if len(on_station(ds, x)) + len(landing) > 1:
                report("two drones on or landing on one station", s)
            loc, _, _, occ, lk, *_ = st[sidx(x)]
            if loc == IDLE and occ and not on_station(ds, x):
                report("station marked occupied without drone", s)
            if loc == IDLE and not occ and on_station(ds, x):
                report("station marked free although a drone is on it", s)
            if lk != sum(1 for n in NEIGH[x] if st[sidx(n)][0] == MAN):
                report("lock counter inconsistent", s)
            for n in NEIGH[x]:
                if loc == MAN and st[sidx(n)][0] == MAN:
                    report("P3 violated (neighboring stations in Maneuver)", s)

    nodes = list(edges)
    discrete = lambda v: [n for lab, n in edges[v] if lab != "tick"]
    for comp in sccs(nodes, discrete):
        if len(comp) > 1 or comp[0] in discrete(comp[0]):
            report("Zeno cycle", comp[0])
            break
    for d in (drones if observed is None else [observed]):
        phase = {v for v in nodes if v[0][d][0] in (SEL, WL, WH, LAND)}
        adj = lambda v: [n for _, n in edges[v] if n in phase]
        for comp in sccs(list(phase), adj):
            members = set(comp)
            if len(comp) > 1 and any(lab == "tick" and n in members for v in comp for lab, n in edges[v]):
                report(f"P6 violated (drone {d} may never land)", comp[0])
                break
    return len(parent), found


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    if n < 2:
        sys.exit("number of drones must be at least 2")
    symmetry = "--symmetry" in sys.argv
    for a in sys.argv[2:]:
        if a.startswith("--topology="):
            set_topology(a.split("=", 1)[1])
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    selected = args[0] if args else ""
    drones = list(range(n))
    for name, opts in VARIANTS.items():
        if not name.startswith(selected):
            continue
        OPTIONS.update({k: False for k in OPTIONS})
        OPTIONS.update(opts)
        if symmetry:
            if not opts.get("fifo_home"):
                print(f"\n{name}: symmetry reduction not applicable (identifier-based priority)")
                continue
            results = [check(drones, observed=d, symmetry=True) for d in range(min(n, 3))]
            states = max(r[0] for r in results)
            found = {k: v for r in results for k, v in r[1].items()}
        else:
            states, found = check(drones)
        print(f"\n{name}, {n} drones, {len(STATIONS)} stations: {states} states")
        if not found:
            print("  all properties satisfied")
        for key, tr in found.items():
            print(f"  {key}\n    trace: {' -> '.join(tr[-12:])}")
