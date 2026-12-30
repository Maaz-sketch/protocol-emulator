"""Just enough of cocotb to run test/test.py on vsim.py."""
class Task:
    def __init__(self, coro): self.coro, self.wait, self.done = coro, None, False
    def __await__(self):
        while not self.done: yield Join(self)
    def cancel(self): self.done = True; self.coro.close()
TESTS, TASKS = [], []
def test(*a, **k):
    def add(f): TESTS.append(f); return f
    return add
def start_soon(coro):
    if coro is None: return None          # the clock: run.py drives it
    t = Task(coro); TASKS.append(t); return t

class Join:
    kind, count = 'join', 1
    def __init__(self, task): self.task = task
