"""Everything is checked against exhaustive simulation of all input patterns."""
import itertools
import pathlib
import random

import pytest

from ATG_SSF import atpg, cli, dalg, faults, podem, sim
from ATG_SSF.netlist import GATES, UNARY, NetlistError, load, parse, parse_bench

BENCHMARKS = sorted((pathlib.Path(__file__).parent.parent / "benchmarks").glob("*.ckt*"))


def random_circuit(seed):
    rng = random.Random(seed)
    nets = [f"i{k}" for k in range(rng.randint(2, 6))]
    lines = []
    for k in range(rng.randint(2, 18)):
        kind = rng.choice(sorted(GATES))
        arity = 1 if kind in UNARY else rng.choice([2, 2, 2, 3])
        inputs = [rng.choice(nets[-8:]) for _ in range(arity)]
        lines.append(f"g{k} {kind} {' '.join(inputs)}")
        nets.append(f"g{k}")
    for k in range(rng.randint(0, 2)):              # some outputs that also fan out
        lines.append(rng.choice(lines).split()[0])
    used = {n for line in lines for n in line.split()[2:]}
    lines += [n for n in used if n.startswith("i")]
    return parse("\n".join(lines))


CIRCUITS = [pytest.param(load(p), id=p.name) for p in BENCHMARKS] + \
           [pytest.param(random_circuit(s), id=f"random{s}") for s in range(400)]


def every_pattern(circuit):
    return [dict(zip(circuit.inputs, bits))
            for bits in itertools.product((0, 1), repeat=len(circuit.inputs))]


def completions(circuit, pattern):
    free = [n for n in circuit.inputs if pattern[n] is None]
    for bits in itertools.product((0, 1), repeat=len(free)):
        yield {**pattern, **dict(zip(free, bits))}


@pytest.mark.parametrize("circuit", CIRCUITS)
@pytest.mark.parametrize("engine", ["dalg", "podem", "sat"])
def test_engine_matches_exhaustive_simulation(circuit, engine):
    if engine == "sat":
        pytest.importorskip("pysat")
    generate = atpg.ENGINES[engine](circuit)
    every = faults.all_faults(circuit)
    truth = sim.detected(circuit, every_pattern(circuit), every)
    for fault in every:
        result = generate(fault, 100_000)
        assert result.status == ("detected" if truth[fault] else "redundant"), str(fault)
        if result.pattern is not None:          # don't-cares must really not matter
            tries = list(completions(circuit, result.pattern))
            assert sim.detected(circuit, tries, [fault])[fault] == (1 << len(tries)) - 1, str(fault)


@pytest.mark.parametrize("circuit", CIRCUITS)
def test_collapsing_and_full_run(circuit):
    patterns = every_pattern(circuit)
    every = faults.all_faults(circuit)
    truth = sim.detected(circuit, patterns, every)
    words = sim.pack(circuit, patterns)

    def response(fault):
        values = sim.simulate(circuit, words, len(patterns), fault)
        return tuple(values[n] for n in circuit.outputs)

    classes = faults.equivalence_classes(circuit)
    assert sorted(map(str, every)) == sorted(str(f) for m in classes.values() for f in m)
    for members in classes.values():            # equivalent means same faulty function
        assert len({response(f) for f in members}) == 1, list(map(str, members))

    report = atpg.run(circuit)
    hit, total = report.coverage()
    assert total == len(every)
    assert hit == sum(1 for f in every if truth[f])
    vectors = [atpg.filled(p) for p in report.patterns]
    if vectors:
        seen = sim.detected(circuit, vectors, every)
        assert [f for f in every if truth[f] and not seen[f]] == []


def reference(circuit, pattern, fault):
    """A second, deliberately naive simulator, so the oracle is not checking itself."""
    def net(name):
        if fault and fault.gate is None and fault.net == name:
            return fault.value
        if name not in circuit.gates:
            return pattern[name]
        gate = circuit.gates[name]
        v = [fault.value if fault and (fault.gate, fault.pin) == (name, i) else net(n)
             for i, n in enumerate(gate.inputs)]
        return int({"AND": all(v), "NAND": not all(v), "OR": any(v), "NOR": not any(v),
                    "XOR": sum(v) % 2, "XNOR": not sum(v) % 2,
                    "BUF": v[0], "NOT": not v[0]}[gate.type])
    return [net(n) for n in circuit.outputs]


@pytest.mark.parametrize("seed", range(40))
def test_bit_parallel_simulator_against_reference(seed):
    circuit = random_circuit(seed)
    patterns = every_pattern(circuit)
    for fault in [None, *faults.all_faults(circuit)]:
        values = sim.simulate(circuit, sim.pack(circuit, patterns), len(patterns), fault)
        for i, pattern in enumerate(patterns):
            assert [values[n] >> i & 1 for n in circuit.outputs] == reference(circuit, pattern, fault)


@pytest.mark.parametrize("seed", range(150))
def test_podem_restarts_never_give_a_wrong_answer(seed):
    circuit = random_circuit(seed)
    generate = podem.engine(circuit)
    every = faults.all_faults(circuit)
    truth = sim.detected(circuit, every_pattern(circuit), every)
    for fault in every:
        result = generate(fault, 0)             # abort at once, so restarts run
        if result.status != "aborted":
            assert result.status == ("detected" if truth[fault] else "redundant"), str(fault)
        if result.pattern is not None:
            assert sim.detected(circuit, [atpg.filled(result.pattern)], [fault])[fault]


