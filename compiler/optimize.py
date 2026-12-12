"""Small, semantics-preserving optimization passes for VOLT IR 0.3."""
from __future__ import annotations

from ir import Block, Instruction, Module, verify

I64_MIN = -(1 << 63)
PURE_OPS = {"const", "unary.+", "unary.-", "unary.!"}
PURE_BINARY = {"+", "-", "*", "==", "!=", "<", "<=", ">", ">=", "&&", "||"}
PURE_OPS.update("binary." + op for op in PURE_BINARY)


def wrap_i64(value: int) -> int:
    value &= (1 << 64) - 1
    return value - (1 << 64) if value >= (1 << 63) else value


def constant_value(inst: Instruction, constants: dict[str, int]) -> int | None:
    if inst.op == "const":
        return wrap_i64(int(inst.args[0])) if inst.args else None
    if inst.op.startswith("unary.") and len(inst.args) == 1:
        operand = constants.get(inst.args[0])
        if operand is None:
            return None
        operator = inst.op[6:]
        if operator == "+":
            return operand
        if operator == "-":
            return wrap_i64(-operand)
        if operator == "!":
            return 0 if operand else 1
        return None
    if inst.op.startswith("binary.") and len(inst.args) == 2:
        left = constants.get(inst.args[0])
        right = constants.get(inst.args[1])
        if left is None or right is None:
            return None
        operator = inst.op[7:]
        if operator == "+":
            return wrap_i64(left + right)
        if operator == "-":
            return wrap_i64(left - right)
        if operator == "*":
            return wrap_i64(left * right)
        if operator in {"/", "%"}:
            if right == 0 or (left == I64_MIN and right == -1):
                return None
            quotient = abs(left) // abs(right)
            quotient = -quotient if (left < 0) != (right < 0) else quotient
            return quotient if operator == "/" else left - quotient * right
        if operator == "==": return int(left == right)
        if operator == "!=": return int(left != right)
        if operator == "<": return int(left < right)
        if operator == "<=": return int(left <= right)
        if operator == ">": return int(left > right)
        if operator == ">=": return int(left >= right)
        if operator == "&&": return int(bool(left) and bool(right))
        if operator == "||": return int(bool(left) or bool(right))
    return None


def replace_args(args: list[str], replacements: dict[str, str]) -> list[str]:
    return [replacements.get(arg, arg) for arg in args]


def constant_fold(block: Block) -> None:
    constants: dict[str, int] = {}
    for inst in block.instructions:
        inst.args = replace_args(inst.args, {})
        value = constant_value(inst, constants)
        if value is not None and inst.result is not None and inst.op != "const":
            inst.op = "const"
            inst.type = "i64"
            inst.args = [str(value)]
        if inst.result is not None:
            if inst.op == "const":
                constants[inst.result] = wrap_i64(int(inst.args[0]))
            else:
                constants.pop(inst.result, None)


def common_subexpressions(block: Block) -> None:
    available: dict[tuple[str, str | None, tuple[str, ...]], str] = {}
    replacements: dict[str, str] = {}
    for inst in block.instructions:
        inst.args = replace_args(inst.args, replacements)
        if inst.result is None or inst.op not in PURE_OPS:
            continue
        key = (inst.op, inst.type, tuple(inst.args))
        previous = available.get(key)
        if previous is not None:
            replacements[inst.result] = previous
        else:
            available[key] = inst.result
    if block.terminator is not None:
        op, args = block.terminator
        block.terminator = (op, replace_args(args, replacements))


def dead_code_eliminate(block: Block) -> None:
    used = set(block.terminator[1] if block.terminator else [])
    kept: list[Instruction] = []
    for inst in reversed(block.instructions):
        has_side_effect = inst.op not in PURE_OPS
        if inst.result is not None and inst.result not in used and not has_side_effect:
            continue
        kept.append(inst)
        used.update(inst.args)
    block.instructions = list(reversed(kept))


def optimize(module: Module) -> Module:
    """Run the 0.3 optimization pipeline and verify the result."""
    for function in module.functions:
        for block in function.blocks:
            constant_fold(block)
            common_subexpressions(block)
            dead_code_eliminate(block)
    verify(module)
    return module
