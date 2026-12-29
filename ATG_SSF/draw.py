"""Optional circuit drawing. Needs: pip install networkx matplotlib"""

COLORS = {"AND": "red", "NAND": "coral", "OR": "lightblue", "NOR": "cornflowerblue",
          "XOR": "pink", "XNOR": "plum", "NOT": "gold", "BUF": "khaki"}


def draw(circuit, path=None):
    """Draw the circuit left to right by level; save to `path` or open a window."""
    try:
        import matplotlib
        if path:
            matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import networkx as nx
    except ImportError as error:
        raise SystemExit(f"drawing needs networkx and matplotlib ({error})")

    level, height, position = {}, {}, {}
    for row, net in enumerate(circuit.inputs):
        level[net], height[net] = 0, row
    for name, gate in circuit.gates.items():
        level[name] = 1 + max(level[n] for n in gate.inputs)
        height[name] = sum(height[n] for n in gate.inputs) / len(gate.inputs)
        while (level[name], height[name]) in position.values():
            height[name] += 0.5
        position[name] = (level[name], height[name])
    position.update({n: (0, height[n]) for n in circuit.inputs})

    graph = nx.DiGraph((n, g.output) for g in circuit.gates.values() for n in g.inputs)
    colors = [COLORS[circuit.gates[n].type] if n in circuit.gates else "lightgreen" for n in graph]
    plt.figure(figsize=(10, 6))
    nx.draw(graph, position, node_color=colors, node_size=1000, with_labels=True, arrows=True)
    if path:
        plt.savefig(path, dpi=120)
    else:
        plt.show()
