# VOLT compiler architecture

## Current pipeline

`volt` is a Python command-line launcher for `compiler/volt.py`. The compiler
tokenizes source into line/column tokens, parses functions into AST dataclasses,
checks names, scopes, mutability, call targets and arity, then emits C11. The
`build` command pipes generated C to GCC/`cc` or Clang with C11, `-O3`, and
`-fwrapv`; optional `--native` adds `-march=native`. C runtime helpers define
division and remainder error behavior. `check` runs the front end without
native compilation.

The 0.2 `ir` command inserts a separate lowering step after the existing front
end. `compiler/ir.py` maps AST expressions and statements to typed instruction
records in named basic blocks. Variables use explicit `alloca`, `load`, and
`store` operations; `if` and `while` become branches. The verifier currently
checks basic block structure, terminators, branch destinations, and referenced
function names. `volt ir file.volt` prints this representation. The 0.3
`opt` command applies constant folding, dead-code elimination, and
common-subexpression elimination, then verifies the result again.

The `llvm` command emits LLVM IR from verified VOLT IR, and `build-llvm` sends
that IR through Clang. The established C backend remains the default native
build path while the LLVM backend is validated. Target selection and debug
metadata are still future work.

## Known limits to resolve before optimization claims

- VOLT IR verification is structural and partial; it does not yet prove SSA
  uniqueness, operand types, call signatures, dominance, or memory correctness.
- The C generator now materializes expressions in VOLT's specified left-to-right
  order and preserves short-circuit evaluation. Runtime coverage checks calls,
  logical operators, and repeated loop-condition evaluation.
- Source locations retain line and column positions in tokens and AST nodes;
  diagnostics report both, but source excerpts are not yet rendered.
- There is no module system, ownership model, concurrency runtime, or direct
  native backend. These are future work, not current capabilities.

## Architecture decisions

- Preserve the parser, checker, and C backend while building the IR beside them.
- Verify IR before any optimizer or backend consumes it.
- Keep optimization passes individually testable and semantics-preserving.
- Adopt LLVM after toolchain availability is established; until then, do not
  claim LLVM support or benchmark superiority.
