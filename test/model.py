"""Reference model of the chip, written from the instruction set, cycle by cycle."""


class Core:
    def __init__(self):
        self.memory = [0] * 64
        self.pc = self.data = self.count = self.count2 = self.timer = self.rx = self.od = 0
        self.out = 0xFF
        self.txq, self.rxq = [], []
        self.split = False

    def head(self):
        return self.rxq[0] if self.rxq else self.rx

    def step(self, pins, bus, other_rx, host, push=False, pop=False):
        word = self.memory[self.pc]
        op, pin = word >> 12, (word >> 9) & 7
        value, drain = word & 1, (word >> 1) & 1
        nxt = (self.pc + 1) % 64
        take = op == 8 and drain and bool(self.txq)
        add_tx = push and (len(self.txq) < 16 or take)
        take_rx = pop and bool(self.rxq)
        add_rx = op == 12 and (len(self.rxq) < 16 or take_rx)
        received, queued = self.rx, self.txq[0] if self.txq else 0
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
        elif op == 10:                        # count2
            self.count2 = word & 0xFF
        elif op == 11:                        # loop2
            if self.count2 != 1:
                nxt = word & 63
            self.count2 = (self.count2 - 1) & 0xFF
        elif op == 7:                         # jmp, jif
            if (word >> 6) & 1:               # jlost
                taken = bus & 1 and not (pins >> pin) & 1
            else:
                taken = not (word >> 8) & 1 or (pins >> pin) & 1 == (word >> 7) & 1
            if taken:
                nxt = word & 63
        elif op == 8:                         # pull, pull other, pull queue
            if not drain:
                self.data = other_rx if value else host
            elif take:
                self.data = queued
            else:
                nxt = self.pc
        elif op == 12:                        # push
            pass
        elif op == 13:                        # split
            self.split = True
        elif op == 9:                         # in
            bit = (pins >> pin) & 1
            self.rx = ((self.rx << 1) | bit) & 0xFF if value else (self.rx >> 1) | (bit << 7)
        else:
            nxt = self.pc                     # stop
        self.pc = nxt
        if take:
            self.txq.pop(0)
        if add_tx:
            self.txq.append(host)
        if take_rx:
            self.rxq.pop(0)
        if add_rx:
            self.rxq.append(received)


class Chip:
    """Running chip (load low). Call step() once per rising clock edge."""

    def __init__(self, programs):
        self.cores = [Core(), Core()]
        for core, words in zip(self.cores, programs):
            core.memory[:len(words)] = words
        self.sync1 = self.pins = self.strobe_old = self.step_number = 0

    def step(self, uio_in, ui_in):
        a, b = self.cores
        bus, rx_a, rx_b = a.out & b.out, a.rx, b.rx
        strobe = bool(self.pins & 2) and not self.strobe_old
        self.strobe_old = bool(self.pins & 2)
        push, pop = strobe and not self.pins & 128, strobe and bool(self.pins & 128)
        second = bool(self.pins & 64)
        reading = bool(self.pins & 128)
        chosen = b if second else a
        if pop and chosen.split and self.step_number != 2:
            pop = False
        if not reading:
            self.step_number = 0
        elif strobe:
            self.step_number = (self.step_number + 1) % 3
        a.step(self.pins, bus, rx_b, ui_in, push and not second, pop and not second)
        b.step(self.pins, bus, rx_a, ui_in, push and second, pop and second)
        self.sync1, self.pins = uio_in, self.sync1

    def outputs(self):
        a, b = self.cores
        uo = a.out & b.out
        if self.pins & 128:
            core = b if self.pins & 64 else a
            if not core.split:
                uo = core.head()
            else:
                flags = (8 * (len(core.txq) == 16) | 4 * (not core.txq)
                         | 2 * (len(core.rxq) == 16) | 1 * bool(core.rxq))
                half = [flags, core.head() & 15, core.head() >> 4][self.step_number]
                uo = (half << 4) | (uo & 15)
        return uo, (a.od | b.od) & 0x30
