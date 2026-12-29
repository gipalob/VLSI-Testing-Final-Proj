"""The scan, bist and testpoints commands."""
import pathlib
import sys

from . import atpg, bist, faults, scan, testpoints


def _write(folder, files):
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text)
    print(f"wrote {', '.join(files)} to {folder}/")
    print(f"run:  cd {folder} && iverilog -g2012 -o sim.vvp *.v && vvp sim.vvp")


def coverage_curve(circuit, counts, seed=bist.SEED):
    """[(tests, detected faults)] for LFSR tests, over the collapsed fault list."""
    target = faults.equivalence_classes(circuit)
    session = bist.Session(circuit, max(counts), seed)
    first = []
    for fault in target:
        mask = session.simulator.detect(fault)
        if mask:
            first.append((mask & -mask).bit_length())
    return [(n, sum(i <= n for i in first)) for n in counts], len(target)


def show_scan(circuit, args):
    if not circuit.flops:
        sys.exit("scan needs flip-flops; this circuit is combinational")
    report = atpg.run(circuit, args.engine, args.backtrack_limit, args.random)
    fault_list = list(report.classes) if args.faults else []
    hit, total = report.coverage()
    length = len(circuit.flops)
    print(f"{length} flip-flops in one chain, {len(report.patterns)} tests, "
          f"{(len(report.patterns) + 1) * length + len(report.patterns)} clocks, "
          f"{100 * hit / total:.2f}% stuck-at coverage")
    if args.output:
        _write(args.output, {"scan.v": scan.netlist(circuit, fault_list),
                             "tb.v": scan.testbench(circuit, report.patterns, len(fault_list)),
                             "vectors.mem": scan.vectors(circuit, report.patterns)})


def show_bist(circuit, args):
    counts = [n for n in (2 ** k for k in range(4, 20)) if n < args.patterns] + [args.patterns]
    curve, total = coverage_curve(circuit, counts)
    print("tests   coverage")
    for count, hit in curve:
        print(f"{count:<8}{100 * hit / total:.2f}%")
    session = bist.Session(circuit, args.patterns)
    missed, aliased = [], 0
    for fault in faults.equivalence_classes(circuit):
        hit, value = session.check(fault)
        if not hit:
            missed.append(fault)
        elif value == session.golden:
            aliased += 1
    print(f"signature {session.golden:08x}; {aliased} detected faults alias to it")
    if missed:
        generate = atpg.ENGINES["dalg"](circuit)
        results = [generate(f, 1000).status for f in missed]
        print(f"{len(missed)} faults missed: {results.count('redundant')} redundant, "
              f"{results.count('detected')} testable, {results.count('aborted')} undecided")
    if args.output:
        _write(args.output, {"bist.v": bist.hardware(session), "tb.v": bist.testbench()})


def show_testpoints(circuit, args):
    points, history = testpoints.insert(circuit, args.patterns, args.observe, args.control)
    total = len(faults.equivalence_classes(circuit))
    print(f"{args.patterns} LFSR tests; coverage of the {total} original faults")
    print(f"  no test points   {100 * (total - history[0]) / total:.2f}%")
    for point, left in zip(points, history[1:]):
        print(f"  + {point.kind:<10} {point.net:<12} {100 * (total - left) / total:.2f}%")


COMMANDS = {"scan": show_scan, "bist": show_bist, "testpoints": show_testpoints}


def add_commands(sub):
    command = sub.add_parser("scan", help="insert a scan chain and apply the tests through it")
    command.add_argument("circuit")
    command.add_argument("--engine", choices=sorted(atpg.ENGINES), default="podem")
    command.add_argument("--backtrack-limit", type=int, default=1000)
    command.add_argument("--random", type=int, default=256, metavar="N")
    command.add_argument("--faults", action="store_true", help="make the testbench inject every fault")
    command.add_argument("-o", "--output", help="write Verilog here")
    command = sub.add_parser("bist", help="LFSR/MISR self-test: coverage, signature, Verilog")
    command.add_argument("circuit")
    command.add_argument("--patterns", type=int, default=1024)
    command.add_argument("-o", "--output", help="write Verilog here")
    command = sub.add_parser("testpoints", help="add test points for random-resistant faults")
    command.add_argument("circuit")
    command.add_argument("--patterns", type=int, default=1024)
    command.add_argument("--observe", type=int, default=8)
    command.add_argument("--control", type=int, default=4)
