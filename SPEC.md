# VOLT language specification — 0.2 draft

## 1. Purpose

VOLT is a general-purpose, ahead-of-time compiled language intended to make high-performance native software practical while keeping costs and memory behavior understandable. Performance is an engineering goal, not a claim that every VOLT program is faster than every program written in another language.

## 2. Compilation model

The reference prototype performs lexical analysis, parsing, static name/mutability checks, C11 code generation, and native compilation through Clang or GCC. The planned architecture is a typed intermediate representation (IR) followed by a native backend. The C backend is an implementation bridge, not a permanent language requirement.

## 3. Types

VOLT 0.1 has one source-level type: signed 64-bit integer, written `i64`. Conditions interpret zero as false and nonzero as true. A later revision will introduce `bool`, fixed-width integer families, floating-point types, pointers/references, arrays, and structs with explicit conversion rules.

## 4. Functions

```volt
fn function_name(value: i64) -> i64 {
    return value + 1;
}
```

Function names are unique within a module. The program entry point is `fn main() -> i64` and must have no parameters. The returned value becomes the process exit code.

## 5. Bindings and scopes

`let` declares an immutable binding. `let mut` declares a mutable binding. Names are lexically scoped. A nested block may shadow a name from an outer block; duplicate declarations within the same block are rejected. Parameters are immutable in 0.1.

## 6. Statements

- Declaration: `let [mut] name: i64 = expression;`
- Assignment: `name = expression;` (mutable bindings only)
- Output: `print(expression);`
- Return: `return expression;`
- Conditional: `if expression { ... } else { ... }`
- Loop: `while expression { ... }`

The `else` branch is optional. There are no `break` or `continue` statements in 0.1.

## 7. Expressions

Integer literals, variable references, function calls, parentheses, unary `-` and `!`, arithmetic, comparisons, and logical operators are supported. The minimum `i64` value is written as the unary expression `-9223372036854775808`; the positive magnitude by itself is invalid. Precedence from low to high is `||`, `&&`, comparisons, `+ -`, `* / %`, unary operators. Binary operators associate left-to-right.

Operands and function arguments evaluate from left to right. `&&` and `||` short-circuit: the right operand is evaluated only when needed. A `while` condition is reevaluated before every iteration, including the first.

## 8. Integer behavior

The prototype uses signed 64-bit values. Addition, subtraction, multiplication, and unary negation use two's-complement wrapping modulo 2^64. Division truncates toward zero. Division or remainder by zero, and `INT64_MIN / -1` or `INT64_MIN % -1`, terminate with a runtime error and exit status 1. These rules are part of the 0.2 prototype contract and must not depend on optimizer settings.

The `main` return value becomes the process exit status after reduction modulo 256. For example, `return 0;` exits successfully and `return -1;` produces status 255 on platforms using the conventional 8-bit process status.

## 9. Memory and safety direction

The planned model combines ownership/borrowing for ordinary values with explicit lifetime regions for bulk allocations. Safe code should be the default. Unsafe operations, raw pointers, and direct hardware access will require visibly marked unsafe blocks in a future revision. No garbage collector is planned as a mandatory runtime dependency.

## 10. Optimization contract

Optimization annotations must be treated as requests or verifiable constraints, never magical promises. For example, a future `@noalloc` annotation will either be proven by the compiler or rejected; the compiler must not silently claim a property it cannot guarantee. Parallelization is permitted only where data dependencies and memory effects make it safe.

## 11. Compatibility policy

The 0.x language is experimental and may change. A 1.0 specification will freeze syntax, integer behavior, ABI rules, and the core memory model.

## 12. Modules and imports

VOLT 0.2 is intentionally single-file: a source file is one module, and functions can call only functions declared in that file. Module and import syntax are deferred until the CLI, diagnostics, and single-file semantics are stable; no import syntax is reserved or implied yet.
