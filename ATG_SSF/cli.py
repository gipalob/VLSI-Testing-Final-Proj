"""Command line: python -m ATG_SSF <command> <circuit>, or just <circuit> for the menu."""
import argparse
import sys

from . import atpg, bench, dft, faults, sim
from .draw import draw
from .menu import Menu
from .netlist import NetlistError, load


def vector(circuit, pattern):
    return "".join("X" if pattern[n] is None else str(pattern[n]) for n in circuit.inputs)


def show_info(circuit, args=None):
    print(f"{len(circuit.inputs)} inputs: {' '.join(circuit.inputs)}")
    print(f"{len(circuit.outputs)} outputs: {' '.join(circuit.outputs)}")
    if circuit.flops:
        print(f"{len(circuit.flops)} flip-flops (full scan: their outputs are inputs, their data inputs outputs)")
    print(f"{len(circuit.gates)} gates")
    for gate in circuit.gates.values():
        print(f"  {gate.output} = {gate.type}({', '.join(gate.inputs)})")


def show_faults(circuit, args=None):
    classes = faults.equivalence_classes(circuit)
    kept = faults.dominance_collapse(circuit, classes)
    print(f"{len(faults.all_faults(circuit))} faults, {len(classes)} after equivalence "
          f"collapsing, {len(kept)} after dominance collapsing")
    for rep, members in classes.items():
        note = "" if rep in kept else "   (dominates another class)"
        print(f"  {', '.join(map(str, members))}{note}")


def show_atpg(circuit, args=None):
    engine = getattr(args, "engine", "podem")
    try:
        report = atpg.run(circuit, engine, getattr(args, "backtrack_limit", 1000),
                          getattr(args, "random", 0), not getattr(args, "no_compact", False))
    except ImportError:
        sys.exit("the sat engine needs: pip install python-sat")
    print(f"Inputs: {' '.join(circuit.inputs)}")
    for i, pattern in enumerate(report.patterns):
        print(f"  t{i}: {vector(circuit, pattern)}")
    for wanted in ("redundant", "aborted"):
        for rep, status in report.status.items():
            if status == wanted:
                print(f"  {wanted}: {', '.join(map(str, report.classes[rep]))}")
    hit, total = report.coverage()
    print(f"{hit}/{total} faults detected ({100 * hit / total:.1f}%) with "
          f"{len(report.patterns)} patterns, {report.backtracks} {'conflicts' if engine == 'sat' else 'backtracks'}")


def show_sim(circuit, args):
    bits = args.vector
    if len(bits) != len(circuit.inputs) or set(bits) - {"0", "1"}:
        sys.exit(f"vector must be {len(circuit.inputs)} bits, one per input: {' '.join(circuit.inputs)}")
    chosen = None
    if args.fault:
        by_name = {str(f): f for f in faults.all_faults(circuit)}
        key = " s-a-".join(args.fault.rsplit("/", 1))
        if key not in by_name:
            sys.exit(f"unknown fault '{args.fault}' (write it as net/0 or net->gate.pin/1)")
        chosen = by_name[key]
    words = {n: int(b) for n, b in zip(circuit.inputs, bits)}
    print_values(circuit, words, chosen)


def print_values(circuit, words, fault):
    good = sim.simulate(circuit, words)
    bad = sim.simulate(circuit, words, fault=fault) if fault else None
    print(f"{'net':<10}{'good':<6}" + (f"faulty ({fault})" if fault else ""))
    for net in circuit.nets:
        row = f"{net:<10}{good[net]:<6}" + (str(bad[net]) if fault else "")
        print(row + ("  <- differs" if fault and good[net] != bad[net] else ""))
    if fault:
        seen = any(good[n] != bad[n] for n in circuit.outputs)
        print("detected at an output" if seen else "not detected by this vector")


def show_draw(circuit, args):
    draw(circuit, args.output)


COMMANDS = {"draw": show_draw, "info": show_info, "faults": show_faults, "atpg": show_atpg, "sim": show_sim}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in [*COMMANDS, "bench", *dft.COMMANDS] and not argv[0].startswith("-"):
        argv = ["menu", *argv]
    parser = argparse.ArgumentParser(prog="python -m ATG_SSF",
                                     description="Stuck-at fault test generation")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in [("menu", "interactive menu"), ("info", "show the netlist"),
                       ("faults", "list collapsed fault classes"),
                       ("atpg", "generate tests"), ("sim", "simulate one vector"),
                       ("draw", "draw the circuit (needs networkx, matplotlib)")]:
        command = sub.add_parser(name, help=text)
        command.add_argument("circuit")
        if name == "draw":
            command.add_argument("-o", "--output", help="save to this image file instead of opening a window")
        if name == "atpg":
            command.add_argument("--engine", choices=sorted(atpg.ENGINES), default="podem")
            command.add_argument("--backtrack-limit", type=int, default=1000)
            command.add_argument("--random", type=int, default=0, metavar="N",
                                 help="try up to N random patterns first")
            command.add_argument("--no-compact", action="store_true")
        if name == "sim":
            command.add_argument("vector", help="one bit per primary input, e.g. 0110")
            command.add_argument("--fault", help="net/0, net/1 or net->gate.pin/1")
    command = sub.add_parser("bench", help="compare engines over several circuits")
    command.add_argument("circuits", nargs="+")
    command.add_argument("--engines", default="dalg,podem,sat")
    command.add_argument("--backtrack-limit", type=int, default=1000)
    command.add_argument("--random", type=int, default=1024, metavar="N")
    dft.add_commands(sub)
    args = parser.parse_args(argv)
    if args.command == "bench":
        return bench.run(args.circuits, args.engines.split(","), args.backtrack_limit, args.random)
    try:
        circuit = load(args.circuit)
    except (OSError, NetlistError) as error:
        sys.exit(f"{args.circuit}: {error}")
    if args.command == "menu":
        Menu(circuit).run()
    else:
        {**COMMANDS, **dft.COMMANDS}[args.command](circuit, args)
