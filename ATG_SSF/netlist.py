"""Combinational gate-level netlists.

A netlist file has one gate per line, ``output type input...``, plus optional
single-name lines declaring primary inputs and outputs. ``$`` starts a comment.
"""
import re
from dataclasses import dataclass

# gate type: (controlling value, inversion). None means no controlling value.
GATES = {
    "AND": (0, 0), "NAND": (0, 1), "OR": (1, 0), "NOR": (1, 1),
    "XOR": (None, 0), "XNOR": (None, 1), "BUF": (None, 0), "NOT": (None, 1),
}
UNARY = {"BUF", "NOT"}


class NetlistError(ValueError):
    pass


@dataclass(frozen=True)
class Gate:
    output: str
    type: str
    inputs: tuple


class Circuit:
    def __init__(self, gates, inputs, outputs):
        self.inputs = tuple(inputs)
        self.outputs = tuple(outputs)
        self._is_output = set(self.outputs)
        self.gates = self._levelize(gates)          # name -> Gate, topological order
        self.nets = self.inputs + tuple(self.gates)
        # sinks[net]: (gate, pin) pairs the net drives
        self.sinks = {net: [] for net in self.nets}
        for gate in self.gates.values():
            for pin, net in enumerate(gate.inputs):
                self.sinks[net].append((gate.output, pin))

    def fanout(self, net):
        """Number of places the net goes, counting a primary output as one."""
        return len(self.sinks[net]) + (net in self._is_output)

    def _levelize(self, gates):
        by_name = {g.output: g for g in gates}
        ordered, state = {}, {}
        for root in by_name:
            stack = [root]
            while stack:
                name = stack[-1]
                if name in ordered:
                    stack.pop()
                    continue
                state[name] = "open"
                waiting = [n for n in by_name[name].inputs if n in by_name and n not in ordered]
                if not waiting:
                    ordered[name] = by_name[name]
                    stack.pop()
                    continue
                for n in waiting:
                    if state.get(n) == "open":
                        raise NetlistError(f"combinational loop through '{n}'")
                stack.extend(waiting)
        return ordered


def parse(text):
    gates, declared = {}, []
    for number, raw in enumerate(text.splitlines(), 1):
        parts = raw.split("$", 1)[0].split()
        if not parts:
            continue
        if len(parts) == 1:
            declared.append(parts[0])
            continue
        output, kind, inputs = parts[0], parts[1].upper(), tuple(parts[2:])
        where = f"line {number} ('{output}')"
        if kind not in GATES:
            raise NetlistError(f"{where}: unsupported gate type '{parts[1]}'")
        if (kind in UNARY and len(inputs) != 1) or (kind not in UNARY and len(inputs) < 2):
            raise NetlistError(f"{where}: wrong number of inputs for {kind}")
        if output in gates:
            raise NetlistError(f"{where}: net is driven twice")
        gates[output] = Gate(output, kind, inputs)
    if not gates:
        raise NetlistError("no gates found")

    used = [net for g in gates.values() for net in g.inputs]
    undriven = [n for n in dict.fromkeys(declared + used) if n not in gates]
    if declared:
        unknown = [n for n in undriven if n not in declared]
        if unknown:
            raise NetlistError(f"nets used but neither driven nor declared: {', '.join(unknown)}")
    outputs = [n for n in gates if n in declared or n not in set(used)]
    return Circuit(gates.values(), undriven, outputs)


def parse_bench(text):
    """The ISCAS .bench format: INPUT(a), OUTPUT(y), y = NAND(a, b)."""
    gates, inputs, outputs = {}, [], []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        declared = re.fullmatch(r"(INPUT|OUTPUT)\s*\(\s*([^\s()]+)\s*\)", line, re.I)
        if declared:
            (inputs if declared[1].upper() == "INPUT" else outputs).append(declared[2])
            continue
        gate = re.fullmatch(r"([^\s=]+)\s*=\s*(\w+)\s*\((.*)\)", line)
        if not gate:
            raise NetlistError(f"line {number}: cannot read '{line}'")
        output, kind = gate[1], gate[2].upper().replace("BUFF", "BUF")
        args = tuple(a.strip() for a in gate[3].split(",") if a.strip())
        if kind not in GATES:
            raise NetlistError(f"line {number}: unsupported gate type '{gate[2]}'")
        if (len(args) != 1) if kind in UNARY else (len(args) < 2):
            raise NetlistError(f"line {number}: wrong number of inputs for {kind}")
        if output in gates or output in inputs:
            raise NetlistError(f"line {number}: net '{output}' is driven twice")
        gates[output] = Gate(output, kind, args)
    known = set(gates) | set(inputs)
    missing = [n for n in [*outputs, *(n for g in gates.values() for n in g.inputs)] if n not in known]
    if missing:
        raise NetlistError(f"nets used but never driven: {', '.join(dict.fromkeys(missing))}")
    if not gates:
        raise NetlistError("no gates found")
    return Circuit(gates.values(), inputs, outputs)


def load(path):
    with open(path) as handle:
        text = handle.read()
    return parse_bench(text) if str(path).endswith(".bench") else parse(text)
