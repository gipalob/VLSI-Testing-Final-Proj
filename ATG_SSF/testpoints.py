"""Test point insertion for faults that random patterns miss.

Observation points are chosen by greedy set cover: simulate the missed faults,
note which nets their errors reach, and observe the net that exposes most.
Control points OR or AND a random bit into a net that is rarely 1 or rarely 0;
the candidates with the most lopsided values are each tried by fault simulation.
"""
from typing import NamedTuple

from . import bist, faults
from .netlist import Circuit, Gate
from .sim import FaultSimulator


class Point(NamedTuple):
    kind: str       # "observe", "control-0" (AND) or "control-1" (OR)
    net: str


def apply(circuit, points):
    """A copy of `circuit` with the test points. Existing fault names stay valid."""
    gates = dict(circuit.gates)
    inputs, outputs = list(circuit.primary_inputs), list(circuit.primary_outputs)
    renamed = {}                                        # net -> its controlled version
    for number, (kind, net) in enumerate(points):
        if kind == "observe":
            if net not in outputs:
                outputs.append(net)
            continue
        source, new, enable = renamed.get(net, net), f"tp{number}", f"tp{number}.r"
        inputs.append(enable)
        for name, gate in list(gates.items()):
            gates[name] = Gate(name, gate.type, tuple(new if n == source else n for n in gate.inputs))
        gates[new] = Gate(new, "OR" if kind == "control-1" else "AND", (source, enable))
        outputs = [new if o == source and o in circuit.primary_outputs else o for o in outputs]
        renamed[net] = new
    captured = [gates.get(c, circuit.gates[c]) for c in circuit.captures]
    body = [g for n, g in gates.items() if n not in circuit.captures]
    return Circuit([*body, *captured], inputs, outputs, circuit.flops)


def missed(circuit, fault_list, count):
    """Faults that `count` LFSR tests do not detect."""
    simulator = FaultSimulator(circuit)
    simulator.load(bist.patterns(circuit, count))
    return [f for f in fault_list if not simulator.detect(f)]


def observation_point(circuit, fault_list, count):
    """The net whose observation catches most of `fault_list`, or None."""
    simulator = FaultSimulator(circuit)
    simulator.load(bist.patterns(circuit, count))
    seen = {}
    for fault in fault_list:
        for net, word in simulator.effects(fault).items():
            if word != simulator.good[net] and net not in circuit.outputs:
                seen[net] = seen.get(net, 0) + 1
    return max(seen, key=seen.get) if seen else None


def control_candidates(circuit, count, limit):
    simulator = FaultSimulator(circuit)
    simulator.load(bist.patterns(circuit, count))
    ones = {n: bin(simulator.good[n]).count("1") / count for n in circuit.nets
            if n not in circuit.captures and not n.startswith("tp")}
    ranked = sorted(ones, key=lambda n: min(ones[n], 1 - ones[n]))
    return [Point("control-1" if ones[n] < 0.5 else "control-0", n) for n in ranked[:limit]]


def insert(circuit, count, observe=0, control=0, candidates=24):
    """Choose up to the given numbers of points. Returns (points, missed after each)."""
    target = list(faults.equivalence_classes(circuit))      # original faults only
    points, remaining = [], missed(circuit, target, count)
    history = [len(remaining)]
    for _ in range(control):
        current = apply(circuit, points)
        trials = [(len(missed(apply(circuit, [*points, p]), target, count)), p)
                  for p in control_candidates(current, count, candidates) if p not in points]
        if not trials:
            break
        left, best = min(trials, key=lambda t: t[0])
        if left >= history[-1]:
            break
        points.append(best)
        history.append(left)
    current = apply(circuit, points)
    remaining = missed(current, target, count)
    for _ in range(observe):
        net = observation_point(current, remaining, count)
        if net is None:
            break
        points.append(Point("observe", net))
        current = apply(circuit, points)
        remaining = missed(current, remaining, count)
        history.append(len(remaining))
    return points, history
