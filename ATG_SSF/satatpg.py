"""Test generation by Boolean satisfiability (needs: pip install python-sat).

A test for a fault is a satisfying assignment of a miter: the good circuit and
the faulty fanout cone share inputs, and some output must differ. If there is no
assignment, the fault is redundant. A "D-chain" (a difference on a net must
continue to one of its successors) is added to help the solver.
"""
from .dalg import Result
from .netlist import GATES


def _clauses(solver, fresh, kind, out, ins):
    control, invert = GATES[kind]
    y = -out if invert else out                      # literal for the uninverted function
    if control == 0:
        for x in ins:
            solver.add_clause([-y, x])
        solver.add_clause([y, *(-x for x in ins)])
    elif control == 1:
        for x in ins:
            solver.add_clause([y, -x])
        solver.add_clause([-y, *ins])
    elif len(ins) == 1:                              # BUF, NOT
        solver.add_clause([-y, ins[0]])
        solver.add_clause([y, -ins[0]])
    else:                                            # XOR chain
        total = ins[0]
        for i, x in enumerate(ins[1:], 1):
            z = y if i == len(ins) - 1 else fresh()
            for clause in ([-z, total, x], [-z, -total, -x], [z, -total, x], [z, total, -x]):
                solver.add_clause(clause)
            total = z


class SatAtpg:
    def __init__(self, circuit, solver="cadical153"):
        from pysat.solvers import Solver
        self.circuit, self.solver_name, self.Solver = circuit, solver, Solver
        self.order = {net: i for i, net in enumerate(circuit.nets)}

    def generate(self, fault, backtrack_limit=100_000):
        circuit = self.circuit
        cone, roots = set(), [fault.gate or fault.net]
        while roots:
            net = roots.pop()
            if net not in cone:
                cone.add(net)
                roots += [g for g, _ in circuit.sinks[net]]
        outputs = [n for n in circuit.outputs if n in cone]
        if not outputs:
            return Result("redundant", None, 0)
        support, roots = set(), outputs + [fault.net]      # everything the outputs depend on
        while roots:
            net = roots.pop()
            if net not in support:
                support.add(net)
                if net in circuit.gates:
                    roots += circuit.gates[net].inputs

        count = [0]

        def fresh():
            count[0] += 1
            return count[0]

        good = {n: fresh() for n in support}
        bad = {n: fresh() for n in cone if n in support}
        with self.Solver(name=self.solver_name) as solver:
            stuck = fresh()
            solver.add_clause([stuck if fault.value else -stuck])
            stem = fault.net if fault.gate is None else None
            for net in sorted(support, key=self.order.get):
                if net in circuit.gates:
                    gate = circuit.gates[net]
                    _clauses(solver, fresh, gate.type, good[net], [good[n] for n in gate.inputs])
                    if net in bad and net != stem:
                        ins = [bad.get(n, good[n]) for n in gate.inputs]
                        if net == fault.gate:
                            ins[fault.pin] = stuck
                        _clauses(solver, fresh, gate.type, bad[net], ins)
            if stem is not None:
                solver.add_clause([bad[stem] if fault.value else -bad[stem]])
            solver.add_clause([-good[fault.net] if fault.value else good[fault.net]])

            differs = {n: fresh() for n in bad}
            for net, d in differs.items():
                solver.add_clause([-d, good[net], bad[net]])
                solver.add_clause([-d, -good[net], -bad[net]])
                if net not in circuit.outputs:
                    solver.add_clause([-d, *(differs[g] for g, _ in circuit.sinks[net] if g in differs)])
            solver.add_clause([differs[fault.gate or fault.net]])
            solver.add_clause([differs[n] for n in outputs if n in differs])

            solver.conf_budget(backtrack_limit)
            answer = solver.solve_limited()
            conflicts = solver.accum_stats().get("conflicts", 0)
            if answer is None:
                return Result("aborted", None, conflicts)
            if not answer:
                return Result("redundant", None, conflicts)
            model = solver.get_model()
            pattern = {n: int(model[good[n] - 1] > 0) if n in good else None for n in circuit.inputs}
            return Result("detected", pattern, conflicts)


def engine(circuit):
    return SatAtpg(circuit).generate


def generate(circuit, fault, backtrack_limit=100_000):
    return SatAtpg(circuit).generate(fault, backtrack_limit)
