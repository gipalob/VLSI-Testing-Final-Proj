"""Full-scan insertion: write a circuit as Verilog with its flip-flops chained.

The netlist can carry selectable stuck-at faults (`fault_sel`), so a simulator
can apply the generated tests through the scan chain to the broken circuit.
Faults act on what the logic reads; the chain itself is assumed to work, which
a flush test checks separately in real parts.
"""
from .netlist import GATES
from .sim import pack, simulate

OPERATORS = {0: " & ", 1: " | ", None: " ^ "}


def netlist(circuit, faults=(), name="dut"):
    """Verilog for `circuit`. Setting fault_sel to i+1 injects faults[i]."""
    wire = {net: f"n{i}" for i, net in enumerate(circuit.nets)}
    stems, branches = {}, {}
    for number, fault in enumerate(faults, 1):
        key = fault.net if fault.gate is None else (fault.gate, fault.pin)
        (stems if fault.gate is None else branches).setdefault(key, []).append((number, fault.value))

    def inject(expression, choices):
        for number, value in choices:
            expression = f"(fault_sel == {number}) ? 1'b{value} : {expression}"
        return expression

    inputs, outputs, flops = circuit.primary_inputs, circuit.primary_outputs, circuit.flops
    ports = ["input clk", "input scan_en", "input scan_in", "output scan_out",
             f"input [{len(inputs) - 1}:0] pi", f"output [{len(outputs) - 1}:0] po",
             "input [31:0] fault_sel"]
    lines = [f"module {name} (", "    " + ",\n    ".join(ports), ");"]
    lines += [f"    wire {wire[n]};    // {n}" for n in circuit.nets]
    if flops:
        chain = f"{{ff[{len(flops) - 2}:0], scan_in}}" if len(flops) > 1 else "scan_in"
        data = "{" + ", ".join(wire[c] for c in reversed(circuit.captures)) + "}"
        lines += [f"    reg [{len(flops) - 1}:0] ff;",
                  f"    always @(posedge clk) ff <= scan_en ? {chain} : {data};",
                  f"    assign scan_out = ff[{len(flops) - 1}];"]
    else:
        lines.append("    assign scan_out = scan_in;")
    for i, net in enumerate(inputs):
        lines.append(f"    assign {wire[net]} = {inject(f'pi[{i}]', stems.get(net, []))};")
    for i, net in enumerate(flops):
        lines.append(f"    assign {wire[net]} = {inject(f'ff[{i}]', stems.get(net, []))};")
    for net, gate in circuit.gates.items():
        control, invert = GATES[gate.type]
        pins = [f"({inject(wire[n], branches[net, p])})" if (net, p) in branches else wire[n]
                for p, n in enumerate(gate.inputs)]
        expression = OPERATORS[control].join(pins)
        if invert:
            expression = f"~({expression})"
        lines.append(f"    assign {wire[net]} = {inject(expression, stems.get(net, []))};")
    lines += [f"    assign po[{i}] = {wire[net]};" for i, net in enumerate(outputs)]
    return "\n".join(lines + ["endmodule", ""])


def bits(pattern, nets):
    """Nets as a binary literal, first net in bit 0."""
    return "".join(str(pattern[n]) for n in reversed(nets))


def vectors(circuit, patterns):
    """One line per test: state to load, inputs, expected outputs, expected capture."""
    words = simulate(circuit, pack(circuit, patterns), len(patterns))
    rows = []
    for i, pattern in enumerate(patterns):
        expected = {n: words[n] >> i & 1 for n in circuit.outputs}
        rows.append("_".join([bits(pattern, circuit.flops), bits(pattern, circuit.primary_inputs),
                              bits(expected, circuit.primary_outputs), bits(expected, circuit.captures)]))
    return "\n".join(rows) + "\n"


def testbench(circuit, patterns, faults=0):
    """Applies vectors.mem through the chain, once per fault (0 is the good circuit).

    Loading one test shifts out the previous response. Prints "FAULT i detected"
    or "FAULT i escaped" for each.
    """
    f, i, o, n = len(circuit.flops), len(circuit.primary_inputs), len(circuit.primary_outputs), len(patterns)
    if not f:
        raise ValueError("scan needs flip-flops")
    return f"""`timescale 1ns/1ns
module tb;
    reg clk = 0, scan_en = 0, scan_in = 0;
    reg [31:0] fault_sel = 0;
    reg [{i - 1}:0] pi = 0;
    wire [{o - 1}:0] po;
    wire scan_out;
    reg [{2 * f + i + o - 1}:0] test [0:{n - 1}];
    reg [{f - 1}:0] state, capture, previous, flush;
    reg [{o - 1}:0] outputs;
    reg failed;
    integer number, t, k;

    dut u (.clk(clk), .scan_en(scan_en), .scan_in(scan_in), .scan_out(scan_out),
           .pi(pi), .po(po), .fault_sel(fault_sel));

    task cycle; begin #5 clk = 1; #5 clk = 0; end endtask

    initial begin
        $readmemb("vectors.mem", test);

        // chain flush: what goes in comes out {f} clocks later
        scan_en = 1;
        for (k = 0; k < {2 * f}; k = k + 1) begin
            scan_in = (k >> 1) & 1;
            #1 if (k >= {f} && scan_out !== (((k - {f}) >> 1) & 1)) begin $display("FLUSH failed"); $finish; end
            cycle;
        end
        $display("FLUSH passed");

        for (number = 0; number <= {faults}; number = number + 1) begin
            fault_sel = number;
            failed = 0;
            previous = 0;
            for (t = 0; t <= {n} && !failed; t = t + 1) begin
                state = 0;
                if (t < {n}) {{state, pi, outputs, capture}} = test[t];
                scan_en = 1;
                for (k = {f - 1}; k >= 0; k = k - 1) begin
                    scan_in = state[k];
                    #1 if (t > 0 && scan_out !== previous[k]) failed = 1;
                    cycle;
                end
                if (t < {n}) begin
                    scan_en = 0;
                    #1 if (po !== outputs) failed = 1;
                    cycle;
                    previous = capture;
                end
            end
            $display("FAULT %0d %s", number, failed ? "detected" : "escaped");
        end
        $finish;
    end
endmodule
"""
