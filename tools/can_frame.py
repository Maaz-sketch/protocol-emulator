#!/usr/bin/env python3
"""Turns a CAN identifier and data (hex) into the 16 bytes for can_tx.asm.

    python3 tools/can_frame.py 123 DE AD
"""
import sys


def crc15(bits):
    crc = 0
    for bit in bits:
        feedback = bit ^ (crc >> 14)
        crc = (crc << 1) & 0x7FFF
        if feedback:
            crc ^= 0x4599
    return crc


def number(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def frame_bytes(identifier, data):
    if not 0 <= identifier < 0x800:
        raise ValueError("identifier must be 0 to 7FF")
    if len(data) > 8 or any(not 0 <= value <= 255 for value in data):
        raise ValueError("data must be 0 to 8 bytes")
    bits = [0] + number(identifier, 11) + [0, 0, 0] + number(len(data), 4)
    for value in data:
        bits += number(value, 8)
    bits += number(crc15(bits), 15)
    line, last, run = [], None, 0
    for bit in bits:                      # after 5 equal bits add the opposite one
        line.append(bit)
        run = run + 1 if bit == last else 1
        last = bit
        if run == 5:
            last, run = 1 - bit, 1
            line.append(last)
    line.append(1)                        # CRC delimiter
    line = [1] * (128 - len(line)) + line  # idle first, so every frame ends at bit 128
    return [int("".join(map(str, line[i:i + 8])), 2) for i in range(0, 128, 8)]


def decode(captured):
    """Turns the 16 bytes from can_rx.asm into (identifier, data), or raises."""
    raw = [(byte >> i) & 1 for byte in captured for i in range(7, -1, -1)]
    bits, last, run, position = [], None, 0, 0

    def field(width):
        nonlocal last, run, position
        value = 0
        for _ in range(width):
            if run == 5:                  # skip the stuff bit
                if position >= len(raw) or raw[position] == last:
                    raise ValueError("stuffing error")
                last, run = raw[position], 1
                position += 1
            if position >= len(raw):
                raise ValueError("frame is cut short")
            bit = raw[position]
            position += 1
            run = run + 1 if bit == last else 1
            last = bit
            bits.append(bit)
            value = value * 2 + bit
        return value

    if field(1) != 0:
        raise ValueError("no start of frame")
    identifier = field(11)
    if field(3) != 0:
        raise ValueError("only standard data frames are decoded")
    length = field(4)
    if length > 8:
        raise ValueError("bad length")
    data = [field(8) for _ in range(length)]
    expected = crc15(bits)
    if field(15) != expected:
        raise ValueError("CRC error")
    return identifier, data


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--decode":
        identifier, data = decode([int(text, 16) for text in sys.argv[2:]])
        sys.exit(print(f"{identifier:03X}", " ".join(f"{b:02X}" for b in data)))
    values = [int(text, 16) for text in sys.argv[1:]]
    print(" ".join(f"{b:02X}" for b in frame_bytes(values[0], values[1:])))
