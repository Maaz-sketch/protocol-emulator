# SPDX-License-Identifier: Apache-2.0

import os
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from asm import assemble  # noqa: E402
from model import Chip  # noqa: E402

BIT = 434  # clock cycles per UART bit
LOAD, STROBE, SEND = 1, 2, 4
RX, READ = 8, 128
SEL = 64  # which core to load or read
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


async def load(dut, name, core=0):
    with open(os.path.join(ROOT, "programs", name)) as source:
        words = assemble(source.read())
    sel = SEL if core else 0
    dut.uio_in.value = LOAD | sel
    await ClockCycles(dut.clk, 5)
    for word in words:
        for byte in (word >> 8, word & 0xFF):
            dut.ui_in.value = byte
            dut.uio_in.value = LOAD | STROBE | sel
            await ClockCycles(dut.clk, 5)
            dut.uio_in.value = LOAD | sel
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


async def i2c_device(dut, bytes_in, reply=None, stretch=0, fast=False):
    """Pretend I2C device. Returns after the stop. Also checks bus timing."""
    device_low, hold, old_sda, old_scl = 0, 0, 1, 1
    bits, shift, started, sending, answers = 0, 0, False, False, []
    since_edge, send = 0, SEND
    # shortest allowed times in 20 ns cycles; fast mode limits are from the I2C spec
    min_low, min_high = (65, 30) if fast else (235, 200)
    min_start_stop = 30 if fast else 200
    cycle, started_at, rose_at = 0, None, None
    for _ in range(40000):
        chip_low = int(dut.uio_oe.value)
        assert chip_low & ~(SDA | SCL) == 0, "drove a pin it should not"
        sda = 0 if (chip_low & SDA) or (device_low & SDA) else 1
        scl = 0 if (chip_low & SCL) or hold else 1
        dut.uio_in.value = send | (SDA if sda else 0) | (SCL if scl else 0)
        since_edge += 1
        cycle += 1
        if old_scl and scl and old_sda and not sda:
            started, bits = True, 0
            started_at, rose_at = cycle, None
        elif old_scl and scl and not old_sda and sda:
            assert since_edge >= min_start_stop, f"stop setup too short: {since_edge}"
            return answers
        elif started and scl and not old_scl:
            assert since_edge >= min_low, f"SCL low too short: {since_edge}"
            if fast and rose_at is not None and 1 <= bits <= 7:  # inside a byte
                assert cycle - rose_at >= 125, f"faster than 400 kHz: {cycle - rose_at}"
            rose_at = cycle
            since_edge = 0
            bits += 1
            if bits <= 8:
                shift = ((shift << 1) | sda) & 0xFF
            elif sending:
                answers.append(sda)
        elif started and old_scl and not scl:
            assert since_edge >= min_high, f"SCL high too short: {since_edge}"
            if started_at is not None:
                assert cycle - started_at >= min_start_stop, "start hold too short"
                started_at = None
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


async def check_i2c_write(dut, program, fast, stretch=0):
    await start(dut)
    await load(dut, program)
    dut.uio_in.value = SDA | SCL
    await ClockCycles(dut.clk, 10)
    dut.ui_in.value = 0xA0
    received = []
    await i2c_device(dut, received, stretch=stretch, fast=fast)
    assert received == [0xA0, 0xC5], received
    assert out(dut, 5) == 0, "error flag set although the device answered"


@cocotb.test()
async def test_i2c_write(dut):
    await check_i2c_write(dut, "i2c_write.asm", False)


@cocotb.test()
async def test_i2c_write_stretched(dut):
    # the device holds SCL low for a while after each bit
    await check_i2c_write(dut, "i2c_write.asm", False, stretch=300)


@cocotb.test()
async def test_i2c_write_400k(dut):
    await check_i2c_write(dut, "i2c_write_400k.asm", True)


@cocotb.test()
async def test_i2c_write_400k_stretched(dut):
    # the device holds SCL low for a while after each bit
    await check_i2c_write(dut, "i2c_write_400k.asm", True, stretch=300)


async def check_i2c_read(dut, program, fast):
    await start(dut)
    await load(dut, program)
    dut.uio_in.value = SDA | SCL
    await ClockCycles(dut.clk, 10)
    dut.ui_in.value = 0xA1
    received = []
    answers = await i2c_device(dut, received, reply=0x5A, fast=fast)
    assert received == [0xA1], received
    assert answers[:1] == [1], "should end with no-acknowledge"
    assert await shown_byte(dut) == 0x5A


@cocotb.test()
async def test_i2c_read(dut):
    await check_i2c_read(dut, "i2c_read.asm", False)


@cocotb.test()
async def test_i2c_read_400k(dut):
    await check_i2c_read(dut, "i2c_read_400k.asm", True)


GATES = os.environ.get("GATES") == "yes"  # the long tests are too slow on gates


async def uart_send_and_check(dut, byte):
    dut.ui_in.value = byte
    dut.uio_in.value = SEND
    for _ in range(20):
        await FallingEdge(dut.clk)
        if out(dut, 0) == 0:
            break
    dut.uio_in.value = 0
    for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
        await ClockCycles(dut.clk, BIT // 2, FallingEdge)
        assert out(dut, 0) == bit, f"sending {byte:#04x}"
        await ClockCycles(dut.clk, BIT - BIT // 2, FallingEdge)
    await ClockCycles(dut.clk, 20)


@cocotb.test(skip=GATES)
async def test_uart_send_every_byte(dut):
    await start(dut)
    await load(dut, "uart_tx.asm")
    for byte in range(256):
        await uart_send_and_check(dut, byte)


@cocotb.test(skip=GATES)
async def test_uart_receive_every_byte(dut):
    await start(dut)
    await load(dut, "uart_rx.asm")
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 50)
    for byte in range(256):
        for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
            dut.uio_in.value = RX if bit else 0
            await ClockCycles(dut.clk, BIT)
        got = await read_byte(dut)
        assert got == byte, f"sent {byte:#04x}, got {got:#04x}"


@cocotb.test()
async def test_reset_while_sending(dut):
    await start(dut)
    await load(dut, "uart_tx.asm")
    dut.ui_in.value = 0x00
    dut.uio_in.value = SEND
    await ClockCycles(dut.clk, 1000)  # in the middle of the byte
    assert out(dut, 0) == 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    assert int(dut.uo_out.value) == 0xFF, "outputs not released"
    assert int(dut.uio_oe.value) == 0
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2000)
    assert int(dut.uo_out.value) == 0xFF, "old program still running"
    await load(dut, "uart_tx.asm")
    await uart_send_and_check(dut, 0x41)


@cocotb.test()
async def test_new_program_without_reset(dut):
    await start(dut)
    await load(dut, "spi_tx.asm")
    await ClockCycles(dut.clk, 20)
    await load(dut, "uart_tx.asm")
    await uart_send_and_check(dut, 0x43)


# ---------------- two cores, and protocols the chip was not designed for ----

async def uart_drive(dut, byte, others=0):
    for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
        dut.uio_in.value = others | (RX if bit else 0)
        await ClockCycles(dut.clk, BIT)


