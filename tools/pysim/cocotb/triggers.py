class Trigger:
    def __init__(self, kind, count=1): self.kind, self.count = kind, count
    def __await__(self): yield self
def RisingEdge(sig): return Trigger("rise")
def FallingEdge(sig): return Trigger("fall")
def ClockCycles(sig, n, edge=None): return Trigger("fall" if edge is FallingEdge else "rise", n)
