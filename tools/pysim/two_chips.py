"""Two simulated chips on one CAN bus, the second with a clock 1 percent slow."""
import os, random, sys
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(os.path.dirname(here))
sys.path[:0] = [here, os.path.join(root, "tools")]
import vsim
from asm import assemble

SOURCE = open(os.path.join(root, "src", "project.v")).read()


class Chip:
    def __init__(self):
        self.d = vsim.Design(SOURCE)
        self.d.s.update(ena=1, rst_n=0, ui_in=0, uio_in=0)
        self.d.settle()
        self.rx, self.send, self.got, self.record = 1, [], [], []
        self.job = None
        self.d.s["rst_n"] = 1

    def clock(self, uio, ui=0):
        self.d.s["uio_in"], self.d.s["ui_in"] = uio | (8 if self.rx else 0), ui
        self.d.settle()
        nb = self.d.edge(self.d.s, False)
        self.d.commit(nb)
        self.d.settle()

    def load(self):
        words = assemble(open(os.path.join(root, "programs", "can_controller.asm")).read())
        for _ in range(5):
            self.clock(65)
        for word in words:
            for byte in (word >> 8, word & 255):
                for level in [67] * 5 + [65] * 5:
                    self.clock(level, byte)

    def host(self):
        """One byte at a time: queue frames to send, read frames received."""
        for _ in range(20):          # let the program switch CAN on
            yield 0, 0
        while True:
            if self.send:
                byte = self.send.pop(0)
                for level in [0] * 4 + [2] * 4 + [0] * 4:
                    yield level, byte
                continue
            for _ in range(4):
                yield 192, 0
            if self.d.s["uo_out"] >> 4 & 1:
                nibbles = []
                for _ in range(3):
                    nibbles.append(self.d.s["uo_out"] >> 4)
                    for level in [194] * 4 + [192] * 4:
                        yield level, 0
                self.record.append(nibbles[1] | nibbles[2] << 4)
                if len(self.record) == 13:
                    self.got.append(self.record)
                    self.record = []

    def step(self):
        self.job = self.job or self.host()
        self.clock(*next(self.job))


def random_record(rng):
    ext, rtr, dlc = rng.getrandbits(1), rng.random() < 0.1, rng.randint(0, 8)
    ident = rng.getrandbits(29 if ext else 11)
    data = [0 if rtr or i >= dlc else rng.getrandbits(8) for i in range(8)]
    return [ext << 7 | rtr << 6 | dlc] + list(ident.to_bytes(4, "big")) + data


def main(rounds=12, seed=1):
    rng = random.Random(seed)
    a, b = Chip(), Chip()
    for chip in (a, b):
        chip.load()
    cycle = 0

    def run(cycles):
        nonlocal cycle
        for _ in range(cycles):
            bus = a.d.s["uo_out"] & b.d.s["uo_out"] & 1
            a.rx = b.rx = bus
            a.step()
            cycle += 1
            if cycle % 100:            # the second clock misses every 100th tick
                b.step()

    run(3000)
    for number in range(rounds):
        ra, rb = random_record(rng), random_record(rng)
        both = number % 3 == 2         # both send at once: arbitration
        a.got, b.got = [], []
        if number % 3 != 1:
            a.send = list(ra)
        if number % 3 == 1 or both:
            b.send = list(rb)
        run(45000)
        ok = True
        if number % 3 != 1:
            ok &= b.got == [ra]
        if number % 3 == 1 or both:
            ok &= a.got == [rb]
        print(f"round {number}: {'both' if both else 'one'} -> {'ok' if ok else 'FAIL'}", flush=True)
        assert ok, (ra, rb, a.got, b.got)
    print("two chips: all frames delivered")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
