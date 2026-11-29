"""Tables, layout drawings, listings and the report page every flow writes, on the figures of
``flow/plot``: ``page`` (a report: its steps, each with tables at the left and drawings at the
right, as one HTML page and as Markdown), ``table``, ``layout`` (a layout from above and as solids,
SVG), ``code`` (a netlist's colouring) and ``pick`` (a row or a line lights its part of a drawing, by
CSS alone).

These files and ``flow/plot``'s import each other and nothing else of the flow, so another project
copies the two folders; ``instance.py`` is the flow's own use of them (an instance's report).
"""
