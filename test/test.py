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
    length = rng.randint(8, 64)
    words = []
    for _ in range(length):
        op = rng.choice([1, 1, 2, 2, 3, 4, 5, 6, 7, 7, 8, 9, 9])
        if rng.random() < 0.01:
            op = rng.choice([0, 12])  # stop
        low = rng.getrandbits(12)
        if op == 4:
            low = rng.randint(1, 6)
        elif op in (6, 7):
            low = (low & ~63) | rng.randrange(length)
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
                uio = rng.getrandbits(8) & 0xFC  # never load or strobe
                ui = rng.getrandbits(8)
            dut.uio_in.value = uio
            dut.ui_in.value = ui
            await RisingEdge(dut.clk)
            model.step(uio, ui)