@cocotb.test()
async def test_uart_full_duplex(dut):
    """Core 0 sends while core 1 receives, at the same time."""
    await start(dut)
    await load(dut, "uart_tx.asm", 0)
    await load(dut, "uart_rx.asm", 1)
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 50)
    for send, receive in ((0x41, 0xBE), (0x00, 0xFF), (0x96, 0x12)):
        dut.ui_in.value = send
        line = []

        async def watch():
            for _ in range(BIT * 11):
                await FallingEdge(dut.clk)
                line.append(out(dut, 0))

        watcher = cocotb.start_soon(watch())
        for number, bit in enumerate([0] + [(receive >> i) & 1 for i in range(8)] + [1]):
            button = SEND if number == 0 else 0
            dut.uio_in.value = button | (RX if bit else 0)
            await ClockCycles(dut.clk, BIT)
        await watcher
        first = line.index(0)
        sent = [line[first + BIT // 2 + BIT * i] for i in range(10)]
        assert sent == [0] + [(send >> i) & 1 for i in range(8)] + [1]
        dut.uio_in.value = READ | SEL | RX
        await ClockCycles(dut.clk, 5)
        assert int(dut.uo_out.value) == receive
        dut.uio_in.value = RX
        await ClockCycles(dut.clk, 100)


@cocotb.test()
async def test_uart_to_spi_bridge(dut):
    """Core 1 receives UART and core 0 forwards it over SPI, with no host."""
    await start(dut)
    await load(dut, "bridge_spi.asm", 0)
    await load(dut, "uart_rx.asm", 1)
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 50)
    seen = []

    async def spi_device():
        value, bits, old = 0, 0, 0
        while True:
            await FallingEdge(dut.clk)
            clock = out(dut, 1)
            if clock and not old:
                value, bits = (value << 1) | out(dut, 2), bits + 1
                if bits == 8:
                    seen.append(value)
                    value, bits = 0, 0
            old = clock

    device = cocotb.start_soon(spi_device())
    for byte in BYTES:
        await uart_drive(dut, byte)
        await ClockCycles(dut.clk, 600)
    device.cancel()
    assert seen == list(BYTES), seen


@cocotb.test()
async def test_ws2812_led(dut):
    await start(dut)
    await load(dut, "ws2812.asm")
    for byte in (0xA5, 0x00, 0xFF):
        dut.ui_in.value = byte
        dut.uio_in.value = SEND
        widths, high = [], 0
        for _ in range(700):
            await FallingEdge(dut.clk)
            if out(dut, 0):
                high += 1
            elif high:
                widths.append(high)
                high = 0
        dut.uio_in.value = 0
        assert widths == [40 if (byte >> i) & 1 else 20 for i in range(7, -1, -1)]
        await ClockCycles(dut.clk, 20)


@cocotb.test()
async def test_ps2_keyboard(dut):
    await start(dut)
    await load(dut, "ps2_rx.asm")
    clock, data = RX, SEND  # PS/2 clock is on input 3, data on input 2
    dut.uio_in.value = clock | data
    await ClockCycles(dut.clk, 20)
    for byte in (0x1C, 0xF0, 0x55):
        parity = 1 - bin(byte).count("1") % 2
        for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [parity, 1]:
            dut.uio_in.value = clock | (data if bit else 0)
            await ClockCycles(dut.clk, 40)
            dut.uio_in.value = data if bit else 0  # clock falls
            await ClockCycles(dut.clk, 40)
        dut.uio_in.value = clock | data
        await ClockCycles(dut.clk, 40)
        assert out(dut, 4) == 1
        dut.uio_in.value = READ | clock | data
        await ClockCycles(dut.clk, 5)
        assert int(dut.uo_out.value) == byte
        dut.uio_in.value = clock | data


@cocotb.test()
async def test_i2c_no_answer(dut):
    """No device on the bus: the program must flag it and release the bus."""
    await start(dut)
    await load(dut, "i2c_write.asm")
    dut.ui_in.value = 0xA0
    for n in range(8000):
        low = int(dut.uio_oe.value)
        button = SEND if n < 200 else 0
        dut.uio_in.value = button | (0 if low & SDA else SDA) | (0 if low & SCL else SCL)
        await FallingEdge(dut.clk)
    assert out(dut, 5) == 1, "missing answer not reported"
    assert int(dut.uio_oe.value) == 0, "bus not released"

# ---------------- SPI modes 1 to 3 and JTAG, added as programs only ---------

async def spi_mode_check(dut, mode):
    await start(dut)
    await load(dut, f"spi_mode{mode}.asm")
    cpol, cpha = mode >> 1, mode & 1
    for byte, reply in ((0x41, 0x3C), (0x00, 0xA5), (0xFF, 0x81), (0x96, 0x00)):
        dut.ui_in.value = byte
        bits = [(reply >> i) & 1 for i in range(7, -1, -1)]
        sent, old, index = [], cpol, -1 if cpha else 0
        for _ in range(600):
            miso = RX if 0 <= index < 8 and bits[index] else 0
            dut.uio_in.value = SEND | miso
            await FallingEdge(dut.clk)
            clock = out(dut, 1)
            if clock != old and out(dut, 3) == 0:
                leading = clock != cpol
                if leading != bool(cpha):
                    sent.append(out(dut, 2))   # sampling edge
                else:
                    index += 1                 # changing edge
            old = clock
        dut.uio_in.value = 0
        assert sent == [(byte >> i) & 1 for i in range(7, -1, -1)], (mode, sent)
        assert out(dut, 1) == cpol and out(dut, 3) == 1
        dut.uio_in.value = READ
        await ClockCycles(dut.clk, 5)
        assert int(dut.uo_out.value) == reply, (mode, hex(int(dut.uo_out.value)))
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 20)


@cocotb.test()
async def test_spi_mode1(dut):
    await spi_mode_check(dut, 1)


@cocotb.test()
async def test_spi_mode2(dut):
    await spi_mode_check(dut, 2)


@cocotb.test()
async def test_spi_mode3(dut):
    await spi_mode_check(dut, 3)


# next state for TMS = 0, 1
TAP = {"reset": ("idle", "reset"), "idle": ("idle", "seldr"),
       "seldr": ("capdr", "selir"), "capdr": ("shdr", "ex1"),
       "shdr": ("shdr", "ex1"), "ex1": ("pause", "update"),
       "pause": ("pause", "ex2"), "ex2": ("shdr", "update"),
       "update": ("idle", "seldr"), "selir": ("reset", "reset")}


