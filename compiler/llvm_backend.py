"""LLVM IR emitter for the verified VOLT IR used by the 0.3 prototype."""
from __future__ import annotations

from ir import Instruction, Module, VoltError, verify


def llvm_name(name: str) -> str:
    if name.startswith("%"):
        name = name[1:]
    name = name.replace(".", "_")
    if name and name[0].isdigit():
        name = "v" + name
    return "%" + name


def llvm_type(typ: str | None) -> str:
    if typ == "ptr<i64>":
        return "ptr"
    if typ == "i64" or typ is None:
        return "i64"
    raise VoltError(f"LLVM emission: unsupported VOLT type {typ}")


def metadata_string(value: str) -> str:
    """Escape a Python string for LLVM metadata string syntax."""
    return value.replace("\\", "\\5C").replace('"', "\\22").replace("\n", "\\0A")


class Emitter:
    def __init__(self, module: Module, target_triple: str = "x86_64-pc-linux-gnu", debug: bool = False, source_name: str = "source.volt"):
        verify(module)
        self.module = module
        self.lines: list[str] = []
        self.cond_id = 0
        self.target_triple = target_triple
        self.debug = debug
        self.source_name = source_name
        self.debug_subprograms: list[tuple[int, str, int]] = []
        self.debug_locations: dict[tuple[int, int], int] = {}

    def emit(self, line: str = "") -> None:
        self.lines.append(line)

    def value(self, value: str) -> str:
        return llvm_name(value) if value.startswith("%") else value

    def instruction(self, inst: Instruction, debug_id: int | None = None) -> None:
        if debug_id is not None:
            debug_id = self.location(debug_id, inst.line)
        suffix = f", !dbg !{debug_id}" if debug_id is not None else ""
        result = f"{llvm_name(inst.result)} = " if inst.result else ""
        op = inst.op
        args = inst.args
        if op == "const":
            self.emit(f"  {result}add i64 0, {args[0]}{suffix}")
        elif op == "alloca":
            self.emit(f"  {result}alloca i64{suffix}")
        elif op == "load":
            self.emit(f"  {result}load i64, ptr {self.value(args[0])}{suffix}")
        elif op == "store":
            self.emit(f"  store i64 {self.value(args[1])}, ptr {self.value(args[0])}{suffix}")
        elif op == "print":
            self.emit(f"  call i32 (ptr, ...) @printf(ptr @volt_fmt, i64 {self.value(args[0])}){suffix}")
        elif op == "call":
            callee, *call_args = args
            rendered = ", ".join(f"i64 {self.value(arg)}" for arg in call_args)
            callee_name = "@volt_fn_" + callee.lstrip("@")
            self.emit(f"  {result}call i64 {callee_name}({rendered}){suffix}")
        elif op.startswith("unary."):
            operator = op[6:]
            operand = self.value(args[0])
            if operator == "+":
                self.emit(f"  {result}add i64 0, {operand}{suffix}")
            elif operator == "-":
                self.emit(f"  {result}sub i64 0, {operand}{suffix}")
            elif operator == "!":
                cmp_name = llvm_name(inst.result) + "_cmp"
                self.emit(f"  {cmp_name} = icmp eq i64 {operand}, 0{suffix}")
                self.emit(f"  {result}zext i1 {cmp_name} to i64{suffix}")
            else:
                raise VoltError(f"LLVM emission: unsupported unary operator {operator}")
        elif op.startswith("binary."):
            operator = op[7:]
            left, right = (self.value(arg) for arg in args)
            arithmetic = {"+": "add", "-": "sub", "*": "mul", "&&": "and", "||": "or"}
            comparisons = {"==": "eq", "!=": "ne", "<": "slt", "<=": "sle", ">": "sgt", ">=": "sge"}
            if operator in arithmetic:
                self.emit(f"  {result}{arithmetic[operator]} i64 {left}, {right}{suffix}")
            elif operator in {"/", "%"}:
                helper = "@volt_div" if operator == "/" else "@volt_mod"
                self.emit(f"  {result}call i64 {helper}(i64 {left}, i64 {right}){suffix}")
            elif operator in comparisons:
                cmp_name = llvm_name(inst.result) + "_cmp"
                self.emit(f"  {cmp_name} = icmp {comparisons[operator]} i64 {left}, {right}{suffix}")
                self.emit(f"  {result}zext i1 {cmp_name} to i64{suffix}")
            else:
                raise VoltError(f"LLVM emission: unsupported binary operator {operator}")
        else:
            raise VoltError(f"LLVM emission: unsupported instruction {op}")

    def terminator(self, terminator: tuple[str, list[str]], debug_id: int | None = None, line: int = 1) -> None:
        if debug_id is not None:
            debug_id = self.location(debug_id, line)
        suffix = f", !dbg !{debug_id}" if debug_id is not None else ""
        op, args = terminator
        if op == "br":
            self.emit(f"  br label %{args[0]}{suffix}")
        elif op == "condbr":
            condition = self.value(args[0])
            self.cond_id += 1
            cond_name = f"%volt_cond_{self.cond_id}"
            self.emit(f"  {cond_name} = icmp ne i64 {condition}, 0")
            self.emit(f"  br i1 {cond_name}, label %{args[1]}, label %{args[2]}{suffix}")
        elif op == "ret":
            self.emit(f"  ret i64 {self.value(args[0])}{suffix}")
        else:
            raise VoltError(f"LLVM emission: unsupported terminator {op}")

    def function(self, function) -> None:
        params = ", ".join(f"i64 {llvm_name('%arg.' + name)}" for name, _ in function.params)
        debug_id = 10 + len(self.debug_subprograms) if self.debug else None
        if self.debug:
            self.debug_subprograms.append((debug_id, function.name, function.line))
        suffix = f" !dbg !{debug_id}" if debug_id is not None else ""
        self.emit(f"define internal i64 @volt_fn_{function.name}({params}){suffix} {{")
        for block in function.blocks:
            self.emit(f"{block.name}:")
            for inst in block.instructions:
                self.instruction(inst, debug_id)
            assert block.terminator is not None
            line = block.instructions[-1].line if block.instructions else function.line
            self.terminator(block.terminator, debug_id, line)
        self.emit("}")
        self.emit()

    def render(self) -> str:
        self.emit("; ModuleID = 'volt'")
        self.emit(f"target triple = \"{self.target_triple}\"")
        self.emit("@volt_fmt = private unnamed_addr constant [6 x i8] c\"%lld\\0A\\00\"")
        self.emit("declare i32 @printf(ptr, ...)")
        self.emit("declare void @exit(i32)")
        self.emit()
        self.emit("define internal i64 @volt_div(i64 %a, i64 %b) {")
        self.emit("  %bad_zero = icmp eq i64 %b, 0")
        self.emit("  %is_min = icmp eq i64 %a, -9223372036854775808")
        self.emit("  %is_minus_one = icmp eq i64 %b, -1")
        self.emit("  %bad_min = and i1 %is_min, %is_minus_one")
        self.emit("  %bad = or i1 %bad_zero, %bad_min")
        self.emit("  br i1 %bad, label %div_error, label %div_ok")
        self.emit("div_error:")
        self.emit("  call void @exit(i32 1)")
        self.emit("  unreachable")
        self.emit("div_ok:")
        self.emit("  %result = sdiv i64 %a, %b")
        self.emit("  ret i64 %result")
        self.emit("}")
        self.emit()
        self.emit("define internal i64 @volt_mod(i64 %a, i64 %b) {")
        self.emit("  %bad_zero = icmp eq i64 %b, 0")
        self.emit("  %is_min = icmp eq i64 %a, -9223372036854775808")
        self.emit("  %is_minus_one = icmp eq i64 %b, -1")
        self.emit("  %bad_min = and i1 %is_min, %is_minus_one")
        self.emit("  %bad = or i1 %bad_zero, %bad_min")
        self.emit("  br i1 %bad, label %mod_error, label %mod_ok")
        self.emit("mod_error:")
        self.emit("  call void @exit(i32 1)")
        self.emit("  unreachable")
        self.emit("mod_ok:")
        self.emit("  %result = srem i64 %a, %b")
        self.emit("  ret i64 %result")
        self.emit("}")
        self.emit()
        for function in self.module.functions:
            self.function(function)
        self.emit("define i32 @main() {")
        self.emit("  %result = call i64 @volt_fn_main()")
        self.emit("  %status = and i64 %result, 255")
        self.emit("  %status32 = trunc i64 %status to i32")
        self.emit("  ret i32 %status32")
        self.emit("}")
        if self.debug:
            self.emit()
            self.emit(f'!llvm.dbg.cu = !{{!0}}')
            self.emit('!llvm.module.flags = !{!2, !3}')
            self.emit(f'!0 = distinct !DICompileUnit(language: DW_LANG_C, file: !1, producer: "VOLT 0.3", isOptimized: false, emissionKind: FullDebug)')
            self.emit(f'!1 = !DIFile(filename: "{metadata_string(self.source_name)}", directory: ".")')
            self.emit('!2 = !{i32 2, !"Debug Info Version", i32 3}')
            self.emit('!3 = !{i32 1, !"wchar_size", i32 4}')
            self.emit('!4 = !DISubroutineType(types: !5)')
            self.emit('!5 = !{!6}')
            self.emit('!6 = !DIBasicType(name: "i64", size: 64, encoding: DW_ATE_signed)')
            for debug_id, function_name, function_line in self.debug_subprograms:
                self.emit(f'!{debug_id} = distinct !DISubprogram(name: "{function_name}", linkageName: "volt_fn_{function_name}", scope: !1, file: !1, line: {function_line}, scopeLine: {function_line}, type: !4, unit: !0, spFlags: DISPFlagDefinition)')
            for (scope_id, line), location_id in sorted(self.debug_locations.items(), key=lambda item: item[1]):
                self.emit(f'!{location_id} = !DILocation(line: {line}, column: 1, scope: !{scope_id})')
        return "\n".join(self.lines) + "\n"

    def location(self, scope_id: int, line: int) -> int:
        key = (scope_id, line)
        if key not in self.debug_locations:
            self.debug_locations[key] = 100 + len(self.debug_locations)
        return self.debug_locations[key]


def emit(module: Module, target_triple: str = "x86_64-pc-linux-gnu", debug: bool = False, source_name: str = "source.volt") -> str:
    return Emitter(module, target_triple, debug, source_name).render()
