"""Minimal two-state simulator for the Verilog subset used by src/project.v.
Parses the source, flattens the hierarchy and compiles it to Python. Anything
outside the subset raises an error. It is not a replacement for Icarus."""
import re

TOK = re.compile(r"\s+|//[^\n]*|/\*.*?\*/|`[^\n]*|(\d*'[bdh][0-9a-fA-F_]+|\d+|[A-Za-z_]\w*|<=|>=|==|!=|&&|\|\||<<|>>|[-+~!&|^?:(){}\[\],;=<>@.#*])", re.S)

def tokens(src):
    pos, out = 0, []
    while pos < len(src):
        m = TOK.match(src, pos)
        assert m, "cannot read: " + src[pos:pos + 30]
        if m.group(1): out.append(m.group(1))
        pos = m.end()
    return out

LEVELS = [["||"], ["&&"], ["|"], ["^"], ["&"], ["==", "!="], ["<", ">", "<=", ">="], ["<<", ">>"], ["+", "-"]]

class Parser:
    def __init__(self, t): self.t, self.i = t, 0
    def peek(self): return self.t[self.i] if self.i < len(self.t) else None
    def next(self):
        self.i += 1
        return self.t[self.i - 1]
    def eat(self, x):
        if self.peek() == x:
            self.i += 1
            return True
        return False
    def need(self, x):
        got = self.next()
        assert got == x, f"expected {x}, got {got} near {' '.join(self.t[self.i-8:self.i+4])}"

    def expr(self):
        c = self.binary(0)
        if self.eat("?"):
            a = self.expr(); self.need(":"); return ("?", c, a, self.expr())
        return c
    def binary(self, level):
        if level == len(LEVELS): return self.unary()
        e = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            op = self.next(); e = ("bin", op, e, self.binary(level + 1))
        return e
    def unary(self):
        if self.peek() in ("~", "!", "&", "|", "-", "^"):
            op = self.next(); return ("un", op, self.unary())
        t = self.next()
        if t == "(":
            e = self.expr(); self.need(")"); return e
        if t == "{":
            parts = [self.expr()]
            while self.eat(","): parts.append(self.expr())
            self.need("}"); return ("cat", parts)
        if "'" in t:
            w, v = t.split("'")
            return ("num", int(v[1:].replace("_", ""), {"b": 2, "d": 10, "h": 16}[v[0]]), int(w))
        if t[0].isdigit(): return ("num", int(t), 32)
        if self.eat("["):
            a = self.expr()
            if self.eat(":"):
                b = self.expr(); self.need("]"); return ("part", t, a, b)
            self.need("]"); return ("idx", t, a)
        return ("id", t)

    def statement(self):
        if self.eat(";"): return ("block", [])
        if self.eat("begin"):
            body = []
            while not self.eat("end"): body.append(self.statement())
            return ("block", body)
        if self.eat("if"):
            self.need("("); c = self.expr(); self.need(")")
            a = self.statement()
            return ("if", c, a, self.statement() if self.eat("else") else ("block", []))
        if self.eat("case"):
            self.need("("); sel = self.expr(); self.need(")")
            arms, default = [], ("block", [])
            while not self.eat("endcase"):
                if self.eat("default"):
                    self.need(":"); default = self.statement()
                else:
                    label = self.expr(); self.need(":"); arms.append((label, self.statement()))
            return ("case", sel, arms, default)
        if self.eat("for"):
            self.need("("); var = self.next(); self.need("="); first = self.expr(); self.need(";")
            cond = self.expr(); self.need(";"); self.need(var); self.need("="); step = self.expr(); self.need(")")
            return ("for", var, first, cond, step, self.statement())
        lhs = self.unary(); self.need("<="); rhs = self.expr(); self.need(";")
        return ("nba", lhs, rhs)

    def range_(self):
        if not self.eat("["): return None
        a = self.expr(); self.need(":"); b = self.expr(); self.need("]")
        assert a[0] == b[0] == "num"
        return (a[1], b[1])

    def module(self):
        self.need("module"); name = self.next()
        m = {"sig": {}, "arr": {}, "par": {}, "ports": {}, "assign": [], "seq": [], "inst": []}
        self.need("(")
        while not self.eat(")"):
            d = self.next()
            self.eat("wire") or self.eat("reg")
            r = self.range_(); n = self.next()
            m["sig"][n] = r[0] - r[1] + 1 if r else 1
            m["ports"][n] = d
            self.eat(",")
        self.need(";")
        while not self.eat("endmodule"):
            t = self.next()
            if t in ("wire", "reg", "integer"):
                r = self.range_(); w = 32 if t == "integer" else r[0] - r[1] + 1 if r else 1
                while True:
                    n = self.next(); arr = self.range_()
                    if arr: m["arr"][n] = (w, abs(arr[1] - arr[0]) + 1)
                    else: m["sig"][n] = w
                    if self.eat("="): m["assign"].append((("id", n), self.expr()))
                    if not self.eat(","): break
                self.need(";")
            elif t == "localparam":
                r = self.range_()
                while True:
                    n = self.next(); self.need("="); v = self.expr()
                    m["par"][n] = ("num", v[1], r[0] - r[1] + 1 if r else v[2])
                    if not self.eat(","): break
                self.need(";")
            elif t == "assign":
                lhs = self.unary(); self.need("="); m["assign"].append((lhs, self.expr())); self.need(";")
            elif t == "always":
                self.need("@"); self.need("(")
                reset = None
                self.need("posedge"); self.need("clk")
                if self.eat("or"):
                    self.need("negedge"); reset = self.next()
                self.need(")")
                m["seq"].append((reset, self.statement()))
            else:
                inst = self.next(); self.need("(")
                conns = {}
                while not self.eat(")"):
                    self.need("."); p = self.next(); self.need("("); conns[p] = self.expr(); self.need(")")
                    self.eat(",")
                self.need(";")
                m["inst"].append((t, inst, conns))
        return name, m