@cocotb.test()
async def test_jtag_idcode(dut):
    await start(dut)
    await load(dut, "jtag_idcode.asm", 0)
    await load(dut, "jtag_uart.asm", 1)
    idcode = 0x4BA00477
    seen = {"state": "shdr", "shift": 0, "tdo": 1}  # TAP starts somewhere else

    async def tap():
        old = out(dut, 1)
        while True:
            await FallingEdge(dut.clk)
            tck = out(dut, 1)
            state = seen["state"]
            if tck and not old:
                if state == "capdr":
                    seen["shift"] = idcode
                elif state == "shdr":
                    seen["shift"] = (seen["shift"] >> 1) | (out(dut, 3) << 31)
                seen["state"] = TAP[state][out(dut, 2)]
            elif old and not tck and seen["state"] == "shdr":
                seen["tdo"] = seen["shift"] & 1
            old = tck

    async def tdo():
        while True:
            dut.uio_in.value = go[0] | (RX if seen["tdo"] else 0)
            await FallingEdge(dut.clk)

    go = [0]
    device = cocotb.start_soon(tap())
    wire = cocotb.start_soon(tdo())
    await ClockCycles(dut.clk, 10)
    go[0] = SEND
    await ClockCycles(dut.clk, 20)
    go[0] = 0
    value = 0
    for number in range(4):
        for _ in range(20000):
            await FallingEdge(dut.clk)
            if not out(dut, 0):
                break
        assert not out(dut, 0), "no start bit"
        await ClockCycles(dut.clk, BIT + BIT // 2, FallingEdge)
        for i in range(8):
            value |= out(dut, 0) << (8 * number + i)
            await ClockCycles(dut.clk, BIT, FallingEdge)
        assert out(dut, 0) == 1, "no stop bit"
    device.cancel()
    wire.cancel()
    assert value == idcode, hex(value)


def random_program(rng):
    length = rng.randint(65, 256) if rng.random() < 0.1 else rng.randint(8, 64)
    words = []
    for _ in range(length):
        op = rng.choice([1, 1, 2, 2, 3, 4, 5, 6, 7, 7, 8, 9, 9, 10, 11, 12, 13, 15, 15])
        if rng.random() < 0.01:
            op = 0  # stop (the model has no CAN block)
        low = rng.getrandbits(12)
        if op == 4:
            low = rng.randint(1, 6)
        elif op in (6, 7, 11, 15):
            low = (low & ~255) | rng.randrange(length)
        words.append(op << 12 | low)
    return words


async def load_words(dut, words, core):
    sel = SEL if core else 0
    dut.uio_in.value = LOAD | sel
    await ClockCycles(dut.clk, 5)
    for word in words:
        for byte in (word >> 8, word & 0xFF):
            dut.ui_in.value = byte
            dut.uio_in.value = LOAD | STROBE | sel
            await ClockCycles(dut.clk, 4)
            dut.uio_in.value = LOAD | sel
            await ClockCycles(dut.clk, 4)


@cocotb.test()
async def test_random_programs_against_model(dut):
    """Random programs and random pins: chip and model must agree every cycle."""
    rng = random.Random(int(os.environ.get("SEED", "1")))
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    for number in range(5 if GATES else 300):
        dut.ena.value = 1
        dut.ui_in.value = 0
        dut.uio_in.value = 0
        dut.rst_n.value = 0
        await ClockCycles(dut.clk, 5)
        dut.rst_n.value = 1
        await ClockCycles(dut.clk, 5)
        programs = [random_program(rng), random_program(rng)]
        for core, words in enumerate(programs):
            await load_words(dut, words, core)
        # lower load, let the synchroniser empty, then start the model in step
        await FallingEdge(dut.clk)
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 2)
        model = Chip(programs)
        uio = ui = 0
        for cycle in range(400):
            await FallingEdge(dut.clk)
            got = (int(dut.uo_out.value), int(dut.uio_oe.value))
            assert got == model.outputs(), f"program {number}, cycle {cycle}: chip {got}, model {model.outputs()}"
            if rng.random() < 0.2:
                uio = rng.getrandbits(8) & 0xFE  # strobe the queues, never load
                ui = rng.getrandbits(8)
            dut.uio_in.value = uio
            dut.ui_in.value = ui
            await RisingEdge(dut.clk)
            model.step(uio, ui)


@cocotb.test()
async def test_nested_loops(dut):
    """An inner loop of 4 inside an outer loop of 3 gives 12 and 3 pulses."""
    await start(dut)
    words = assemble("""
        set 0 0
        set 1 0
        count2 3
        outer:
        count 4
        inner:
        set 0 1
        set 0 0
        loop inner
        set 1 1
        set 1 0
        loop2 outer
        stop
    """)
    await load_words(dut, words, 0)
    dut.uio_in.value = 0
    pulses, last = [0, 0], 0xFF
    for _ in range(100):
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        now = int(dut.uo_out.value)
        for pin in (0, 1):
            pulses[pin] += bool(now & ~last & (1 << pin))
        last = now
    assert pulses == [12, 3], pulses


async def strobe(dut, byte=0, read=False):
    """One strobe while the cores are running (core 0)."""
    level = 0x80 if read else 0
    dut.ui_in.value = byte
    for value in (level, level | STROBE, level):
        dut.uio_in.value = value
        await ClockCycles(dut.clk, 5)


@cocotb.test()
async def test_send_queue(dut):
    """The host queues bytes, the core sends them later, in order."""
    await start(dut)
    words = assemble("wait 2 1\n" "next:\n" "pull queue\n" + "out 0\n" * 8 + "jmp next")
    await load_words(dut, words, 0)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 5)
    queued = [0xA5, 0x3C, 0x01, 0x80] * 4
    for byte in queued + [0x77]:          # the 17th does not fit
        await strobe(dut, byte)
    dut.uio_in.value = 0x04                        # go
    bits = []
    for _ in range(220):
        await FallingEdge(dut.clk)
        bits.append(int(dut.uo_out.value) & 1)

    def frame(byte):                               # 8 bits, then jmp and pull
        return [(byte >> i) & 1 for i in range(8)]

    start_at = bits.index(0) - 1                   # 0xA5: first bit 1, second 0
    got = [bits[start_at + 10 * k:start_at + 10 * k + 8] for k in range(16)]
    assert got == [frame(b) for b in queued], got
    assert set(bits[start_at + 158:]) == {1}, "a 17th byte was sent"


@cocotb.test()
async def test_receive_queue(dut):
    """The core queues received bytes, the host reads them later, in order."""
    await start(dut)
    words = assemble("next:\n" "wait 2 1\n" + "in 3 msb\n" * 8 + "push\n" "wait 2 0\n" "jmp next")
    await load_words(dut, words, 0)
    sent = [0xFF, 0x00] * 8 + [0xFF]              # the 17th is dropped
    for byte in sent:
        line = 0x08 if byte else 0x00
        for value in (line, line | 0x04, line):
            dut.uio_in.value = value
            await ClockCycles(dut.clk, 20)
    got = []
    for _ in range(16):
        dut.uio_in.value = 0x80
        await ClockCycles(dut.clk, 5)
        got.append(int(dut.uo_out.value))
        await strobe(dut, read=True)
    assert got == sent[:16], got


@cocotb.test()
async def test_read_keeps_outputs(dut):
    """After "split", a read leaves outputs 0 to 3 to the programs."""
    await start(dut)
    program = "split\n set 1 0\n wait 2 1\n" + "in 3 msb\n" * 8 + "push\n stop"
    await load_words(dut, assemble(program), 0)
    dut.uio_in.value = 0                          # leave load before driving the pins
    await ClockCycles(dut.clk, 10)
    dut.uio_in.value = 0x04 | 0x08
    await ClockCycles(dut.clk, 3)
    dut.uio_in.value = 0x04
    await ClockCycles(dut.clk, 30)
    dut.uio_in.value = 0x80
    await ClockCycles(dut.clk, 6)
    values = []
    for _ in range(3):
        values.append(int(dut.uo_out.value))
        for level in (0x80 | STROBE, 0x80):
            dut.uio_in.value = level
            await ClockCycles(dut.clk, 6)
    values.append(int(dut.uo_out.value))
    assert all(v & 0x0F == 0x0D for v in values), [hex(v) for v in values]
    flags, low, high, after = (v >> 4 for v in values)
    assert flags == 0b0101                        # send empty, one byte waiting
    assert high >= 8 and low == 0                 # the first bits received were high
    assert after == 0b0100                        # the byte has been removed


async def press(dut, level, byte=0):
    """One strobe with the other uio bits held at level (READ, SEL or neither)."""
    dut.ui_in.value = byte
    for value in (level, level | STROBE, level):
        dut.uio_in.value = value
        await ClockCycles(dut.clk, 5)


async def look(dut, level):
    dut.uio_in.value = level
    await ClockCycles(dut.clk, 5)
    return int(dut.uo_out.value)


async def split_read(dut, sel=0):
    """Flags and byte in split mode. Takes three strobes and removes the byte."""
    nibbles = []
    for _ in range(3):
        nibbles.append(await look(dut, READ | sel) >> 4)
        await press(dut, READ | sel)
    await look(dut, sel)
    return nibbles[0], nibbles[1] | nibbles[2] << 4


