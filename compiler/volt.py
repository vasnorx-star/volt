#!/usr/bin/env python3
"""VOLT 0.1 - a tiny ahead-of-time compiler prototype.

The front end is written in Python. It emits portable C11, then invokes the
system C compiler to produce a native executable. This is a bootstrap
implementation, not the final VOLT compiler architecture.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


class VoltError(Exception):
    pass


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int
    column: int


TOKEN_RE = re.compile(
    r"(?P<SPACE>\s+)"
    r"|(?P<COMMENT>//[^\n]*)"
    r"|(?P<NUMBER>0|[1-9][0-9]*)"
    r"|(?P<IDENT>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<OP>==|!=|<=|>=|&&|\|\||->|[{}(),:;=+\-*/%!<>])"
)

KEYWORDS = {"fn", "let", "mut", "i64", "print", "return", "if", "else", "while"}
I64_MAX = 9223372036854775807
I64_MIN_MAGNITUDE = 9223372036854775808


def lex(source: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    line = 1
    column = 1
    while pos < len(source):
        match = TOKEN_RE.match(source, pos)
        if not match:
            excerpt = source[pos:pos + 20].splitlines()[0]
            raise VoltError(f"{line}:{column}: unexpected character near {excerpt!r}")
        kind = match.lastgroup or ""
        value = match.group()
        if kind not in ("SPACE", "COMMENT"):
            if kind == "IDENT" and value in KEYWORDS:
                kind = value.upper()
            tokens.append(Token(kind, value, line, column))
        lines = value.split("\n")
        if len(lines) > 1:
            line += len(lines) - 1
            column = len(lines[-1]) + 1
        else:
            column += len(value)
        pos = match.end()
    tokens.append(Token("EOF", "", line, column))
    return tokens


@dataclass
class Expr:
    kind: str
    value: object | None = None
    left: Expr | None = None
    right: Expr | None = None
    args: list[Expr] | None = None
    line: int = 1
    column: int = 1


@dataclass
class Stmt:
    kind: str
    name: str | None = None
    mutable: bool = False
    expr: Expr | None = None
    body: list[Stmt] | None = None
    else_body: list[Stmt] | None = None
    line: int = 1
    column: int = 1


@dataclass
class Function:
    name: str
    params: list[tuple[str, str]]
    body: list[Stmt]
    line: int
    column: int


class Parser:
    PRECEDENCE = {
        "||": 1,
        "&&": 2,
        "==": 3, "!=": 3, "<": 3, "<=": 3, ">": 3, ">=": 3,
        "+": 4, "-": 4,
        "*": 5, "/": 5, "%": 5,
    }

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.index = 0

    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        token = self.current
        if token.kind != "EOF":
            self.index += 1
        return token

    def accept(self, value: str) -> Token | None:
        if self.current.value == value:
            return self.advance()
        return None

    def expect(self, value: str) -> Token:
        if self.current.value != value:
            token = self.current
            raise VoltError(f"{token.line}:{token.column}: expected {value!r}, got {token.value or 'end of file'!r}")
        return self.advance()

    def expect_kind(self, kind: str, what: str) -> Token:
        if self.current.kind != kind:
            token = self.current
            raise VoltError(f"{token.line}:{token.column}: expected {what}, got {token.value or 'end of file'!r}")
        return self.advance()

    def parse(self) -> list[Function]:
        functions: list[Function] = []
        while self.current.kind != "EOF":
            functions.append(self.parse_function())
        if not functions:
            raise VoltError("source file must contain at least one function")
        return functions

    def parse_function(self) -> Function:
        start = self.expect("fn")
        name = self.expect_kind("IDENT", "function name").value
        self.expect("(")
        params: list[tuple[str, str]] = []
        if self.current.value != ")":
            while True:
                param_name = self.expect_kind("IDENT", "parameter name").value
                self.expect(":")
                self.expect("i64")
                params.append((param_name, "i64"))
                if not self.accept(","):
                    break
        self.expect(")")
        self.expect("->")
        self.expect("i64")
        body = self.parse_block()
        return Function(name, params, body, start.line, start.column)

    def parse_block(self) -> list[Stmt]:
        self.expect("{")
        statements: list[Stmt] = []
        while self.current.value != "}":
            if self.current.kind == "EOF":
                token = self.current
                raise VoltError(f"{token.line}:{token.column}: expected '}}' before end of file")
            statements.append(self.parse_statement())
        self.expect("}")
        return statements

    def parse_statement(self) -> Stmt:
        token = self.current
        if self.accept("let"):
            mutable = bool(self.accept("mut"))
            name = self.expect_kind("IDENT", "variable name").value
            self.expect(":")
            self.expect("i64")
            self.expect("=")
            expr = self.parse_expression()
            self.expect(";")
            return Stmt("let", name=name, mutable=mutable, expr=expr, line=token.line, column=token.column)
        if self.accept("print"):
            self.expect("(")
            expr = self.parse_expression()
            self.expect(")")
            self.expect(";")
            return Stmt("print", expr=expr, line=token.line, column=token.column)
        if self.accept("return"):
            expr = self.parse_expression()
            self.expect(";")
            return Stmt("return", expr=expr, line=token.line, column=token.column)
        if self.accept("if"):
            condition = self.parse_expression()
            body = self.parse_block()
            else_body = self.parse_block() if self.accept("else") else None
            return Stmt("if", expr=condition, body=body, else_body=else_body, line=token.line, column=token.column)
        if self.accept("while"):
            condition = self.parse_expression()
            body = self.parse_block()
            return Stmt("while", expr=condition, body=body, line=token.line, column=token.column)
        if self.current.kind == "IDENT" and self.tokens[self.index + 1].value == "=":
            name = self.advance().value
            self.expect("=")
            expr = self.parse_expression()
            self.expect(";")
            return Stmt("assign", name=name, expr=expr, line=token.line, column=token.column)
        raise VoltError(f"{token.line}:{token.column}: expected let, assignment, print, return, if, or while")

    def parse_expression(self, min_precedence: int = 1) -> Expr:
        token = self.advance()
        if token.kind == "NUMBER":
            left = Expr("number", value=int(token.value), line=token.line, column=token.column)
        elif token.kind == "IDENT":
            if self.accept("("):
                args: list[Expr] = []
                if self.current.value != ")":
                    while True:
                        args.append(self.parse_expression())
                        if not self.accept(","):
                            break
                self.expect(")")
                left = Expr("call", value=token.value, args=args, line=token.line, column=token.column)
            else:
                left = Expr("variable", value=token.value, line=token.line, column=token.column)
        elif token.value in ("-", "!"):
            left = Expr("unary", value=token.value, left=self.parse_expression(6), line=token.line, column=token.column)
        elif token.value == "(":
            left = self.parse_expression()
            self.expect(")")
        else:
            raise VoltError(f"{token.line}:{token.column}: expected an expression, got {token.value or 'end of file'!r}")

        while True:
            op = self.current.value
            precedence = self.PRECEDENCE.get(op, 0)
            if precedence < min_precedence:
                break
            self.advance()
            right = self.parse_expression(precedence + 1)
            left = Expr("binary", value=op, left=left, right=right, line=left.line, column=left.column)
        return left


@dataclass
class Symbol:
    mutable: bool


class Checker:
    def __init__(self, functions: list[Function]):
        self.functions: dict[str, Function] = {}
        for function in functions:
            if function.name in self.functions:
                raise VoltError(f"{function.line}:{function.column}: duplicate function '{function.name}'")
            self.functions[function.name] = function
        self.scopes: list[dict[str, Symbol]] = []
        self.current_function = ""

    def fail(self, line: int, column: int, message: str) -> None:
        raise VoltError(f"{line}:{column}: {message}")

    def check(self) -> None:
        if len(self.functions) == 0:
            raise VoltError("no functions found")
        for function in self.functions.values():
            self.current_function = function.name
            if function.name == "print":
                self.fail(function.line, function.column, "'print' is reserved")
            names = [name for name, _ in function.params]
            if len(names) != len(set(names)):
                self.fail(function.line, function.column, f"duplicate parameter in function '{function.name}'")
            self.scopes = [{}]
            for name, _ in function.params:
                self.scopes[0][name] = Symbol(mutable=False)
            self.check_block(function.body, create_scope=False)
        main = self.functions.get("main")
        if main is None:
            raise VoltError("program must define fn main() -> i64")
        if main.params:
            self.fail(main.line, main.column, "main must not take parameters")

    def find_symbol(self, name: str) -> Symbol | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def check_expr(self, expr: Expr) -> None:
        if expr.kind == "number":
            if expr.value > I64_MAX:
                self.fail(expr.line, expr.column, "integer literal is larger than the maximum i64 value")
        elif expr.kind == "variable":
            if self.find_symbol(str(expr.value)) is None:
                self.fail(expr.line, expr.column, f"unknown variable '{expr.value}'")
        elif expr.kind == "call":
            function = self.functions.get(str(expr.value))
            if function is None:
                self.fail(expr.line, expr.column, f"unknown function '{expr.value}'")
            assert expr.args is not None
            if len(expr.args) != len(function.params):
                self.fail(expr.line, expr.column, f"function '{expr.value}' expects {len(function.params)} argument(s), got {len(expr.args)}")
            for arg in expr.args:
                self.check_expr(arg)
        elif expr.kind == "unary":
            assert expr.left is not None
            # The one i64 value whose magnitude is outside the positive range
            # is valid only as the operand of unary minus.
            if not (expr.value == "-" and expr.left.kind == "number" and expr.left.value == I64_MIN_MAGNITUDE):
                self.check_expr(expr.left)
        elif expr.kind == "binary":
            assert expr.left is not None and expr.right is not None
            self.check_expr(expr.left)
            self.check_expr(expr.right)
        else:
            self.fail(expr.line, expr.column, f"internal error: unknown expression kind {expr.kind}")

    def check_block(self, statements: list[Stmt], create_scope: bool = True) -> None:
        if create_scope:
            self.scopes.append({})
        for stmt in statements:
            if stmt.kind == "let":
                assert stmt.name is not None and stmt.expr is not None
                self.check_expr(stmt.expr)
                if stmt.name in self.scopes[-1]:
                    self.fail(stmt.line, stmt.column, f"variable '{stmt.name}' is already declared in this scope")
                self.scopes[-1][stmt.name] = Symbol(mutable=stmt.mutable)
            elif stmt.kind == "assign":
                assert stmt.name is not None and stmt.expr is not None
                symbol = self.find_symbol(stmt.name)
                if symbol is None:
                    self.fail(stmt.line, stmt.column, f"unknown variable '{stmt.name}'")
                if not symbol.mutable:
                    self.fail(stmt.line, stmt.column, f"cannot assign to immutable variable '{stmt.name}'; declare it with 'let mut'")
                self.check_expr(stmt.expr)
            elif stmt.kind in ("print", "return"):
                assert stmt.expr is not None
                self.check_expr(stmt.expr)
            elif stmt.kind == "if":
                assert stmt.expr is not None and stmt.body is not None
                self.check_expr(stmt.expr)
                self.check_block(stmt.body)
                if stmt.else_body is not None:
                    self.check_block(stmt.else_body)
            elif stmt.kind == "while":
                assert stmt.expr is not None and stmt.body is not None
                self.check_expr(stmt.expr)
                self.check_block(stmt.body)
        if create_scope:
            self.scopes.pop()


class CGenerator:
    def __init__(self):
        self.lines: list[str] = []
        self.indent = 0
        self.next_local = 0
        self.scopes: list[dict[str, str]] = []

    def emit(self, line: str = "") -> None:
        self.lines.append("    " * self.indent + line if line else "")

    def c_function(self, name: str) -> str:
        return f"volt_fn_{name}"

    def lookup(self, name: str) -> str:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise VoltError(f"internal compiler error: unresolved variable '{name}' during code generation")

    def expression(self, expr: Expr) -> str:
        if expr.kind == "number":
            return f"INT64_C({expr.value})"
        if expr.kind == "variable":
            return self.lookup(str(expr.value))
        if expr.kind == "call":
            assert expr.args is not None
            # Materialize arguments in source order before making the call.
            args = ", ".join(self.expression(arg) for arg in expr.args)
            return self.materialize(f"{self.c_function(str(expr.value))}({args})")
        if expr.kind == "unary":
            assert expr.left is not None
            if expr.value == "-" and expr.left.kind == "number" and expr.left.value == I64_MIN_MAGNITUDE:
                return "INT64_MIN"
            operand = self.expression(expr.left)
            return self.materialize(f"({expr.value}{operand})")
        if expr.kind == "binary":
            assert expr.left is not None and expr.right is not None
            left = self.expression(expr.left)
            if expr.value == "&&":
                result = self.materialize("INT64_C(0)")
                self.emit(f"if (({left}) != 0) {{")
                self.indent += 1
                right = self.expression(expr.right)
                self.emit(f"{result} = (({right}) != 0);")
                self.indent -= 1
                self.emit("}")
                return result
            if expr.value == "||":
                result = self.materialize("INT64_C(1)")
                self.emit(f"if (({left}) == 0) {{")
                self.indent += 1
                right = self.expression(expr.right)
                self.emit(f"{result} = (({right}) != 0);")
                self.indent -= 1
                self.emit("}")
                return result
            right = self.expression(expr.right)
            if expr.value == "/":
                return self.materialize(f"volt_div({left}, {right})")
            if expr.value == "%":
                return self.materialize(f"volt_mod({left}, {right})")
            return self.materialize(f"({left} {expr.value} {right})")
        raise VoltError(f"internal compiler error: unknown expression kind {expr.kind}")

    def materialize(self, expression: str) -> str:
        """Evaluate an expression now and return its stable C temporary."""
        self.next_local += 1
        name = f"volt_temp_{self.next_local}"
        self.emit(f"int64_t {name} = (int64_t)({expression});")
        return name

    def block(self, statements: list[Stmt], new_scope: bool = True) -> None:
        if new_scope:
            self.scopes.append({})
        for stmt in statements:
            if stmt.kind == "let":
                assert stmt.name is not None and stmt.expr is not None
                # Evaluate before binding the new name, so shadowing initializers
                # can correctly refer to an outer variable with the same name.
                initializer = self.expression(stmt.expr)
                self.next_local += 1
                cname = f"volt_local_{self.next_local}"
                self.scopes[-1][stmt.name] = cname
                self.emit(f"int64_t {cname} = {initializer};")
            elif stmt.kind == "assign":
                assert stmt.name is not None and stmt.expr is not None
                self.emit(f"{self.lookup(stmt.name)} = {self.expression(stmt.expr)};")
            elif stmt.kind == "print":
                assert stmt.expr is not None
                self.emit(f'printf("%" PRId64 "\\n", (int64_t)({self.expression(stmt.expr)}));')
            elif stmt.kind == "return":
                assert stmt.expr is not None
                self.emit(f"return (int64_t)({self.expression(stmt.expr)});")
            elif stmt.kind == "if":
                assert stmt.expr is not None and stmt.body is not None
                self.emit(f"if (({self.expression(stmt.expr)}) != 0) {{")
                self.indent += 1
                self.block(stmt.body)
                self.indent -= 1
                if stmt.else_body is not None:
                    self.emit("} else {")
                    self.indent += 1
                    self.block(stmt.else_body)
                    self.indent -= 1
                self.emit("}")
            elif stmt.kind == "while":
                assert stmt.expr is not None and stmt.body is not None
                # Expression lowering can emit temporaries and side effects.
                # Put them inside the loop so the condition is reevaluated.
                self.emit("while (1) {")
                self.indent += 1
                condition = self.expression(stmt.expr)
                self.emit(f"if (({condition}) == 0) break;")
                self.block(stmt.body)
                self.indent -= 1
                self.emit("}")
        if new_scope:
            self.scopes.pop()

    def generate(self, functions: list[Function]) -> str:
        self.emit("/* Generated by VOLT 0.1. Do not edit by hand. */")
        self.emit("#include <inttypes.h>")
        self.emit("#include <stdint.h>")
        self.emit("#include <stdio.h>")
        self.emit("#include <stdlib.h>")
        self.emit()
        self.emit("static int64_t volt_div(int64_t a, int64_t b) {")
        self.indent += 1
        self.emit('if (b == 0 || (a == INT64_MIN && b == -1)) {')
        self.indent += 1
        self.emit('fputs("VOLT runtime error: invalid integer division\\n", stderr);')
        self.emit("exit(1);")
        self.indent -= 1
        self.emit("}")
        self.emit("return a / b;")
        self.indent -= 1
        self.emit("}")
        self.emit("static int64_t volt_mod(int64_t a, int64_t b) {")
        self.indent += 1
        self.emit('if (b == 0 || (a == INT64_MIN && b == -1)) {')
        self.indent += 1
        self.emit('fputs("VOLT runtime error: invalid integer remainder\\n", stderr);')
        self.emit("exit(1);")
        self.indent -= 1
        self.emit("}")
        self.emit("return a % b;")
        self.indent -= 1
        self.emit("}")
        self.emit()
        self.emit("static int volt_exit_status(int64_t value) {")
        self.indent += 1
        self.emit("return (int)((uint64_t)value & UINT64_C(255));")
        self.indent -= 1
        self.emit("}")
        self.emit()
        for function in functions:
            params = ", ".join(f"int64_t volt_arg_{i}" for i, _ in enumerate(function.params)) or "void"
            self.emit(f"static int64_t {self.c_function(function.name)}({params});")
        self.emit()
        for function in functions:
            params = ", ".join(f"int64_t volt_arg_{i}" for i, _ in enumerate(function.params)) or "void"
            self.emit(f"static int64_t {self.c_function(function.name)}({params}) {{")
            self.indent += 1
            self.scopes = [{}]
            for i, (name, _) in enumerate(function.params):
                self.scopes[0][name] = f"volt_arg_{i}"
            self.block(function.body, new_scope=False)
            self.emit("return INT64_C(0);")
            self.indent -= 1
            self.emit("}")
            self.emit()
        self.emit("int main(void) {")
        self.indent += 1
        self.emit("return volt_exit_status(volt_fn_main());")
        self.indent -= 1
        self.emit("}")
        return "\n".join(self.lines) + "\n"


def compile_source(source: str) -> tuple[list[Function], str]:
    tokens = lex(source)
    functions = Parser(tokens).parse()
    Checker(functions).check()
    c_source = CGenerator().generate(functions)
    return functions, c_source


def command_build(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    source = source_path.read_text(encoding="utf-8")
    _, c_source = compile_source(source)

    if args.emit_c:
        c_path = Path(args.emit_c)
        c_path.write_text(c_source, encoding="utf-8")
        print(f"Emitted C source: {c_path}")
        if not args.output:
            return 0

    compiler = args.cc or os.environ.get("CC") or shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    if not compiler:
        raise VoltError("no C compiler found; install GCC or Clang, or pass --cc")
    output_path = Path(args.output or source_path.with_suffix(""))
    command = shlex.split(compiler) + ["-std=c11", "-O3", "-fwrapv", "-Wall", "-Wextra"]
    if args.native:
        command.append("-march=native")
    command += ["-x", "c", "-", "-o", str(output_path)]
    result = subprocess.run(command, input=c_source, text=True, capture_output=True)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise VoltError("native compilation failed:\n" + details)
    output_path.chmod(output_path.stat().st_mode | 0o111)
    print(f"Built {output_path} with {compiler} (-O3{' -march=native' if args.native else ''})")
    return 0


def command_check(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    compile_source(source_path.read_text(encoding="utf-8"))
    print(f"VOLT check passed: {source_path}")
    return 0


def command_ir(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    functions, _ = compile_source(source_path.read_text(encoding="utf-8"))
    from ir import lower
    ir_module = lower(functions)
    if args.output:
        Path(args.output).write_text(ir_module.format(), encoding="utf-8")
    else:
        print(ir_module.format(), end="")
    return 0


def command_opt(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    functions, _ = compile_source(source_path.read_text(encoding="utf-8"))
    from ir import lower
    from optimize import optimize
    ir_module = optimize(lower(functions))
    if args.output:
        Path(args.output).write_text(ir_module.format(), encoding="utf-8")
    else:
        print(ir_module.format(), end="")
    return 0


def llvm_source(source_path: Path, target: str = "x86_64-pc-linux-gnu", debug: bool = False) -> str:
    functions, _ = compile_source(source_path.read_text(encoding="utf-8"))
    from ir import lower
    from llvm_backend import emit
    from optimize import optimize
    return emit(optimize(lower(functions)), target, debug, source_path.name)


def command_llvm(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    ir_source = llvm_source(source_path, args.target, args.debug)
    if args.output:
        Path(args.output).write_text(ir_source, encoding="utf-8")
    else:
        print(ir_source, end="")
    return 0


def command_build_llvm(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    if not source_path.is_file():
        raise VoltError(f"source file not found: {source_path}")
    compiler = args.cc or os.environ.get("CC") or shutil.which("clang")
    if not compiler:
        raise VoltError("Clang is required for LLVM builds; install Clang or pass --cc")
    output_path = Path(args.output or source_path.with_suffix(""))
    optimization = "-O0" if args.debug else "-O3"
    command = shlex.split(compiler) + ["-x", "ir", optimization, "-Wall", "-Wextra", "--target=" + args.target]
    if args.debug:
        command.append("-g")
    if args.cpu:
        cpu_flag = "-march=" if ("x86" in args.target or "amd64" in args.target) else "-mcpu="
        command.append(cpu_flag + args.cpu)
    if args.native:
        command.append("-march=native")
    command += ["-", "-o", str(output_path)]
    result = subprocess.run(command, input=llvm_source(source_path, args.target, args.debug), text=True, capture_output=True)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise VoltError("LLVM compilation failed:\n" + details)
    output_path.chmod(output_path.stat().st_mode | 0o111)
    print(f"Built {output_path} with LLVM via {compiler}")
    return 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="volt", description="VOLT 0.1 compiler prototype")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="compile a .volt source file to a native executable")
    build.add_argument("source", help="path to .volt source")
    build.add_argument("-o", "--output", help="output executable path")
    build.add_argument("--emit-c", help="also write generated C to this path")
    build.add_argument("--cc", help="C compiler command (defaults to clang, cc, or gcc)")
    build.add_argument("--native", action="store_true", help="optimize for the current CPU; binary may not run on other CPUs")
    build.set_defaults(handler=command_build)
    check = subparsers.add_parser("check", help="parse and type-check a .volt source file")
    check.add_argument("source", help="path to .volt source")
    check.set_defaults(handler=command_check)
    ir = subparsers.add_parser("ir", help="lower a program to verified VOLT IR and print it")
    ir.add_argument("source", help="path to .volt source")
    ir.add_argument("-o", "--output", help="write IR to a file")
    ir.set_defaults(handler=command_ir)
    optimize_ir = subparsers.add_parser("opt", help="optimize verified VOLT IR and print it")
    optimize_ir.add_argument("source", help="path to .volt source")
    optimize_ir.add_argument("-o", "--output", help="write optimized IR to a file")
    optimize_ir.set_defaults(handler=command_opt)
    llvm = subparsers.add_parser("llvm", help="emit LLVM IR from verified VOLT IR")
    llvm.add_argument("source", help="path to .volt source")
    llvm.add_argument("-o", "--output", help="write LLVM IR to a file")
    llvm.add_argument("--target", default="x86_64-pc-linux-gnu", help="LLVM target triple")
    llvm.add_argument("--debug", action="store_true", help="include LLVM debug metadata")
    llvm.set_defaults(handler=command_llvm)
    build_llvm = subparsers.add_parser("build-llvm", help="compile a .volt source file through LLVM and Clang")
    build_llvm.add_argument("source", help="path to .volt source")
    build_llvm.add_argument("-o", "--output", help="output executable path")
    build_llvm.add_argument("--cc", help="Clang command (defaults to clang)")
    build_llvm.add_argument("--target", default="x86_64-pc-linux-gnu", help="LLVM target triple")
    build_llvm.add_argument("--cpu", help="target CPU name passed to Clang")
    build_llvm.add_argument("--debug", action="store_true", help="include debug information")
    build_llvm.add_argument("--native", action="store_true", help="optimize for the current CPU")
    build_llvm.set_defaults(handler=command_build_llvm)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except VoltError as exc:
        print(f"volt: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"volt: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
