"""Bit-parallel logic and fault simulation: bit i of every word is pattern i."""
import heapq

from .netlist import GATES


def evaluate(kind, words, mask):
    control, invert = GATES[kind]
    out = words[0]
    for word in words[1:]:
        if control == 0:
            out &= word
        elif control == 1:
            out |= word
        else:
            out ^= word
    return out ^ mask if invert else out


def simulate(circuit, inputs, width=1, fault=None):
    """Values of every net. `inputs` maps each primary input to a `width`-bit word."""
    mask = (1 << width) - 1
    values = {}

    def stuck():
        return mask if fault.value else 0

    stem = fault.net if fault is not None and fault.gate is None else None
    for net in circuit.inputs:
        values[net] = stuck() if net == stem else inputs[net] & mask
    for name, gate in circuit.gates.items():
        words = [values[n] for n in gate.inputs]
        if fault is not None and fault.gate == name:
            words[fault.pin] = stuck()
        values[name] = stuck() if name == stem else evaluate(gate.type, words, mask)
    return values


def pack(circuit, patterns):
    """Turn a list of {input: 0/1} patterns into one word per input."""
    return {net: sum(1 << i for i, p in enumerate(patterns) if p[net]) for net in circuit.inputs}


class FaultSimulator:
    """Simulates the good circuit once, then each fault only where it differs."""

    def __init__(self, circuit):
        self.circuit = circuit
        self.gates = list(circuit.gates.values())                   # topological order
        index = {g.output: i for i, g in enumerate(self.gates)}
        self.readers = {net: sorted({index[g] for g, _ in sinks}) for net, sinks in circuit.sinks.items()}
        self.index = index
        self.outputs = set(circuit.outputs)

    def load(self, patterns):
        """Set the patterns (a list of {input: 0/1}) that detect() works on."""
        self.mask = (1 << len(patterns)) - 1
        self.good = simulate(self.circuit, pack(self.circuit, patterns), len(patterns))

    def detect(self, fault):
        """A mask of the loaded patterns that detect `fault`."""
        hit = 0
        for net, value in self.effects(fault).items():
            if net in self.outputs:
                hit |= value ^ self.good[net]
        return hit

    def effects(self, fault):
        """Every net the fault changes under the loaded patterns, with its faulty word."""
        good, mask = self.good, self.mask
        stuck = mask if fault.value else 0
        changed, seen, heap = {}, set(), []

        def change(net, value):
            changed[net] = value
            for i in self.readers[net]:
                if i not in seen:
                    seen.add(i)
                    heapq.heappush(heap, i)

        if fault.gate is None:
            if stuck == good[fault.net]:
                return {}
            change(fault.net, stuck)
        else:
            seen.add(self.index[fault.gate])
            heap.append(self.index[fault.gate])
        while heap:
            gate = self.gates[heapq.heappop(heap)]
            words = [changed.get(n, good[n]) for n in gate.inputs]
            if gate.output == fault.gate:
                words[fault.pin] = stuck
            value = evaluate(gate.type, words, mask)
            if value != good[gate.output] and gate.output != (fault.net if fault.gate is None else None):
                change(gate.output, value)
        return changed


def detected(circuit, patterns, faults):
    """Map each fault to a mask of the patterns that detect it (0 if none)."""
    simulator = FaultSimulator(circuit)
    simulator.load(patterns)
    return {fault: simulator.detect(fault) for fault in faults}
