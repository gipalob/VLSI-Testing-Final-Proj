"""Test generation for a whole circuit: collapse, generate, drop, compact."""
import random
from typing import NamedTuple

from . import dalg, faults, podem, satatpg, sim

ENGINES = {"dalg": dalg.engine, "podem": podem.engine, "sat": satatpg.engine}
BATCH = 64


class Report(NamedTuple):
    patterns: list      # list of {input: 0/1}
    status: dict        # equivalence representative -> detected/redundant/aborted
    classes: dict       # representative -> member faults
    targeted: int       # faults handed to the test generator
    backtracks: int     # conflicts, for the SAT engine

    def coverage(self):
        """(detected, total) over the uncollapsed fault list."""
        hit = sum(len(self.classes[r]) for r, s in self.status.items() if s == "detected")
        return hit, sum(len(m) for m in self.classes.values())

    def count(self, status):
        """Collapsed faults with this status."""
        return sum(s == status for s in self.status.values())


def filled(pattern, rng=None):
    """Give don't-care inputs a value: zero, or random if `rng` is given."""
    return {n: (rng.getrandbits(1) if rng else 0) if v is None else v for n, v in pattern.items()}


def _random_phase(circuit, simulator, classes, status, rng, limit):
    """Cheap coverage first: keep each random pattern that is first to detect something."""
    patterns = []
    for _ in range(0, limit, BATCH):
        batch = [{n: rng.getrandbits(1) for n in circuit.inputs} for _ in range(BATCH)]
        simulator.load(batch)
        useful = 0
        for fault in classes:
            if fault not in status:
                mask = simulator.detect(fault)
                if mask:
                    status[fault] = "detected"
                    useful |= mask & -mask
        if not useful:
            break
        patterns += [p for i, p in enumerate(batch) if useful >> i & 1]
    return patterns


def compact(simulator, patterns, detected_faults):
    """Reverse-order compaction: later patterns target hard faults and often
    cover what earlier ones were kept for."""
    if not patterns:
        return patterns
    simulator.load(patterns)
    masks = [simulator.detect(f) for f in detected_faults]
    keep = []
    for i in reversed(range(len(patterns))):
        if any(m >> i & 1 for m in masks):
            keep.append(patterns[i])
            masks = [m for m in masks if not m >> i & 1]
    return keep[::-1]


def run(circuit, engine="podem", backtrack_limit=1000, random_patterns=0, compaction=True, seed=1):
    classes = faults.equivalence_classes(circuit)
    preferred = faults.dominance_collapse(circuit, classes)
    chosen = set(preferred)
    rng = random.Random(seed)
    simulator = sim.FaultSimulator(circuit)
    status, targeted, backtracks = {}, 0, 0
    patterns = _random_phase(circuit, simulator, classes, status, rng, random_patterns)
    generate = ENGINES[engine](circuit)
    for fault in preferred + [r for r in classes if r not in chosen]:
        if fault in status:
            continue
        result = generate(fault, backtrack_limit)
        targeted += 1
        backtracks += result.backtracks
        status[fault] = result.status
        if result.status == "detected":
            pattern = filled(result.pattern, rng)
            patterns.append(pattern)
            simulator.load([pattern])
            if not simulator.detect(fault):
                raise AssertionError(f"generated test does not detect {fault}")
            for other in classes:           # fault dropping, including ones given up on
                if status.get(other, "aborted") == "aborted" and simulator.detect(other):
                    status[other] = "detected"
    if compaction:
        patterns = compact(simulator, patterns, [f for f, s in status.items() if s == "detected"])
    return Report(patterns, {r: status[r] for r in classes}, classes, targeted, backtracks)
