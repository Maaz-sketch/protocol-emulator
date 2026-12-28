# SPDX-License-Identifier: Apache-2.0

import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from asm import assemble  # noqa: E402

BIT = 434  # clock cycles per UART bit
LOAD, STROBE, SEND = 1, 2, 4
BYTES = (0x41, 0x43, 0x00, 0xFF, 0x55)


def out(dut, pin):
    return (int(dut.uo_out.value) >> pin) & 1


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())  # 50 MHz
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)


async def load(dut, name):
    with open(os.path.join(ROOT, "programs", name)) as source:
        words = assemble(source.read())
    dut.uio_in.value = LOAD
    await ClockCycles(dut.clk, 5)
    for word in words:
        for byte in (word >> 8, word & 0xFF):
            dut.ui_in.value = byte
            dut.uio_in.value = LOAD | STROBE
            await ClockCycles(dut.clk, 5)
            dut.uio_in.value = LOAD
            await ClockCycles(dut.clk, 5)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 20)


@cocotb.test()
async def test_uart_program(dut):
    await start(dut)
    await load(dut, "uart_tx.asm")

    for byte in BYTES:
        dut.ui_in.value = byte
        dut.uio_in.value = SEND
        for _ in range(20):
            await FallingEdge(dut.clk)
            if out(dut, 0) == 0:
                break
        dut.uio_in.value = 0
        expected = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
        for number, bit in enumerate(expected):
            for cycle in range(BIT):
                assert out(dut, 0) == bit, f"byte {byte:#04x} bit {number} cycle {cycle}"
                await FallingEdge(dut.clk)
        await ClockCycles(dut.clk, 20)


@cocotb.test()
async def test_spi_program(dut):
    """Same chip, different program."""
    await start(dut)
    await load(dut, "spi_tx.asm")

    for byte in BYTES:
        dut.ui_in.value = byte
        dut.uio_in.value = SEND
        received, old_clock = [], 0
        for _ in range(600):
            await FallingEdge(dut.clk)
            clock = out(dut, 1)
            if clock and not old_clock:
                assert out(dut, 3) == 0, "device not selected"
                received.append(out(dut, 2))
            old_clock = clock
        dut.uio_in.value = 0
        assert received == [(byte >> i) & 1 for i in range(7, -1, -1)]
        assert out(dut, 3) == 1
        await ClockCycles(dut.clk, 20)