# copies every queued byte to the receive queue, through pins: out, then in
ECHO = """
    split
    start:
    pull queue
    count 8
    bit:
    out 0
    delay 3
    in 3
    loop bit
    push
    jmp start
"""


async def echo_setup(dut, core):
    """Load ECHO and wire output 0 back to input 3 whenever look() or press() run."""
    await load_words(dut, assemble(ECHO), core)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 10)


async def wired(dut, cycles, level=0):
    for _ in range(cycles):
        await FallingEdge(dut.clk)
        dut.uio_in.value = level | (RX if out(dut, 0) else 0)


@cocotb.test()
async def test_split_read_order_and_flags(dut):
    """Sixteen different bytes come back in order, with the right flags each time."""
    await start(dut)
    await echo_setup(dut, 0)
    sent = [(37 * i + 11) & 0xFF for i in range(16)]
    for byte in sent:
        dut.ui_in.value = byte
        for level in (0, STROBE, 0):
            await wired(dut, 5, level)
        await wired(dut, 80)
    got = []
    for i in range(16):
        flags, byte = await split_read(dut)
        got.append(byte)
        full = 0b0010 if i == 0 else 0
        assert flags == 0b0101 | full, (i, bin(flags))
    assert got == sent, got
    assert await look(dut, READ) >> 4 == 0b0100   # empty, nothing waiting


@cocotb.test()
async def test_send_full_flag(dut):
    """A stopped core fills up: flags change at 16, and the 17th byte is dropped."""
    await start(dut)
    await load_words(dut, assemble("split\n stop"), 0)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 10)
    for count in range(1, 18):
        await press(dut, 0, count)
        flags = await look(dut, READ) >> 4
        await look(dut, 0)
        assert flags == (0b1000 if count >= 16 else 0), (count, bin(flags))


@cocotb.test()
async def test_queues_are_separate_and_cleared(dut):
    """Core 1's queue is its own, and loading empties it and turns split off."""
    await start(dut)
    for core in (0, 1):
        await load_words(dut, assemble("split\n stop"), core)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 10)
    await press(dut, SEL, 0x99)
    assert await look(dut, READ | SEL) >> 4 == 0b0000   # core 1 holds a byte
    await look(dut, 0)
    assert await look(dut, READ) >> 4 == 0b0100         # core 0 does not
    await load_words(dut, assemble("split\n stop"), 1)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 10)
    assert await look(dut, READ | SEL) >> 4 == 0b0100
    await load_words(dut, assemble("stop"), 1)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 10)
    assert await look(dut, READ | SEL) == 0             # whole byte again, not flags


SWD_ID = 0x2BA01477


async def swd_target(dut, idcode, ack=(1, 0, 0), present=True):
    """Model SWD target. Records each bit the chip drives and answers the request."""
    seen = []
    reply = list(ack) + [(idcode >> i) & 1 for i in range(32)] + [bin(idcode).count("1") & 1]
    after, drive, old, highs, released = [], 1, 0, 0, []
    for cycle in range(14000):
        await FallingEdge(dut.clk)
        clock = out(dut, 0)
        low = (int(dut.uio_oe.value) >> 4) & 1
        line = 0 if low else drive
        if clock and not old:
            if len(seen) < 136:
                seen.append(line)
            else:
                edge = len(after) + 1          # edge 1 is the turnaround
                after.append(line)
                released.append(not low)
                drive = reply[edge - 1] if present and edge <= len(reply) else 1
        if not clock and old:
            highs += 1
        old = clock
        dut.uio_in.value = (SEND if cycle > 10 else 0) | ((0 if low else drive) << 4)
    return seen, after, released


async def swd_run(dut, **target):
    await start(dut)
    await load(dut, "swd_idcode.asm")
    for byte in [0xFF] * 7 + [0x9E, 0xE7] + [0xFF] * 6 + [0x0F]:
        await strobe(dut, byte)
    dut.ui_in.value = 0xA5
    seen, after, released = await swd_target(dut, SWD_ID, **target)
    got = []
    for _ in range(6):
        got.append(await look(dut, READ | SDA))
        await press(dut, READ | SDA)
    return seen, after, released, got


@cocotb.test()
async def test_swd_idcode(dut):
    """Every bit sent is checked, then the ID, acknowledge and parity read back."""
    seen, after, released, got = await swd_run(dut)

    def lsb(value, width):
        return [(value >> i) & 1 for i in range(width)]

    assert seen[:56] == [1] * 56, "line reset"
    assert seen[56:72] == lsb(0xE79E, 16), "JTAG to SWD code"
    assert seen[72:124] == [1] * 52 and seen[124:128] == [0] * 4, "second reset and idle"
    assert seen[128:] == lsb(0xA5, 8), "read DPIDR request"
    # turnaround, 3 acknowledge, 32 data, 1 parity, turnaround, 8 idle
    assert len(after) == 46, len(after)
    assert all(released[:38]), "chip drove the line while the target owned it"
    assert not any(released[38:]) and after[38:] == [0] * 8, "idle clocks"
    assert got[0] & 0xE0 == 0x20, hex(got[0])
    assert int.from_bytes(bytes(got[1:5]), "little") == SWD_ID, got
    assert got[5] >> 7 == bin(SWD_ID).count("1") & 1


@cocotb.test()
async def test_swd_no_target(dut):
    """With nothing connected the pull-up reads as acknowledge 111, not OK."""
    _, _, _, got = await swd_run(dut, present=False)
    assert got[0] & 0xE0 == 0xE0, hex(got[0])


from can_frame import crc15, frame_bytes  # noqa: E402

CAN_BIT = 100  # clock cycles at 500 kbit/s


async def can_capture(dut, cycles=15000, other=None):
    """Raise input 2 and run a shared bus. other(cycle, txd) is a second node's
    output. Returns what this chip drives (TXD) for every cycle."""
    line = []
    for cycle in range(cycles):
        await FallingEdge(dut.clk)
        txd = out(dut, 0)
        line.append(txd)
        bus = txd & (other(cycle, txd) if other else 1)
        dut.uio_in.value = SEND | (RX if bus else 0)
    return line


def can_decode(line):
    """Independent receiver: returns identifier and data, checking the rest."""
    begin = line.index(0)
    changes = [i for i in range(begin + 1, len(line)) if line[i] != line[i - 1]]
    assert all((i - begin) % CAN_BIT == 0 for i in changes), "edge off the bit grid"
    levels = [line[i] for i in range(begin + CAN_BIT // 2, len(line), CAN_BIT)]
    plain, last, run, position = [], None, 0, 0

    def field(width):
        nonlocal last, run, position
        value = 0
        for _ in range(width):
            bit = levels[position]
            position += 1
            if run == 5:                      # this one must be a stuff bit
                assert bit != last, "stuffing error"
                last, run = bit, 1
                bit = levels[position]
                position += 1
            run = run + 1 if bit == last else 1
            last = bit
            plain.append(bit)
            value = value * 2 + bit
        return value

    assert field(1) == 0
    identifier = field(11)
    assert field(3) == 0                      # RTR, IDE, reserved
    data = [field(8) for _ in range(field(4))]
    expected = crc15(plain)
    assert field(15) == expected, "CRC"
    if run == 5:
        assert levels[position] != last, "stuff bit after the CRC"
        position += 1
    assert set(levels[position:]) == {1}, "line not idle after the frame"
    return identifier, data


async def can_send(dut, identifier, data):
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 200)
    for byte in frame_bytes(identifier, data):
        await strobe(dut, byte)
    assert can_decode(await can_capture(dut)) == (identifier, data)


@cocotb.test()
async def test_can_crc(dut):
    """The CRC matches the published check value for CRC-15/CAN."""
    assert crc15([(b >> i) & 1 for b in b"123456789" for i in range(7, -1, -1)]) == 0x059E


@cocotb.test()
async def test_can_frames(dut):
    """Fixed and random frames, including every length and heavy bit stuffing."""
    await start(dut)
    await load(dut, "can_tx.asm")
    rng = random.Random(7)
    frames = [(0x123, [0xDE, 0xAD]), (0, [0] * 8), (0x7FF, [0xFF] * 8),
              (0x555, []), (0x0F0, [0x0F] * 8)]
    frames += [(rng.randrange(2048), [rng.randrange(256) for _ in range(n)])
               for n in range(9)]
    for identifier, data in frames:
        await can_send(dut, identifier, data)


@cocotb.test()
async def test_can_one_frame_per_edge(dut):
    """Holding input 2 high must not start a second frame."""
    await start(dut)
    await load(dut, "can_tx.asm")
    for byte in frame_bytes(0x321, [1, 2, 3]):
        await strobe(dut, byte)
    can_decode(await can_capture(dut))
    for byte in frame_bytes(0x321, [1, 2, 3]):
        await strobe(dut, byte)               # strobe() lowers input 2
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 20)
    assert can_decode(await can_capture(dut)) == (0x321, [1, 2, 3])
    assert set(await can_capture(dut, 3000)) == {1}, "sent again without a new edge"


