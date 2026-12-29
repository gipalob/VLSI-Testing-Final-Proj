"""The interactive menu from the course assignment."""
import argparse

from . import faults

ITEMS = {"0": "Read the input net-list", "1": "Perform fault collapsing",
         "2": "List fault classes", "3": "Simulate",
         "4": "Generate tests (D-Algorithm)",
         "5": "Generate tests (PODEM)", "6": "Generate tests (Boolean satisfiability)", "7": "Exit", "8": "Draw the circuit"}


class Menu:
    def __init__(self, circuit):
        self.circuit = circuit
        self.classes = None

    def run(self):
        try:
            while True:
                print("\nMain Menu:")
                for key, label in ITEMS.items():
                    print(f"[{key}]: {label}")
                choice = input("Selection: ").strip()
                if choice == "7":
                    return
                self.choose(choice)
        except (EOFError, KeyboardInterrupt):
            print()

    def choose(self, choice):
        from . import cli
        if choice == "0":
            cli.show_info(self.circuit)
        elif choice == "1":
            self.classes = faults.equivalence_classes(self.circuit)
            print(f"{len(faults.all_faults(self.circuit))} faults collapsed to {len(self.classes)} classes")
        elif choice == "8":
            try:
                cli.draw(self.circuit)
            except SystemExit as missing:
                print(missing)
        elif choice in ("2", "3", "4", "5", "6") and self.classes is None:
            print("Perform fault collapsing first (option 1).")
        elif choice == "2":
            cli.show_faults(self.circuit)
        elif choice == "3":
            self.simulate()
        elif choice in ("4", "5", "6"):
            engine = {"4": "dalg", "5": "podem", "6": "sat"}[choice]
            try:
                cli.show_atpg(self.circuit, argparse.Namespace(engine=engine))
            except SystemExit as missing:
                print(missing)
        else:
            print(f"Invalid selection: {choice}")

    def simulate(self):
        every = faults.all_faults(self.circuit)
        for i, fault in enumerate(every):
            print(f"  {i:>3}  {fault}")
        picked = input("Fault number to inject (blank for none): ").strip()
        fault = every[int(picked)] if picked.isdigit() and int(picked) < len(every) else None
        words = {}
        for net in self.circuit.inputs:
            bit = ""
            while bit not in ("0", "1"):
                bit = input(f"  {net}: ").strip()
            words[net] = int(bit)
        from . import cli
        cli.print_values(self.circuit, words, fault)
