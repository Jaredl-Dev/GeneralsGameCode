"""Resolve the game and retail conditionals of a source file for one game.

Only conditionals whose outcome depends on RTS_GENERALS, RTS_ZEROHOUR and RETAIL_COMPATIBLE_*
are resolved. Any other #if is kept as written, with its contents still resolved, so the
output shows the code a game compiles in the given retail setting without losing context.
Evaluation is three-valued: a condition is only decided when the known macros decide it,
for example `RTS_GENERALS && defined(_DEBUG)` is false for Zero Hour but stays open for
Generals.
"""

from __future__ import annotations

import re

_DIRECTIVE_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)$", re.S)
_TOKEN_RE = re.compile(r"\s*(?:(\d+)[uUlL]*|([A-Za-z_]\w*)|(\|\||&&|==|!=|<=|>=|[!()<>+\-*/%]))")
_RETAIL_RE = re.compile(r"^RETAIL_COMPATIBLE_\w+$")
_GAME_MACROS = ("RTS_GENERALS", "RTS_ZEROHOUR")


class Macros:
    def __init__(self, game: str, retail: bool):
        self.game_macro = "RTS_GENERALS" if game == "generals" else "RTS_ZEROHOUR"
        self.retail = 1 if retail else 0

    def value(self, name: str):
        if name in _GAME_MACROS:
            return 1 if name == self.game_macro else 0
        if _RETAIL_RE.match(name):
            return self.retail
        return None

    def defined(self, name: str):
        if name in _GAME_MACROS:
            return 1 if name == self.game_macro else 0
        if _RETAIL_RE.match(name):
            return 1
        return None


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return text.split("//", 1)[0]


def _tokenize(text: str) -> list[str]:
    tokens, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError(f"cannot parse '{text}'")
        tokens.append(m.group(1) or m.group(2) or m.group(3))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return tokens


class _Parser:
    def __init__(self, tokens: list[str], macros: Macros):
        self.t = tokens
        self.i = 0
        self.m = macros

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, expected=None):
        tok = self.peek()
        if expected is not None and tok != expected:
            raise ValueError(f"expected {expected}, got {tok}")
        self.i += 1
        return tok

    def parse(self):
        v = self.or_()
        if self.peek() is not None:
            raise ValueError(f"unexpected {self.peek()}")
        return v

    def or_(self):
        v = self.and_()
        while self.peek() == "||":
            self.take()
            r = self.and_()
            if v == 1 or r == 1 or (v not in (None, 0)) or (r not in (None, 0)):
                v = 1
            elif v is None or r is None:
                v = None
            else:
                v = 0
        return v

    def and_(self):
        v = self.cmp()
        while self.peek() == "&&":
            self.take()
            r = self.cmp()
            if v == 0 or r == 0:
                v = 0
            elif v is None or r is None:
                v = None
            else:
                v = 1
        return v

    def cmp(self):
        v = self.add()
        while self.peek() in ("==", "!=", "<", ">", "<=", ">="):
            op = self.take()
            r = self.add()
            if v is None or r is None:
                v = None
            else:
                v = int({"==": v == r, "!=": v != r, "<": v < r, ">": v > r,
                         "<=": v <= r, ">=": v >= r}[op])
        return v

    def add(self):
        v = self.mul()
        while self.peek() in ("+", "-"):
            op = self.take()
            r = self.mul()
            v = None if v is None or r is None else (v + r if op == "+" else v - r)
        return v

    def mul(self):
        v = self.unary()
        while self.peek() in ("*", "/", "%"):
            op = self.take()
            r = self.unary()
            if v is None or r is None or (op != "*" and r == 0):
                v = None
            else:
                v = v * r if op == "*" else (int(v / r) if op == "/" else v % r)
        return v

    def unary(self):
        tok = self.peek()
        if tok == "!":
            self.take()
            v = self.unary()
            return None if v is None else int(not v)
        if tok == "-":
            self.take()
            v = self.unary()
            return None if v is None else -v
        if tok == "(":
            self.take()
            v = self.or_()
            self.take(")")
            return v
        if tok == "defined":
            self.take()
            if self.peek() == "(":
                self.take()
                name = self.take()
                self.take(")")
            else:
                name = self.take()
            return self.m.defined(name)
        if tok is None:
            raise ValueError("unexpected end of expression")
        self.take()
        if tok.isdigit():
            return int(tok)
        if re.match(r"[A-Za-z_]\w*$", tok):
            # A function-like macro call such as __has_include(x) is unknown.
            if self.peek() == "(":
                depth = 0
                while self.peek() is not None:
                    t = self.take()
                    depth += t == "("
                    depth -= t == ")"
                    if depth == 0:
                        break
                return None
            return self.m.value(tok)
        raise ValueError(f"unexpected {tok}")


