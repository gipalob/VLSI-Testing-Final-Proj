"""Bit-parallel logic and fault simulation: bit i of every word is pattern i."""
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


def detected(circuit, patterns, faults):
    """Map each fault to a mask of the patterns that detect it (0 if none)."""
    width = len(patterns)
    words = pack(circuit, patterns)
    good = simulate(circuit, words, width)
    result = {}
    for fault in faults:
        bad = simulate(circuit, words, width, fault)
        mask = 0
        for net in circuit.outputs:
            mask |= good[net] ^ bad[net]
        result[fault] = mask
    return result