@cocotb.test()
async def test_can_gap_between_frames(dut):
    """Starting again at once still leaves 12 idle bit times after the last frame."""
    await start(dut)
    await load(dut, "can_tx.asm")
    for byte in frame_bytes(0, []):
        await strobe(dut, byte)
    first = await can_capture(dut, 1100 + 128 * CAN_BIT + 400)
    assert can_decode(first) == (0, [])
    dut.uio_in.value = RX                     # lower start, queue the next
    for byte in frame_bytes(0x7FF, []):
        dut.ui_in.value = byte
        for value in (RX, RX | STROBE, RX):
            dut.uio_in.value = value
            await ClockCycles(dut.clk, 5)
    line = await can_capture(dut)
    assert line.index(0) >= 16 * CAN_BIT, line.index(0)
    assert can_decode(line) == (0x7FF, [])


from can_frame import decode  # noqa: E402


def wire_bits(identifier, data):
    """Bits from start of frame to the CRC delimiter."""
    packed = frame_bytes(identifier, data)
    bits = [(byte >> i) & 1 for byte in packed for i in range(7, -1, -1)]
    return bits[bits.index(0):]


class Node:
    """Another device on the bus. It starts together with the chip's first
    dominant bit (or at cycle "begin") and stops if it loses arbitration."""

    def __init__(self, bits=(), begin=None, ack=None, bit=CAN_BIT, stubborn=False):
        self.bits, self.begin, self.ack, self.bit = bits, begin, ack, bit
        self.stubborn = stubborn  # keeps driving, like an error flag
        self.sof, self.lost, self.mine = None, False, 1

    def __call__(self, cycle, txd):
        if self.sof is None and not txd:
            self.sof = cycle
        start_at = self.begin if self.begin is not None else self.sof
        level = 1
        if start_at is not None and cycle >= start_at and not self.lost:
            index = int((cycle - start_at) / self.bit)
            if index < len(self.bits):
                level = self.bits[index]
                # it listens too: recessive here but dominant from us
                if not self.stubborn and level and not txd and (cycle - start_at) % self.bit > 60:
                    self.lost, level = True, 1
        if self.ack is not None and self.sof is not None:
            if 0 <= cycle - self.sof - self.ack * CAN_BIT < CAN_BIT:
                level = 0
        return level


def flags(dut):
    return {"acked": out(dut, 1), "gave_up": out(dut, 2), "finished": out(dut, 3)}


async def can_queue(dut, identifier, data):
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 200)
    for byte in frame_bytes(identifier, data):
        await strobe(dut, byte)


async def can_try(dut, identifier, data, node):
    await can_queue(dut, identifier, data)
    line = await can_capture(dut, other=node)
    return line, flags(dut)


OK = {"acked": 1, "gave_up": 0, "finished": 1}
NO_ACK = {"acked": 0, "gave_up": 0, "finished": 1}
GAVE_UP = {"acked": 0, "gave_up": 1, "finished": 1}


@cocotb.test()
async def test_can_acknowledge(dut):
    await start(dut)
    await load(dut, "can_tx.asm")
    for identifier, data in [(0x123, [0xDE, 0xAD]), (0, [0] * 8), (0x7FF, [0xFF] * 8), (0x2A5, [])]:
        node = Node(ack=len(wire_bits(identifier, data)))
        _, result = await can_try(dut, identifier, data, node)
        assert result == OK, (identifier, result)
        _, result = await can_try(dut, identifier, data, None)
        assert result == NO_ACK, (identifier, result)


@cocotb.test()
async def test_can_arbitration_lost_then_retry(dut):
    """A higher priority frame wins untouched; the retry then goes through."""
    await start(dut)
    await load(dut, "can_tx.asm")
    for ours, theirs in [((0x400, [1]), (0x100, [2])),            # first ID bit
                         ((0x101, [1]), (0x100, [2])),            # last ID bit
                         ((0x222, [0xF0, 0xFF]), (0x222, [0xF0, 0x0F]))]:  # in the data
        other = wire_bits(*theirs)
        node = Node(other)
        line, result = await can_try(dut, *ours, node)
        assert result == GAVE_UP, (ours, result)
        assert not node.lost, "the winner was disturbed"
        lost_at = next(i for i in range(len(other)) if wire_bits(*ours)[i] != other[i])
        after = line[node.sof + lost_at * CAN_BIT:]
        assert set(after) == {1}, "still driving after losing"
        line, result = await can_try(dut, *ours, Node(ack=len(wire_bits(*ours))))
        assert result == OK and can_decode(line) == ours, "queue not left clean"


@cocotb.test()
async def test_can_arbitration_won(dut):
    await start(dut)
    await load(dut, "can_tx.asm")
    ours = (0x100, [0x55, 0xAA])
    node = Node(wire_bits(0x101, [9]), ack=len(wire_bits(*ours)))
    line, result = await can_try(dut, *ours, node)
    assert node.lost and result == OK, result
    assert can_decode(line[:]) == ours


@cocotb.test()
async def test_can_waits_for_idle_bus(dut):
    """Asked to send during someone else's frame, the chip stays silent."""
    await start(dut)
    await load(dut, "can_tx.asm")
    ours = (0x001, [7])
    theirs = wire_bits(0x7F0, [0xFF] * 8) + [1] * 8       # includes ACK and EOF
    await can_queue(dut, *ours)
    line = await can_capture(dut, 30000, Node(theirs, begin=0))
    first = line.index(0)
    assert first >= (len(theirs) + 3) * CAN_BIT, (first, len(theirs))
    assert flags(dut) == NO_ACK and can_decode(line) == ours


@cocotb.test()
async def test_can_backs_off_on_interference(dut):
    """Another node forcing the bus low (an error flag) at any point stops us."""
    await start(dut)
    await load(dut, "can_tx.asm")
    ours = (0x6DB, [0xFF] * 8)
    bits = wire_bits(*ours)
    recessive = [i for i, bit in enumerate(bits[:-1]) if bit]
    for index in recessive[::9]:
        node = Node([1] * index + [0] * 6, stubborn=True)
        _, result = await can_try(dut, *ours, node)
        assert result == GAVE_UP, (index, result)
    _, result = await can_try(dut, *ours, Node(ack=len(bits)))
    assert result == OK


