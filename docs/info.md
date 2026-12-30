## How it works

Two identical small processors ("cores") share the chip's pins. Each holds its own
program of up to 64 instructions, 16 bits each. A protocol is a program, so new
protocols can be added after fabrication by loading a new one.

Each instruction takes one clock cycle, except `delay n` (n cycles) and `wait`
(until the pin matches). Each core has one 8-bit send register, one 8-bit receive
register, a loop counter and a delay timer.

| Instruction | Meaning |
|---|---|
| `stop` | stay here |
| `set p v` / `odset p v` | drive output p to v / open-drain pin p (4 or 5): 0 pulls low, 1 releases |
| `out p [msb]` / `odout p [msb]` | send the next bit of the send register to pin p |
| `in p [msb]` | shift input p into the receive register |
| `wait p v` / `waitout p v` | wait for input p / combined output p to equal v |
| `jmp label` / `jif p v label` | jump / jump if input p equals v |
| `count n`, `loop label` | repeat a block n times (1 to 255, no nesting) |
| `delay n` | take n cycles (1 to 4095) |
| `pull` / `pull other` | load the send register from `ui_in` / from the other core's receive register |

Outputs of the two cores are combined with AND, so lines rest high and an unused
core does not disturb them. `uio[4]` and `uio[5]` are open-drain and are low if
either core pulls them low. All `uio` inputs pass through two flip-flops.

## How to test

Run the clock at 50 MHz and reset.

1. Assemble: `python3 tools/asm.py programs/uart_tx.asm` prints one hex word per line.
2. Raise `uio[0]` (load). `uio[6]` selects core 0 or core 1.
3. For each word, put the high byte on `ui_in` and pulse `uio[1]` (strobe), then the
   low byte and pulse again. Hold each level for at least 4 clock cycles.
4. Lower load. Both cores start at instruction 0.

Loading starts at address 0 and does not erase later words, so reset first if the
new program is shorter. Raise `uio[7]` (read) to show the received byte of the core
chosen by `uio[6]` on `uo_out`; program outputs are hidden while read is high.

| Program | What it does |
|---|---|
| `uart_tx.asm`, `uart_rx.asm` | UART, 115200 baud |
| `spi_tx.asm`, `spi_transfer.asm` | SPI controller, mode 0, 1 MHz |
| `spi_mode1.asm`, `spi_mode2.asm`, `spi_mode3.asm` | SPI controller, modes 1 to 3 |
| `jtag_idcode.asm` + `jtag_uart.asm` | core 0 reads a JTAG data register, core 1 sends it over UART |
| `i2c_write.asm`, `i2c_read.asm` | I2C controller, one byte, 100 kHz |
| `i2c_write_400k.asm`, `i2c_read_400k.asm` | the same at 400 kHz (fast mode) |
| `bridge_spi.asm` | with `uart_rx.asm` on core 1: UART to SPI bridge |
| `ws2812.asm` | WS2812 LED data |
| `ps2_rx.asm` | PS/2 keyboard receive (parity not checked) |

The comment at the top of each program gives its pins.

## External hardware

Depends on the program. I2C needs pull-up resistors on `uio[4]` and `uio[5]`. PS/2
and WS2812 devices run at 5 V, so they need level shifting.
