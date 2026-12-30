"""Reference model of the chip, written from the instruction set, cycle by cycle."""


class Core:
    def __init__(self):
        self.memory = [0] * 64
        self.pc = self.data = self.count = self.timer = self.rx = self.od = 0
        self.out = 0xFF

    def step(self, pins, bus, other_rx, host):
        word = self.memory[self.pc]
        op, pin = word >> 12, (word >> 9) & 7
        value, drain = word & 1, (word >> 1) & 1
        nxt = (self.pc + 1) % 64
        if op in (1, 2):                      # set, out
            if op == 2:
                bit = (self.data >> 7) & 1 if value else self.data & 1
                self.data = (self.data << 1) & 0xFF if value else self.data >> 1
            else:
                bit = value
            if drain:
                self.od = self.od & ~(1 << pin) | ((1 - bit) << pin)
            else:
                self.out = self.out & ~(1 << pin) | (bit << pin)
        elif op == 3:                         # wait, waitout
            if ((bus if drain else pins) >> pin) & 1 != value:
                nxt = self.pc
        elif op == 4:                         # delay
            if self.timer + 1 >= word & 0xFFF:
                self.timer = 0
            else:
                self.timer += 1
                nxt = self.pc
        elif op == 5:
            self.count = word & 0xFF
        elif op == 6:                         # loop
            if self.count != 1:
                nxt = word & 63
            self.count = (self.count - 1) & 0xFF
        elif op == 7:                         # jmp, jif
            if not (word >> 8) & 1 or (pins >> pin) & 1 == (word >> 7) & 1:
                nxt = word & 63
        elif op == 8:
            self.data = other_rx if value else host
        elif op == 9:                         # in
            bit = (pins >> pin) & 1
            self.rx = ((self.rx << 1) | bit) & 0xFF if value else (self.rx >> 1) | (bit << 7)
        else:
            nxt = self.pc                     # stop
        self.pc = nxt


class Chip:
    """Running chip (load low). Call step() once per rising clock edge."""

    def __init__(self, programs):
        self.cores = [Core(), Core()]
        for core, words in zip(self.cores, programs):
            core.memory[:len(words)] = words
        self.sync1 = self.pins = 0

    def step(self, uio_in, ui_in):
        a, b = self.cores
        bus, rx_a, rx_b = a.out & b.out, a.rx, b.rx
        a.step(self.pins, bus, rx_b, ui_in)
        b.step(self.pins, bus, rx_a, ui_in)
        self.sync1, self.pins = uio_in, self.sync1

    def outputs(self):
        a, b = self.cores
        if self.pins & 128:
            uo = b.rx if self.pins & 64 else a.rx
        else:
            uo = a.out & b.out
        return uo, (a.od | b.od) & 0x30
