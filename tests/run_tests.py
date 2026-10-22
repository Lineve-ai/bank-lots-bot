"""Запуск тестов без pytest: python tests/run_tests.py"""
import inspect, pathlib, sys, tempfile, traceback
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tests.test_parsers as t

ok = fail = 0
for name, fn in inspect.getmembers(t, inspect.isfunction):
    if not name.startswith("test_"):
        continue
    try:
        fn(pathlib.Path(tempfile.mkdtemp())) if "tmp_path" in inspect.signature(fn).parameters else fn()
        ok += 1; print("PASS", name)
    except Exception:
        fail += 1; print("FAIL", name); traceback.print_exc()
print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
