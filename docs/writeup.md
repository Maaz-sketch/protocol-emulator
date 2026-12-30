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
This design has two cores with 256 private instructions each. PIO is far more capable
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
- Gate-level simulation on a locally synthesised netlist, with IHP's SRAM model:
  14 selected tests, including the SRAM tests and the random model comparison. The flip-flop models from the current IHP PDK need their
  `delayed_*` signals wired to the inputs to simulate in Icarus 12; this was done
  in a local copy of the models.

Limits of this verification: the reference model was written alongside the design,
so both can share a wrong assumption. Loading and strobing are not randomised in the
model test. There are no formal proofs and no FPGA test. One early gate-level run of
the random test failed once; the cause was not captured and later runs passed.

The later queue, split-read and SWD changes were also checked with a small
simulator written for this project (`tools/pysim`), which covers only the Verilog
used here. It is not a substitute for the Icarus and gate-level runs.

## Instruction memory

Each core has its own `RM_IHPSG13_1P_256x16` SRAM macro. The SRAM reads on the
clock edge, so the core gives it the address of the next instruction, worked out
from the current one. Every instruction, jumps included, still takes one cycle.
SRAM has no reset, so a length register makes unloaded addresses read as STOP.
`jmp` and `jlost` have their own opcode to make room for 8-bit targets.

Compared with flip-flop memory, after synthesis onto typical-corner cells:

| | Flip-flop memory | SRAM |
|---|---|---|
| Instructions per core | 64 | 256 |
| Flip-flops | 3,209 | 1,189 |
| Standard cell area | 268,500 um2 | 115,300 um2 |
| SRAM macro area | none | 56,300 um2 |

The path from SRAM output through the core to the SRAM address is estimated at
13 ns at the slow corner, without wire or clock delays. The clock period is 20 ns.
Macro placement and power follow Tiny Tapeout's `ttihp-cmos5l-sram-example`,
which says it is not yet proven in silicon.

## CAN block

A protocol this demanding does not fit the two cores, so CAN has its own state
machine that shares the queues. Checks beyond `test/test.py` are in `tools/canbus`:

- three copies of the block on one bus, with clock mismatch, loop delay and noise
- frames exchanged both ways with the OpenCores SJA1000-compatible controller

These found faults that the directed tests had missed. The worst: a start bit
arriving on the sample clock was counted twice, and a broken RXD wire left TXD
dominant for ever. Both now have tests.

Synthesis onto `sg13cmos5l` cells (no placement or routing): 287,800 um2, against
238,500 um2 without the block. The longest path is 3.1 ns at the slow corner
without wire load, and it is in a processor core, not in the CAN block.

## Size, timing and checks

This version has not been placed and routed. Area, utilisation, timing, DRC, LVS
and precheck results must come from the GitHub `gds` workflow.

## Limitations

- No USB or 10 Mbit Ethernet.
- Queue flags can only be read after the program has run `split`.
- Two loop counters, so loops nest only two deep.
- Reading a received byte takes over `uo_out[7:4]` even in split mode. Without
  `split` it takes over all eight outputs.
- JTAG only reads a data register (IDCODE after reset). SWD only reads the target ID
  register (no memory access, no retry). The CAN block has no
  CAN FD or acceptance filter, buffers one long frame, and is not conformance
  tested.

## Use of AI

The RTL, assembler, example programs, tests, reference model and this documentation
were written with Claude (Anthropic), across several chat sessions.
