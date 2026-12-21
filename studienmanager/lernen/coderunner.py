"""Führt Code-Antworten (Python, C, C++, Java, JavaScript, Bash) gegen die Tests einer Frage aus.

Der Code läuft lokal in einem temporären Ordner mit Zeitlimit. Er hat dieselben
Rechte wie das Programm – führe nur Lernsets aus Quellen aus, denen du vertraust.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

MAX_OUTPUT = 4000

PY_HARNESS = r'''
import contextlib, io, json, math, sys, traceback
spec = json.load(open("tests.json", encoding="utf-8"))
ns = {"__name__": "__loesung__"}
result = {"load_error": None, "tests": []}
try:
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(open("loesung.py", encoding="utf-8").read(), "loesung.py", "exec"), ns)
except BaseException:
    result["load_error"] = traceback.format_exc(limit=2)
    print("@@RESULT@@" + json.dumps(result))
    sys.exit(0)

def same(a, b, tol):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k], tol) for k in a)
    return a == b

for i, t in enumerate(spec["tests"]):
    name = t.get("name") or t.get("call") or f"Test {i+1}"
    entry = {"name": name, "ok": False, "expected": None, "got": None, "error": None}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            got = eval(t["call"], ns)
        if "expected_expr" in t:
            expected = eval(t["expected_expr"], ns)
        else:
            expected = t.get("expected")
        entry["expected"] = repr(expected)
        entry["got"] = repr(got)
        entry["ok"] = same(got, expected, float(t.get("tol", 1e-6)))
    except BaseException as exc:
        entry["error"] = f"{type(exc).__name__}: {exc}"
    result["tests"].append(entry)

if spec.get("test_code"):
    entry = {"name": "Zusatztests", "ok": False, "expected": "alle assert erfüllt", "got": None, "error": None}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(spec["test_code"], ns)
        entry["ok"] = True
        entry["got"] = "alle assert erfüllt"
    except AssertionError as exc:
        entry["error"] = "assert fehlgeschlagen" + (f": {exc}" if str(exc) else "")
    except BaseException as exc:
        entry["error"] = f"{type(exc).__name__}: {exc}"
    result["tests"].append(entry)

print("@@RESULT@@" + json.dumps(result))
'''


def _trim(text: str) -> str:
    text = text or ""
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n… (gekürzt)"


def _norm_output(text: str) -> list[str]:
    lines = [ln.rstrip() for ln in (text or "").replace("\r\n", "\n").strip().split("\n")]
    return [re.sub(r"[ \t]+", " ", ln) for ln in lines]


_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def _outputs_match(got: str, expected: str, tol: float | None) -> bool:
    g, e = _norm_output(got), _norm_output(expected)
    if g == e:
        return True
    if tol is None or len(g) != len(e):
        return False
    for gl, el in zip(g, e):
        gt, et = gl.split(" "), el.split(" ")
        if len(gt) != len(et):
            return False
        for a, b in zip(gt, et):
            if a == b:
                continue
            if _NUM.match(a) and _NUM.match(b) and math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol):
                continue
            return False
    return True


INSTALL_HINTS = {
    "c": "Kein C-Compiler gefunden. macOS: im Terminal xcode-select --install · Windows: MSYS2/MinGW · Linux: Paket gcc",
    "cpp": "Kein C++-Compiler gefunden. macOS: im Terminal xcode-select --install · Windows: MSYS2/MinGW · Linux: Paket g++",
    "java": "Kein Java gefunden (javac und java). Installiere ein JDK, z. B. von adoptium.net.",
    "javascript": "Node.js nicht gefunden. Installiere es von nodejs.org.",
    "bash": "bash nicht gefunden. Unter Windows z. B. über Git for Windows oder WSL.",
}


def _java_class(code: str) -> str:
    m = re.search(r"public\s+(?:final\s+)?class\s+([A-Za-z_]\w*)", code) or re.search(r"\bclass\s+([A-Za-z_]\w*)", code)
    return m.group(1) if m else "Main"


def find_compiler(language: str) -> str | None:
    names = ["cc", "clang", "gcc"] if language == "c" else ["c++", "clang++", "g++"]
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def _python_exe() -> str:
    """Python für Lösungen. Unter Windows python.exe statt pythonw.exe (das hat keine Standardausgabe)."""
    exe = sys.executable
    if os.name == "nt" and os.path.basename(exe).lower() == "pythonw.exe":
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(alt):
            return alt
    return exe


def _run(cmd: list[str], cwd: str, stdin: str, timeout: float) -> tuple[int | None, str, str, bool]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON",))}
    try:
        # Ausgaben als UTF-8 lesen (Python-Lösungen laufen dafür mit -X utf8), sonst gehen Umlaute
        # unter Windows (cp1252) kaputt. CREATE_NO_WINDOW: kein aufblitzendes Konsolenfenster.
        proc = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return None, out, "", True


def _stdin_tests(cmd: list[str], tmp: str, tests: list[dict], timeout: float) -> list[dict]:
    results = []
    for i, t in enumerate(tests):
        name = t.get("name") or f"Test {i + 1}"
        args = [str(a) for a in t.get("args", [])]
        code, out, err, timed_out = _run(cmd + args, tmp, str(t.get("stdin", "")), timeout)
        expected = str(t.get("expected_stdout", ""))
        entry = {"name": name, "ok": False, "expected": expected.strip(), "got": _trim(out.strip()), "error": None,
                 "stdin": str(t.get("stdin", ""))}
        if timed_out:
            entry["error"] = f"Zeitlimit von {timeout:g} s überschritten (Endlosschleife?)"
        elif code not in (0, None) and not t.get("allow_nonzero_exit"):
            entry["error"] = f"Programm endete mit Code {code}" + (f"\n{_trim(err)}" if err.strip() else "")
        else:
            entry["ok"] = _outputs_match(out, expected, t.get("tol"))
        results.append(entry)
    return results


def run_code(question: dict, code: str) -> dict:
    """Ergebnis: {ok, passed, total, compile_output, tests:[...], message}"""
    lang = question.get("language", "python")
    tests = question.get("tests") or []
    timeout = float(question.get("timeout", 5))
    result = {"ok": False, "passed": 0, "total": 0, "compile_output": "", "tests": [], "message": ""}
    if not tests and not question.get("test_code"):
        result["message"] = "Diese Frage hat keine automatischen Tests – vergleiche mit der Musterlösung."
        return result

    with tempfile.TemporaryDirectory(prefix="lernset-") as tmp:
        if lang == "python":
            with open(os.path.join(tmp, "loesung.py"), "w", encoding="utf-8") as fh:
                fh.write(code + ("\n\n" + question["harness"] if question.get("harness") else ""))
            call_tests = [t for t in tests if "call" in t]
            io_tests = [t for t in tests if "call" not in t]
            if call_tests or question.get("test_code"):
                with open(os.path.join(tmp, "tests.json"), "w", encoding="utf-8") as fh:
                    json.dump({"tests": call_tests, "test_code": question.get("test_code", "")}, fh)
                with open(os.path.join(tmp, "harness.py"), "w", encoding="utf-8") as fh:
                    fh.write(PY_HARNESS)
                rc, out, err, timed_out = _run([_python_exe(), "-I", "-X", "utf8", "harness.py"], tmp, "", timeout * max(1, len(call_tests)))
                if timed_out:
                    result["message"] = f"Zeitlimit überschritten – läuft dein Code in eine Endlosschleife?"
                    result["tests"] = [{"name": t.get("name") or t["call"], "ok": False, "error": "Zeitlimit"} for t in call_tests]
                else:
                    marker = out.rfind("@@RESULT@@")
                    if marker < 0:
                        result["compile_output"] = _trim(err or out)
                        result["message"] = "Der Code konnte nicht ausgeführt werden."
                    else:
                        data = json.loads(out[marker + 10:].strip().splitlines()[0])
                        if data.get("load_error"):
                            result["compile_output"] = _trim(data["load_error"])
                            result["message"] = "Fehler beim Laden deines Codes (Syntax- oder Laufzeitfehler)."
                        result["tests"].extend(data.get("tests", []))
            if io_tests and not result["compile_output"]:
                result["tests"].extend(_stdin_tests([_python_exe(), "-I", "-X", "utf8", "loesung.py"], tmp, io_tests, timeout))
        elif lang in ("javascript", "bash"):
            exe = shutil.which("node" if lang == "javascript" else "bash")
            if not exe:
                result["message"] = INSTALL_HINTS[lang]
                return result
            src = "loesung.js" if lang == "javascript" else "loesung.sh"
            with open(os.path.join(tmp, src), "w", encoding="utf-8") as fh:
                fh.write(code + ("\n\n" + question["harness"] + "\n" if question.get("harness") else "\n"))
            result["tests"] = _stdin_tests([exe, src], tmp, tests, timeout)
        elif lang == "java":
            javac, java = shutil.which("javac"), shutil.which("java")
            if not javac or not java:
                result["message"] = INSTALL_HINTS["java"]
                return result
            full = code + ("\n\n" + question["harness"] + "\n" if question.get("harness") else "\n")
            cls = _java_class(full)
            with open(os.path.join(tmp, f"{cls}.java"), "w", encoding="utf-8") as fh:
                fh.write(full)
            rc, out, err, timed_out = _run([javac, "-encoding", "UTF-8", "-d", ".", f"{cls}.java"], tmp, "", 60)
            result["compile_output"] = _trim((out + err).strip())
            if timed_out or rc != 0:
                result["message"] = "Kompilieren fehlgeschlagen." if not timed_out else "Kompilieren dauerte zu lange."
                result["total"] = len(tests)
                return result
            result["tests"] = _stdin_tests([java, "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8", "-cp", ".", cls], tmp, tests, max(timeout, 5))
        elif lang not in ("c", "cpp"):
            result["message"] = "Diese Sprache wird nicht ausgeführt – vergleiche mit der Musterlösung."
            return result
        else:
            compiler = find_compiler(lang)
            if not compiler:
                result["message"] = INSTALL_HINTS[lang]
                return result
            src = "loesung.c" if lang == "c" else "loesung.cpp"
            with open(os.path.join(tmp, src), "w", encoding="utf-8") as fh:
                fh.write(code + ("\n\n" + question["harness"] + "\n" if question.get("harness") else "\n"))
            std = ["-std=c11"] if lang == "c" else ["-std=c++17"]
            cmd = [compiler, *std, "-O0", "-Wall", "-o", "programm", src]
            if lang == "c":
                cmd.append("-lm")
            rc, out, err, timed_out = _run(cmd, tmp, "", 30)
            result["compile_output"] = _trim((out + err).strip())
            if timed_out or rc != 0:
                result["message"] = "Kompilieren fehlgeschlagen." if not timed_out else "Kompilieren dauerte zu lange."
                result["total"] = len(tests)
                return result
            result["tests"] = _stdin_tests([os.path.join(tmp, "programm")], tmp, tests, timeout)

    result["total"] = len(result["tests"])
    result["passed"] = sum(1 for t in result["tests"] if t.get("ok"))
    result["ok"] = result["total"] > 0 and result["passed"] == result["total"]
    if not result["message"]:
        result["message"] = ("Alle Tests bestanden." if result["ok"]
                             else f"{result['passed']} von {result['total']} Tests bestanden.")
    return result
