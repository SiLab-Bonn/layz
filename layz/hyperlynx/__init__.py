"""HyperLynx's results, read from the files its GUI saves: layz makes the board (layz.gds2hyp), the
GUI simulates it, and a flow's steps (layz.flow) check and plot what it wrote.

    files.py     readers: the .bud (VRMs, sinks, models, stackup), a DC drop batch (report.txt,
                 DCDrop_<net>.txt, PowerScope's .tps maps), Touchstone exports, oscilloscope CSVs
    analysis.py  the results against limits, as tables
    plots.py     the results as figure specs, written through layz.figures
    copper.py    a .hyp's copper per net and layer (the connectivity check)
"""
