## How it works

Two identical small processors ("cores") share the chip's pins. Each holds its own
program of up to 256 instructions, 16 bits each. A protocol is a program, so new
protocols can be added after fabrication by loading a new one.

Each instruction takes one clock cycle, except `delay n` (n cycles) and `wait`
(until the pin matches). Each core has one 8-bit send register, one 8-bit receive
register, two loop counters and a delay timer.

| Instruction | Meaning |
|---|---|
| `stop` | stay here |
| `set p v` / `odset p v` | drive output p to v / open-drain pin p (4 or 5): 0 pulls low, 1 releases |
| `out p [msb]` / `odout p [msb]` | send the next bit of the send register to pin p |
| `in p [msb]` | shift input p into the receive register |
| `wait p v` / `waitout p v` | wait for input p / combined output p to equal v |
| `jmp label` / `jif p v label` | jump / jump if input p equals v |
| `jlost p label` | jump if output 0 is high but input p is low |
| `count n`, `loop label` | repeat a block n times (1 to 255, no nesting) |
| `count2 n`, `loop2 label` | a second counter, so one loop can sit inside another |
| `delay n` | take n cycles (1 to 4095) |
| `pull` / `pull other` | load the send register from `ui_in` / from the other core's receive register |
| `pull queue` | load the send register from the send queue; waits while it is empty |
| `push` | copy the receive register into the receive queue; dropped if the queue is full |
| `split` | read this core in half bytes, so outputs 0 to 3 keep running |
| `can n` | switch on the CAN block, `n` cycles per bit (core 1 only) |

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

Each core keeps its program in a 256 x 16 SRAM macro. SRAM has no reset, so
addresses beyond the last word of the latest load behave as `stop`. After reset
a core does nothing until it has been loaded.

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
| `swd_idcode.asm` | SWD: switch from JTAG to SWD and read the target ID register |
| `can_controller.asm` | CAN 2.0A/B node using the CAN block |
| `can_tx.asm`, `can_rx.asm` | simpler CAN send and listen-only receive, in software |

The comment at the top of each program gives its pins.

## Byte queues

Each core has a send queue and a receive queue of 16 bytes. While the cores run,
`uio[6]` selects the core.

- To queue a byte: keep `uio[7]` (read) low, put the byte on `ui_in` and pulse
  `uio[1]` (strobe).
- To read: raise `uio[7]`. `uo_out` shows the oldest queued byte. Pulse strobe to
  remove it and see the next one. With an empty queue it shows the receive register.

If the program has run `split`, a read leaves `uo_out[3:0]` to the programs.
`uo_out[7:4]` shows, in turn, the flags, the low half and the high half of the
byte. Each strobe moves on one step, and the third strobe removes the byte.
The flags, from bit 7 to bit 4, are: send queue full, send queue empty, receive
queue full, byte waiting. Lower read before changing `uio[6]`.

Without `split` there are no flags, and all eight outputs show the byte. Do not
queue more than 16 bytes ahead, or the extra bytes are dropped. Loading a program
empties both queues and turns `split` off.

## Reading a target ID over SWD

Connect output 0 to SWCLK and `uio[4]` to SWDIO with a pull-up, and share ground.
The target must use 3.3 V logic.

1. Load `swd_idcode.asm` into core 0.
2. Queue these 16 bytes: `FF` seven times, `9E`, `E7`, `FF` six times, `0F`.
3. Hold `A5` on `ui_in` and raise input 2.
4. Read 6 bytes: acknowledge, ID (lowest byte first), parity. The top three bits
   of the first byte are `001` for OK. `111` usually means no target answered.

The program runs once and does not check parity; the host does. Load it again (or
reset) before another attempt.

## CAN

Connect output 0 to TXD and `uio[3]` to RXD of a 3.3 V CAN transceiver.

### CAN block (recommended)

Load `programs/can_controller.asm` into core 1. The instruction `can n` switches on
a hardware controller with `n` clock cycles per bit (100 = 500 kbit/s).

A frame is 13 bytes: flags (bit 7 extended, bit 6 remote, bits 3..0 length code),
the identifier in 4 bytes (highest first), then 8 data bytes (pad with zeros).

- Send: queue the 13 bytes to core 0. Output 1 stays high until another node has
  acknowledged the frame. It is retried automatically. Wait for output 1 to go
  low before queueing the next frame: the queue holds only 16 bytes, and bytes
  that do not fit are lost, which shifts every later frame. There is no abort;
  loading a program clears a stuck frame.
- Receive: read 13 bytes from core 1 (split mode). The queue holds one frame; if
  it is not read before the next frame ends, the new one is dropped, although it
  has already been acknowledged.
- Status: output 2 = error passive, output 3 = bus off (recovers after 128 runs of
  11 idle bits), output 4 = a received frame was dropped (cleared by loading).

It handles standard, extended and remote frames, acknowledges, sends error and
overload frames, and resynchronises its bit timing. A broken RXD wire ends in bus
off instead of holding TXD low.

`can n` accepts 20 to 4095. Classic CAN tops out at 1 Mbit/s (`n` = 50). In
simulation, three controllers exchanged frames without errors with clocks up to
0.8 % fast or slow at `n` = 50 and 100.

Limits: no CAN FD, no acceptance filter, sample point fixed at 75 percent.
Differences from ISO 11898-1:

- a passive error flag lasts 6 bit times, not until 6 equal bits are seen
- a bus stuck dominant does not keep raising the error counters
- errors during a transmitter's own error frame count as receive errors
- a receiver does not count a failure to drive its ACK bit

It has not had a conformance test and has not run on hardware.

### Program versions

`can_tx.asm` and `can_rx.asm` still work without the CAN block, with the limits
written at the top of each file.

## External hardware

Depends on the program. I2C needs pull-up resistors on `uio[4]` and `uio[5]`. PS/2
and WS2812 devices run at 5 V, so they need level shifting.
