# Stuck-at test generation and design for testability

A Python tool that finds manufacturing faults in gate-level circuits: it
generates test vectors, inserts scan chains and built-in self-test, and checks
the hardware it generates in Verilog simulation.

It began as the final project for CIS 4930, VLSI Testing (Fall 2025).

- **Fault model:** single stuck-at faults, including each fanout branch, with
  equivalence and dominance collapsing.
- **Three test generators:** D-algorithm, PODEM and Boolean satisfiability,
  with fault dropping and test compaction.
- **Design for testability:** full-scan insertion, LFSR/MISR self-test and test
  point insertion.
- **Benchmarks:** ISCAS-85 (combinational) and a selection of ISCAS-89
  (sequential).

## Quick start

Python 3.9 or newer. The core needs no packages.

```sh
python -m ATG_SSF benchmarks/t4_3.ckt                      # interactive menu
python -m ATG_SSF atpg benchmarks/iscas85/c880.bench       # generate tests
python -m ATG_SSF sim benchmarks/t4_3.ckt 1100 --fault 7gat/0
python -m ATG_SSF bist benchmarks/iscas89/s641.bench       # self-test coverage
python -m ATG_SSF testpoints benchmarks/iscas89/s420.bench

# scan chain, tests and a fault-injecting testbench, run with Icarus Verilog
python -m ATG_SSF scan benchmarks/iscas89/s298.bench --faults -o out/scan
cd out/scan && iverilog -g2012 -o sim.vvp *.v && vvp sim.vvp
```

In that last output, fault 0 is the fault-free circuit, so it should "escape".

The satisfiability engine needs `pip install python-sat`; drawing a circuit
needs `networkx` and `matplotlib`.

## How it works

**Faults.** A net that feeds several places can break on any one branch while
the others stay healthy, so each branch is a separate fault. Faults that make
identical circuits are merged into one class, and coverage is reported over
those classes or the full fault list.

**Test generation.** A test must set the faulty line to the opposite of its
stuck value and carry the difference to an output. A fault with no test is
*redundant*.

| Engine | Searches over | Proves redundancy by |
|---|---|---|
| `dalg` | internal lines, using D-frontier and J-frontier | exhausting the search |
| `podem` (default) | primary inputs only, guided by SCOAP | exhausting the search |
| `sat` | a good-versus-faulty miter, solved by CaDiCaL | unsatisfiability |

Each new test is fault-simulated (many patterns at once, one per
bit, re-evaluating only what the fault changes) so other faults it catches are not
targeted again. Reverse-order compaction then drops tests that add nothing: on
c880 it takes 77 patterns down to 65.

**Scan.** Flip-flops are chained into a shift register, which turns a
sequential circuit into a combinational one from the tester's point of view. On
s1423 (74 flip-flops), 75 tests reach 99.13% coverage in 5,699 clocks.

**Built-in self-test.** An LFSR fills the scan chain with pseudo-random bits and
a 32-bit MISR compresses the responses into one signature.

**Test points.** Some faults are very unlikely to be hit at random. Control
points force rarely-set signals; observation points expose signals whose errors
never reach an output.

## Results

### Test generation on ISCAS-85

Up to 1,024 random patterns first, then each engine with a limit of 1,000
backtracks or conflicts. *Gave up* counts faults the engine could neither test
nor prove redundant.

| Circuit | Fault classes | Redundant | D-alg gave up | PODEM gave up | SAT gave up | Coverage (SAT) |
|---|---|---|---|---|---|---|
| c432 | 524 | 4 | 3 | 4 | 0 | 98.84% |
| c499 | 758 | 8 | 0 | 8 | 0 | 99.20% |
| c880 | 942 | 0 | 0 | 0 | 0 | 100.00% |
| c1355 | 1,574 | 8 | 0 | 8 | 0 | 99.70% |
| c1908 | 1,879 | 9 | 2 | 3 | 0 | 99.71% |
| c2670 | 2,747 | 117 | 11 | 39 | 0 | 96.40% |
| c3540 | 3,428 | 137 | 2 | 53 | 0 | 96.38% |
| c5315 | 5,350 | 59 | 0 | 6 | 0 | 99.42% |
| c6288 | 7,744 | 34 | 0 | 2 | 0 | 99.46% |
| c7552 | 7,550 | 131 | 0 | 70 | 0 | 98.55% |

SAT settles every fault. PODEM does worse than the D-algorithm here, the reverse
of the textbook expectation: this PODEM is a basic one, without static learning
or the other techniques that make production versions strong. Reproduce with
`python -m ATG_SSF bench benchmarks/iscas85/*.bench` (SAT pattern counts and
times vary a little between runs).

### Random-pattern self-test

![Coverage against number of pseudo-random tests](docs/img/coverage.png)

More patterns stop helping on circuits such as c2670: going from 1,024 to 4,096
tests adds 0.04 points.

![Coverage with test points compared with more tests](docs/img/testpoints.png)

| Circuit | 1,024 tests | 4,096 tests | 1,024 + test points | Testable without test points |
|---|---|---|---|---|
| s420 | 88.84% | 91.63% | 99.77% | 100.00% |
| s953 | 84.89% | 94.90% | 96.01% | 100.00% |
| s1196 | 87.76% | 94.52% | 98.63% | 100.00% |
| s5378 | 93.66% | 97.22% | 96.31% | 99.13% |
| c2670 | 84.38% | 84.42% | 96.98% | 95.74% |
| c7552 | 91.97% | 93.38% | 97.28% | 98.26% |

Test points here means at most 4 control and 8 observation points. They are not
always the better choice (see s5378). c2670 ends above its "testable" figure
because observation points make some redundant faults detectable.
`python docs/make_charts.py` recomputes this table and both charts.

## Verification

```sh
pip install -r requirements-dev.txt
pytest -n auto
```

- **Exhaustive oracles:** on hundreds of random circuits, every engine's verdict
  on every fault is compared with simulating all input patterns.
- **Published figures:** benchmark sizes, collapsed fault counts and redundant
  fault counts.
- **Hardware:** in Icarus Verilog, the scan testbench must catch exactly the
  faults the Python model predicts, and the self-test hardware must produce the
  predicted signature for the good circuit and each faulty one. These tests are
  skipped if `iverilog` is not installed.

## Limits

- Stuck-at faults only: no transition, delay or bridging faults.
- Faults are injected into the logic, not the scan chain itself, which gets only
  a flush test.
- The generated Verilog has been simulated, not synthesised or timed.
- Sequential circuits are handled by full scan, with a single clock.

## Layout

| Path | Contents |
|---|---|
| `ATG_SSF/netlist.py`, `faults.py`, `sim.py` | parsing, fault list, simulation |
| `ATG_SSF/dalg.py`, `podem.py`, `satatpg.py`, `atpg.py` | test generation |
| `ATG_SSF/scan.py`, `bist.py`, `testpoints.py` | design for testability |
| `benchmarks/` | course circuits (`.ckt`), ISCAS-85 and ISCAS-89 (`.bench`) |
| `tests/` | test suite |
| `docs/` | charts and the original course report |

Netlists are read in ISCAS `.bench` format or the course format, one gate per
line: `output type input...`, with `$` starting a comment.

## History and credits

The course project was written by [gipalob](https://github.com/gipalob) and
[Logan White](https://github.com/LWhite49): netlist parsing, fault collapsing,
simulation and the D-algorithm, as described in the
[original report](docs/final-report-fall-2025.pdf). The report describes that
code, not what is here now. After the course the core was rewritten (fanout
branch faults, corrected collapsing, a complete D-algorithm), and PODEM,
satisfiability, the design-for-testability tools and the tests were added.
