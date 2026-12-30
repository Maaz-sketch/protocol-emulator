"""python run.py <repo> [test name ...]"""
import os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
repo = os.path.abspath(sys.argv[1])
sys.path[:0] = [here, os.path.join(repo, "test")]
import cocotb, vsim
import test as suite

design = vsim.Design(open(os.path.join(repo, "src", "project.v")).read())
writes = {}
class Signal:
    def __init__(self, name): self.name = name
    @property
    def value(self): return design.s.get(self.name, 0)
    @value.setter
    def value(self, v):
        if self.name != "clk": writes[self.name] = int(v)
class Dut:
    def __init__(self): self.sigs = {}
    def __getattr__(self, n): return self.sigs.setdefault(n, Signal(n))

def flush():
    for n, v in writes.items():
        assert 0 <= v <= (255 if n in ("ui_in", "uio_in") else 1), (n, v)
        design.s[n] = v
    writes.clear(); design.settle()

def resume(task):
    try: task.wait = task.coro.send(None); task.left = task.wait.count
    except StopIteration:
        task.done = True
        for other in list(cocotb.TASKS):
            if not other.done and other.wait and other.wait.kind == "join" and other.wait.task is task:
                resume(other)

def run(fn):
    cocotb.TASKS.clear(); writes.clear()
    main = cocotb.start_soon(fn(Dut()))
    half = 0
    while not main.done:
        kind = "rise" if half % 2 == 0 else "fall"
        nb = design.edge(design.s, False) if kind == "rise" else []
        for t in list(cocotb.TASKS):
            if t.done: continue
            if t.wait is None: continue
            if t.wait.kind == kind:
                t.left -= 1
                if t.left == 0: resume(t)
        design.commit(nb)
        flush()
        fresh = [t for t in cocotb.TASKS if t.wait is None and not t.done]
        while fresh:
            for t in fresh: resume(t)
            flush()
            fresh = [t for t in cocotb.TASKS if t.wait is None and not t.done]
        half += 1
        assert half < 20_000_000, "timeout"
    for t in cocotb.TASKS:
        if not t.done: t.cancel()
    return half // 2

wanted = sys.argv[2:]
passed = failed = 0
for fn in cocotb.TESTS:
    if wanted and fn.__name__ not in wanted: continue
    begin = time.time()
    try:
        cycles = run(fn); passed += 1
        print(f"PASS {fn.__name__}  {cycles} cycles  {time.time()-begin:.1f}s", flush=True)
    except Exception as e:
        failed += 1
        print(f"FAIL {fn.__name__}: {type(e).__name__}: {str(e)[:200]}", flush=True)
print(f"TOTAL {passed + failed} PASS {passed} FAIL {failed}")
sys.exit(bool(failed))
