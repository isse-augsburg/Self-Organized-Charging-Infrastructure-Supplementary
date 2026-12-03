"""Create a verification variant of the UPPAAL model charging-protocol.xml.

The variant uses scaled time constants (the order of the constants is kept), which keeps the
state space tractable, a given number of drones, and given values of the model switches.

Usage:
  python3 make_variant.py <model.xml> <variant.xml> <drones> <maneuver_failures> <fallback> <fifo_home>

Examples (variants reported in the paper, Table 4):
  python3 make_variant.py charging-protocol.xml implementation2.xml 2 true false false
  python3 make_variant.py charging-protocol.xml variant2.xml 2 false true true
"""
import sys

if len(sys.argv) != 7:
    sys.exit(__doc__)

src, dst = sys.argv[1], sys.argv[2]
drones = int(sys.argv[3])
failures, fallback, fifo = sys.argv[4], sys.argv[5], sys.argv[6]
if drones not in (2, 3) or not all(v in ("true", "false") for v in (failures, fallback, fifo)):
    sys.exit(__doc__)

replacements = [
    ("const int T_WTO   = 400;", "const int T_WTO   = 3;"),
    ("const int T_TO    = 160;", "const int T_TO    = 2;"),
    ("const int T_WAIT  = 800;", "const int T_WAIT  = 3;"),
    ("const int T_LAND  = 600;", "const int T_LAND  = 2;"),
    ("const int B_MAX   = 5;", "const int B_MAX   = 2;"),
    ("const int MIN_MAN = 20; ", "const int MIN_MAN = 1; "),
    ("const bool MANEUVER_FAILURES = true;", f"const bool MANEUVER_FAILURES = {failures};"),
    ("const bool FALLBACK = false;", f"const bool FALLBACK = {fallback};"),
    ("const bool FIFO_HOME = false;", f"const bool FIFO_HOME = {fifo};"),
]
if drones == 2:
    replacements += [
        ("const int ND = 3;", "const int ND = 2;"),
        ("const int site_of[ND] = { 0, 2, HOME };", "const int site_of[ND] = { 0, 2 };"),
        ("Drone(2).Select --&gt; Drone(2).OnSite", "Drone(1).Select --&gt; Drone(1).OnSite"),
    ]

model = open(src).read()
for old, new in replacements:
    if old not in model:
        sys.exit(f"unexpected model content, could not find: {old}")
    model = model.replace(old, new)
open(dst, "w").write(model)
