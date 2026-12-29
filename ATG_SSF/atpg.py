"""Test generation for a whole circuit: collapse, generate, drop, verify."""
from typing import NamedTuple

from . import dalg, faults, sim


class Report(NamedTuple):
    patterns: list      # list of {input: 0/1/None}
    status: dict        # equivalence representative -> detected/redundant/aborted
    classes: dict       # representative -> member faults
    targeted: int       # faults handed to the test generator
    backtracks: int

    def coverage(self):
        """(detected, total) over the uncollapsed fault list."""
        hit = sum(len(self.classes[r]) for r, s in self.status.items() if s == "detected")
        return hit, sum(len(m) for m in self.classes.values())


def filled(pattern):
    return {net: value or 0 for net, value in pattern.items()}


def run(circuit, engine=dalg.generate, backtrack_limit=100_000):
    classes = faults.equivalence_classes(circuit)
    preferred = faults.dominance_collapse(circuit, classes)
    rest = [r for r in classes if r not in set(preferred)]
    status, patterns, targeted, backtracks = {}, [], 0, 0
    for fault in preferred + rest:
        if fault in status:
            continue
        result = engine(circuit, fault, backtrack_limit)
        targeted += 1
        backtracks += result.backtracks
        status[fault] = result.status
        if result.status == "detected":
            patterns.append(result.pattern)
            pending = [r for r in classes if r not in status or status[r] == "aborted"]
            for other, mask in sim.detected(circuit, [filled(result.pattern)], [fault, *pending]).items():
                if mask:
                    status[other] = "detected"
                elif other == fault:
                    raise AssertionError(f"generated test does not detect {fault}")
    return Report(patterns, {r: status[r] for r in classes}, classes, targeted, backtracks)