def flatten(mods, name, prefix, flat):
    m = mods[name]
    def ren(e):
        if isinstance(e, list): return [ren(x) for x in e]
        if not isinstance(e, tuple): return e
        if e[0] == "id":
            return m["par"].get(e[1]) or ("id", prefix + e[1])
        if e[0] in ("idx", "part"): return (e[0], prefix + e[1], *ren(e[2:]))
        if e[0] == "for": return ("for", prefix + e[1], *ren(e[2:]))
        return tuple(ren(x) if isinstance(x, (tuple, list)) else x for x in e)
    for n, w in m["sig"].items(): flat["sig"][prefix + n] = w
    for n, v in m["arr"].items(): flat["arr"][prefix + n] = v
    flat["assign"] += [(ren(a), ren(b)) for a, b in m["assign"]]
    flat["seq"] += [(prefix + r if r else None, ren(s)) for r, s in m["seq"]]
    for kind, inst, conns in m["inst"]:
        sub = prefix + inst + "__"
        flatten(mods, kind, sub, flat)
        for port, d in mods[kind]["ports"].items():
            outer = ren(conns[port])
            if d == "input": flat["assign"].append((("id", sub + port), outer))
            else: flat["assign"].append((outer, ("id", sub + port)))

class Compiler:
    def __init__(self, flat): self.sig, self.arr = flat["sig"], flat["arr"]
    def width(self, e):
        k = e[0]
        if k == "num": return e[2]
        if k == "id": return self.sig[e[1]]
        if k == "idx": return self.arr[e[1]][0] if e[1] in self.arr else 1
        if k == "part": return e[2][1] - e[3][1] + 1
        if k == "cat": return sum(self.width(x) for x in e[1])
        if k == "?": return max(self.width(e[2]), self.width(e[3]))
        if k == "un": return self.width(e[2]) if e[1] in "~-" else 1
        if e[1] in ("+", "-", "&", "|", "^"): return max(self.width(e[2]), self.width(e[3]))
        if e[1] in ("<<", ">>"): return self.width(e[2])
        return 1
    def code(self, e, ctx=0):
        """Python for e, evaluated at width max(ctx, own width)."""
        k = e[0]; w = max(ctx, self.width(e)); mask = (1 << w) - 1
        if k == "num": return str(e[1])
        if k == "id": return "v_" + e[1]
        if k == "idx":
            if e[1] in self.arr: return f"v_{e[1]}[{self.code(e[2])}]"
            return f"((v_{e[1]}>>{self.code(e[2])})&1)"
        if k == "part": return f"((v_{e[1]}>>{e[3][1]})&{(1 << self.width(e)) - 1})"
        if k == "cat":
            shift, out = 0, []
            for x in reversed(e[1]):
                out.append(f"(({self.code(x)})<<{shift})"); shift += self.width(x)
            return "(" + "|".join(out) + ")"
        if k == "?": return f"(({self.code(e[2], w)}) if ({self.code(e[1])}) else ({self.code(e[3], w)}))"
        if k == "un":
            op, x = e[1], e[2]
            if op == "~": return f"((~({self.code(x, w)}))&{mask})"
            if op == "-": return f"((-({self.code(x, w)}))&{mask})"
            if op == "!": return f"(0 if ({self.code(x)}) else 1)"
            if op == "&": return f"(1 if ({self.code(x)})=={(1 << self.width(x)) - 1} else 0)"
            if op == "|": return f"(1 if ({self.code(x)}) else 0)"
            return f"(bin({self.code(x)}).count('1')&1)"
        op, a, b = e[1], e[2], e[3]
        if op in ("==", "!=", "<", ">", "<=", ">="):
            c = max(self.width(a), self.width(b))
            return f"(1 if ({self.code(a, c)}){op}({self.code(b, c)}) else 0)"
        if op in ("&&", "||"):
            return f"(1 if ({self.code(a)}) {'and' if op == '&&' else 'or'} ({self.code(b)}) else 0)"
        if op in ("<<", ">>"): return f"((({self.code(a, w)}){op}({self.code(b)}))&{mask})"
        return f"((({self.code(a, w)}){op}({self.code(b, w)}))&{mask})"

    def stmt(self, s, ind, out):
        p = "    " * ind
        if s[0] == "block":
            if not s[1]: out.append(p + "pass")
            for x in s[1]: self.stmt(x, ind, out)
        elif s[0] == "if":
            out.append(f"{p}if {self.code(s[1])}:"); self.stmt(s[2], ind + 1, out)
            out.append(p + "else:"); self.stmt(s[3], ind + 1, out)
        elif s[0] == "case":
            out.append(f"{p}sel = {self.code(s[1])}")
            word = "if"
            for label, body in s[2]:
                out.append(f"{p}{word} sel == {self.code(label)}:"); self.stmt(body, ind + 1, out); word = "elif"
            out.append(p + "else:"); self.stmt(s[3], ind + 1, out)
        elif s[0] == "for":
            var = "v_" + s[1]
            out.append(f"{p}{var} = {self.code(s[2])}")
            out.append(f"{p}while {self.code(s[3])}:"); self.stmt(s[5], ind + 1, out)
            out.append(f"{p}    {var} = {self.code(s[4])}")
        else:
            lhs, rhs = s[1], s[2]
            targets = lhs[1] if lhs[0] == "cat" else [lhs]
            total = sum(self.width(x) for x in targets)
            out.append(f"{p}t = ({self.code(rhs, total)})&{(1 << total) - 1}")
            for x in targets:
                total -= self.width(x)
                val = f"((t>>{total})&{(1 << self.width(x)) - 1})"
                if x[0] == "id": out.append(f"{p}nb.append(('{x[1]}', None, None, {val}))")
                elif x[1] in self.arr: out.append(f"{p}nb.append(('{x[1]}', 'a', {self.code(x[2])}, {val}))")
                else: out.append(f"{p}nb.append(('{x[1]}', 'b', {self.code(x[2])}, {val}))")

