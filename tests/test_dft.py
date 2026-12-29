import pathlib
import random
import shutil
import subprocess

import pytest

from ATG_SSF import atpg, bist, cli, faults, scan, sim, testpoints
from ATG_SSF.netlist import load, parse_bench

ISCAS = pathlib.Path(__file__).parent.parent / "benchmarks" / "iscas89"
needs_iverilog = pytest.mark.skipif(not shutil.which("iverilog"), reason="needs Icarus Verilog")


def random_sequential(seed, inputs=None, flops=None, outputs=None, gates=18):
    rng = random.Random(seed)
    inputs = inputs or rng.randint(1, 4)
    flops = rng.randint(1, 4) if flops is None else flops
    nets = [f"i{k}" for k in range(inputs)] + [f"q{k}" for k in range(flops)]
    lines = [f"INPUT(i{k})" for k in range(inputs)]
    for g in range(gates):
        kind = rng.choice(["AND", "NAND", "OR", "NOR", "XOR", "XNOR", "NOT", "BUFF"])
        args = rng.sample(nets, 1 if kind in ("NOT", "BUFF") else min(len(nets), rng.randint(2, 3)))
        if len(args) == 1 and kind not in ("NOT", "BUFF"):
            kind = "NOT"
        lines.append(f"g{g} = {kind}({', '.join(args)})")
        nets.append(f"g{g}")
    lines += [f"q{k} = DFF({rng.choice(nets)})" for k in range(flops)]
    lines += [f"OUTPUT({n})" for n in rng.sample(nets, outputs or rng.randint(1, 3))]
    return parse_bench("\n".join(lines))


# --- netlists with flip-flops ---
def test_full_scan_view():
    c = parse_bench("INPUT(a)\nOUTPUT(y)\nq = DFF(y)\ny = NAND(a, q)")
    assert (c.primary_inputs, c.flops, c.inputs) == (("a",), ("q",), ("a", "q"))
    assert c.outputs == ("y.po", "q.d")     # y also feeds the flip-flop: the pin is a separate branch
    assert c.gates["q.d"].inputs == ("y",)
    assert {str(f) for f in faults.all_faults(c)} >= {"y->y.po.0 s-a-0", "y->q.d.0 s-a-0"}


@pytest.mark.parametrize("name, collapsed", [
    ("s27", 32), ("s298", 308), ("s344", 342), ("s382", 399), ("s420", 430), ("s526", 555),
    ("s641", 467), ("s820", 850), ("s953", 1079), ("s1196", 1242), ("s1423", 1515),
    ("s1488", 1486), ("s5378", 4603), ("s9234", 6927), ("s13207", 9815)])
def test_iscas89_fault_counts_match_published_figures(name, collapsed):
    assert len(faults.equivalence_classes(load(ISCAS / f"{name}.bench"))) == collapsed


def test_iscas89_redundancies_match_published_figure():
    pytest.importorskip("pysat")
    report = atpg.run(load(ISCAS / "s1423.bench"), "sat", random_patterns=1024, backtrack_limit=20_000)
    assert (report.count("redundant"), report.count("aborted")) == (14, 0)


# --- BIST model ---
@pytest.mark.parametrize("seed", range(60))
def test_signature_shortcut_matches_simulating_each_faulty_circuit(seed):
    circuit = random_sequential(seed)
    session = bist.Session(circuit, 12)
    packed = sim.pack(circuit, session.patterns)
    for fault in faults.all_faults(circuit):
        words = sim.simulate(circuit, packed, 12, fault)
        for n in circuit.primary_inputs:        # the input cells hold the stimulus, fault or not
            words["cell", n] = packed[n]
        assert session.check(fault)[1] == bist.signature(bist.stream(circuit, words, 12)), str(fault)


def test_lfsr_tests_do_not_repeat_quickly():
    c = load(ISCAS / "s641.bench")
    assert len({tuple(p.values()) for p in bist.patterns(c, 2000)}) == 2000
    with pytest.raises(ValueError):
        bist.patterns(c, 1, seed=0)


# --- generated hardware, run in Icarus ---
def icarus(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text)
    subprocess.run(["iverilog", "-g2012", "-o", "sim.vvp", *(n for n in files if n.endswith(".v"))],
                   cwd=folder, check=True, capture_output=True)
    out = subprocess.run(["vvp", "sim.vvp"], cwd=folder, check=True, capture_output=True, text=True).stdout
    return [line.split() for line in out.splitlines()]


