"""Typed, control-flow-aware VOLT IR for the 0.3 bootstrap.

This IR is intentionally a verified inspection/lowering stage; native builds
still use the established C backend until a native backend is available.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from volt import Expr, Function, Stmt, VoltError


@dataclass
class Instruction:
    result: str | None
    op: str
    type: str | None
    args: list[str] = field(default_factory=list)
    line: int = 1


@dataclass
class Block:
    name: str
    instructions: list[Instruction] = field(default_factory=list)
    terminator: tuple[str, list[str]] | None = None


@dataclass
class IRFunction:
    name: str
    params: list[tuple[str, str]]
    blocks: list[Block]
    line: int = 1


@dataclass
class Module:
    functions: list[IRFunction]

    def format(self) -> str:
        lines = ["module volt-ir v0.3"]
        for fn in self.functions:
            params = ", ".join(f"%{n}: {t}" for n, t in fn.params)
            lines.append(f"fn @{fn.name}({params}) -> i64 {{")
            for block in fn.blocks:
                lines.append(f"{block.name}:")
                for inst in block.instructions:
                    lhs = f"{inst.result}: {inst.type} = " if inst.result else ""
                    lines.append(f"  {lhs}{inst.op}" + (" " + ", ".join(inst.args) if inst.args else ""))
                assert block.terminator is not None
                op, args = block.terminator
                lines.append(f"  {op}" + (" " + ", ".join(args) if args else ""))
            lines.append("}")
        return "\n".join(lines) + "\n"


class Lowerer:
    def __init__(self, function: Function):
        self.function = function
        self.blocks = [Block("entry")]
        self.current = self.blocks[0]
        self.temp = 0
        self.block_id = 0
        self.scopes: list[dict[str, str]] = [{}]

    def value(self, op: str, typ: str, *args: str, line: int = 1) -> str:
        self.temp += 1
        name = f"%{self.temp}"
        self.current.instructions.append(Instruction(name, op, typ, list(args), line))
        return name

    def emit(self, op: str, *args: str, line: int = 1) -> None:
        self.current.instructions.append(Instruction(None, op, None, list(args), line))

    def block(self, prefix: str) -> Block:
        self.block_id += 1
        result = Block(f"{prefix}.{self.block_id}")
        self.blocks.append(result)
        return result

    def jump(self, target: Block) -> None:
        if self.current.terminator is None:
            self.current.terminator = ("br", [target.name])

    def lookup(self, name: str) -> str:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise VoltError(f"internal IR error: unknown variable {name}")

    def expression(self, expr: Expr) -> str:
        if expr.kind == "number":
            return self.value("const", "i64", str(expr.value), line=expr.line)
        if expr.kind == "variable":
            location = self.lookup(str(expr.value))
            return location if location.startswith("%arg.") else self.value("load", "i64", location, line=expr.line)
        if expr.kind == "call":
            assert expr.args is not None
            args = [self.expression(arg) for arg in expr.args]
            return self.value("call", "i64", "@" + str(expr.value), *args, line=expr.line)
        if expr.kind == "unary":
            assert expr.left
            return self.value("unary." + str(expr.value), "i64", self.expression(expr.left), line=expr.line)
        if expr.kind == "binary":
            assert expr.left and expr.right
            lhs = self.expression(expr.left)
            if expr.value in ("&&", "||"):
                result_ptr = self.value("alloca", "ptr<i64>", line=expr.line)
                initial = "0" if expr.value == "&&" else "1"
                initial_value = self.value("const", "i64", initial, line=expr.line)
                self.emit("store", result_ptr, initial_value, line=expr.line)
                rhs_block = self.block("logic.rhs")
                done_block = self.block("logic.end")
                if expr.value == "&&":
                    self.current.terminator = ("condbr", [lhs, rhs_block.name, done_block.name])
                else:
                    self.current.terminator = ("condbr", [lhs, done_block.name, rhs_block.name])
                self.current = rhs_block
                rhs = self.expression(expr.right)
                zero = self.value("const", "i64", "0", line=expr.line)
                normalized = self.value("binary.!=", "i64", rhs, zero, line=expr.line)
                self.emit("store", result_ptr, normalized, line=expr.line)
                self.jump(done_block)
                self.current = done_block
                return self.value("load", "i64", result_ptr, line=expr.line)
            rhs = self.expression(expr.right)
            return self.value("binary." + str(expr.value), "i64", lhs, rhs, line=expr.line)
        raise VoltError(f"internal IR error: expression {expr.kind}")

    def statements(self, statements: list[Stmt], scoped: bool = True) -> None:
        if scoped:
            self.scopes.append({})
        for stmt in statements:
            if self.current.terminator is not None:
                # Keep unreachable source out of the CFG.
                break
            if stmt.kind == "let":
                assert stmt.name is not None and stmt.expr is not None
                ptr = self.value("alloca", "ptr<i64>", line=stmt.line)
                initial = self.expression(stmt.expr)
                self.emit("store", ptr, initial, line=stmt.line)
                self.scopes[-1][stmt.name] = ptr
            elif stmt.kind == "assign":
                assert stmt.name is not None and stmt.expr is not None
                self.emit("store", self.lookup(stmt.name), self.expression(stmt.expr), line=stmt.line)
            elif stmt.kind == "print":
                assert stmt.expr
                self.emit("print", self.expression(stmt.expr), line=stmt.line)
            elif stmt.kind == "return":
                assert stmt.expr
                self.current.terminator = ("ret", [self.expression(stmt.expr)])
            elif stmt.kind == "if":
                assert stmt.expr and stmt.body is not None
                cond = self.expression(stmt.expr)
                yes, no, merge = self.block("if.then"), self.block("if.else"), self.block("if.end")
                self.current.terminator = ("condbr", [cond, yes.name, no.name])
                self.current = yes
                self.statements(stmt.body)
                self.jump(merge)
                self.current = no
                if stmt.else_body is not None:
                    self.statements(stmt.else_body)
                self.jump(merge)
                self.current = merge
            elif stmt.kind == "while":
                assert stmt.expr and stmt.body is not None
                cond, body, done = self.block("while.cond"), self.block("while.body"), self.block("while.end")
                self.jump(cond)
                self.current = cond
                value = self.expression(stmt.expr)
                self.current.terminator = ("condbr", [value, body.name, done.name])
                self.current = body
                self.statements(stmt.body)
                self.jump(cond)
                self.current = done
        if scoped:
            self.scopes.pop()

    def lower(self) -> IRFunction:
        self.scopes = [{name: f"%arg.{name}" for name, _ in self.function.params}]
        self.statements(self.function.body, scoped=False)
        if self.current.terminator is None:
            zero = self.value("const", "i64", "0", line=self.function.line)
            self.current.terminator = ("ret", [zero])
        return IRFunction(self.function.name, self.function.params, self.blocks, self.function.line)


def lower(functions: list[Function]) -> Module:
    module = Module([Lowerer(fn).lower() for fn in functions])
    verify(module)
    return module


def verify(module: Module) -> None:
    names = {fn.name for fn in module.functions}
    if len(names) != len(module.functions):
        raise VoltError("IR verification failed: duplicate function")
    for fn in module.functions:
        blocks = {block.name: block for block in fn.blocks}
        if len(blocks) != len(fn.blocks) or not fn.blocks or fn.blocks[0].name != "entry":
            raise VoltError(f"IR verification failed in @{fn.name}: invalid blocks")
        for block in fn.blocks:
            if block.terminator is None:
                raise VoltError(f"IR verification failed in @{fn.name}:{block.name}: missing terminator")
            op, args = block.terminator
            targets = args[-2:] if op == "condbr" else args if op == "br" else []
            if op not in ("br", "condbr", "ret"):
                raise VoltError(f"IR verification failed: invalid terminator {op}")
            if any(target not in blocks for target in targets):
                raise VoltError(f"IR verification failed in @{fn.name}:{block.name}: unknown branch target")
            for inst in block.instructions:
                if inst.op == "call" and inst.args[0][1:] not in names:
                    raise VoltError(f"IR verification failed: unknown callee {inst.args[0]}")
                if inst.op == "store" and len(inst.args) != 2:
                    raise VoltError("IR verification failed: malformed store")
