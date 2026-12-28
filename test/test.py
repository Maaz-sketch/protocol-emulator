# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

BIT = 434  # clock cycles per UART bit


def tx(dut):
    return int(dut.uo_out.value) & 1


def busy(dut):
    return (int(dut.uo_out.value) >> 1) & 1


async def send_and_check(dut, byte):
    dut.ui_in.value = byte
    dut.uio_in.value = 1
    for _ in range(10):  # wait for the start bit
        await FallingEdge(dut.clk)
        if tx(dut) == 0:
            break
    assert tx(dut) == 0, "no start bit"
    dut.uio_in.value = 0

    # start bit, 8 data bits (smallest first), stop bit
    expected = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    for number, bit in enumerate(expected):
        for cycle in range(BIT):  # the bit must hold for its whole time
            assert tx(dut) == bit, f"byte {byte:#04x}, bit {number}, cycle {cycle}"
            assert busy(dut) == 1
            await FallingEdge(dut.clk)

    assert tx(dut) == 1
    assert busy(dut) == 0


@cocotb.test()
async def test_uart_tx(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())  # 50 MHz

    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)
    assert tx(dut) == 1, "line should rest high"

    for byte in (0x41, 0x43, 0x00, 0xFF, 0x55):
        await send_and_check(dut, byte)
        await ClockCycles(dut.clk, 20)