async def can_read(dut):
    """Read 16 captured bytes from core 1 in split mode."""
    got = []
    for _ in range(16):
        _, byte = await split_read(dut, SEL | RX)   # RXD stays idle
        got.append(byte)
    return got


@cocotb.test()
async def test_can_receive(dut):
    """Listen-only receive, with the sender's clock slightly fast and slow."""
    await start(dut)
    await load(dut, "can_rx.asm", 1)
    rng = random.Random(3)
    frames = [(0, [0] * 8), (0x7FF, [0xFF] * 8), (0x123, [])]
    frames += [(rng.randrange(2048), [rng.randrange(256) for _ in range(n)]) for n in range(1, 9)]
    for number, (identifier, data) in enumerate(frames):
        period = (99.8, 100, 100.2)[number % 3]
        bits = wire_bits(identifier, data) + [0] + [1] * 8     # someone else acks
        node = Node(bits, begin=1500, bit=period)
        for cycle in range(16000):
            await FallingEdge(dut.clk)
            assert out(dut, 0) == 1, "a listener drove the bus"
            dut.uio_in.value = RX if node(cycle, 1) else 0
        assert decode(await can_read(dut)) == (identifier, data), (number, period)


@cocotb.test()
async def test_can_send_and_receive_together(dut):
    """Core 0 sends while core 1 captures the same bus."""
    await start(dut)
    await load(dut, "can_tx.asm", 0)
    await load(dut, "can_rx.asm", 1)
    dut.uio_in.value = RX
    await ClockCycles(dut.clk, 1500)
    ours = (0x5A5, [1, 2, 3, 4])
    for byte in frame_bytes(*ours):
        dut.ui_in.value = byte
        for value in (RX, RX | STROBE, RX):
            dut.uio_in.value = value
            await ClockCycles(dut.clk, 5)
    await can_capture(dut, 16000, Node(ack=len(wire_bits(*ours))))
    assert flags(dut) == OK
    got = await can_read(dut)
    assert decode(got) == ours, got


# ---------------- CAN block, checked against a separate Python CAN node -------

def can_crc(bits):
    reg = 0
    for bit in bits:
        top = bit ^ (reg >> 14)
        reg = (reg << 1) & 0x7FFF
        reg ^= 0x4599 * top
    return reg


def msb(value, width):
    return [(value >> i) & 1 for i in reversed(range(width))]


def frame(ident, data=(), ext=False, rtr=False, dlc=None):
    return (ident, list(data), ext, rtr, len(data) if dlc is None else dlc)


def record(f):
    ident, data, ext, rtr, dlc = f
    head = [ext << 7 | rtr << 6 | dlc] + list(ident.to_bytes(4, "big"))
    return head + data + [0] * (8 - len(data))


def stuffed(f, bad_crc=False, bad_stuff=False):
    """Bus levels from SOF to the last CRC bit."""
    ident, data, ext, rtr, dlc = f
    if ext:
        bits = [0] + msb(ident >> 18, 11) + [1, 1] + msb(ident & 0x3FFFF, 18) + [rtr, 0, 0]
    else:
        bits = [0] + msb(ident, 11) + [rtr, 0, 0]
    bits += msb(dlc, 4) + [b for value in data for b in msb(value, 8)]
    bits += msb(can_crc(bits) ^ bad_crc, 15)
    line, run = [], 0
    for bit in bits:
        run = run + 1 if line and bit == line[-1] else 1
        line.append(int(bit))
        if run == 5 and not bad_stuff:
            line.append(1 - line[-1])
            run = 1
    return line


def parser(found):
    """Feed bus samples from the one after SOF; fills found when the CRC is in."""
    plain, last, run = [0], 0, 1

    def take(width):
        nonlocal last, run
        value = 0
        for _ in range(width):
            bit = yield
            if run == 5:
                assert bit != last, "stuff error from the chip"
                last, run = bit, 1
                bit = yield
            run = run + 1 if bit == last else 1
            last = bit
            plain.append(bit)
            value = value * 2 + bit
        return value

    ident = yield from take(11)
    rtr = yield from take(1)
    ext = yield from take(1)
    if ext:
        ident = ident << 18 | (yield from take(18))
        rtr = yield from take(1)
        yield from take(2)
    else:
        yield from take(1)
    dlc = yield from take(4)
    data = []
    for _ in range(0 if rtr else min(dlc, 8)):
        data.append((yield from take(8)))
    expected = can_crc(plain)
    assert (yield from take(15)) == expected, "CRC from the chip"
    if run == 5:
        yield                                  # the last stuff bit
    found.append(frame(ident, data, bool(ext), bool(rtr), dlc))
    yield


