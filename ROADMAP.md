# VOLT roadmap — engineering priorities

This roadmap deliberately prioritizes a correct compiler foundation over flashy optimization annotations.

## 0.1 — working bootstrap (implemented)

- Lexer and parser for a small, documented language subset
- Static checks for names, mutability, function calls, and parameter counts
- C11 code generation and native executable builds
- Basic examples, error handling, and front-end tests

## 0.2 — compiler correctness and IR foundation (complete)

- [x] Add typed values, functions, basic blocks, branches, calls, and explicit local memory operations in VOLT IR
- [x] Verify block terminators, branch targets, and function references before displaying IR
- [x] Add `volt ir <source>` for inspection without changing native build behavior
- [x] Add unit coverage for lowering and malformed control flow
- [x] Add compile-and-run integration coverage and document evaluation order precisely
- [x] Improve source spans and diagnostics
- [x] Specify overflow, integer division, and process exit behavior precisely
- [x] Defer module/import support while stabilizing the single-file semantics and CLI

The IR is currently an inspectable, verified lowering stage. The C11 backend remains the only native code generator. Optimizations and direct machine-code generation must wait until the IR semantics and verifier have stronger coverage.

## 0.3 — optimization and native backend (in progress)

- [x] Implement and test constant folding on VOLT IR
- [x] Implement and test dead-code elimination on VOLT IR
- [x] Implement and test common-subexpression elimination on VOLT IR
- [x] Add `volt opt <source>` for optimized IR inspection
- [x] Lower verified VOLT IR to LLVM IR when LLVM development tools are available
- [x] Add LLVM target triples and CPU feature selection
- [x] Add LLVM debug metadata and function scopes
- [ ] Preserve source line and column mapping in LLVM debug locations
- Keep portable builds separate from CPU-specific builds
- Evaluate inlining and loop optimization only with correctness tests and reproducible benchmarks

## 0.4 — native LLVM backend

- Lower typed VOLT IR directly to LLVM IR
- Add target triples and CPU feature selection
- Generate debug information
- Keep portable builds separate from CPU-specific builds

## 0.5 — memory model

- Define ownership and borrowing
- Add stack, static, and explicit region allocation
- Reject use-after-lifetime and invalid aliasing in safe code
- Keep raw-pointer and hardware-specific operations behind explicit unsafe boundaries

## 0.6 — data and parallelism

- Add arrays, slices, structs, enums, and generics
- Add safe task parallelism and a runtime scheduler
- Add SIMD abstractions with scalar fallbacks
- Verify parallelization against explicit data-dependency rules

## 1.0 — stable language

- Freeze language syntax and semantics
- Publish ABI and platform support guarantees
- Provide a standard library, package manager, formatter, debugger, and profiler
- Publish reproducible benchmarks with source, compiler versions, flags, and raw results

## Performance rule

Never claim a benchmark win from generated assembly, a single hand-picked loop, or mismatched compiler settings. Benchmark complete equivalent workloads, include warm-up where relevant, run repeated trials, report distributions, and inspect machine code when a result is surprising.
