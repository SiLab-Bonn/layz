* High-impedance CMOS input: 10 kohm and 2 pF to ground (no termination).
* Ports as HyperLynx wires a SPICE receiver: Vin the pin, Vcc unused, Gnd.
.SUBCKT hiz Vin Vcc Gnd
Rin  Vin Gnd 10k
Cin  Vin Gnd 2p
RPWR Vcc Gnd 100k
.ENDS
