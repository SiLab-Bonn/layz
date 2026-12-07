"""layz: layout tools for SiLab FR4 PCBs, RDL chips and flex PCBs."""

from pathlib import Path

__version__ = "0.2.0"

# the clone layz runs from: a flow names a file it ships (tech/, designs/) from here, wherever the
# clone lies (REPO / "tech" / "bonnrdl" / "pdk.yml")
REPO = Path(__file__).resolve().parents[1]
