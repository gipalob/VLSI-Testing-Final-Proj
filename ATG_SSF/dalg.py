"""Test generation with the D-algorithm.

The good and faulty circuits are solved together. A net's pair of values gives
the usual D notation: D is good 1 / faulty 0, D' is good 0 / faulty 1. Nets
outside the fault's fanout cone share one variable for both circuits.

The search implies values forwards and backwards, then decides: first on the
D-frontier (to push the fault effect to an output), then on the J-frontier (to
justify values already required). Every decision tries both values of one
variable, so the search is complete: if it runs out, the fault is redundant.
"""
from typing import NamedTuple, Optional

from .netlist import GATES


class Result(NamedTuple):
    status: str                 # "detected", "redundant" or "aborted"
    pattern: Optional[dict]     # {input: 0, 1 or None for don't care}
    backtracks: int


class Conflict(Exception):
    pass


class _Search:
    def __init__(self, circuit, fault):
        cone = set()
        roots = [fault.gate] if fault.gate else [fault.net]
        while roots:
            net = roots.pop()
            if net not in cone:
                cone.add(net)
                roots += [g for g, _ in circuit.sinks[net]]

        def good(net):
            return ("good", net)

        def bad(net):
            return ("bad", net) if net in cone else ("good", net)

        stem = fault.net if fault.gate is None else None
        self.circuit = circuit
        # a term is a variable (tuple) or a constant (int)
        self.gate_pins = {}     # gate -> [(good term, faulty term)] per input
        self.constraints = []   # (type, output variable, input terms)
        for name, gate in circuit.gates.items():
            self.constraints.append((gate.type, good(name), [good(n) for n in gate.inputs]))
            pins = [(good(n), fault.value if fault.gate == name and fault.pin == i else bad(n))
                    for i, n in enumerate(gate.inputs)]
            if stem in gate.inputs:
                pins = [(g, fault.value if n == stem else b) for (g, b), n in zip(pins, gate.inputs)]
            self.gate_pins[name] = pins
            if name in cone and name != stem:
                self.constraints.append((gate.type, bad(name), [b for _, b in pins]))
        self.outputs = []       # (good term, faulty term) seen at each primary output
        for net in circuit.outputs:
            self.outputs.append((good(net), fault.value if net == stem else bad(net)))
        self.gate_out = {name: (good(name), fault.value if name == stem else bad(name))
                         for name in circuit.gates}
        self.uses = {}
        for index, (_, out, ins) in enumerate(self.constraints):
            for term in [out, *ins]:
                if isinstance(term, tuple):
                    self.uses.setdefault(term, set()).add(index)
        self.values, self.trail, self.queue = {}, [], set()
        self.activation = (good(fault.net), 1 - fault.value)

    def get(self, term):
        return term if isinstance(term, int) else self.values.get(term)

    def set(self, term, value):
        current = self.get(term)
        if current is None:
            self.values[term] = value
            self.trail.append(term)
            self.queue |= self.uses.get(term, set())
        elif current != value:
            raise Conflict

    def imply(self):
        while self.queue:
            self._imply_gate(*self.constraints[self.queue.pop()])

    def _imply_gate(self, kind, out, ins):
        control, invert = GATES[kind]
        values = [self.get(t) for t in ins]
        unknown = [i for i, v in enumerate(values) if v is None]
        result = self.get(out)
        if kind in ("BUF", "NOT"):
            if values[0] is not None:
                self.set(out, values[0] ^ invert)
            elif result is not None:
                self.set(ins[0], result ^ invert)
        elif control is None:                               # XOR, XNOR
            parity = sum(v for v in values if v is not None) % 2
            if not unknown:
                self.set(out, parity ^ invert)
            elif len(unknown) == 1 and result is not None:
                self.set(ins[unknown[0]], parity ^ invert ^ result)
        elif control in values:
            self.set(out, control ^ invert)
        elif not unknown:
            self.set(out, (1 - control) ^ invert)
        elif result == (1 - control) ^ invert:              # needs every input non-controlling
            for term in ins:
                self.set(term, 1 - control)
        elif result == control ^ invert and len(unknown) == 1:
            self.set(ins[unknown[0]], control)

    def error(self, pair):
        g, b = self.get(pair[0]), self.get(pair[1])
        return g is not None and b is not None and g != b

    def d_frontier(self):
        for name in reversed(self.circuit.gates):           # nearest the outputs first
            g, b = self.gate_out[name]
            if self.get(g) is not None and self.get(b) is not None:
                continue
            if any(self.error(pin) for pin in self.gate_pins[name]):
                yield name

    def j_frontier(self):
        for kind, out, ins in self.constraints:
            if self.get(out) is None:
                continue
            values = [self.get(t) for t in ins]
            if None in values and GATES[kind][0] not in values:
                yield kind, ins
            elif None in values and GATES[kind][0] is None:
                yield kind, ins

    def decision(self):
        """Next (variable, first value) to try, or None when a test is complete."""
        if not any(self.error(pair) for pair in self.outputs):
            for name in self.d_frontier():
                control = GATES[self.circuit.gates[name].type][0]
                for pin in self.gate_pins[name]:
                    for term in pin:
                        if self.get(term) is None:
                            return term, 0 if control is None else 1 - control
            raise Conflict                                  # fault effect is blocked
        for kind, ins in self.j_frontier():
            control = GATES[kind][0]
            for term in ins:
                if self.get(term) is None:
                    return term, 0 if control is None else control
        return None

    def undo(self, length):
        while len(self.trail) > length:
            del self.values[self.trail.pop()]
        self.queue.clear()


def engine(circuit):
    return lambda fault, backtrack_limit: generate(circuit, fault, backtrack_limit)


def generate(circuit, fault, backtrack_limit=100_000):
    search = _Search(circuit, fault)
    stack, backtracks = [], 0       # (trail length, variable, untried value or None)
    try:
        search.set(*search.activation)
        search.queue = set(range(len(search.constraints)))
        search.imply()
    except Conflict:
        return Result("redundant", None, 0)
    while True:
        try:
            choice = search.decision()
            if choice is None:
                pattern = {n: search.get(("good", n)) for n in circuit.inputs}
                return Result("detected", pattern, backtracks)
            term, value = choice
            stack.append((len(search.trail), term, 1 - value))
            search.set(term, value)
            search.imply()
        except Conflict:
            while True:             # undo to the latest decision with a value left
                while stack and stack[-1][2] is None:
                    stack.pop()
                if not stack:
                    return Result("redundant", None, backtracks)
                length, term, value = stack.pop()
                search.undo(length)
                backtracks += 1
                if backtracks > backtrack_limit:
                    return Result("aborted", None, backtracks)
                stack.append((length, term, None))
                try:
                    search.set(term, value)
                    search.imply()
                    break
                except Conflict:
                    continue
