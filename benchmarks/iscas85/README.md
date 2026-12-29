The ISCAS-85 combinational benchmark circuits (Brglez and Fujiwara, 1985), in
`.bench` format, as distributed by TalTech: <https://pld.ttu.ee/~maksim/benchmarks/iscas85/bench/>.
They are third-party academic benchmarks, included unchanged.

Compare the engines on them (the SAT engine needs `pip install python-sat`):

    python -m ATG_SSF bench benchmarks/iscas85/*.bench
