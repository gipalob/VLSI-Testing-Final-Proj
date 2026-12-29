"""Test generation with PODEM.

Unlike the D-algorithm, PODEM only ever decides primary input values. Each
decision is followed by forward simulation of the good and faulty circuits, so
nothing has to be justified afterwards. An objective (activate the fault, then
push it through the D-frontier) is traced back to an input, guided by SCOAP
controllability and distance to an output. Both values of every input are tried,
so running out of choices proves the fault redundant.

A search that hits its backtrack limit is restarted with random backtrace
choices, since one bad early heuristic can trap it. The order of choices never
affects correctness, only how long it takes.
"""
import heapq
import random

from .dalg import Result
from .netlist import GATES


def controllability(circuit):
    """SCOAP (CC0, CC1): roughly how many inputs it takes to set a net to 0 or 1."""
    cc = {net: (1, 1) for net in circuit.inputs}
    for name, gate in circuit.gates.items():
        control, invert = GATES[gate.type]
        pairs = [cc[n] for n in gate.inputs]
        if control is not None:
            easy = min(p[control] for p in pairs) + 1
            hard = sum(p[1 - control] for p in pairs) + 1
            values = {control ^ invert: easy, (1 - control) ^ invert: hard}
        else:
            zero, one = pairs[0]
            for z, o in pairs[1:]:
                zero, one = min(zero + z, one + o), min(zero + o, one + z)
            values = {invert: zero + 1, 1 - invert: one + 1}
        cc[name] = (values[0], values[1])
    return cc


def _value(kind, inputs):
    """Three-valued gate evaluation; None is unknown."""
    control, invert = GATES[kind]
    if control is not None:
        if control in inputs:
            return control ^ invert
        return None if None in inputs else (1 - control) ^ invert
    if None in inputs:
        return None
    return (sum(inputs) & 1) ^ invert