def names(e, found):
    if isinstance(e, tuple):
        if e[0] in ("id", "idx", "part"): found.add(e[1])
        for x in e[1:]: names(x, found)
    elif isinstance(e, list):
        for x in e: names(x, found)
    return found

class Design:
    def __init__(self, source, top=None):
        p = Parser(tokens(source)); mods = {}; first = None
        while p.peek():
            n, m = p.module(); mods[n] = m; first = first or n
        flat = {"sig": {}, "arr": {}, "assign": [], "seq": []}
        flatten(mods, top or first, "", flat)
        c = Compiler(flat)
        # order the continuous assignments so each follows what it reads
        driver = {}
        for i, (lhs, _) in enumerate(flat["assign"]):
            assert lhs[0] == "id" and lhs[1] not in driver, f"bad driver {lhs}"
            driver[lhs[1]] = i
        order, state = [], {}
        def visit(i):
            if state.get(i) == 2: return
            assert state.get(i) != 1, "combinational loop"
            state[i] = 1
            for n in names(flat["assign"][i][1], set()):
                if n in driver: visit(driver[n])
            state[i] = 2; order.append(i)
        for i in range(len(flat["assign"])): visit(i)
        regs = list(flat["sig"]) + list(flat["arr"])
        load = [f"    v_{n} = s['{n}']" for n in regs]
        comb = ["def comb(s):"] + load
        for i in order:
            lhs, rhs = flat["assign"][i]; w = c.width(lhs)
            comb.append(f"    s['{lhs[1]}'] = v_{lhs[1]} = ({c.code(rhs, w)})&{(1 << w) - 1}")
        seq = ["def edge(s, only_reset):", "    nb = []"] + load
        for reset, body in flat["seq"]:
            guard = f"not only_reset or not v_{reset}" if reset else "not only_reset"
            seq.append(f"    if {guard}:"); c.stmt(body, 2, seq)
        seq.append("    return nb")
        env = {}; exec("\n".join(comb + seq), env)
        self.comb, self.edge = env["comb"], env["edge"]
        self.s = {n: 0 for n in flat["sig"]}
        for n, (w, size) in flat["arr"].items(): self.s[n] = [0] * size
        self.comb(self.s)

    def commit(self, nb):
        s, changed = self.s, False
        for n, kind, at, val in nb:
            if kind is None: new = val
            elif kind == "b": new = s[n] & ~(1 << at) | val << at
            else:
                if s[n][at] != val: s[n][at] = val; changed = True
                continue
            if s[n] != new: s[n] = new; changed = True
        return changed

    def settle(self):
        for _ in range(8):
            self.comb(self.s)
            if not self.commit(self.edge(self.s, True)): return
        raise RuntimeError("did not settle")
