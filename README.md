# VOLT 0.1 — first compiler prototype

VOLT is an experimental, performance-first programming language. This first milestone is deliberately small: it defines a real language subset, checks programs, generates C11, and invokes an optimizing native C compiler to produce executables.

VOLT is also an experiment in what AI-assisted development can create: the project explores how far an AI-guided workflow can take a small programming-language and compiler project while keeping its limitations visible.

**Honest status:** VOLT 0.1 is not yet a new machine-code backend and has not been shown to outperform C, C++, or Rust. The front end is written in Python and currently uses the system C compiler as its code-generation backend. This is a practical bootstrap route: it lets us test VOLT syntax and semantics while relying on a mature optimizer. A later milestone can replace the C backend with LLVM IR or a dedicated backend.

**Keywords:** experimental programming language, compiler, language design, systems programming, native code generation, C11, Python, typed IR.

## Project map

- [Language specification](SPEC.md) — current syntax and semantics
- [Architecture](ARCHITECTURE.md) — compiler pipeline and implementation status
- [Roadmap](ROADMAP.md) — planned milestones and project principles
- [Examples](examples/) — small programs to build and run
- [Tests](tests/) — front-end, IR, and runtime checks

## Requirements

- Python 3.10 or newer
- A C compiler: Clang or GCC (`cc` usually works)

On Ubuntu, the compiler can be installed with:

```bash
sudo apt update
sudo apt install build-essential
```

## Build and run

From this directory:

```bash
./volt check examples/hello.volt
./volt build examples/hello.volt -o hello
./hello
```

Expected output:

```text
42
```

Build the factorial example with CPU-specific optimizations:

```bash
./volt build examples/factorial.volt -o factorial --native
./factorial
```

`--native` enables `-march=native`. The resulting executable may use CPU instructions not available on other computers, so omit that flag when portability matters.

Inspect generated C:

```bash
./volt build examples/hello.volt --emit-c hello.generated.c
```

Inspect the verified VOLT IR lowering (native builds still use the C backend):

```bash
./volt ir examples/branches.volt
```

Inspect the 0.3 optimization pipeline:

```bash
./volt opt examples/branches.volt
```

The optimizer currently runs on VOLT IR for inspection and testing. The
existing C backend remains the default native build path while the LLVM path
is validated.

Emit LLVM IR or build through Clang when LLVM is installed:

```bash
./volt llvm examples/hello.volt -o hello.ll
./volt build-llvm examples/hello.volt -o hello --debug
./hello
```

LLVM target selection is explicit when needed, for example
`--target=aarch64-linux-gnu` or `--cpu=skylake`. Cross-target linking still
requires a compatible Clang sysroot and runtime.

## VOLT 0.1 language

A program consists of functions. Every function currently returns `i64`.

```volt
fn double(n: i64) -> i64 {
    return n * 2;
}

fn main() -> i64 {
    let answer: i64 = double(21);
    print(answer);
    return 0;
}
```

Supported features:

- `i64` function parameters and return values
- Immutable bindings: `let x: i64 = expression;`
- Mutable bindings: `let mut x: i64 = expression;`
- Assignment to mutable bindings
- Function calls
- `print(expression);` for integer output
- `if` / `else` and `while`
- Integer arithmetic: `+`, `-`, `*`, `/`, `%`
- Comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`
- Logical operators: `&&`, `||`, and unary `!`
- Unary negative numbers and `//` comments

Conditions use zero as false and nonzero as true. Integer addition, subtraction, and multiplication are compiled with the backend's signed-wrap option. Division or remainder by zero, and the signed minimum divided by negative one, produce a VOLT runtime error.

A function that reaches its end without an explicit `return` returns zero in this prototype. `main` must exist and take no parameters.

## Design decisions

- **Target:** general-purpose native applications, with systems programming as an eventual use case.
- **Priority:** execution speed, without making memory safety an afterthought.
- **Compilation:** ahead-of-time native builds; no interpreter in the final execution path.
- **Memory:** future ownership and region-based model. The current prototype deliberately avoids pretending that this is implemented already.
- **Optimization:** use the established C optimizer for the bootstrap, then move to a typed intermediate representation and LLVM or a purpose-built backend.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the implemented pipeline, IR status, and known correctness gaps.

## Next milestones

1. Add constant folding, dead-code elimination, and common-subexpression elimination.
2. Replace C emission with LLVM IR generation.
3. Add LLVM target selection and debug information.
4. Add arrays, structs, and explicit memory regions.
5. Add SIMD and profile-guided optimization behind reproducible benchmarks.
6. Build a standard library, package manager, debugger, and profiler.

Performance claims will only be made after repeatable, apples-to-apples benchmarks against established compilers.
