## How it works

A tiny processor built for pin control. It holds a program of up to 64
instructions (16 bits each): set, out, wait, delay, count, loop, jmp, pull,
in and stop. Changing the program changes the protocol. Example programs for
UART transmit, UART receive, SPI and I2C (write and read one byte) are in the
programs folder. For I2C, uio[4] is SDA and uio[5] is SCL; both need pull-up
resistors. After an I2C write, bits 0 and 1 of the received byte are 0 if the
device acknowledged.

## How to test

Run the clock at 50 MHz and reset. Assemble a program with
`python3 tools/asm.py programs/uart_tx.asm`. Raise uio_in[0] (load), then for
each instruction put the high byte and then the low byte on ui_in, pulsing
uio_in[1] (strobe) for each, holding each level for at least 5 clock cycles.
Lower load to run. Put a data byte on ui_in and raise uio_in[2] to send it. Received data comes in
on uio_in[3]. Raise uio_in[7] (read) to show the received byte on uo_out.

## External hardware

A USB to UART adapter or a logic analyser to view the outputs.
