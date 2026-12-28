## How it works

This project is a programmable protocol emulator, currently in development.
The goal is a small chip that can be reprogrammed to support protocols
such as UART, SPI and I2C. The current circuit is a placeholder from the
Tiny Tapeout template: uo_out is the 8-bit sum of ui_in and uio_in.

## How to test

Apply a clock and reset the design. Set values on ui_in and uio_in, and
check that uo_out equals their 8-bit sum. For example, 20 and 30 give 50.

## External hardware

None for the current placeholder circuit.
