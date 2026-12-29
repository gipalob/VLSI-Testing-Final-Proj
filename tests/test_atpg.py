"""Everything is checked against exhaustive simulation of all input patterns."""
import itertools
import pathlib
import random

import pytest

from ATG_SSF import atpg, cli, dalg, faults, sim
from ATG_SSF.netlist import GATES, UNARY, NetlistError, load, parse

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
def test_dalgorithm_matches_exhaustive_simulation(circuit):
    every = faults.all_faults(circuit)
    truth = sim.detected(circuit, every_pattern(circuit), every)
    for fault in every:
        result = dalg.generate(circuit, fault)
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
