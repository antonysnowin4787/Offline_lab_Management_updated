"""Running student code: input, output, limits, and what the program can reach.

Needs Python and, for the C and Java tests, gcc and a JDK on the server (those
tests are skipped if missing). The account tests run only when the restricted
Windows account is set up (tools/setup_runner.ps1).
"""
import os
import shutil
import time
import unittest

import eventlet

from tests.helpers import lab, ROOT

run = lab.execute_code
ENV_FILE = str(ROOT / ".env").replace("\\", "/")


class Basics(unittest.TestCase):
    def test_hello(self):
        out, err, rc = run("python", "print('hello')")
        self.assertEqual((out.strip(), rc), ("hello", 0), err)

    def test_program_input(self):
        out, err, rc = run("python", "a=int(input()); b=int(input()); print(a+b)", "5\n7\n")
        self.assertEqual(out.strip(), "12", err)

    def test_unicode_output(self):
        out, err, rc = run("python", "print('ünï ✓ 日本')")
        self.assertEqual(out.strip(), "ünï ✓ 日本", err)

    def test_errors_are_reported(self):
        out, err, rc = run("python", "print(1/0)")
        self.assertNotEqual(rc, 0)
        self.assertIn("ZeroDivisionError", err)

    def test_missing_input_ends_quickly(self):
        started = time.time()
        out, err, rc = run("python", "print(input())")
        self.assertLess(time.time() - started, 3)
        self.assertIn("EOFError", err)

    @unittest.skipUnless(shutil.which("gcc"), "gcc not installed")
    def test_c_with_scanf(self):
        out, err, rc = run("c", '#include <stdio.h>\nint main(){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a*b);}', "6 7")
        self.assertEqual(out.strip(), "42", err)

    @unittest.skipUnless(shutil.which("gcc"), "gcc not installed")
    def test_c_compile_error(self):
        out, err, rc = run("c", "int main(){ return 0 }")
        self.assertIn("Compilation Error", err)

    @unittest.skipUnless(shutil.which("javac"), "JDK not installed")
    def test_java_with_scanner(self):
        code = ('import java.util.*;public class Main{public static void main(String[] a)'
                '{System.out.println(new Scanner(System.in).nextInt()+1);}}')
        out, err, rc = run("java", code, "41")
        self.assertEqual(out.strip(), "42", err)


class Limits(unittest.TestCase):
    def test_infinite_loop_is_stopped(self):
        started = time.time()
        out, err, rc = run("python", "while True: pass")
        self.assertIn("longer than", err)
        self.assertLess(time.time() - started, 9)

    def test_memory_hog_is_stopped(self):
        out, err, rc = run("python", "a=[]\nwhile True: a.append(bytearray(20*2**20))")
        self.assertTrue("MB of memory" in err or "MemoryError" in err, err[-200:])

    def test_output_flood_is_capped(self):
        out, err, rc = run("python", "while True: print('x'*1000)")
        self.assertLessEqual(len(out), lab.MAX_OUTPUT_BYTES + 100)
        self.assertIn("too much output", err)

    def test_cannot_start_other_programs(self):
        out, err, rc = run("python", "import subprocess; print(subprocess.run(['cmd', '/c', 'echo hi']).returncode)")
        self.assertNotEqual(rc, 0, out)

    def test_server_settings_are_hidden(self):
        out, err, rc = run("python", "import os; print(os.environ.get('DATABASE_URL'), os.environ.get('SECRET_KEY'))")
        self.assertEqual(out.strip(), "None None", err)

    def test_runs_limited_at_once(self):
        peak = [0]

        def watch():
            for _ in range(80):
                peak[0] = max(peak[0], lab._runs_in_progress)
                eventlet.sleep(0.05)
        runs = [eventlet.spawn(run, "python", "import time; time.sleep(1.5)")
                for _ in range(lab.MAX_CONCURRENT_RUNS + 2)]
        watcher = eventlet.spawn(watch)
        for g in runs:
            g.wait()
        watcher.wait()
        self.assertEqual(peak[0], lab.MAX_CONCURRENT_RUNS)


@unittest.skipUnless(getattr(lab, "USE_RUNNER_ACCOUNT", False), "restricted account not set up")
class RestrictedAccount(unittest.TestCase):
    def whoami(self, language="python"):
        code = ("import ctypes\nb=ctypes.create_unicode_buffer(256); n=ctypes.c_ulong(256)\n"
                "ctypes.windll.advapi32.GetUserNameW(b, ctypes.byref(n)); print(b.value)")
        return run(language, code)

    def test_runs_as_restricted_account(self):
        out, err, rc = self.whoami()
        self.assertEqual(out.strip().lower(), lab.RUNNER_USER.lower(), err)

    def test_cannot_read_env_file(self):
        out, err, rc = run("python", f"print(open(r'{ENV_FILE}').read())")
        self.assertIn("PermissionError", err)
        self.assertNotIn("DATABASE_URL", out)

    def test_cannot_list_project_folder(self):
        out, err, rc = run("python", f"import os; print(os.listdir(r'{ROOT}'))")
        self.assertIn("PermissionError", err)

    def test_c_include_cannot_leak_env_file(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc not installed")
        out, err, rc = run("c", f'#include "{ENV_FILE}"\nint main(){{return 0;}}')
        self.assertIn("Compilation Error", err)
        self.assertNotIn("DATABASE_URL", err)
        self.assertNotIn("SECRET_KEY", err)

    def test_no_network(self):
        code = ("import socket\ns = socket.socket(); s.settimeout(2)\n"
                "try:\n    s.connect(('1.1.1.1', 53)); print('CONNECTED')\n"
                "except OSError as e:\n    print('blocked')\n")
        out, err, rc = run("python", code)
        self.assertEqual(out.strip(), "blocked", err)

    def test_cannot_change_its_own_python(self):
        out, err, rc = run("python", f"open(r'{lab.RUNNER_HOME}\\python\\evil.txt', 'w').write('x')")
        self.assertIn("PermissionError", err)

    @unittest.skipUnless(shutil.which("javac"), "JDK not installed")
    def test_java_runs_as_restricted_account(self):
        code = 'public class Main{public static void main(String[] a){System.out.println(System.getProperty("user.name"));}}'
        out, err, rc = run("java", code)
        self.assertEqual(out.strip().lower(), lab.RUNNER_USER.lower(), err)

    def test_work_folders_are_emptied(self):
        run("python", "open('leftover.txt', 'w').write('x')")
        leftovers = [f for slot in (lab.RUNNER_HOME / "work").iterdir() for f in slot.iterdir()]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
