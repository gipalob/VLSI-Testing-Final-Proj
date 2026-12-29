A selection of the ISCAS-89 sequential benchmark circuits (Brglez, Bryan and
Kozminski, 1989), in `.bench` format, as distributed by TalTech:
<https://pld.ttu.ee/~maksim/benchmarks/iscas89/bench/>. They are third-party
academic benchmarks, included unchanged.

    python -m ATG_SSF scan benchmarks/iscas89/s298.bench --faults -o out/scan
    python -m ATG_SSF bist benchmarks/iscas89/s641.bench
    python -m ATG_SSF testpoints benchmarks/iscas89/s953.bench