class Peer:
    """The rest of the bus. Runs every clock, drives RXD, and records the chip."""

    def __init__(self, dut):
        self.dut, self.host = dut, 0
        self.queue, self.force, self.ack = [], 0, True
        self.retry = True       # resend after losing arbitration
        self.deaf = False       # RXD reads recessive whatever the bus does
        self.got, self.acks, self.log = [], 0, []
        self.period, self.now = 100.0, 0
        self.tx = None          # [levels, start time, lost]
        self.rx = None          # [parser, next sample time, found, ack time]
        self.idle = 0

    def send(self, f, delay=0, **faults):
        self.queue.append((stuffed(f, **faults), delay))

    async def run(self):
        old = 1
        while True:
            await FallingEdge(self.dut.clk)
            self.now += 1
            chip = out(self.dut, 0)
            mine = 1
            if self.tx:
                levels, begin, lost = self.tx
                at = int((self.now - begin) // self.period)
                if at >= 0 and not lost and at < len(levels):
                    mine = levels[at]
                    if at < 32 and mine and not chip and (self.now - begin) % self.period > 0.7 * self.period:
                        self.tx[2], mine = True, 1        # lost arbitration
                if at >= len(levels) + 10:
                    if lost and self.retry:
                        self.queue.insert(0, (levels, 0))
                    self.tx = None
            elif self.queue and self.idle >= 11 * 100:
                levels, delay = self.queue.pop(0)
                self.tx = [levels, self.now + delay, False]
            if self.rx and self.rx[3] is not None:
                if self.rx[3] <= self.now < self.rx[3] + 100 and self.ack:
                    mine = 0
            bus = chip & mine & (0 if self.force else 1)
            self.force -= self.force > 0
            self.log.append(chip)
            self.idle = self.idle + 1 if bus else 0
            if self.rx is None and old and not bus and self.idle == 0 and not chip:
                found = []
                reader = parser(found)
                next(reader)
                self.rx = [reader, self.now + 175, found, None]
            elif self.rx and self.rx[3] is None and self.now >= self.rx[1]:
                self.rx[1] += 100
                try:
                    self.rx[0].send(chip if self.tx is None else bus)
                except AssertionError:
                    self.rx = None
                if self.rx and self.rx[2]:
                    if self.tx is None or self.tx[2]:     # the chip really sent it
                        self.got.append(self.rx[2][0])
                        self.acks += 1
                        self.rx[3] = self.rx[1] + 25      # ACK slot
                    else:
                        self.rx = None
            if self.rx and self.rx[3] is not None and self.now > self.rx[3] + 800:
                self.rx = None
            if self.rx and self.idle > 1100:
                self.rx = None
            old = bus
            self.dut.uio_in.value = self.host | (RX if bus or self.deaf else 0)


async def can_node(dut):
    await start(dut)
    await load(dut, "can_controller.asm", 1)
    peer = Peer(dut)
    task = cocotb.start_soon(peer.run())
    await ClockCycles(dut.clk, 1500)
    return peer, task


async def host_strobe(dut, peer, level, byte=0):
    dut.ui_in.value = byte
    for value in (level, level | STROBE, level):
        peer.host = value
        await ClockCycles(dut.clk, 5)


async def host_send(dut, peer, f):
    for byte in record(f):
        await host_strobe(dut, peer, 0, byte)
    peer.host = 0


async def host_receive(dut, peer, cycles=40000):
    """Wait for the byte-waiting flag, then read one 13-byte record."""
    for _ in range(cycles // 20):
        peer.host = READ | SEL
        await ClockCycles(dut.clk, 6)
        if (int(dut.uo_out.value) >> 4) & 1:
            break
        peer.host = 0
        await ClockCycles(dut.clk, 14)
    else:
        raise AssertionError("no frame received")
    result = []
    for _ in range(13):
        nibbles = []
        for _ in range(3):
            await ClockCycles(dut.clk, 6)
            nibbles.append(int(dut.uo_out.value) >> 4)
            await host_strobe(dut, peer, READ | SEL)
        result.append(nibbles[1] | nibbles[2] << 4)
    peer.host = 0
    return result


async def until(dut, condition, cycles=60000):
    for _ in range(cycles // 10):
        if condition():
            return
        await ClockCycles(dut.clk, 10)
    raise AssertionError("timed out")


def status(dut, name):
    return out(dut, {"pending": 1, "passive": 2, "bus_off": 3, "overrun": 4}[name])


SAMPLES = [frame(0x123, [0xDE, 0xAD]), frame(0, [0] * 8), frame(0x7FF, [0xFF] * 8),
           frame(0x1ABCDEF5, [1, 2, 3, 4, 5], ext=True), frame(0, [], ext=True),
           frame(0x1FFFFFFF, [0x55] * 8, ext=True), frame(0x321, rtr=True, dlc=4),
           frame(0x0CF00400, rtr=True, dlc=8, ext=True), frame(0x555)]


@cocotb.test()
async def test_canhw_receive_and_acknowledge(dut):
    """All frame types, with the sender's clock up to 1.5 percent off."""
    peer, task = await can_node(dut)
    for number, f in enumerate(SAMPLES):
        peer.period = (100.0, 98.5, 101.5)[number % 3]
        before = len(peer.log)
        peer.send(f)
        got = await host_receive(dut, peer)
        assert got == record(f), (number, got, record(f))
        assert 0 in peer.log[before:], "no acknowledge"
        low = sum(1 for level in peer.log[before:] if not level)
        assert 90 <= low <= 110, ("only the ACK bit should be driven", low)
    task.cancel()


@cocotb.test()
async def test_canhw_back_to_back(dut):
    """Frames separated only by the minimum gap are all received."""
    peer, task = await can_node(dut)
    frames = SAMPLES[:6]
    for f in frames:
        levels = stuffed(f) + [1] * 10          # delimiter, ACK, EOF, 3 bit gap
        peer.queue.append((levels, 0))
    joined = []
    for levels, _ in peer.queue:
        joined += levels + [1, 1, 1]
    peer.queue = [(joined, 0)]
    for f in frames:
        assert await host_receive(dut, peer) == record(f), f
    assert not status(dut, "overrun")
    task.cancel()


@cocotb.test()
async def test_canhw_overrun(dut):
    """An unread long frame makes the next one be dropped and flagged."""
    peer, task = await can_node(dut)
    peer.send(SAMPLES[1])
    peer.send(SAMPLES[2])
    await until(dut, lambda: status(dut, "overrun"))
    assert await host_receive(dut, peer) == record(SAMPLES[1])
    task.cancel()


@cocotb.test()
async def test_canhw_error_frames(dut):
    """Bad CRC and bad stuffing: no ACK, an error flag, nothing delivered."""
    peer, task = await can_node(dut)
    peer.retry = False
    for fault in ({"bad_crc": True}, {"bad_stuff": True}):
        before = len(peer.log)
        peer.send(frame(0x000, [0, 0, 0]), **fault)
        await ClockCycles(dut.clk, 14000)
        line = "".join(map(str, peer.log[before:]))
        assert "0" * 590 in line, ("no error flag", fault)
        peer.send(SAMPLES[0])
        assert await host_receive(dut, peer) == record(SAMPLES[0]), "not recovered"
    task.cancel()


@cocotb.test()
async def test_canhw_transmit(dut):
    peer, task = await can_node(dut)
    for f in SAMPLES:
        count = len(peer.got)
        await host_send(dut, peer, f)
        await until(dut, lambda: len(peer.got) > count and not status(dut, "pending"))
        assert peer.got[-1] == f, (peer.got[-1], f)
    assert len(peer.got) == len(SAMPLES) and not status(dut, "passive")
    task.cancel()


@cocotb.test(skip=GATES)
async def test_canhw_no_ack_retries(dut):
    """Alone on the bus it keeps retrying, turns passive, never bus off."""
    peer, task = await can_node(dut)
    peer.ack = False
    await host_send(dut, peer, SAMPLES[0])
    await until(dut, lambda: status(dut, "passive"), 400000)
    await ClockCycles(dut.clk, 150000)
    assert status(dut, "pending") and not status(dut, "bus_off")
    # error passive: 8 extra bit times before every retry
    gaps = [len(run) for run in "".join(map(str, peer.log[-60000:])).split("0")]
    gaps = [n for n in gaps if n > 1000]
    assert gaps and min(gaps) >= 2200, gaps
    peer.ack, peer.rx = True, None
    await until(dut, lambda: not status(dut, "pending"))
    assert peer.got[-1] == SAMPLES[0]
    task.cancel()


@cocotb.test(skip=GATES)
async def test_canhw_bus_off_and_recovery(dut):
    peer, task = await can_node(dut)

    async def break_dominant_bits():
        quiet = 1000
        while not status(dut, "bus_off"):
            await FallingEdge(dut.clk)
            if not out(dut, 0) and quiet > 800:          # start of frame
                await ClockCycles(dut.clk, 2700)
                peer.force = 300            # hold the bus low inside the data
                quiet = 0
            quiet = quiet + 1 if out(dut, 0) else 0

    breaker = cocotb.start_soon(break_dominant_bits())
    await host_send(dut, peer, frame(0x7FF, [0xFF]))
    await until(dut, lambda: status(dut, "bus_off"), 600000)
    breaker.cancel()
    peer.force = 0
    before = len(peer.log)
    await ClockCycles(dut.clk, 100000)
    assert set(peer.log[before:]) == {1}, "drove the bus while off"
    peer.rx = None
    await until(dut, lambda: not status(dut, "bus_off"), 200000)
    await until(dut, lambda: not status(dut, "pending"))
    task.cancel()


@cocotb.test()
async def test_canhw_arbitration(dut):
    """Both start within 40 cycles of each other; the lower identifier wins and
    the loser sends afterwards. The chip also receives the frame it lost to."""
    peer, task = await can_node(dut)
    cases = [(frame(0x400, [1]), frame(0x100, [2])), (frame(0x100, [3]), frame(0x400, [4])),
             (frame(0x04000000, [5], ext=True), frame(0x100, [6]))]
    for ours, theirs in cases:
        for offset in (-40, -10, 0, 10, 40):
            count = len(peer.got)
            await ClockCycles(dut.clk, 2000)
            for byte in record(ours)[:-1]:
                await host_strobe(dut, peer, 0, byte)
            # last byte starts the chip's frame; the peer starts around then
            peer.idle = max(peer.idle, 1100)
            peer.send(theirs, delay=15 + offset if offset > 0 else 0)
            if offset < 0:
                await ClockCycles(dut.clk, -offset)
            await host_strobe(dut, peer, 0, record(ours)[-1])
            got = await host_receive(dut, peer)
            assert got == record(theirs), (ours, theirs, offset, got)
            await until(dut, lambda: len(peer.got) > count and not status(dut, "pending"))
            assert peer.got[-1] == ours, (offset, peer.got[-1])
    assert not status(dut, "passive")
    task.cancel()


@cocotb.test(skip=GATES)
async def test_canhw_start_edge_every_phase(dut):
    """A start bit may arrive on any clock of the idle bit, including the one
    where the chip samples."""
    peer, task = await can_node(dut)
    peer.retry = False           # a resend would hide a damaged frame
    for offset in range(100):
        await until(dut, lambda: peer.tx is None and peer.idle >= 1100)
        # counted from the last edge the chip saw, so every clock gets a turn
        assert peer.idle < 3000
        peer.send(frame(0x000), delay=3000 - peer.idle + offset)
        assert await host_receive(dut, peer) == record(frame(0x000)), offset
    task.cancel()


@cocotb.test()
async def test_canhw_rxd_stuck_recessive(dut):
    """A broken RXD wire must not leave TXD dominant. Afterwards the node
    listens as soon as it leaves bus off."""
    peer, task = await can_node(dut)
    peer.deaf, peer.retry = True, False
    await host_send(dut, peer, frame(0x7FF, [0xFF]))
    await until(dut, lambda: status(dut, "passive"), 5000)
    await until(dut, lambda: status(dut, "bus_off"), 200000)
    longest = max(map(len, "".join(map(str, peer.log)).split("1")))
    assert longest <= 1700, ("TXD held dominant", longest)
    peer.deaf, peer.rx = False, None
    await until(dut, lambda: not status(dut, "bus_off"), 200000)
    peer.send(frame(0x000, [7]))
    assert await host_receive(dut, peer) == record(frame(0x000, [7]))
    task.cancel()


@cocotb.test()
async def test_canhw_lost_dominant_stuff_bit(dut):
    """A dominant stuff bit that reads back recessive is a transmit error, even
    in the identifier. 16 of them make the node error passive."""
    peer, task = await can_node(dut)
    attempts = 0

    async def corrupt_every_attempt():
        nonlocal attempts
        quiet = 1000
        while not status(dut, "passive"):
            await FallingEdge(dut.clk)
            if not out(dut, 0) and quiet > 800:      # start of frame
                await ClockCycles(dut.clk, 610)      # SOF, five ones, stuff bit
                peer.deaf = True
                await ClockCycles(dut.clk, 80)
                peer.deaf = False
                attempts += 1
                quiet = 0
            quiet = quiet + 1 if out(dut, 0) else 0

    corruptor = cocotb.start_soon(corrupt_every_attempt())
    await host_send(dut, peer, frame(0x7FF))
    await until(dut, lambda: status(dut, "passive"), 100000)
    corruptor.cancel()
    assert attempts in (15, 16), attempts     # the 16th may still be counting
    task.cancel()


async def make_receiver_passive(dut, peer):
    """Each time, the bus is still dominant after the chip's error flag, which
    says the others saw nothing wrong until the chip flagged."""
    peer.retry = False
    for number in range(20):
        if status(dut, "passive"):
            return number
        peer.send(frame(0x000, [1]), bad_crc=True)
        low = 0
        for _ in range(20000):               # wait for the end of the chip's flag
            await FallingEdge(dut.clk)
            if low >= 500 and out(dut, 0):
                break
            low = low + 1 if not out(dut, 0) else 0
        else:
            raise AssertionError("no error flag")
        peer.force = 100
        await ClockCycles(dut.clk, 3000)
    raise AssertionError("still error active")


@cocotb.test()
async def test_canhw_faulty_receiver_turns_passive(dut):
    peer, task = await can_node(dut)
    assert await make_receiver_passive(dut, peer) == 15
    peer.send(SAMPLES[0])                    # one good frame: active again
    assert await host_receive(dut, peer) == record(SAMPLES[0])
    assert not status(dut, "passive")
    task.cancel()


@cocotb.test()
async def test_canhw_dominant_last_delimiter_bit(dut):
    """That is an overload condition, not an error: even a passive node answers
    with six dominant bits."""
    peer, task = await can_node(dut)
    await make_receiver_passive(dut, peer)
    await ClockCycles(dut.clk, 3000)
    before = len(peer.log)
    # CRC delimiter to EOF, flag and delimiter: the 17th bit is delimiter bit 8
    peer.queue.append((stuffed(frame(0x000, [1]), bad_crc=True) + [1] * 16 + [0], 0))
    await ClockCycles(dut.clk, 14000)
    line = "".join(map(str, peer.log[before:]))
    assert "0" * 590 in line, "no overload flag"
    task.cancel()


async def pulses_on(dut, cycles, pins=4):
    """Rising edges seen on outputs 0 to pins - 1."""
    count, last = [0] * pins, int(dut.uo_out.value)
    for _ in range(cycles):
        await FallingEdge(dut.clk)
        now = int(dut.uo_out.value)
        for pin in range(pins):
            count[pin] += bool(now & ~last & (1 << pin))
        last = now
    return count


@cocotb.test()
async def test_long_program(dut):
    """256 words, with loop, jif and jmp targets above 63."""
    await start(dut)
    pad = "set 3 1\n"
    program = ("set 0 0\n set 1 0\n jmp far\n" + pad * 97 +
               "far:\n count 3\n again:\n set 0 1\n set 0 0\n loop again\n"
               " jif 2 0 high\n stop\n" + pad * 140 +
               "high:\n set 1 1\n set 1 0\n")
    words = assemble(program + pad * (256 - len(assemble(program + "high2:\n"))) )
    words[-1] = assemble("stop")[0]
    assert len(words) == 256
    await load_words(dut, words, 0)
    dut.uio_in.value = 0
    assert await pulses_on(dut, 400, 2) == [3, 1]


@cocotb.test()
async def test_shorter_reload_hides_old_words(dut):
    """Words left in the SRAM from a longer program, or from before reset, never run."""
    await start(dut)
    await load_words(dut, assemble("set 0 0\n set 0 1\n jmp two\ntwo:\n set 1 0\n set 1 1\n stop"), 0)
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 20)
    await load_words(dut, assemble("set 0 0"), 0)   # word 1 still holds "set 0 1"
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 20)
    assert int(dut.uo_out.value) == 0xFE
    dut.rst_n.value = 0                             # the SRAM keeps its words
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    for _ in range(50):
        await FallingEdge(dut.clk)
        assert int(dut.uo_out.value) == 0xFF


@cocotb.test()
async def test_load_drops_right_after_last_word(dut):
    """load falls one cycle after the last strobe: word 0 must still be read."""
    for core in (0, 1):
        await start(dut)
        sel = SEL if core else 0
        # an old word 0 that would be run by mistake if it were still on the SRAM output
        await load_words(dut, assemble("set 1 0"), core)
        dut.uio_in.value = 0                      # end that load
        await ClockCycles(dut.clk, 10)
        dut.uio_in.value = LOAD | sel
        await ClockCycles(dut.clk, 5)
        word = assemble("set 0 0")[0]
        await FallingEdge(dut.clk)
        for byte, strobing in ((word >> 8, True), (word >> 8, False), (word & 0xFF, True)):
            dut.ui_in.value = byte
            dut.uio_in.value = LOAD | sel | (STROBE if strobing else 0)
            if byte == word >> 8:
                await ClockCycles(dut.clk, 4)
                await FallingEdge(dut.clk)
            else:
                await FallingEdge(dut.clk)
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 12)
        assert int(dut.uo_out.value) == 0xFE, (core, int(dut.uo_out.value))
