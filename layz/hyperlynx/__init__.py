"""Run HyperLynx (Siemens, licensed) headless from layz: the targets of a flow (`layz --design`).

HyperLynx ships its own Python (``Scripting/bin/pythonHL``, 3.11) with a ``hyperlynx`` module
that drives BoardSim without its GUI. layz (its own venv) prepares everything around it and
runs small scripts (``runner/``) with that Python:

    setup.py     find the install, build a writable overlay of it, the environment
    run.py       the API a flow's targets call (layz.flow): copy the board into a run folder,
                 write job.json, run a runner, collect its CSVs
    analysis.py  the results against limits
    runner/      the scripts HyperLynx's Python runs (stdlib + hyperlynx only)
    plots.py     plots of a run folder: figure specs, written through layz.figures
"""
