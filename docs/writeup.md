# Protocol emulator: design write-up

## Idea

Two very small processors instead of one larger one. A protocol emulator often has
two jobs with independent timing: receiving while sending, or translating between
two buses. With one program these must be interleaved by hand, instruction by
instruction. With two cores each job is written as a simple program.

The cores cooperate in two cheap ways:

- `waitout` lets one core wait on a pin the other drives (a "byte ready" flag).
- `pull other` takes the byte the other core received.

Together these make a UART to SPI bridge that runs with no host after loading.

## Compared with the RP2040 PIO

PIO has two blocks of four state machines, and each block shares 32 instructions.
This design has two cores with 64 private instructions each. PIO is far more capable
per instruction (side-set, automatic FIFO transfer, clock dividers). This design
trades that for a small instruction set that is easy to read and to model.

## Added without changing the hardware

SPI modes 1 to 3, I2C at 400 kHz and a JTAG register reader were written after the
RTL was finished, as programs only. The JTAG reader uses both cores: one drives the test
port and the other reports over UART.

## Timing

Every instruction is one cycle, so timing is counted directly from the program.
At 50 MHz one cycle is 20 ns. Inputs are delayed two cycles by the synchroniser.

## Verification

- cocotb tests run real protocol programs against test benches playing the other
  device, including a missing I2C device and reset in the middle of a byte.
- I2C writes run with and without clock stretching. Stretching alone would hide
  an SCL low time that is too short.
- Every UART byte value is sent and received (RTL only, too slow on gates).
- A cycle-accurate reference model (`test/model.py`) is compared with the chip
  while both cores run random programs with random pin inputs: 300 programs per run on RTL (also repeated with 16 other seeds),
  5 per run on gates (also repeated with 19 seeds), 400 cycles each.
- Gate-level simulation on a locally synthesised netlist: all tests except the two
  every-byte sweeps. The flip-flop models from the current IHP PDK need their
  `delayed_*` signals wired to the inputs to simulate in Icarus 12; this was done
  in a local copy of the models.

Limits of this verification: the reference model was written alongside the design,
so both can share a wrong assumption. Loading and strobing are not randomised in the
model test. There are no formal proofs and no FPGA test. One early gate-level run of
the random test failed once; the cause was not captured and later runs passed.

## Size

Yosys synthesis for sg13cmos5l: 7,234 cells, 2,201 flip-flops, about 0.175 mm2,
before clock tree and routing. Most flip-flops are instruction memory.

## Limitations

- No USB or 10 Mbit Ethernet.
- One send and one receive byte per core; no FIFOs.
- One loop counter, so loops cannot be nested.
- Instruction memory is flip-flops, not SRAM.
- Reading a received byte puts it on `uo_out` in place of the program outputs, so
  the attached device sees those pins change. Where that matters (JTAG), the second
  core forwards the bytes over UART and read mode is not used.
- JTAG only reads a data register (IDCODE after reset). No SWD or CAN programs.

## Use of AI

The RTL, assembler, example programs, tests, reference model and this documentation
were written with Claude (Anthropic), across several chat sessions.