def test_fanout_branches_are_separate_faults():
    c = parse("a\nb\nx AND a b\ny OR a b\nx\ny")
    names = {str(f) for f in faults.all_faults(c)}
    assert {"a s-a-0", "a->x.0 s-a-0", "a->y.0 s-a-0"} <= names


@pytest.mark.parametrize("text, message", [
    ("a\nb\ny MUX a b", "unsupported gate type"),
    ("a\ny NOT a a", "wrong number of inputs"),
    ("a\nb\ny AND a b\ny OR a b", "driven twice"),
    ("a\ny AND a z\nz NOT y", "combinational loop"),
    ("a\ny AND a typo", "neither driven nor declared"),
    ("$ nothing", "no gates"),
])
def test_bad_netlists_are_rejected(text, message):
    with pytest.raises(NetlistError, match=message):
        parse(text)


def test_command_line(capsys):
    path = str(BENCHMARKS[0])
    for command in ("info", "faults", "atpg"):
        cli.main([command, path])
    n = len(load(path).inputs)
    cli.main(["sim", path, "0" * n, "--fault", f"{load(path).inputs[0]}/1"])
    assert "faults detected" in capsys.readouterr().out


def test_menu(monkeypatch, capsys):
    path = str(BENCHMARKS[0])
    circuit = load(path)
    answers = iter(["0", "2", "1", "2", "3", "0", *["1"] * len(circuit.inputs), "4", "7"])
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    cli.main([path])
    out = capsys.readouterr().out
    assert "Perform fault collapsing first" in out and "faults detected" in out


ISCAS = pathlib.Path(__file__).parent.parent / "benchmarks" / "iscas85"


@pytest.mark.parametrize("name, inputs, outputs, gates, collapsed", [
    ("c17", 5, 2, 6, 22), ("c432", 36, 7, 160, 524), ("c499", 41, 32, 202, 758),
    ("c880", 60, 26, 383, 942), ("c1355", 41, 32, 546, 1574), ("c1908", 33, 25, 880, 1879),
    ("c2670", 233, 140, 1193, 2747), ("c3540", 50, 22, 1669, 3428), ("c5315", 178, 123, 2307, 5350),
    ("c6288", 32, 32, 2416, 7744), ("c7552", 207, 108, 3512, 7550)])
def test_iscas85_sizes_match_published_figures(name, inputs, outputs, gates, collapsed):
    circuit = load(ISCAS / f"{name}.bench")
    assert (len(circuit.inputs), len(circuit.outputs), len(circuit.gates)) == (inputs, outputs, gates)
    assert len(faults.equivalence_classes(circuit)) == collapsed


@pytest.mark.parametrize("engine", ["podem", "sat"])
@pytest.mark.parametrize("name, redundant", [("c17", 0), ("c432", 4), ("c499", 8), ("c880", 0)])
def test_iscas85_redundancies_match_published_figures(name, redundant, engine):
    if engine == "sat":
        pytest.importorskip("pysat")
    report = atpg.run(load(ISCAS / f"{name}.bench"), engine, random_patterns=1024,
                      backtrack_limit=20_000 if engine == "sat" else 1000)
    if engine == "sat":
        assert (report.count("redundant"), report.count("aborted")) == (redundant, 0)
    else:       # PODEM may give up on a redundant fault, but must find every testable one
        assert report.count("redundant") + report.count("aborted") == redundant


@pytest.mark.parametrize("seed", range(100))
def test_compaction_keeps_coverage(seed):
    circuit = random_circuit(seed)
    full = atpg.run(circuit, "podem", compaction=False, random_patterns=128)
    small = atpg.run(circuit, "podem", compaction=True, random_patterns=128)
    every = faults.all_faults(circuit)
    assert len(small.patterns) <= len(full.patterns)
    hit = lambda report: {f for f, m in sim.detected(circuit, report.patterns, every).items() if m} \
        if report.patterns else set()
    assert hit(small) == hit(full)


@pytest.mark.parametrize("text, message", [
    ("INPUT(a)\ny = MUX(a, a)", "unsupported gate type"),
    ("INPUT(a)\ny = DFF(a, a)", "wrong number of inputs for DFF"),
    ("INPUT(a)\nOUTPUT(y)\ny = AND(a, b)", "never driven"),
    ("INPUT(a)\ny = NOT(a, a)", "wrong number of inputs"),
    ("INPUT(a)\nnonsense", "cannot read"),
])
def test_bad_bench_files_are_rejected(text, message):
    with pytest.raises(NetlistError, match=message):
        parse_bench(text)


@pytest.mark.parametrize("seed", range(150))
def test_fault_simulator_against_full_resimulation(seed):
    """Every test above trusts sim.detected, which only re-evaluates what changes."""
    circuit = random_circuit(seed)
    patterns = every_pattern(circuit)
    words = sim.pack(circuit, patterns)
    good = sim.simulate(circuit, words, len(patterns))
    every = faults.all_faults(circuit)
    fast = sim.detected(circuit, patterns, every)
    for fault in every:
        bad = sim.simulate(circuit, words, len(patterns), fault)
        mask = 0
        for net in circuit.outputs:
            mask |= good[net] ^ bad[net]
        assert fast[fault] == mask, str(fault)