def evaluate(expr: str, macros: Macros):
    """1, 0 or None when the known macros do not decide the expression."""
    try:
        return _Parser(_tokenize(_strip_comments(expr)), macros).parse()
    except ValueError:
        return None


def _condition(kind: str, rest: str, macros: Macros):
    rest = _strip_comments(rest).strip()
    if kind == "ifdef":
        return macros.defined(rest.split()[0]) if rest else None
    if kind == "ifndef":
        v = macros.defined(rest.split()[0]) if rest else None
        return None if v is None else int(not v)
    return evaluate(rest, macros)


def resolve(lines: list[str], game: str, retail: bool) -> list[str]:
    """Return the lines that game compiles, with the known conditionals removed."""
    return [text for _, text in resolve_with_lines(lines, game, retail)]


def resolve_with_lines(lines: list[str], game: str, retail: bool) -> list[tuple[int, str]]:
    """Like resolve(), but pair each kept line with its 1-based line number in lines."""
    macros = Macros(game, retail)
    out: list[tuple[int, str]] = []
    # Frame: [mode, parent_active, active, taken, emit_endif]
    stack: list[list] = []
    active = True
    i = 0
    while i < len(lines):
        start = i
        logical = lines[i]
        while logical.endswith("\\") and i + 1 < len(lines):
            i += 1
            logical = logical[:-1] + " " + lines[i]
        physical = lines[start:i + 1]
        i += 1
        m = _DIRECTIVE_RE.match(logical)
        if not m:
            if active:
                out.extend(zip(range(start + 1, i + 1), physical))
            continue
        kind, rest = m.group(1), m.group(2)
        if kind in ("if", "ifdef", "ifndef"):
            v = _condition(kind, rest, macros)
            if v is None:
                stack.append(["keep", active, active, False, True])
                if active:
                    out.extend(zip(range(start + 1, i + 1), physical))
            else:
                stack.append(["resolve", active, active and bool(v), bool(v), False])
                active = active and bool(v)
            continue
        if not stack:
            if active:
                out.extend(zip(range(start + 1, i + 1), physical))
            continue
        frame = stack[-1]
        mode, parent = frame[0], frame[1]
        if kind == "elif":
            if mode == "keep":
                if parent:
                    out.extend(zip(range(start + 1, i + 1), physical))
                active = parent
            elif frame[3]:
                active = False
            else:
                v = evaluate(rest, macros)
                if v is None:
                    # Earlier branches were all false and are dropped, so this branch
                    # becomes the start of a kept conditional.
                    frame[0] = "keep"
                    frame[4] = True
                    if parent:
                        out.append((start + 1, re.sub(r"#(\s*)elif", r"#\1if", physical[0], count=1)))
                        out.extend(zip(range(start + 2, i + 1), physical[1:]))
                    active = parent
                else:
                    frame[3] = bool(v)
                    active = parent and bool(v)
            frame[2] = active
        elif kind == "else":
            if mode == "keep":
                if parent:
                    out.extend(zip(range(start + 1, i + 1), physical))
                active = parent
            else:
                active = parent and not frame[3]
                frame[3] = True
            frame[2] = active
        elif kind == "endif":
            stack.pop()
            if frame[4] and parent:
                out.extend(zip(range(start + 1, i + 1), physical))
            active = parent
    return out
