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
RX, READ = 8, 128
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


async def read_byte(dut):
    dut.uio_in.value = READ | RX
    await ClockCycles(dut.clk, 5)
    value = int(dut.uo_out.value)
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 5)
    return value


@cocotb.test()
async def test_uart_receive(dut):
    """Also checks a sender that is 2% fast or slow."""
    await start(dut)
    dut.uio_in.value = 0
    await load(dut, "uart_rx.asm")
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 50)

    for bit_time in (BIT, BIT - 9, BIT + 9):
        for byte in BYTES:
            for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
                dut.uio_in.value = RX if bit else 0
                await ClockCycles(dut.clk, bit_time)
            assert out(dut, 4) == 1, "no byte ready"
            got = await read_byte(dut)
            assert got == byte, f"sent {byte:#04x}, got {got:#04x}, bit time {bit_time}"


@cocotb.test()
async def test_spi_transfer(dut):
    """Send one byte and receive another at the same time."""
    await start(dut)
    await load(dut, "spi_transfer.asm")

    for byte, reply in zip(BYTES, (0x3C, 0xA5, 0xFF, 0x00, 0x81)):
        dut.ui_in.value = byte
        bits = [(reply >> i) & 1 for i in range(7, -1, -1)]
        sent, old_clock, index = [], 0, 0
        for _ in range(600):
            miso = RX if index < 8 and bits[index] else 0
            dut.uio_in.value = SEND | miso
            await FallingEdge(dut.clk)
            clock = out(dut, 1)
            if clock and not old_clock:
                sent.append(out(dut, 2))
            if old_clock and not clock:
                index += 1  # the device changes its bit when SCK falls
            old_clock = clock
        dut.uio_in.value = 0
        assert sent == [(byte >> i) & 1 for i in range(7, -1, -1)]
        dut.uio_in.value = READ
        await ClockCycles(dut.clk, 5)
        assert int(dut.uo_out.value) == reply
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 20)


SDA, SCL = 16, 32


async def i2c_device(dut, bytes_in, reply=None, stretch=0):
    """Pretend I2C device. Returns after the stop. Also checks bus timing."""
    device_low, hold, old_sda, old_scl = 0, 0, 1, 1
    bits, shift, started, sending, answers = 0, 0, False, False, []
    since_edge, send = 0, SEND
    for _ in range(40000):
        chip_low = int(dut.uio_oe.value)
        assert chip_low & ~(SDA | SCL) == 0, "drove a pin it should not"
        sda = 0 if (chip_low & SDA) or (device_low & SDA) else 1
        scl = 0 if (chip_low & SCL) or hold else 1
        dut.uio_in.value = send | (SDA if sda else 0) | (SCL if scl else 0)
        since_edge += 1
        if old_scl and scl and old_sda and not sda:
            started, bits = True, 0
        elif old_scl and scl and not old_sda and sda:
            return answers
        elif started and scl and not old_scl:
            assert since_edge >= 235, f"SCL low too short: {since_edge}"
            since_edge = 0
            bits += 1
            if bits <= 8:
                shift = ((shift << 1) | sda) & 0xFF
            elif sending:
                answers.append(sda)
        elif started and old_scl and not scl:
            assert since_edge >= 200, f"SCL high too short: {since_edge}"
            since_edge = 0
            if bits == 8 and not sending:
                bytes_in.append(shift)
                device_low = SDA  # acknowledge
                send = 0          # the user lets go of the send button
            elif bits == 9:
                device_low, bits = 0, 0
                if sending:           # our byte is done: stop talking
                    sending, started = False, False
                elif reply is not None:
                    sending = True
                else:
                    send = SEND   # press again for the next byte
                    if bytes_in:
                        dut.ui_in.value = 0xC5
            if sending and bits < 8:
                device_low = 0 if (reply >> (7 - bits)) & 1 else SDA
            elif sending and bits == 8:
                device_low = 0
            hold = stretch
        if hold and (chip_low & SCL) == 0:
            hold -= 1             # device holds SCL low after the chip lets go
        old_sda, old_scl = sda, scl
        await FallingEdge(dut.clk)
    raise AssertionError("no stop seen")


async def shown_byte(dut):
    dut.uio_in.value = READ | SDA | SCL
    await ClockCycles(dut.clk, 5)
    value = int(dut.uo_out.value)
    dut.uio_in.value = SDA | SCL
    return value


@cocotb.test()
async def test_i2c_write(dut):
    await start(dut)
    await load(dut, "i2c_write.asm")
    dut.uio_in.value = SDA | SCL
    await ClockCycles(dut.clk, 10)
    dut.ui_in.value = 0xA0
    received = []
    await i2c_device(dut, received, stretch=300)
    assert received == [0xA0, 0xC5], received
    assert await shown_byte(dut) & 3 == 0, "answers not seen"


@cocotb.test()
async def test_i2c_read(dut):
    await start(dut)
    await load(dut, "i2c_read.asm")
    dut.uio_in.value = SDA | SCL
    await ClockCycles(dut.clk, 10)
    dut.ui_in.value = 0xA1
    received = []
    answers = await i2c_device(dut, received, reply=0x5A)
    assert received == [0xA1], received
    assert answers[:1] == [1], "should end with no-acknowledge"
    assert await shown_byte(dut) == 0x5A
