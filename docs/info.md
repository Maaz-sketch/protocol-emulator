## How it works

This is the first milestone of a programmable protocol emulator: a UART
transmitter. It sends one byte as a start bit, 8 data bits (smallest first)
and a stop bit. At a 50 MHz clock each bit lasts 434 cycles (115200 baud).
It is fixed logic for now and is not yet programmable.

## How to test

Run the clock at 50 MHz and reset the design. Put a byte on ui_in, then raise
uio_in[0] (send). The byte appears on uo_out[0] (TX). uo_out[1] (busy) stays
high while it is being sent. Lower send before sending the next byte.

## External hardware

A USB to UART adapter, to read TX on a computer.
