![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Protocol Emulator

A programmable protocol emulator ASIC for Jane Street's competition, built with
Tiny Tapeout on the IHP CMOS5L process.

**Status:** project setup. The circuit is still the template's 8-bit adder.

## Goals

- UART, SPI and I2C, loaded as programs after fabrication

## Files

- `src/project.v`: the chip design
- `test/`: cocotb tests
- `docs/info.md`: datasheet text

## Credits

Based on the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template)
(Apache 2.0). Setup was done with help from Claude, an AI assistant by Anthropic.
