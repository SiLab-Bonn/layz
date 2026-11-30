* 50 ohm termination to ground with 5 pF of input capacitance (as Andreas' fast_rcv_50.sp).
* Ports as HyperLynx wires a SPICE receiver: Vin the pin, Vcc unused, Gnd.
.SUBCKT term_50 Vin Vcc Gnd
Rin  Vin Gnd 50
Cin  Vin Gnd 5p
RPWR Vcc Gnd 100k
.ENDS
