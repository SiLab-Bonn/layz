* CMOS output at 3.3 V: 0 to 3.3 V open circuit, 50 ohm output resistance, 300 ps edges (10-90 %).
* Into a 50 ohm termination the receiver sees half: 0 to 1.65 V.
* Ports as HyperLynx wires a SPICE driver: Vin its stimulus (0-5 V, "Stimulus" or "Inverted
* Stimulus"), Vout the pin, Vcc unused, Gnd.
.SUBCKT cmos_3v3 Vin Vout Vcc Gnd
* the stimulus, sensed without load, then one pole for the edge: 10-90 % in 2.2 RC = 300 ps
Ein   n1   Gnd  Vin  Gnd  1
Redge n1   n2   1k
Cedge n2   Gnd  0.136p
* scaled to the rail (3.3 V / 5 V) behind the output resistance
Eout  n3   Gnd  n2   Gnd  0.66
Rout  n3   Vout 50
RPWR  Vcc  Gnd  10k
.ENDS
