## How it works

A tiny processor built for pin control. It holds a program of up to 32
instructions (16 bits each): set, out, wait, delay, count, loop, jmp, pull
and stop. Changing the program changes the protocol. Example programs for
UART transmit and SPI transmit are in the programs folder. It cannot receive
data yet.

## How to test

Run the clock at 50 MHz and reset. Assemble a program with
`python3 tools/asm.py programs/uart_tx.asm`. Raise uio_in[0] (load), then for
each instruction put the high byte and then the low byte on ui_in, pulsing
uio_in[1] (strobe) for each, holding each level for at least 5 clock cycles.
Lower load to run. Put a data byte on ui_in and raise uio_in[2] to send it.

## External hardware

A USB to UART adapter or a logic analyser to view the outputs.
