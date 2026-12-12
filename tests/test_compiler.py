import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("volt", ROOT / "compiler" / "volt.py")
volt = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
import sys
sys.modules[SPEC.name] = volt
SPEC.loader.exec_module(volt)
IR_SPEC = importlib.util.spec_from_file_location("ir", ROOT / "compiler" / "ir.py")
ir = importlib.util.module_from_spec(IR_SPEC)
assert IR_SPEC.loader is not None
sys.modules[IR_SPEC.name] = ir
IR_SPEC.loader.exec_module(ir)
OPT_SPEC = importlib.util.spec_from_file_location("optimize", ROOT / "compiler" / "optimize.py")
optimize = importlib.util.module_from_spec(OPT_SPEC)
assert OPT_SPEC.loader is not None
sys.modules[OPT_SPEC.name] = optimize
OPT_SPEC.loader.exec_module(optimize)
LLVM_SPEC = importlib.util.spec_from_file_location("llvm_backend", ROOT / "compiler" / "llvm_backend.py")
llvm_backend = importlib.util.module_from_spec(LLVM_SPEC)
assert LLVM_SPEC.loader is not None
sys.modules[LLVM_SPEC.name] = llvm_backend
LLVM_SPEC.loader.exec_module(llvm_backend)


class VoltFrontEndTests(unittest.TestCase):
    def test_valid_program_generates_c(self):
        source = """
        fn twice(x: i64) -> i64 { return x * 2; }
        fn main() -> i64 { print(twice(21)); return 0; }
        """
        functions, c_source = volt.compile_source(source)
        self.assertEqual(len(functions), 2)
        self.assertIn("volt_fn_twice", c_source)
        self.assertIn("printf", c_source)

    def test_minimum_i64_literal_is_allowed_only_with_unary_minus(self):
        source = "fn main() -> i64 { return -9223372036854775808; }"
        _, c_source = volt.compile_source(source)
        self.assertIn("INT64_MIN", c_source)

        with self.assertRaisesRegex(volt.VoltError, "larger than the maximum i64"):
            volt.compile_source("fn main() -> i64 { return 9223372036854775808; }")

    def test_assignment_to_immutable_is_rejected(self):
        source = "fn main() -> i64 { let x: i64 = 1; x = 2; return 0; }"
        with self.assertRaisesRegex(volt.VoltError, "immutable"):
            volt.compile_source(source)

    def test_unknown_variable_is_rejected(self):
        source = "fn main() -> i64 { print(missing); return 0; }"
        with self.assertRaisesRegex(volt.VoltError, r"1:26: unknown variable"):
            volt.compile_source(source)

    def test_diagnostics_include_source_column(self):
        source = "fn main() -> i64 { let value: i64 = 1; value = 2; return 0; }"
        with self.assertRaisesRegex(volt.VoltError, r"1:40: cannot assign to immutable"):
            volt.compile_source(source)

    def test_wrong_call_arity_is_rejected(self):
        source = "fn add(x: i64, y: i64) -> i64 { return x + y; } fn main() -> i64 { print(add(1)); return 0; }"
        with self.assertRaisesRegex(volt.VoltError, "expects 2"):
            volt.compile_source(source)

    def test_duplicate_function_is_rejected(self):
        source = "fn main() -> i64 { return 0; } fn main() -> i64 { return 1; }"
        with self.assertRaisesRegex(volt.VoltError, "duplicate function"):
            volt.compile_source(source)

    def test_shadowing_initializer_uses_outer_binding(self):
        source = """
        fn main() -> i64 {
            let x: i64 = 1;
            if 1 { let x: i64 = x + 1; print(x); }
            print(x);
            return 0;
        }
        """
        _, c_source = volt.compile_source(source)
        self.assertIn("INT64_C(1)", c_source)
        self.assertIn("+ INT64_C(1)", c_source)

    def test_ir_has_typed_memory_and_control_flow(self):
        source = "fn main() -> i64 { let mut x: i64 = 1; while x < 3 { x = x + 1; } return x; }"
        functions, _ = volt.compile_source(source)
        module = ir.lower(functions)
        rendered = module.format()
        self.assertIn("ptr<i64> = alloca", rendered)
        self.assertIn("store", rendered)
        self.assertIn("condbr", rendered)
        self.assertIn("binary.<", rendered)

    def test_ir_rejects_unknown_branch_targets(self):
        fn = ir.IRFunction("main", [], [ir.Block("entry", terminator=("br", ["missing"]))])
        with self.assertRaisesRegex(volt.VoltError, "unknown branch target"):
            ir.verify(ir.Module([fn]))

    def test_optimizations_fold_constants_and_remove_dead_values(self):
        source = "fn main() -> i64 { print((2 + 3) * 4); return 0; }"
        functions, _ = volt.compile_source(source)
        module = optimize.optimize(ir.lower(functions))
        rendered = module.format()
        self.assertIn("const 20", rendered)
        self.assertNotIn("binary.+", rendered)
        self.assertNotIn("binary.*", rendered)

    def test_optimizations_preserve_calls_and_verify_cfg(self):
        source = "fn mark(x: i64) -> i64 { print(x); return x; } fn main() -> i64 { return mark(7); }"
        functions, _ = volt.compile_source(source)
        module = optimize.optimize(ir.lower(functions))
        rendered = module.format()
        self.assertIn("call @mark", rendered)
        ir.verify(module)

    @unittest.skipUnless(shutil.which("clang") and shutil.which("llvm-as"), "LLVM toolchain unavailable")
    def test_llvm_backend_emits_assembleable_ir(self):
        source = "fn twice(x: i64) -> i64 { return x * 2; } fn main() -> i64 { print(twice(21)); return 0; }"
        functions, _ = volt.compile_source(source)
        llvm_source = llvm_backend.emit(ir.lower(functions))
        debug_source = llvm_backend.emit(ir.lower(functions), debug=True, source_name='sample "program".volt')
        with tempfile.TemporaryDirectory() as directory:
            ir_path = Path(directory) / "program.ll"
            bitcode = Path(directory) / "program.bc"
            ir_path.write_text(llvm_source, encoding="utf-8")
            assembled = subprocess.run([shutil.which("llvm-as"), str(ir_path), "-o", str(bitcode)], capture_output=True, text=True)
            debug_path = Path(directory) / "debug.ll"
            debug_bitcode = Path(directory) / "debug.bc"
            debug_path.write_text(debug_source, encoding="utf-8")
            debug_assembled = subprocess.run([shutil.which("llvm-as"), str(debug_path), "-o", str(debug_bitcode)], capture_output=True, text=True)
        self.assertEqual(assembled.returncode, 0, assembled.stderr)
        self.assertEqual(debug_assembled.returncode, 0, debug_assembled.stderr)
        self.assertIn('filename: "sample \\22program\\22.volt"', debug_source)
        self.assertIn("!DILocation", debug_source)

    @unittest.skipUnless(shutil.which("clang"), "Clang unavailable")
    def test_llvm_backend_preserves_short_circuit(self):
        source = """
        fn mark(x: i64) -> i64 { print(x); return x; }
        fn main() -> i64 {
            print(0 && mark(9));
            print(1 || mark(8));
            return 0;
        }
        """
        functions, _ = volt.compile_source(source)
        llvm_source = llvm_backend.emit(optimize.optimize(ir.lower(functions)))
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "program"
            built = subprocess.run(
                [shutil.which("clang"), "-x", "ir", "-O2", "-", "-o", str(executable)],
                input=llvm_source, text=True, capture_output=True,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(executable)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "0\n1\n")

    @unittest.skipUnless(shutil.which("cc") or shutil.which("gcc"), "C compiler unavailable")
    def test_runtime_expression_order_short_circuit_and_loop_condition(self):
        source = """
        fn mark(x: i64) -> i64 { print(x); return x; }
        fn condition(x: i64) -> i64 { print(x); return x < 3; }
        fn main() -> i64 {
            print(mark(1) + mark(2));
            print(0 && mark(9));
            print(1 || mark(8));
            let mut i: i64 = 0;
            while condition(i) { i = i + 1; }
            return 0;
        }
        """
        _, c_source = volt.compile_source(source)
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "program"
            built = subprocess.run(
                [shutil.which("cc") or shutil.which("gcc"), "-std=c11", "-O2", "-fwrapv", "-x", "c", "-", "-o", str(executable)],
                input=c_source, text=True, capture_output=True,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(executable)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "1\n2\n3\n0\n1\n0\n1\n2\n3\n")

    @unittest.skipUnless(shutil.which("cc") or shutil.which("gcc"), "C compiler unavailable")
    def test_integer_rules_and_process_exit_status(self):
        source = "fn main() -> i64 { print(9223372036854775807 + 1); return -1; }"
        _, c_source = volt.compile_source(source)
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "program"
            built = subprocess.run(
                [shutil.which("cc") or shutil.which("gcc"), "-std=c11", "-O2", "-fwrapv", "-x", "c", "-", "-o", str(executable)],
                input=c_source, text=True, capture_output=True,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(executable)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 255)
        self.assertEqual(ran.stdout, "-9223372036854775808\n")

    @unittest.skipUnless(shutil.which("cc") or shutil.which("gcc"), "C compiler unavailable")
    def test_invalid_division_is_runtime_error(self):
        source = "fn main() -> i64 { print(1 / 0); return 0; }"
        _, c_source = volt.compile_source(source)
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "program"
            built = subprocess.run(
                [shutil.which("cc") or shutil.which("gcc"), "-std=c11", "-O2", "-fwrapv", "-x", "c", "-", "-o", str(executable)],
                input=c_source, text=True, capture_output=True,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(executable)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 1)
        self.assertIn("invalid integer division", ran.stderr)


if __name__ == "__main__":
    unittest.main()
