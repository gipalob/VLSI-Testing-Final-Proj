"""Logic built-in self-test: an LFSR feeds the scan chain, a MISR checks it.

The chain is the primary inputs (through input cells added by the wrapper)
followed by the flip-flops. Each test shifts the chain full from the LFSR, then
pulses one capture clock. The MISR takes the serial output while shifting and
the primary outputs at capture, so only a 32-bit signature has to be compared.
"""
from .scan import netlist
from .sim import FaultSimulator

WIDTH = 32
MASK = (1 << WIDTH) - 1
TAPS = (31, 21, 1, 0)       # x^32 + x^22 + x^2 + x + 1, primitive
SEED = 0xACE1BEEF


def feedback(state):
    return (state >> TAPS[0] ^ state >> TAPS[1] ^ state >> TAPS[2] ^ state >> TAPS[3]) & 1


def step(state, data=0):
    """One clock of the LFSR (data=0) or MISR."""
    return ((state << 1 | feedback(state)) & MASK) ^ data


def patterns(circuit, count, seed=SEED):
    """The stimulus the hardware applies, as a list of {input: 0/1}."""
    if not seed & MASK:
        raise ValueError("the LFSR seed must not be zero")
    state, chain, out = seed & MASK, circuit.inputs, []
    for _ in range(count):
        stream = []
        for _ in chain:
            stream.append(feedback(state))
            state = step(state)
        out.append(dict(zip(chain, reversed(stream))))      # the first bit travels furthest
    return out


def fold(circuit, words, i):
    """Primary outputs of test i, XORed down to the MISR width."""
    data = 0
    for k, net in enumerate(circuit.primary_outputs):
        data ^= (words.get(net, 0) >> i & 1) << (k % WIDTH)
    return data


def stream(circuit, words, count):
    """MISR input for every clock, given the captured output words of each test.

    The chain reads out from its last cell: flip-flops first, then input cells.
    Input cells hold the stimulus, which a fault cannot change, so `words` needs
    only the outputs; `words` may also be a fault's error words.
    """
    held = [words.get(("cell", n), 0) for n in reversed(circuit.primary_inputs)]
    captured = [words.get(n, 0) for n in reversed(circuit.captures)]
    for i in range(count + 1):                      # the extra round unloads the last test
        for word in captured + held:
            yield word >> (i - 1) & 1 if i else 0
        if i < count:
            yield fold(circuit, words, i)


def signature(data):
    state = 0
    for value in data:
        state = step(state, value)
    return state


class Session:
    """A BIST run of `count` tests: the good signature, and what faults do to it."""

    def __init__(self, circuit, count, seed=SEED):
        self.circuit, self.count, self.seed = circuit, count, seed
        self.patterns = patterns(circuit, count, seed)
        self.simulator = FaultSimulator(circuit)
        self.simulator.load(self.patterns)
        words = {n: self.simulator.good[n] for n in circuit.outputs}
        for n in circuit.primary_inputs:
            words["cell", n] = sum(p[n] << i for i, p in enumerate(self.patterns))
        self.golden = signature(stream(circuit, words, count))

    def check(self, fault):
        """(mask of tests that expose the fault, signature of the faulty circuit)."""
        good = self.simulator.good
        errors = {n: v ^ good[n] for n, v in self.simulator.effects(fault).items()
                  if n in self.simulator.outputs}
        hit = 0
        for word in errors.values():
            hit |= word
        # the MISR is linear: faulty signature = good signature XOR signature of the errors
        return hit, self.golden ^ (signature(stream(self.circuit, errors, self.count)) if hit else 0)


def hardware(session, faults=()):
    """Verilog: the scan netlist plus LFSR, MISR and controller."""
    c = session.circuit
    i, o, f, count = len(c.primary_inputs), len(c.primary_outputs), len(c.flops), session.count
    length = i + f
    folded = " ^ ".join(f"(32'd1 << {k % WIDTH}) * po[{k}]" for k in range(o))
    cells = "cells <= {cells[%d:0], serial};" % (i - 2) if i > 1 else "cells <= serial;"
    lfsr = " ^ ".join(f"lfsr[{t}]" for t in TAPS)
    misr = " ^ ".join(f"signature[{t}]" for t in TAPS)
    head = f"cells[{i - 1}]" if i else "serial"
    return netlist(c, faults) + f"""
module bist (input clk, input reset, input [31:0] fault_sel,
             output done, output pass, output reg [31:0] signature);
    reg [31:0] lfsr, test, position;
    reg [{i - 1}:0] cells;
    wire [{o - 1}:0] po;
    wire serial = {lfsr};
    wire scan_out;
    wire unloading = test == {count};
    wire shifting = !done && position < {length};
    // the end of the chain: the flip-flops come out first, then what the input cells held
    wire observed = {("scan_out" if f else head)};

    assign done = unloading && position == {length};
    assign pass = done && signature == 32'h{session.golden:08x};

    dut u (.clk(clk & !done), .scan_en(shifting), .scan_in({head}), .scan_out(scan_out),
           .pi(cells), .po(po), .fault_sel(fault_sel));

    always @(posedge clk) begin
        if (reset) begin
            lfsr <= 32'h{session.seed & MASK:08x};
            signature <= 0;
            test <= 0;
            position <= 0;
            cells <= 0;
        end else if (!done) begin
            if (shifting) begin
                lfsr <= {{lfsr[30:0], serial}};
                {cells}
                signature <= {{signature[30:0], {misr}}} ^ (test == 0 ? 32'd0 : {{31'd0, observed}});
                position <= position + 1;
            end else begin
                signature <= {{signature[30:0], {misr}}} ^ {folded};
                test <= test + 1;
                position <= 0;
            end
        end
    end
endmodule
"""


def testbench(faults=0):
    """Prints "FAULT i <signature>" for the good circuit (0) and each fault."""
    return f"""`timescale 1ns/1ns
module tb;
    reg clk = 0, reset = 1;
    reg [31:0] fault_sel = 0;
    wire done, pass;
    wire [31:0] signature;
    integer number;

    bist u (.clk(clk), .reset(reset), .fault_sel(fault_sel), .done(done), .pass(pass), .signature(signature));

    initial begin
        for (number = 0; number <= {faults}; number = number + 1) begin
            fault_sel = number;
            reset = 1;
            #5 clk = 1; #5 clk = 0;
            reset = 0;
            while (!done) begin #5 clk = 1; #5 clk = 0; end
            $display("FAULT %0d %h %s", number, signature, pass ? "pass" : "fail");
        end
        $finish;
    end
endmodule
"""
