"""Gate-level netlists.

A Circuit is always combinational. A netlist with flip-flops is loaded as its
full-scan view: each flip-flop output is a pseudo-input, and each data input is
a pseudo-output, a buffer named "<flop>.d" so that a fault on the branch into
the flip-flop stays distinct. In .bench files, an output pin on a net that also
feeds logic gets a buffer "<net>.po" for the same reason.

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
    def __init__(self, gates, inputs, outputs, flops=()):
        self.flops = tuple(flops)                   # flip-flop output nets, in scan order
        self.primary_inputs = tuple(inputs)
        self.primary_outputs = tuple(outputs)
        self.captures = tuple(f"{q}.d" for q in self.flops)
        gates = [*gates]
        self.inputs = self.primary_inputs + self.flops
        self.outputs = self.primary_outputs + self.captures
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
    gates, inputs, outputs, flops = {}, [], [], {}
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
        if output in gates or output in inputs or output in flops:
            raise NetlistError(f"line {number}: net '{output}' is driven twice")
        if kind == "DFF":
            if len(args) != 1:
                raise NetlistError(f"line {number}: wrong number of inputs for DFF")
            flops[output] = args[0]
            continue
        if kind not in GATES:
            raise NetlistError(f"line {number}: unsupported gate type '{gate[2]}'")
        if (len(args) != 1) if kind in UNARY else (len(args) < 2):
            raise NetlistError(f"line {number}: wrong number of inputs for {kind}")
        gates[output] = Gate(output, kind, args)
    known = set(gates) | set(inputs) | set(flops)
    used = [*outputs, *(n for g in gates.values() for n in g.inputs), *flops.values()]
    missing = [n for n in used if n not in known]
    if missing:
        raise NetlistError(f"nets used but never driven: {', '.join(dict.fromkeys(missing))}")
    if not gates:
        raise NetlistError("no gates found")
    # an output pin on a net that also feeds logic is a branch of its own
    read = {n for g in gates.values() for n in g.inputs} | set(flops.values())
    taps = {o: Gate(f"{o}.po", "BUF", (o,)) for o in outputs if o in read}
    outputs = [taps[o].output if o in taps else o for o in outputs]
    captures = [Gate(f"{q}.d", "BUF", (d,)) for q, d in flops.items()]
    return Circuit([*gates.values(), *taps.values(), *captures], inputs, outputs, flops)


def load(path):
    with open(path) as handle:
        text = handle.read()
    return parse_bench(text) if str(path).endswith(".bench") else parse(text)
