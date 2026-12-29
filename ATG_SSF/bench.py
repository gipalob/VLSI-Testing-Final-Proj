"""Run engines over several circuits and print a comparison table."""
import time
from concurrent.futures import ProcessPoolExecutor

from . import atpg
from .netlist import load


def measure(job):
    path, engine, limit, patterns = job
    circuit = load(path)
    start = time.time()
    report = atpg.run(circuit, engine, limit, patterns)
    seconds = time.time() - start
    hit, total = report.coverage()
    return {"circuit": path.rsplit("/", 1)[-1].split(".")[0], "engine": engine, "gates": len(circuit.gates),
            "faults": len(report.classes), "redundant": report.count("redundant"),
            "aborted": report.count("aborted"), "coverage": 100 * hit / total,
            "patterns": len(report.patterns), "targeted": report.targeted,
            "backtracks": report.backtracks, "seconds": seconds}


HEADER = ("| Circuit | Engine | Gates | Faults | Redundant | Aborted | Coverage | Patterns | Backtracks | Seconds |\n"
          "|---|---|---|---|---|---|---|---|---|---|")


def row(r):
    return ("| {circuit} | {engine} | {gates} | {faults} | {redundant} | {aborted} | {coverage:.2f}% | "
            "{patterns} | {backtracks} | {seconds:.1f} |").format(**r)


def run(paths, engines, limit=1000, patterns=1024, jobs=None):
    work = [(str(p), e, limit, patterns) for p in paths for e in engines]
    print(HEADER, flush=True)
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for result in pool.map(measure, work):
            print(row(result), flush=True)
