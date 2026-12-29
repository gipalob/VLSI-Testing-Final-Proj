"""Single stuck-at faults and structural fault collapsing.

A fault sits on a *line*. A net with one destination is one line. A net with
fanout is a stem plus one branch per destination, and each can fail on its own.
"""
from typing import NamedTuple, Optional

from .netlist import GATES


class Fault(NamedTuple):
    net: str
    value: int                  # stuck-at value
    gate: Optional[str] = None  # set for a fanout branch: the gate it feeds
    pin: Optional[int] = None

    def __str__(self):
        line = self.net if self.gate is None else f"{self.net}->{self.gate}.{self.pin}"
        return f"{line} s-a-{self.value}"


def input_line(circuit, gate, pin, value):
    """The fault on the line entering pin `pin` of `gate`."""
    net = circuit.gates[gate].inputs[pin]
    if circuit.fanout(net) > 1:
        return Fault(net, value, gate, pin)
    return Fault(net, value)


def all_faults(circuit):
    faults = []
    for net in circuit.nets:
        faults += [Fault(net, 0), Fault(net, 1)]
        if circuit.fanout(net) > 1:
            faults += [Fault(net, v, g, p) for g, p in circuit.sinks[net] for v in (0, 1)]
    return faults


def equivalence_classes(circuit):
    """Group faults that produce identical faulty circuits (gate-local rules)."""
    faults = all_faults(circuit)
    parent = {f: f for f in faults}

    def find(f):
        while parent[f] != f:
            parent[f] = parent[parent[f]]
            f = parent[f]
        return f

    for name, gate in circuit.gates.items():
        control, invert = GATES[gate.type]
        for pin in range(len(gate.inputs)):
            if gate.type in ("BUF", "NOT"):
                pairs = [(0, invert), (1, 1 - invert)]
            elif control is not None:
                pairs = [(control, control ^ invert)]
            else:
                pairs = []
            for in_value, out_value in pairs:
                a = find(input_line(circuit, name, pin, in_value))
                b = find(Fault(name, out_value))
                if a != b:
                    parent[b] = a        # keep the fault nearer the inputs
    classes = {}
    for f in faults:
        classes.setdefault(find(f), []).append(f)
    return classes                       # representative -> members


def dominance_collapse(circuit, classes):
    """Representatives left after also dropping dominating gate-output faults.

    Any test for a gate input stuck at the non-controlling value also detects the
    matching output fault. That only covers the output fault if the input fault
    is testable, so callers must fault-simulate the full equivalence list after
    generating tests (atpg.run does).
    """
    member_of = {f: rep for rep, members in classes.items() for f in members}
    dropped = set()
    for name, gate in circuit.gates.items():
        control, invert = GATES[gate.type]
        if control is not None:
            dropped.add(member_of[Fault(name, (1 - control) ^ invert)])
    return [rep for rep in classes if rep not in dropped]
