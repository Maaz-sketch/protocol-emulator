![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Protocol Emulator

A programmable protocol emulator ASIC for Jane Street's competition, built with
Tiny Tapeout on the IHP CMOS5L process.

Two small processors share the pins, each running its own 256-instruction program.
UART, SPI (modes 0 to 3), I2C (100 and 400 kHz), JTAG register read, SWD ID read, CAN 2.0A/B (hardware block), WS2812, PS/2 receive and a UART to SPI bridge are programs, loaded
after fabrication.

- [How it works, instruction set and how to test](docs/info.md)
- [Design write-up: architecture, verification, limitations](docs/writeup.md)

## Files

- `src/project.v`: the chip design
- `test/`: cocotb tests and reference model (`cd test && make`)
- `tools/asm.py`: assembler
- `programs/`: example protocol programs

## Credits

Based on the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template)
(Apache 2.0). Designed with help from Claude, an AI assistant by Anthropic.