class Podem:
    def __init__(self, circuit):
        self.circuit = circuit
        self.gates = list(circuit.gates.values())
        self.index = {g.output: i for i, g in enumerate(self.gates)}
        self.readers = {net: sorted({self.index[g] for g, _ in sinks})
                        for net, sinks in circuit.sinks.items()}
        self.outputs = set(circuit.outputs)
        self.cc = controllability(circuit)
        self.depth = {}                             # gates to the nearest output
        for net in reversed(circuit.nets):
            steps = [self.depth[g] + 1 for g, _ in circuit.sinks[net] if g in self.depth]
            if net in self.outputs:
                steps.append(0)
            if steps:
                self.depth[net] = min(steps)

    def generate(self, fault, backtrack_limit=10_000, restarts=3):
        total = 0
        for attempt in range(restarts + 1):
            rng = random.Random(f"{fault}/{attempt}") if attempt else None
            result = self._search(fault, backtrack_limit, rng)
            total += result.backtracks
            if result.status != "aborted":
                break
        return result._replace(backtracks=total)

    def _search(self, fault, backtrack_limit, rng):
        self.rng = rng
        self.fault = fault
        self.stem = fault.net if fault.gate is None else None
        cone, roots = set(), [fault.gate or fault.net]
        while roots:
            net = roots.pop()
            if net not in cone:
                cone.add(net)
                roots += [g for g, _ in self.circuit.sinks[net]]
        self.cone = [self.gates[i] for i in sorted(self.index[n] for n in cone if n in self.index)]
        self.cone_outputs = [n for n in cone if n in self.outputs]
        self.good = dict.fromkeys(self.circuit.nets)
        self.bad = dict.fromkeys(self.circuit.nets)
        self.trail = []
        if self.stem is not None:
            self.bad[self.stem] = fault.value
            self._propagate(self.readers[self.stem])
        else:
            self._propagate([self.index[fault.gate]])

        stack, backtracks = [], 0       # (trail length, input, value, already flipped)
        while True:
            if any(self._error(self.good[n], self.bad[n]) for n in self.cone_outputs):
                return Result("detected", {n: self.good[n] for n in self.circuit.inputs}, backtracks)
            objective = self._objective()
            if objective is not None:
                net, value = self._backtrace(*objective)
                stack.append((len(self.trail), net, value, False))
                self._assign(net, value)
                continue
            while stack and stack[-1][3]:
                stack.pop()
            if not stack:
                return Result("redundant", None, backtracks)
            length, net, value, _ = stack.pop()
            self._undo(length)
            backtracks += 1
            if backtracks > backtrack_limit:
                return Result("aborted", None, backtracks)
            stack.append((length, net, 1 - value, True))
            self._assign(net, 1 - value)

    # --- implication ---
    @staticmethod
    def _error(good, bad):
        return good is not None and bad is not None and good != bad

    def _set(self, net, good, bad):
        if (self.good[net], self.bad[net]) == (good, bad):
            return False
        self.trail.append((net, self.good[net], self.bad[net]))
        self.good[net], self.bad[net] = good, bad
        return True

    def _pins(self, gate):
        """Faulty-circuit values on a gate's inputs."""
        values = [self.bad[n] for n in gate.inputs]
        if gate.output == self.fault.gate:
            values[self.fault.pin] = self.fault.value
        return values

    def _assign(self, net, value):
        if self._set(net, value, self.fault.value if net == self.stem else value):
            self._propagate(self.readers[net])

    def _propagate(self, start):
        heap = list(start)
        heapq.heapify(heap)
        queued = set(heap)
        while heap:
            gate = self.gates[heapq.heappop(heap)]
            good = _value(gate.type, [self.good[n] for n in gate.inputs])
            bad = self.fault.value if gate.output == self.stem else _value(gate.type, self._pins(gate))
            if self._set(gate.output, good, bad):
                for i in self.readers[gate.output]:
                    if i not in queued:
                        queued.add(i)
                        heapq.heappush(heap, i)

    def _undo(self, length):
        while len(self.trail) > length:
            net, good, bad = self.trail.pop()
            self.good[net], self.bad[net] = good, bad

    # --- search guidance ---
    def _unknown(self, net):
        return self.good[net] is None or self.bad[net] is None

    def _objective(self):
        """(net, value) to work towards, or None if no test lies below this point."""
        site = self.good[self.fault.net]
        if site == self.fault.value:
            return None                             # the fault cannot be activated
        if site is None:
            return self.fault.net, 1 - self.fault.value

        frontier = []
        for gate in self.cone:
            if not self._unknown(gate.output):
                continue
            pins = zip((self.good[n] for n in gate.inputs), self._pins(gate))
            if any(self._error(g, b) for g, b in pins):
                frontier.append(gate)
        frontier.sort(key=lambda g: self.depth.get(g.output, 1 << 30))
        for gate in frontier:
            if not self._x_path(gate.output):
                continue
            for net in gate.inputs:
                if self._unknown(net) and net != self.stem:
                    control = GATES[gate.type][0]
                    return net, 0 if control is None else 1 - control
        return None

    def _x_path(self, start):
        """Is there still a route of undetermined nets from here to an output?"""
        seen, todo = set(), [start]
        while todo:
            net = todo.pop()
            if net in self.outputs:
                return True
            for gate, _ in self.circuit.sinks[net]:
                if gate not in seen and self._unknown(gate):
                    seen.add(gate)
                    todo.append(gate)
        return False

    def _backtrace(self, net, value):
        """Walk an objective back to an unassigned primary input."""
        while net in self.circuit.gates:
            gate = self.circuit.gates[net]
            control, invert = GATES[gate.type]
            choices = [n for n in gate.inputs if self._unknown(n) and n != self.stem]
            if not choices:
                choices = [n for n in gate.inputs if self._unknown(n)]
            wanted = value ^ invert
            if self.rng:
                net = self.rng.choice(choices)
                value = self.rng.getrandbits(1) if control is None else \
                    (control if wanted == control else 1 - control)
            elif control is None:
                others = sum(self.good[n] or 0 for n in gate.inputs) & 1
                net = min(choices, key=lambda n: min(self.cc[n]))
                value = wanted ^ others
            elif wanted == control:                 # one input is enough: take the easiest
                net = min(choices, key=lambda n: self.cc[n][control])
                value = control
            else:                                   # all are needed: do the hardest first
                net = max(choices, key=lambda n: self.cc[n][1 - control])
                value = 1 - control
        return net, value


def engine(circuit):
    return Podem(circuit).generate


def generate(circuit, fault, backtrack_limit=10_000):
    """One-off generation; use engine(circuit) for many faults."""
    return Podem(circuit).generate(fault, backtrack_limit)
