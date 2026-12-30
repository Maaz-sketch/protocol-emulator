#!/usr/bin/env python3
"""Assembler: turns a .asm program into 16-bit instruction words."""
import sys

OPS = {"stop": 0, "set": 1, "out": 2, "wait": 3, "delay": 4,
       "count": 5, "loop": 6, "jmp": 7, "pull": 8, "in": 9,
       "count2": 10, "loop2": 11, "push": 12, "split": 13, "can": 14}
GOTO = 15                      # "jmp" and "jlost"
WORDS = 256                    # per core


def assemble(text):
    lines, labels = [], {}
    for raw in text.splitlines():
        line = raw.split(";")[0].strip().lower()
        if line.endswith(":"):
            labels[line[:-1]] = len(lines)
        elif line:
            lines.append(line.split())
    assert len(lines) <= WORDS, f"program is longer than {WORDS} instructions"

    words = []
    for name, *args in lines:
        open_drain = name in ("odset", "odout")  # same as set/out, on uio pins
        if open_drain:
            name = name[2:]
        if name == "jif":              # pin, value, label: jump if pin equals value
            words.append(OPS["jmp"] << 12 | int(args[0]) << 9
                         | int(args[1]) << 8 | labels[args[2]])
            continue
        if name == "jlost":            # pin, label: output 0 high but the pin low
            words.append(GOTO << 12 | int(args[0]) << 9 | 1 << 8 | labels[args[1]])
            continue
        if name == "jmp":
            words.append(GOTO << 12 | labels[args[0]])
            continue
        if name == "waitout":          # wait on an output pin (from the other core)
            name, open_drain = "wait", True
        word = OPS[name] << 12
        if name == "pull":             # "pull other" takes the other core's byte
            assert args in ([], ["other"], ["queue"]), "use: pull, pull other or pull queue"
            word |= (args == ["other"]) | (args == ["queue"]) << 1
        elif name in ("set", "wait"):  # pin, value
            word |= (int(args[0]) << 9) | int(args[1])
        elif name in ("out", "in"):    # pin, optional "msb"
            word |= (int(args[0]) << 9) | (args[1:] == ["msb"])
        elif name in ("delay", "count", "count2"):
            limit = 4095 if name == "delay" else 255
            assert 1 <= int(args[0]) <= limit, f"{name} must be 1 to {limit}"
            word |= int(args[0])
        elif name == "can":            # clock cycles per bit
            assert 20 <= int(args[0]) <= 4095, "can needs 20 to 4095 cycles per bit"
            word |= int(args[0])
        elif name in ("loop", "loop2"):  # label
            word |= labels[args[0]]
        words.append(word | (open_drain << 1))
    return words


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        for value in assemble(source.read()):
            print(f"{value:04x}")
