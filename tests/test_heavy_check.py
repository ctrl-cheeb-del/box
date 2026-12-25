"""Linux/macOS integration tests using real processes, isolated state and tiny jobs."""
import importlib.machinery
import importlib.util
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import shutil
import sqlite3
import fcntl
from unittest import mock

QUEUE = Path(__file__).resolve().parents[1] / "bin/heavy-check"


@contextlib.contextmanager
def chdir(path):
    # contextlib.chdir is 3.11+; macOS boxes ship 3.9.
    previous = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "queue supports Linux and macOS")
class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = self.root / "config.json"
        self.configure()
        self.env = os.environ | {"HEAVY_CHECK_STATE": str(self.root / "state"), "HEAVY_CHECK_CONFIG": str(self.config)}
        self.ids = []

    def configure(self, slots=2, reserve=0):
        self.config.write_text(json.dumps({"slots": slots, "reserve_gib": reserve, "headroom_gib": 0, "idle_gib": reserve, "io_full_pct": 100, "memory_full_pct": 100}))

    def cli(self, *args, cwd=None, check=True):
        return subprocess.run([sys.executable, str(QUEUE), *args], env=self.env, cwd=cwd or self.root,
                              text=True, capture_output=True, timeout=15, check=check)

    def submit(self, code, cwd=None):
        job = self.cli("submit", "--", sys.executable, "-c", code, cwd=cwd).stdout.strip()
        self.ids.append(job)
        return job

    def jobs(self):
        return {j["id"]: j for j in json.loads(self.cli("status", "--json").stdout)}

    def wait(self, condition, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            result = condition()
            if result:
                return result
            time.sleep(0.05)
        self.fail("condition timed out; jobs=" + str(self.jobs()))

    def finished(self, job):
        return self.wait(lambda: (j if (j := self.jobs()[job])["finished"] else None))

    def tearDown(self):
        jobs = self.jobs() if self.ids else {}
        for job in self.ids:
            self.cli("cancel", job, cwd=jobs[job]["cwd"], check=False)
        for job in self.ids:
            self.finished(job)
        self.temp.cleanup()

    def foreground(self, code="pass", cwd=None):
        process = subprocess.Popen([sys.executable, str(QUEUE), "run", "--", sys.executable, "-c", code],
                                   cwd=cwd or self.root, env=self.env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        def cleanup():
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=15)
        self.addCleanup(cleanup)
        job = self.wait(lambda: next((j for j in self.jobs().values() if j["submitter"] == process.pid), None))
        self.ids.append(job["id"])
        return process, job

    def test_pause_blocks_admission_until_cleared(self):
        config = json.loads(self.config.read_text())
        self.config.write_text(json.dumps(config | {"paused": True}))
        job = self.submit("print('admitted')")
        self.wait(lambda: "maintenance pause" in self.cli("logs", job).stdout)
        self.assertEqual(self.jobs()[job]["state"], "queued")
        self.config.write_text(json.dumps(config))
        self.assertEqual(self.finished(job)["code"], 0)

    def test_queue_diagnostics_show_position_holders_memory_and_changes(self):
        self.configure(slots=1)
        holder = self.submit("import time; time.sleep(30)")
        running = self.wait(lambda: (j if (j := self.jobs()[holder])["state"] == "running" else None))
        other = self.root / "other"
        other.mkdir()
        waiting = self.submit("pass", other)
        self.wait(lambda: "place 1 of 1 queued" in self.cli("logs", waiting).stdout)
        log = self.cli("logs", waiting).stdout
        for expected in ("waiting 0s", "slots full (1/1)", "GiB free, 0.0 GiB needed", "(HEAVY_CHECK_MAX_WAIT=900s)",
                         f"ahead: {holder} running", f"in {self.root.name} ({Path(sys.executable).name} -c"):
            self.assertIn(expected, log)
        same = self.submit("pass")
        self.wait(lambda: "same cwd already running" in self.cli("logs", same).stdout)
        log = self.cli("logs", same).stdout
        self.assertIn(f"place 2 of 2 queued; ahead: {holder} running", log)
        self.assertIn(f"{waiting} queued", log)
        self.cli("cancel", waiting, cwd=other)
        self.assertEqual(self.finished(waiting)["code"], 130)

    def test_cancel_defaults_to_cwd_and_explicit_targets_cannot_cross_it(self):
        self.configure(reserve=1000000)
        first = self.submit("pass")
        second = self.submit("pass")
        other = self.root / "other"
        other.mkdir()
        foreign = self.submit("pass", other)
        for args in ((foreign,), ("--id", foreign), ("--pid", str(self.jobs()[foreign]["owner"]))):
            result = self.cli("cancel", *args, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no matching job owned by you in this cwd", result.stderr)
        result = self.cli("cancel")
        self.assertIn(first, result.stdout)
        self.assertIn(second, result.stdout)
        for job in (first, second):
            final = self.finished(job)
            self.assertEqual(final["code"], 130)
            self.assertIn("cancel verb", final["cancel_reason"])
            self.assertIsNotNone(final["cancel_pid"])
            self.assertIsNotNone(final["cancel_at"])
        self.assertEqual(self.jobs()[foreign]["state"], "queued")
        self.cli("cancel", "--pid", str(self.jobs()[foreign]["owner"]), cwd=other)
        self.assertEqual(self.finished(foreign)["code"], 130)

    def test_explicit_cancel_reaches_foreground_caller_with_reason(self):
        self.configure(reserve=1000000)
        process, job = self.foreground("raise Exception('must not run')")
        result = self.cli("cancel", "--id", job["id"])
        stdout, stderr = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 130)
        self.assertEqual(stdout, "")
        self.assertIn(f"id={job['id']} pid={job['owner']}", stderr)
        self.assertIn("cancelled (exit 130): cancel verb by pid=", stderr)
        self.assertIn(self.jobs()[job["id"]]["cancel_reason"], self.cli("status").stdout)
        self.assertIn(job["id"], result.stdout)

    def test_caller_signal_only_cancels_its_job_and_records_sender(self):
        self.configure(reserve=1000000)
        first, job = self.foreground()
        other = self.root / "other"
        other.mkdir()
        second, survivor = self.foreground(cwd=other)
        os.killpg(first.pid, signal.SIGTERM)
        _, stderr = first.communicate(timeout=15)
        self.assertEqual(first.returncode, 130)
        final = self.jobs()[job["id"]]
        self.assertEqual(final["cancel_signal"], signal.SIGTERM)
        self.assertIn("SIGTERM", final["cancel_reason"])
        if hasattr(signal, "sigtimedwait"):
            self.assertEqual(final["cancel_pid"], os.getpid())
        else:
            self.assertIn("sender pid=unknown", final["cancel_reason"])
        self.assertIn(final["cancel_reason"], stderr)
        self.assertEqual(self.jobs()[survivor["id"]]["state"], "queued")
        self.configure()
        second.communicate(timeout=15)
        self.assertEqual(second.returncode, 0)

    def test_queued_workers_survive_term_and_recover_after_kill(self):
        self.configure(reserve=1000000)
        self.env["HEAVY_CHECK_TEST_ORIGINAL"] = "original"
        process, job = self.foreground("import os; print(os.environ['HEAVY_CHECK_TEST_ORIGINAL'])")
        self.env["HEAVY_CHECK_TEST_ORIGINAL"] = "changed"
        self.wait(lambda: "place 1 of 1" in self.cli("logs", job["id"]).stdout)
        os.kill(job["owner"], signal.SIGTERM)
        self.wait(lambda: self.jobs()[job["id"]]["recovery_reason"])
        retained = self.jobs()[job["id"]]
        self.assertEqual(retained["state"], "queued")
        self.assertIn("SIGTERM", retained["recovery_reason"])
        os.kill(job["owner"], signal.SIGKILL)
        recovered = self.wait(lambda: (j if (j := self.jobs()[job["id"]])["owner"] != job["owner"] else None))
        self.assertEqual(recovered["state"], "queued")
        self.assertIn("disappeared", recovered["recovery_reason"])
        self.configure()
        stdout, stderr = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 0, stderr)
        self.assertEqual(stdout.strip(), "original")
        self.assertNotIn("environment", recovered)
        self.assertIn("restarted", stderr)

    def test_dead_foreground_caller_frees_its_place_in_line(self):
        self.configure(reserve=1000000)
        process, job = self.foreground()
        os.kill(process.pid, signal.SIGKILL)
        process.communicate(timeout=15)
        final = self.finished(job["id"])
        self.assertEqual((final["state"], final["code"]), ("cancelled", 130))
        self.assertIn(f"caller pid={process.pid} exited while the job was queued", final["cancel_reason"])

    def test_dead_foreground_caller_frees_its_slot(self):
        self.configure(slots=1)
        process, job = self.foreground("import time; time.sleep(30)")
        self.wait(lambda: self.jobs()[job["id"]]["state"] == "running")
        other = self.root / "other"
        other.mkdir()
        waiting = self.submit("pass", other)
        os.kill(process.pid, signal.SIGKILL)
        process.communicate(timeout=15)
        self.assertIn("exited while the job was running", self.finished(job["id"])["cancel_reason"])
        self.assertEqual(self.finished(waiting)["code"], 0)

    def test_lone_job_needs_only_idle_memory(self):
        # Nothing of ours is running, so headroom + reserve does not apply.
        self.config.write_text(json.dumps({"slots": 2, "reserve_gib": 1000000, "headroom_gib": 1000000, "idle_gib": 0, "io_full_pct": 100, "memory_full_pct": 100}))
        self.assertEqual(self.cli("run", "--", sys.executable, "-c", "print('ran')").stdout.strip(), "ran")

    def test_install_needs_no_slot_or_check_memory_but_keeps_the_checkout_rule(self):
        # regression: REV-6590 six installs sat queued at "9.8 GiB free, 10.0 needed" and timed out
        self.config.write_text(json.dumps({"slots": 1, "reserve_gib": 1000000, "headroom_gib": 0, "idle_gib": 0,
                                           "light_gib": 0, "io_full_pct": 100, "memory_full_pct": 100}))
        fake_bun = self.root / "bun"
        fake_bun.write_text(f"#!{sys.executable}\nimport sys\nprint('installed', *sys.argv[1:])\n")
        fake_bun.chmod(0o755)
        holder = self.submit("import time; time.sleep(30)")
        self.wait(lambda: self.jobs()[holder]["state"] == "running")
        check = self.root / "check"
        check.mkdir()
        blocked = self.submit("raise SystemExit('a check must not start')", check)
        self.wait(lambda: "slots full (1/1)" in self.cli("logs", blocked).stdout)
        install = self.root / "install"
        install.mkdir()
        result = self.cli("bun", "--", str(fake_bun), "install", "--frozen-lockfile", cwd=install)
        self.assertEqual(result.stdout.strip(), "installed install --frozen-lockfile")
        self.assertEqual(self.jobs()[blocked]["state"], "queued")
        same = subprocess.Popen([sys.executable, str(QUEUE), "bun", "--", str(fake_bun), "install"], cwd=self.root,
                                env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: same.poll() is None and same.kill())
        waiting = self.wait(lambda: next((j for j in self.jobs().values() if j["submitter"] == same.pid), None))
        self.ids.append(waiting["id"])
        self.wait(lambda: "light job, needs no slot" in self.cli("logs", waiting["id"]).stdout
                  and "same cwd already running" in self.cli("logs", waiting["id"]).stdout)
        self.cli("cancel", holder)
        self.assertEqual(self.finished(waiting["id"])["code"], 0)

    def test_submitted_job_outlives_its_submitter(self):
        self.configure(reserve=1000000)
        job = self.submit("pass")
        time.sleep(1.5)
        self.assertEqual(self.jobs()[job]["state"], "queued")
        self.configure()
        self.assertEqual(self.finished(job)["code"], 0)

    def test_max_wait_fails_with_who_was_ahead_and_how_to_override(self):
        self.configure(slots=1)
        holder = self.submit("import time; time.sleep(30)")
        self.wait(lambda: self.jobs()[holder]["state"] == "running")
        other = self.root / "other"
        other.mkdir()
        self.env["HEAVY_CHECK_MAX_WAIT"] = "2"
        started = time.monotonic()
        result = self.cli("run", "--", sys.executable, "-c", "print('ran')", cwd=other, check=False)
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertLess(time.monotonic() - started, 8)
        self.assertNotIn("ran", result.stdout)
        for expected in ("timeout (exit 124): gave up after waiting 2s", "the command never started",
                         f"Ahead of it:\n  {holder} running", "HEAVY_CHECK_MAX_WAIT=30m", "heavy-check status"):
            self.assertIn(expected, result.stderr)
        self.assertEqual(self.jobs()[holder]["state"], "running")

    def test_bad_max_wait_fails_before_queueing(self):
        self.env["HEAVY_CHECK_MAX_WAIT"] = "soon"
        result = self.cli("run", "--", sys.executable, "-c", "pass", check=False)
        self.assertEqual(result.returncode, 125)
        self.assertIn("HEAVY_CHECK_MAX_WAIT='soon'", result.stderr)
        self.assertEqual(self.jobs(), {})

    def test_stray_slot_lock_holder_does_not_block_the_line(self):
        self.configure(slots=1)
        state = self.root / "state"
        state.mkdir()
        stray = open(state / "slot-0.lock", "a+")
        self.addCleanup(stray.close)
        fcntl.flock(stray, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = self.cli("run", "--", sys.executable, "-c", "print('ran')")
        self.assertEqual(result.stdout.strip(), "ran")
        self.assertIn("ignoring stray lock holders", result.stderr)

    def test_command_does_not_inherit_the_slot_lock(self):
        self.configure(slots=1)
        result = self.cli("run", "--", "sh", "-c", "ls -l /proc/$$/fd 2>/dev/null || lsof -p $$")
        self.assertNotIn("slot-", result.stdout)

    def test_running_worker_death_is_not_success_and_other_queued_jobs_survive(self):
        self.configure(slots=1)
        process, job = self.foreground("import time; time.sleep(30)")
        running = self.wait(lambda: (j if (j := self.jobs()[job["id"]])["state"] == "running" else None))
        other = self.root / "other"
        other.mkdir()
        queued = self.submit("print('survived')", other)
        os.kill(running["owner"], signal.SIGKILL)
        _, stderr = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 125)
        self.assertIn("lost (exit 125)", stderr)
        self.assertIn("disappeared", stderr)
        self.assertEqual(self.finished(queued)["code"], 0)

    def test_running_worker_signal_cancels_with_reason_and_releases_slot(self):
        self.configure(slots=1)
        process, job = self.foreground("import time; time.sleep(30)")
        running = self.wait(lambda: (j if (j := self.jobs()[job["id"]])["state"] == "running" else None))
        os.kill(running["owner"], signal.SIGTERM)
        _, stderr = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 130)
        self.assertIn("SIGTERM", stderr)
        self.assertEqual(self.finished(self.submit("pass"))["code"], 0)

    def test_two_slots_fifo_and_async_submission(self):
        events = self.root / "events"
        def command(n):
            return f"import time; f=open({str(events)!r},'a',buffering=1); f.write('{n} start\\n'); time.sleep(2); f.write('{n} end\\n')"
        directories = [self.root / str(n) for n in range(4)]
        for path in directories:
            path.mkdir()
        first = self.submit(command(0), directories[0])
        self.wait(lambda: self.jobs()[first]["state"] == "running")
        second = self.submit(command(1), directories[1])
        self.wait(lambda: self.jobs()[second]["state"] == "running")
        third = self.submit(command(2), directories[2])
        fourth = self.submit(command(3), directories[3])
        self.assertEqual(self.jobs()[third]["state"], "queued")
        for job in (first, second, third, fourth):
            self.assertEqual(self.finished(job)["code"], 0)
        active, maximum, starts = 0, 0, []
        for line in events.read_text().splitlines():
            n, event = line.split()
            active += 1 if event == "start" else -1
            maximum = max(maximum, active)
            if event == "start":
                starts.append(int(n))
        self.assertEqual(maximum, 2)
        self.assertEqual(starts, [0, 1, 2, 3])

    def test_memory_gate_and_queued_cancellation(self):
        self.configure(reserve=1000000)
        job = self.submit("raise Exception('must not start')")
        self.assertEqual(self.jobs()[job]["state"], "queued")
        self.cli("cancel", job)
        self.assertEqual(self.finished(job)["state"], "cancelled")
        next_job = self.submit("print('released')")
        self.configure()
        self.assertEqual(self.finished(next_job)["code"], 0)

    def test_nested_run_and_exit_code(self):
        self.configure(slots=1)
        nested = [sys.executable, str(QUEUE), "run", "--", sys.executable, "-c", "raise SystemExit(7)"]
        job = self.submit(f"import subprocess; raise SystemExit(subprocess.call({nested!r}))")
        self.assertEqual(self.finished(job)["code"], 7)
        self.assertIn("failed", self.cli("logs", job).stdout)

    def test_cancel_kills_child_group_and_releases_slot(self):
        self.configure(slots=1)
        marker = self.root / "should-not-exist"
        grandchild = f"import time; from pathlib import Path; time.sleep(3); Path({str(marker)!r}).touch()"
        job = self.submit(f"import subprocess,time; subprocess.Popen([{sys.executable!r},'-c',{grandchild!r}]); time.sleep(30)")
        self.wait(lambda: self.jobs()[job]["state"] == "running")
        self.cli("cancel", job)
        self.assertEqual(self.finished(job)["state"], "cancelled")
        self.assertEqual(self.finished(self.submit("pass"))["code"], 0)
        time.sleep(1)
        self.assertFalse(marker.exists())

    # regression: REV-4014 cancelling a running sample left its setsid'd children alive
    def test_cancel_kills_children_that_left_the_process_group(self):
        self.configure(slots=1)
        escaped, orphan = self.root / "escaped", self.root / "orphan"
        touch = "import time; from pathlib import Path; time.sleep(3); Path({!r}).touch()"
        # The orphan's parent exits at once, so only its environment ties it to the job.
        daemon = (f"import subprocess,sys; subprocess.Popen([sys.executable,'-c',{touch.format(str(orphan))!r}], "
                  "start_new_session=True)")
        job = self.submit(f"import subprocess,sys,time; "
                          f"subprocess.Popen([sys.executable,'-c',{touch.format(str(escaped))!r}], start_new_session=True); "
                          f"subprocess.run([sys.executable,'-c',{daemon!r}]); time.sleep(30)")
        self.wait(lambda: self.jobs()[job]["state"] == "running")
        time.sleep(0.5)
        self.cli("cancel", job)
        self.assertEqual(self.finished(job)["state"], "cancelled")
        time.sleep(3.5)
        self.assertFalse(escaped.exists())
        if sys.platform == "linux":
            self.assertFalse(orphan.exists())

    def test_crashed_supervisor_and_invalid_command_release_slots(self):
        self.configure(slots=1)
        job = self.submit("import time; time.sleep(30)")
        running = self.wait(lambda: (j if (j := self.jobs()[job])["state"] == "running" else None))
        os.kill(running["owner"], signal.SIGKILL)
        self.assertEqual(self.finished(job)["state"], "lost")
        bad = self.cli("run", "--", "/no/such/program", check=False)
        self.assertEqual(bad.returncode, 125)
        self.assertEqual(self.finished(self.submit("pass"))["code"], 0)

    def test_same_checkout_is_serial_and_foreground_output_preserved(self):
        first = self.submit("import time; time.sleep(1)")
        self.wait(lambda: self.jobs()[first]["state"] == "running")
        second = self.submit("print('second')")
        self.assertEqual(self.jobs()[second]["state"], "queued")
        self.assertEqual(self.finished(second)["code"], 0)
        result = self.cli("run", "--", sys.executable, "-c", "print('visible'); raise SystemExit(3)", check=False)
        self.assertEqual(result.stdout.strip(), "visible")
        self.assertEqual(result.returncode, 3)

    def test_waiting_checkout_does_not_block_other_checkouts(self):
        first = self.submit("import time; time.sleep(3)")
        self.wait(lambda: self.jobs()[first]["state"] == "running")
        second = self.submit("pass")
        other = self.root / "other"
        other.mkdir()
        third = self.submit("pass", other)
        self.assertEqual(self.finished(third)["code"], 0)
        self.assertEqual(self.jobs()[second]["state"], "queued")

    def test_real_bun_script_wiring_and_nested_slot_reuse(self):
        bun = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
        if not Path(bun).is_file():
            self.skipTest("Bun not installed")
        self.configure(slots=1)
        scripts = {"check": f"{bun} run typecheck && {bun} run test",
                   "typecheck": "python3 -c 'print(123)'", "test": "python3 -c 'print(456)'"}
        (self.root / "package.json").write_text(json.dumps({"scripts": scripts}, indent=2))
        subprocess.run([sys.executable, str(QUEUE.with_name("wire-heavy-checks")), str(self.root), "--apply"],
                       check=True, stdout=subprocess.DEVNULL)
        env = self.env | {"PATH": str(QUEUE.parent) + ":" + str(Path(bun).parent) + ":" + os.environ["PATH"]}
        result = subprocess.run([bun, "run", "check"], cwd=self.root, env=env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("123", result.stdout)
        self.assertIn("456", result.stdout)
        self.assertEqual(len(self.jobs()), 1, "nested scripts must reuse the outer slot")

    def test_machine_launcher_queues_unmodified_projects_and_can_be_uninstalled(self):
        bun = Path(shutil.which("bun") or Path.home() / ".bun/bin/bun")
        if not bun.is_file():
            self.skipTest("Bun not installed")
        if b"box-heavy-check-launcher-v1" in bun.read_bytes()[:256]:
            bun = bun.with_name(bun.name + ".heavy-check-original")
        home = self.root / "home"
        executable = home / ".bun/bin/bun"
        executable.parent.mkdir(parents=True)
        shutil.copy2(bun, executable)
        installer = [sys.executable, str(QUEUE.with_name("install-heavy-checks")), "--home", str(home)]
        subprocess.run(installer, check=True, capture_output=True)
        subprocess.run(installer, check=True, capture_output=True)
        version = subprocess.run([str(executable), "--version"], env=self.env, text=True, capture_output=True, check=True)
        self.assertTrue(version.stdout.strip())
        self.assertEqual(len(self.jobs()), 0, "lightweight commands bypass the queue")
        (self.root / "package.json").write_text(json.dumps({"scripts": {
            "check": "bun run typecheck && bun run test", "typecheck": "echo typed", "test": "echo checked"}}))
        env = self.env | {"PATH": str(executable.parent) + ":" + os.environ["PATH"]}
        result = subprocess.run([str(executable), "run", "check"], cwd=self.root, env=env,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("checked", result.stdout)
        self.assertEqual(len(self.jobs()), 1, "unmodified nested scripts share the automatically acquired slot")
        executable.with_name("bunx").symlink_to(executable)
        # Avoid network/package execution while checking bunx remains an alias for `bun x`.
        alias_help = subprocess.run([str(executable.with_name("bunx")), "--help"], env=self.env,
                                    text=True, capture_output=True, timeout=15)
        native_help = subprocess.run([str(bun), "x", "--help"], text=True, capture_output=True, timeout=15)
        self.assertEqual(alias_help.returncode, native_help.returncode)
        self.assertIn("bunx", alias_help.stderr + alias_help.stdout)
        original_npx = self.root / "fake-npx"
        original_npx.write_text("#!/bin/sh\necho npx-ok\n")
        original_npx.chmod(0o755)
        subprocess.run(installer + ["--npx", str(original_npx)], check=True, capture_output=True)
        subprocess.run(installer + ["--npx", str(original_npx)], check=True, capture_output=True)
        guarded_npx = home / ".local/bin/npx"
        result = subprocess.run([str(guarded_npx), "tsc", "--noEmit"], cwd=self.root,
                                env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("npx-ok", result.stdout)
        self.assertEqual(len(self.jobs()), 2)
        subprocess.run(installer + ["--uninstall"], check=True, capture_output=True)
        self.assertFalse(guarded_npx.exists())
        self.assertIn("echo npx-ok", original_npx.read_text())
        self.assertNotIn(b"box-heavy-check-launcher-v1", executable.read_bytes()[:256])
        subprocess.run([str(executable), "--version"], check=True, capture_output=True)


class QueueMetadataTests(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("queue_metadata", str(QUEUE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        self.queue = importlib.util.module_from_spec(spec)
        loader.exec_module(self.queue)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.queue.ROOT = Path(self.temp.name)

    def test_cgroup_headroom_uses_tightest_ancestor(self):
        root = self.queue.ROOT / "cgroup"
        leaf = root / "parent" / "child"
        leaf.mkdir(parents=True)
        for directory, current, high, maximum in (
            (root, 12, "max", "max"), (leaf.parent, 10, 12, 16), (leaf, 3, 8, 10)
        ):
            for name, value in (("current", current), ("high", high), ("max", maximum)):
                (directory / f"memory.{name}").write_text(str(value if value == "max" else value * 1073741824))
        membership = self.queue.ROOT / "membership"
        membership.write_text("0::/parent/child\n")
        self.assertEqual(self.queue.cgroup_available_gib(root, membership), 2)
        (root / "memory.current").unlink()
        self.assertEqual(self.queue.cgroup_available_gib(root, membership), 2)
        (leaf.parent / "memory.current").write_text(str(13 * 1073741824))
        self.assertEqual(self.queue.cgroup_available_gib(root, membership), 0)

    def test_own_cgroup_cap_below_the_need_leaves_the_box_to_decide(self):
        # regression: REV-7036 under systemd-run --scope -p MemoryMax=8G a job needing 10 GiB
        # read "8.0 GiB free" forever while the box had 34 GiB available
        root = self.queue.ROOT / "cgroup"
        leaf = root / "app" / "run-1.scope"
        leaf.mkdir(parents=True)
        gib = 1073741824
        for directory, current, high, maximum in ((leaf.parent, 6, 26, "max"), (leaf, 0, "max", 8)):
            (directory / "memory.current").write_text(str(current * gib))
            (directory / "memory.high").write_text(str(high if high == "max" else high * gib))
            (directory / "memory.max").write_text(str(maximum if maximum == "max" else maximum * gib))
        membership = self.queue.ROOT / "membership"
        membership.write_text("0::/app/run-1.scope\n")
        self.assertEqual(self.queue.cgroup_available_gib(root, membership, required=10), 20)
        self.assertIn("memory.max of 8.0 GiB is below the need", self.queue.MEMORY_NOTE)
        # A cap that fits the need still gates, and a small cap on an ancestor always does.
        self.assertEqual(self.queue.cgroup_available_gib(root, membership, required=6), 8)
        (leaf.parent / "memory.high").write_text(str(9 * gib))
        self.assertEqual(self.queue.cgroup_available_gib(root, membership, required=10), 3)

    def test_inactive_file_cache_is_not_counted_as_used(self):
        # regression: REV-6902 22 GiB of a slice's memory.current was inactive file cache, so a
        # check queued 14 min at "4.9 GiB free" on a box with 33 GiB available
        root = self.queue.ROOT / "cgroup"
        leaf = root / "agents"
        leaf.mkdir(parents=True)
        gib = 1073741824
        (leaf / "memory.current").write_text(str(22 * gib))
        (leaf / "memory.high").write_text(str(27 * gib))
        (leaf / "memory.max").write_text("max")
        (leaf / "memory.stat").write_text(f"anon {3 * gib}\nactive_file {gib}\ninactive_file {18 * gib}\n")
        membership = self.queue.ROOT / "membership"
        membership.write_text("0::/agents\n")
        self.assertEqual(self.queue.cgroup_available_gib(root, membership), 23)

    def test_pressure_blocks_and_missing_psi(self):
        root = self.queue.ROOT / "pressure"
        root.mkdir()
        with mock.patch.object(self.queue.sys, "platform", "linux"):
            self.assertEqual(self.queue.pressure_blocks(self.queue.DEFAULTS, root), [])
            (root / "io").write_text("some avg10=99.0\nfull avg10=30.0 avg60=0 total=1\n")
            (root / "memory").write_text("full avg10=8.0 avg60=0 total=1\n")
            self.assertEqual(len(self.queue.pressure_blocks(self.queue.DEFAULTS, root)), 2)
            (root / "io").write_text("full avg10=0.0\n")
            (root / "memory").write_text("full avg10=0.0\n")
            self.assertEqual(self.queue.pressure_blocks(self.queue.DEFAULTS, root), [])
            self.assertEqual(self.queue.pressure_blocks(self.queue.DEFAULTS | {"paused": True}, root), ["maintenance pause"])

    def test_npx_dispatch(self):
        for args in (["tsc", "--noEmit"], ["--yes", "tsc"], ["--package", "typescript", "tsc"],
                     ["next", "build"], ["jscpd", "apps/web"], ["knip"], ["biome", "check", "."],
                     ["playwright", "test"]):
            self.assertTrue(self.queue.heavy_npx(args))
        for args in (["convex", "dev"], ["tsc", "--help"], ["eslint", "."],
                     ["next", "dev"], ["next", "start"], ["biome", "check", "one.ts"],
                     ["biome", "format", "--write", "."]):
            self.assertFalse(self.queue.heavy_npx(args))

    def test_max_wait_parsing(self):
        parse = self.queue.max_wait
        self.assertEqual(parse({}), 900)
        self.assertEqual(parse({"HEAVY_CHECK_MAX_WAIT": "90"}), 90)
        self.assertEqual(parse({"HEAVY_CHECK_MAX_WAIT": "30m"}), 1800)
        self.assertEqual(parse({"HEAVY_CHECK_MAX_WAIT": "1.5h"}), 5400)
        self.assertIsNone(parse({"HEAVY_CHECK_MAX_WAIT": "0"}))
        with self.assertRaises(ValueError):
            parse({"HEAVY_CHECK_MAX_WAIT": "-5"})

    def test_reap_times_out_a_job_whose_worker_never_will(self):
        # A worker from an older install has no max wait; reap ends its wait instead.
        with self.queue.database() as db:
            db.execute("""INSERT INTO jobs (id,created,cwd,command,state,owner,identity,environment)
                VALUES ('old',?,'/x','["true"]','queued',?,?,'{}')""",
                       (time.time() - 900 - 61, os.getpid(), self.queue.identity(os.getpid())))
            db.execute("""INSERT INTO jobs (id,created,cwd,command,state,owner,identity,environment)
                VALUES ('patient',?,'/y','["true"]','queued',?,?,'{"HEAVY_CHECK_MAX_WAIT": "0"}')""",
                       (time.time() - 99999, os.getpid(), self.queue.identity(os.getpid())))
            self.queue.reap(db)
            old = db.execute("SELECT * FROM jobs WHERE id='old'").fetchone()
            self.assertEqual(old["cancel"], 1)
            self.assertIn("past its max wait of 15m00s", old["cancel_reason"])
            self.assertEqual(db.execute("SELECT cancel FROM jobs WHERE id='patient'").fetchone()[0], 0)

    def test_polling_does_not_read_finished_jobs(self):
        with self.queue.database() as db:
            for query in ("SELECT * FROM jobs WHERE state IN ('queued','running')",
                          "SELECT 1 FROM jobs WHERE state='running' AND cwd='/x'"):
                plan = " ".join(row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + query))
                self.assertIn("USING INDEX jobs_state", plan)

    def test_dead_worker_of_a_cancelled_queued_job_is_not_restarted(self):
        with self.queue.database() as db:
            db.execute("""INSERT INTO jobs (id,created,cwd,command,state,owner,identity,cancel)
                VALUES ('gone',?,'/x','["true"]','queued',424242,'old',1)""", (time.time(),))
            with mock.patch.object(self.queue, "launch") as launch:
                self.queue.reap(db)
            launch.assert_not_called()
            job = db.execute("SELECT * FROM jobs WHERE id='gone'").fetchone()
            self.assertEqual((job["state"], job["code"]), ("cancelled", 130))

    def test_a_lock_held_past_busy_timeout_waits_instead_of_crashing(self):
        # REV-7978: a caller polling while other clients held the lock died with "database is locked".
        self.queue.BUSY_SECONDS = 0.1
        with self.queue.database():
            pass
        holder = sqlite3.connect(self.queue.ROOT / "queue.sqlite", isolation_level=None, check_same_thread=False)
        holder.execute("BEGIN IMMEDIATE")
        release = threading.Timer(1.0, lambda: holder.execute("COMMIT"))
        release.start()
        self.addCleanup(holder.close)
        self.addCleanup(release.cancel)
        started = time.monotonic()
        with self.queue.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        self.assertGreaterEqual(time.monotonic() - started, 0.9)

    def test_legacy_database_is_migrated_without_losing_jobs(self):
        with sqlite3.connect(self.queue.ROOT / "queue.sqlite") as db:
            db.execute("""CREATE TABLE jobs (
                id TEXT PRIMARY KEY, created REAL, cwd TEXT, command TEXT,
                state TEXT, owner INTEGER, identity TEXT, pgid INTEGER,
                child_identity TEXT, started REAL, finished REAL, code INTEGER,
                cancel INTEGER DEFAULT 0)""")
            db.execute("INSERT INTO jobs (id,state,code) VALUES ('old','done',0)")
        with self.queue.database() as db:
            job = db.execute("SELECT * FROM jobs WHERE id='old'").fetchone()
            self.assertEqual(job["code"], 0)
            self.assertIsNone(job["cancel_reason"])
            self.assertIsNone(job["uid"])
        with self.queue.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)

    def test_reaping_worker_preserves_original_cancel_request(self):
        with self.queue.database() as db:
            db.execute("""INSERT INTO jobs (id,state,owner,identity,cancel,cancel_reason,cancel_pid)
                VALUES ('dying','running',424242,'old',1,'cancel verb by pid=123',123)""")
            with mock.patch.object(self.queue, "identity", return_value=None):
                self.queue.reap(db)
            job = db.execute("SELECT * FROM jobs WHERE id='dying'").fetchone()
            self.assertEqual(job["state"], "lost")
            self.assertEqual(job["code"], 125)
            self.assertEqual(job["cancel_reason"], "cancel verb by pid=123")
            self.assertEqual(job["cancel_pid"], 123)
            self.assertIn("disappeared", job["recovery_reason"])

    def test_notices_only_change_or_heartbeat_and_first_cancel_reason_wins(self):
        queue = self.queue
        with queue.database() as db:
            db.execute("""INSERT INTO jobs (id,created,cwd,command,state,owner,identity)
                VALUES ('waiting',?,?,'["unused"]','queued',?,?)""",
                       (time.time(), str(queue.ROOT), os.getpid(), queue.identity(os.getpid())))
        ticks = iter((0.25, 30.5, 31))
        clock = [0]
        def advance(_):
            clock[0] = next(ticks)
            if clock[0] == 31:
                with queue.database() as db:
                    queue.request_cancel(db, "waiting", "first cancel", 123)
                    queue.request_cancel(db, "waiting", "second cancel", 456)
        stderr = io.StringIO()
        config = {"slots": 1, "reserve_gib": 6, "headroom_gib": 4, "idle_gib": 10}
        with mock.patch.object(queue, "settings", return_value=config), \
             mock.patch.object(queue, "available_gib", return_value=2.25), \
             mock.patch.object(queue, "watch_signals"), \
             mock.patch.object(queue, "pending_signal", return_value=None), \
             mock.patch.object(queue.time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(queue.time, "sleep", side_effect=advance), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(queue.work("waiting"), 130)
        output = stderr.getvalue()
        self.assertEqual(output.count("place 1 of 1 queued"), 2)
        self.assertIn("blocked by: memory", output)
        self.assertIn("memory 2.2 GiB free, 10.0 GiB needed", output)
        self.assertIn("cancelled (exit 130): first cancel", output)
        with queue.database() as db:
            job = db.execute("SELECT * FROM jobs WHERE id='waiting'").fetchone()
            self.assertEqual(job["cancel_pid"], 123)
            self.assertEqual(job["code"], 130)


class WiringTests(unittest.TestCase):
    def test_bun_dispatch_classification(self):
        loader = importlib.machinery.SourceFileLoader("queue_classifier", str(QUEUE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        # regression: REV-4714 run from inside revnu2, its selfQueued list reclassified `run check`
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path(directory, "package.json").write_text("{}")
            (Path(directory) / "tests").mkdir()
            for args in (["run", "check"], ["run", "--silent", "typecheck:scripts"],
                         ["--cwd", "/project", "run", "build"], ["run", "--filter", "*", "test"],
                         ["run", "knip"], ["knip"],
                         ["test"], ["test", "--timeout", "5000"],
                         ["test", "tests"],
                         ["test", "a.test.ts", "b.test.ts", "c.test.ts", "d.test.ts", "e.test.ts"],
                         ["x", "tsc", "-b"], ["x", "next", "build"], ["x", "jscpd", "apps/web"],
                         ["x", "knip"], ["x", "biome", "check", "."], ["x", "playwright", "test"],
                         ["check"], ["build"], ["install"], ["install", "--frozen-lockfile"], ["run", "tsc", "--noEmit"],
                         ["node_modules/typescript7/bin/tsc", "--noEmit"], ["scripts/tsc-first-cause.ts"],
                         ["specs/paced-email/check.ts"]):
                with self.subTest(args=args):
                    self.assertTrue(module.heavy_bun(args))
            for args in (["--version"], ["run", "dev"], ["run", "lint"],
                         ["scripts/small.ts"], ["test", "unit.test.ts"],
                         ["test", "a.test.ts", "b.test.ts", "c.test.ts", "d.test.ts"],
                         ["test", "-t", "one test"], ["test", "tests", "-t", "one test"],
                         ["x", "next", "dev"], ["x", "next", "start", "--port", "3900"],
                         ["x", "biome", "check", "one.ts"], ["x", "biome", "format", "--write", "."],
                         ["run", "check", "--help"],
                         # regression: REV-6979 a 50 ms `--table` print waited minutes behind full checks
                         ["specs/wake-fire/check.ts", "--table"], ["specs/paced-email/check.ts", "--guarantees"]):
                with self.subTest(args=args):
                    self.assertFalse(module.heavy_bun(args))

    def test_boat_overflow_classification_and_repo_detection(self):
        loader = importlib.machinery.SourceFileLoader("queue_boat", str(QUEUE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "scripts").mkdir()
            (root / "scripts/boat.ts").write_text("// boat\n")
            fake_home = root / "home"
            (fake_home / ".ascii/bin").mkdir(parents=True)
            (fake_home / ".ascii/bin/boat").write_text("#!/bin/sh\n")
            with mock.patch.object(module.shutil, "which", return_value=None):
                self.assertIsNone(module.boat_repo_root(root, {}, home=fake_home))
                self.assertEqual(module.boat_repo_root(root, {"BOAT_API_KEY": "secret"}, home=fake_home), root)
                (root / ".env.local").write_text("BOAT_API_KEY=from-file\n")
                self.assertEqual(module.boat_repo_root(root, {}, home=fake_home), root)
                self.assertIsNone(module.boat_repo_root(root / "scripts", {}, home=fake_home))
            for action, raw, expected in (
                ("bun", ["test"], ["bun", "test"]),
                ("bun", ["--no-env-file", "test", f"{root}/tests/a.test.ts"], ["bun", "--no-env-file", "test", "tests/a.test.ts"]),
                ("bun", ["x", "tsc", "--noEmit", "-p", "apps/web"], ["bun", "x", "tsc", "--noEmit", "-p", "apps/web"]),
                ("bun", ["x", "jscpd", "apps/web"], ["bun", "x", "jscpd", "apps/web"]),
                ("bun", ["x", "biome", "check", "."], ["bun", "x", "biome", "check", "."]),
                ("bun", ["run", "typecheck:tests"], ["bun", "run", "typecheck:tests"]),
                ("bun", ["run", "knip"], ["bun", "run", "knip"]),
                ("bun", ["specs/wake-fire/check.ts"], ["bun", "specs/wake-fire/check.ts"]),
                ("npx", ["tsc", "--noEmit"], ["npx", "tsc", "--noEmit"]),
                ("npx", ["jscpd", "apps/web"], ["npx", "jscpd", "apps/web"]),
            ):
                with self.subTest(action=action, raw=raw):
                    self.assertEqual(module.boat_safe_command(action, raw, root), expected)
            for action, raw in (
                ("bun", ["x", "next", "build"]),
                ("bun", ["run", "build"]),
                ("bun", ["x", "tsc", "-b"]),
                ("bun", ["x", "jscpd", "-o", "report", "apps/web"]),
                ("bun", ["x", "biome", "check", "--write", "."]),
                ("bun", ["test", "-u"]),
                ("bun", ["--cwd", str(root), "test"]),
                ("bun", ["test", "/tmp/outside.test.ts"]),
                ("npx", ["next", "build"]),
                ("npx", ["tsc", "-b"]),
            ):
                with self.subTest(local_only=(action, raw)):
                    self.assertIsNone(module.boat_safe_command(action, raw, root))

    def test_self_queued_scripts_bypass_the_launcher(self):
        loader = importlib.machinery.SourceFileLoader("queue_self", str(QUEUE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sub").mkdir()
            (root / "package.json").write_text(json.dumps(
                {"heavyCheck": {"selfQueued": ["check", "scripts/check.ts"]}}))
            with chdir(root / "sub"):
                self.assertFalse(module.heavy_bun(["run", "check", "--only", "nosuch"]))
                self.assertFalse(module.heavy_bun(["run", "check", "--bogus"]))
                self.assertTrue(module.heavy_bun(["run", "typecheck"]))
                # regression: REV-2858 bare `bun test:loaded` queued though the project listed it
                self.assertFalse(module.heavy_bun(["check", "--fast"]))
                self.assertTrue(module.heavy_bun(["typecheck"]))
            # `bun run check` runs `bun scripts/check.ts`; its --fast mode must not queue.
            with chdir(root):
                self.assertFalse(module.heavy_bun(["--no-env-file", "scripts/check.ts", "--fast"]))
                self.assertFalse(module.heavy_bun([str(root / "scripts/check.ts")]))
                self.assertTrue(module.heavy_bun(["other/check.ts"]))
            with chdir(root / "sub"):
                self.assertFalse(module.heavy_bun(["../scripts/check.ts"]))
                self.assertTrue(module.heavy_bun(["scripts/check.ts"]))
            other = root / "other"
            other.mkdir()
            (other / "package.json").write_text("{}")
            with chdir(other):
                self.assertTrue(module.heavy_bun(["run", "check"]))
                self.assertFalse(module.heavy_bun(["--cwd", str(root), "run", "check"]))
            (other / "package.json").write_text("not json")
            with chdir(other):
                self.assertTrue(module.heavy_bun(["run", "check"]))

    def test_wiring_preserves_commands_and_is_idempotent(self):
        loader = importlib.machinery.SourceFileLoader("wire", str(QUEUE.with_name("wire-heavy-checks")))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        wire = importlib.util.module_from_spec(spec)
        loader.exec_module(wire)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = {"check": "echo first && echo second", "typecheck": "echo typed", "lint": "echo lint"}
            original = json.dumps({"scripts": scripts}, indent=2) + "\n"
            (root / "package.json").write_text(original)
            with contextlib.redirect_stdout(io.StringIO()):
                wire.wire(root)
            self.assertEqual((root / "package.json").read_text(), original)
            with contextlib.redirect_stdout(io.StringIO()):
                wire.wire(root, True)
            first = (root / "package.json").read_text()
            with contextlib.redirect_stdout(io.StringIO()):
                wire.wire(root, True)
            self.assertEqual((root / "package.json").read_text(), first)
            wired = json.loads(first)["scripts"]
            self.assertEqual(wired["heavy:raw:check"], scripts["check"])
            self.assertEqual(wired["lint"], scripts["lint"])


if __name__ == "__main__":
    unittest.main()
