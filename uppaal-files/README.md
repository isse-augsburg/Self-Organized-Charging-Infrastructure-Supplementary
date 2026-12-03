# Timed automata model of the charging protocol

This folder contains the model checking files for Section 5.4 of the paper.

## Files

- `charging-protocol.xml`: UPPAAL 5.0 model of drones, charging stations, and the home-base cluster (cf. Fig. 4).
  Scenario: three stations in a row (S0, S1, S2), the home-base cluster, and three drones. Time unit 50 ms.
  Switches in the global declarations:
  - `MANEUVER_FAILURES` (default `true`): granted maneuvers may fail and run into their timeout.
  - `FALLBACK` (default `false`): after a failed landing attempt, the drone only selects the home-base cluster and waits there without timeout.
  - `FIFO_HOME` (default `false`): the home-base cluster serves drones in request order instead of smallest ID first.

  The defaults correspond to the implementation (Fig. 4).
- `make_variant.py`: creates a variant with scaled time constants, a given number of drones, and given switches.
  With the original constants, the state space is too large for an exhaustive analysis.
- `ta_check.py`: independent explicit-state checker (discrete time) of the same automata, used to cross-check the UPPAAL results and to analyze scenarios with more drones. Drones 0 and 1 start on the two outer stations, all further drones on the home-base cluster.

## Reproduction

UPPAAL (two drones):

```sh
python3 make_variant.py charging-protocol.xml implementation2.xml 2 true false false
python3 make_variant.py charging-protocol.xml variant2.xml 2 false true true
verifyta -q -u implementation2.xml
verifyta -q -u variant2.xml
```

Explicit-state checker (two or three drones, no dependencies besides Python 3):

```sh
python3 ta_check.py 2
python3 ta_check.py 3
python3 ta_check.py 4 variant --symmetry
python3 ta_check.py 3 --topology=square
python3 ta_check.py 3 --topology=full
```

With `--symmetry`, the checker exploits that drones are interchangeable in the variant (first-come-first-served access at the home-base cluster).
P6 is then checked for the observed drones 0, 1, and 2, and all further drones start in the same state as drone 2.
The run with four drones takes about 3 minutes and 8 GB of memory per observed drone.

## Results

| Property | Implementation | Variant |
| --- | --- | --- |
| no deadlock | satisfied | satisfied |
| P1 exclusive station use | satisfied | satisfied |
| P3 no neighboring maneuvers | satisfied | satisfied |
| at most one drone per station | satisfied | satisfied |
| lock counters consistent | satisfied | satisfied |
| P6 every landing request terminates | violated | satisfied |

Implementation: protocol as in Fig. 4. Variant: granted maneuvers succeed, fallback to the home-base cluster after a failed landing attempt, and first-come-first-served access at the home-base cluster.
Both tools yield the same results for two drones. `ta_check.py` confirms them for three drones and, for the variant, for four drones (3,068,440 states per observed drone with symmetry reduction). Omitting any one of the three measures of the variant leads to starvation again (three drones).
The topologies `square` (four stations on the corners of a square, neighbors along the edges) and `full` (four stations that are all neighbors of each other) yield the same results for two and three drones (implementation: 1,481,824 and 1,842,064 states with three drones). `ta_check.py` additionally checks the initial sketch of the automata and reproduces the three flaws described in the paper.