def check_scan(circuit, folder):
    report = atpg.run(circuit, "podem", random_patterns=64)
    every = faults.all_faults(circuit)
    lines = icarus(folder, {"scan.v": scan.netlist(circuit, every),
                            "tb.v": scan.testbench(circuit, report.patterns, len(every)),
                            "vectors.mem": scan.vectors(circuit, report.patterns)})
    assert lines[0] == ["FLUSH", "passed"]
    got = [line[2] == "detected" for line in lines if line[0] == "FAULT"]
    truth = sim.detected(circuit, report.patterns, every)
    assert got == [False] + [bool(truth[f]) for f in every]


def check_bist(circuit, folder, count=12):
    session = bist.Session(circuit, count)
    every = faults.all_faults(circuit)
    lines = icarus(folder, {"bist.v": bist.hardware(session, every), "tb.v": bist.testbench(len(every))})
    got = [int(line[2], 16) for line in lines if line[0] == "FAULT"]
    assert got == [session.golden] + [session.check(f)[1] for f in every]
    assert lines[0][-1] == "pass"


SHAPES = [dict(seed=s) for s in range(8)] + [
    dict(seed=100, inputs=1, flops=1), dict(seed=101, inputs=1, flops=3),
    dict(seed=102, inputs=3, flops=1), dict(seed=103, inputs=4, flops=3, outputs=40, gates=45)]


@needs_iverilog
@pytest.mark.parametrize("shape", SHAPES)
def test_scan_hardware_detects_exactly_what_the_model_says(shape, tmp_path):
    check_scan(random_sequential(**shape), tmp_path)


@needs_iverilog
@pytest.mark.parametrize("shape", SHAPES + [dict(seed=104, inputs=3, flops=0)])
def test_bist_hardware_signatures_match_the_model(shape, tmp_path):
    check_bist(random_sequential(**shape), tmp_path)


@needs_iverilog
def test_hardware_on_a_benchmark(tmp_path):
    circuit = load(ISCAS / "s298.bench")
    check_scan(circuit, tmp_path / "scan")
    check_bist(circuit, tmp_path / "bist", 32)


# --- test points ---
@pytest.mark.parametrize("seed", range(60))
def test_test_points_are_transparent_when_disabled(seed):
    circuit = random_sequential(seed)
    nets = [n for n in circuit.nets if n not in circuit.captures]
    rng = random.Random(seed)
    points = [testpoints.Point(rng.choice(["observe", "control-0", "control-1"]), n)
              for n in rng.sample(nets, min(4, len(nets)))]
    changed = testpoints.apply(circuit, points)
    neutral = {f"tp{i}.r": int(p.kind == "control-0") for i, p in enumerate(points) if p.kind != "observe"}
    for k in range(32):
        stimulus = {n: rng.getrandbits(1) for n in circuit.inputs}
        before = sim.simulate(circuit, stimulus)
        after = sim.simulate(changed, {**stimulus, **neutral})
        assert [after[o] for o in changed.outputs[:len(circuit.primary_outputs)]] == \
               [before[o] for o in circuit.primary_outputs]
        assert [after[c] for c in circuit.captures] == [before[c] for c in circuit.captures]


def test_test_points_raise_coverage_and_the_history_is_accurate():
    circuit = load(ISCAS / "s420.bench")
    points, history = testpoints.insert(circuit, 256, observe=4, control=3)
    assert history == sorted(history, reverse=True) and history[-1] < history[0] / 2
    target = list(faults.equivalence_classes(circuit))
    assert len(testpoints.missed(testpoints.apply(circuit, points), target, 256)) == history[-1]


# --- command line ---
@pytest.mark.parametrize("arguments", [
    ["info", "s27"], ["scan", "s27", "--faults"], ["bist", "s27", "--patterns", "40"],
    ["testpoints", "s298", "--patterns", "64"]])
def test_commands(arguments, tmp_path, capsys):
    command, name, *rest = arguments
    if command in ("scan", "bist"):
        rest += ["-o", str(tmp_path)]
    cli.main([command, str(ISCAS / f"{name}.bench"), *rest])
    assert capsys.readouterr().out


def test_scan_refuses_a_combinational_circuit():
    with pytest.raises(SystemExit, match="flip-flops"):
        cli.main(["scan", str(ISCAS.parent / "iscas85" / "c17.bench")])
