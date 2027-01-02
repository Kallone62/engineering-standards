import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workers

LIMITS = {"first_step_seconds": 3, "silent_seconds": 3, "idle_seconds": 60,
          "rest_seconds": 900, "longest_rest_seconds": 3600}
FAKE = r'''
import json, pathlib, subprocess, sys, time
def say(**event): print(json.dumps(event), flush=True)
mode = sys.argv[1]
if mode == "silent": time.sleep(60)
if mode == "child":
    child = "import time,pathlib; time.sleep(4); pathlib.Path(r'%s').write_text('x')" % sys.argv[2]
    subprocess.Popen([sys.executable, "-c", child]); time.sleep(60)
say(type="step_start", part={})
if mode == "limit":
    say(type="error", error={"message": "HTTP 429"}); sys.exit(0)
say(type="tool_use", part={})
if mode == "half":
    pathlib.Path("yarim.txt").write_text("x"); say(type="error", error={"message": "koptu"}); sys.exit(1)
if mode == "stall": time.sleep(60)
if mode == "endless":  # Ends by itself after all, so a limit that no longer works fails a test instead of hanging it.
    for _ in range(100): say(type="tool_use", part={}); time.sleep(.1)
if mode == "flood":
    end = time.monotonic() + 8
    while time.monotonic() < end: say(type="tool_use", part={})
if mode == "slow":  # Works far longer than the silence limit, but never falls silent.
    for _ in range(int(sys.argv[2])): say(type="tool_use", part={}); time.sleep(.5)
if mode == "once":  # Changes a file at the start and only talks afterwards.
    pathlib.Path("is.txt").write_text("x")
    for _ in range(100): say(type="tool_use", part={}); time.sleep(.1)
if mode in ("late", "noisy"):  # Says that it is done and takes its time to exit.
    time.sleep(1); say(type="step_finish", part={"reason": "stop"})
    if mode == "late": time.sleep(1.5); print("kapaniyor", flush=True); time.sleep(1); sys.exit(0)
    end = time.monotonic() + 10
    while time.monotonic() < end: print("gurultu", flush=True); time.sleep(.001)
if mode in ("done_again", "done_and_talk"):  # Says over and over that it is done, and changes nothing.
    for _ in range(100):
        say(type="step_finish", part={"reason": "stop"}); time.sleep(.1)
        if mode == "done_and_talk": say(type="tool_use", part={})
if mode == "done_and_work":  # Says over and over that it is done and still changes a file each time.
    for n in range(12): pathlib.Path("is.txt").write_text(str(n)); say(type="step_finish", part={"reason": "stop"}); time.sleep(.5)
    sys.exit(0)
if mode == "writer":  # Changes one file again and again, deep in the copy, and talks in between.
    deep = pathlib.Path("a/b"); deep.mkdir(parents=True)
    for n in range(12):
        if n % 3 == 0: (deep / "is.txt").write_text(str(n))
        say(type="tool_use", part={}); time.sleep(.5)
if mode == "slow_then_stall":
    for _ in range(8): say(type="tool_use", part={}); time.sleep(.5)
    time.sleep(60)
if mode == "unfinished": sys.exit(0)
if mode == "good": pathlib.Path("yeni dosya.txt").write_text("tamam")
say(type="text", part={"text": "bitti"})
say(type="step_finish", part={"reason": "stop"})
'''


class LastChange(unittest.TestCase):
    OLD = 1_000_000_000

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.tree = self.base / "kopya"
        (self.tree / "a").mkdir(parents=True)
        (self.tree / "a" / "is.txt").write_text("x")
        self.age()

    def age(self):
        for path in (self.tree / "a" / "is.txt", self.tree / "a", self.tree):
            if path.exists():
                os.utime(path, (self.OLD, self.OLD))

    def test_a_removed_file_is_a_change(self):
        self.assertEqual(workers.last_change(self.tree), self.OLD)
        (self.tree / "a" / "is.txt").unlink()
        self.assertGreater(workers.last_change(self.tree), self.OLD)

    def test_a_file_that_vanishes_while_it_is_read_is_passed_over(self):
        real = os.lstat

        def lstat(path, **options):
            if str(path).endswith("is.txt"):
                raise FileNotFoundError(path)
            return real(path, **options)

        with mock.patch.object(workers.os, "lstat", lstat):
            self.assertEqual(workers.last_change(self.tree), self.OLD)

    def test_a_change_beyond_the_usual_length_of_a_windows_path_is_seen(self):
        deep = self.tree / "a" / ("k" * 120) / ("m" * 120)
        os.makedirs(workers.long_path(deep))
        # The folder's own cleanup cannot remove a long name where Windows has long paths switched off.
        self.addCleanup(shutil.rmtree, workers.long_path(deep.parent))
        os.utime(workers.long_path(deep.parent), (self.OLD, self.OLD))
        with open(workers.long_path(deep / "uzun.txt"), "w") as handle:
            handle.write("x")
        os.utime(workers.long_path(deep), (self.OLD, self.OLD))
        self.age()
        with mock.patch.object(workers.os, "walk", side_effect=os.walk) as walk:
            self.assertGreater(workers.last_change(self.tree), self.OLD)
        # Some computers open long names without this form too, so the result alone would not show that it is used.
        walk.assert_called_once_with(workers.long_path(self.tree))

    def test_nothing_behind_a_link_counts_and_a_loop_ends(self):
        outside = self.base / "disari"
        outside.mkdir()
        for name, target in (("bag", outside), ("dongu", self.tree)):
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(target), str(self.tree / name))
            else:
                os.symlink(target, self.tree / name)
        before = workers.last_change(self.tree)
        later = time.time() + 2
        (outside / "yeni.txt").write_text("x")
        os.utime(outside / "yeni.txt", (later, later))
        self.assertEqual(workers.last_change(self.tree), before)

    def test_a_relative_path_is_read_and_a_missing_one_is_unknown(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        self.assertEqual(workers.last_change("kopya"), self.OLD)
        self.assertIsNone(workers.last_change("yok"))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_a_network_folder_keeps_its_name(self):
        for path, full in ((r"\\sunucu\pay\is", r"\\?\UNC\sunucu\pay\is"), (r"C:\is", r"\\?\C:\is"), (r"\\?\C:\is", r"\\?\C:\is")):
            self.assertEqual(workers.long_path(path), full)


class Lanes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root, self.repo, self.fake = base / "root", base / "proje", base / "fake.py"
        self.root.mkdir()
        self.repo.mkdir()
        self.fake.write_text(FAKE, encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.email", "a@example.invalid")
        self.git("config", "user.name", "a")
        (self.repo / "kod.txt").write_text("eski")
        self.git("add", ".")
        self.git("commit", "-qm", "ilk")
        self.extra = str(base / "cocuk.txt")
        self.calls = []
        patch = mock.patch.object(workers, "launch", self.launch)
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout

    def launch(self, lane, prompt, scratch):
        self.calls.append(lane["id"])
        return [sys.executable, str(self.fake), lane["model"], self.extra], dict(os.environ)

    def run_task(self, *modes, skip=(), limits=LIMITS, step=workers.work):
        lanes = [{"id": "%d-%s" % (n, mode), "adapter": "fcc", "model": mode} for n, mode in enumerate(modes)]
        return workers.start(self.root, self.repo, "Görev", skip, limits, lanes, step=step)

    def attempt(self, mode, limits=LIMITS, **options):
        return workers.attempt([sys.executable, str(self.fake), mode, self.extra], dict(os.environ), self.repo,
                               self.root / "deneme.log", limits, **options)

    def assert_project_untouched(self):
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.repo / "kod.txt").read_text(), "eski")

    def test_closed_lane_moves_on_and_result_is_isolated(self):
        result = self.run_task("limit", "good", "good")
        self.assertEqual((result["status"], result["lane"], result["changed"]),
                         ("review", "1-good", ["yeni dosya.txt"]))
        self.assertEqual((Path(result["worktree"]) / "yeni dosya.txt").read_text(), "tamam")
        self.assertEqual(self.calls, ["0-limit", "1-good"])
        self.assert_project_untouched()

    def test_a_name_longer_than_windows_allows_reaches_the_worker(self):
        name = "/".join(("k" * 120, "m" * 120 + ".txt"))
        long = lambda folder: Path(("\\\\?\\" if os.name == "nt" else "") + str(Path(folder) / name))
        long(self.repo).parent.mkdir()
        # Removed here because the folder's own cleanup cannot; the copies under root stay behind if a check fails.
        for left in (self.repo / ("k" * 120), self.root):
            self.addCleanup(shutil.rmtree, workers.long_path(left))
        long(self.repo).write_text("uzun")
        self.git("-c", "core.longpaths=true", "add", ".")
        self.git("commit", "-qm", "uzun")
        result = self.run_task("good")
        self.assertEqual(result["status"], "review")
        self.assertEqual(long(result["worktree"]).read_text(), "uzun")
        workers.close(self.root, result["id"])

    def test_silent_lane_is_left_quickly_and_rests(self):
        started = time.monotonic()
        self.run_task("silent", "good")
        self.assertLess(time.monotonic() - started, 12)
        self.calls.clear()
        self.run_task("silent", "good")
        self.assertEqual(self.calls, ["1-good"])

    def test_rested_lane_is_tried_again_and_success_clears_it(self):
        folder = workers.state_dir(self.root)
        workers.rest(folder, "0-good", LIMITS, "x")
        workers.lane_state(folder, lambda state: state["0-good"].update(until=time.time() - 1))
        self.assertEqual(self.run_task("good")["lane"], "0-good")
        self.assertEqual(workers.lane_state(folder), {})

    def test_repeated_failures_rest_longer_up_to_the_limit(self):
        folder, pauses = workers.state_dir(self.root), []
        for _ in range(4):
            workers.rest(folder, "a", LIMITS, "x")
            pauses.append(round((workers.lane_state(folder)["a"]["until"] - time.time()) / 100) * 100)
        self.assertEqual(pauses, [900, 1800, 3600, 3600])

    def test_half_finished_work_is_discarded(self):
        result = self.run_task("half", "good")
        self.assertEqual(result["changed"], ["yeni dosya.txt"])
        self.assertEqual(result["attempts"][0]["outcome"], "closed")
        self.assertFalse((Path(result["worktree"]).parent / "1").exists())
        self.assertEqual(len(self.git("branch", "--list", "worker/*").split("\n")), 2)

    def test_stall_and_unfinished_exit_are_not_success(self):
        result = self.run_task("stall", "unfinished", "good")
        self.assertEqual([row["outcome"] for row in result["attempts"]], ["closed", "closed", "done"])

    def test_a_lane_that_keeps_working_is_not_cut_however_long_it_takes(self):
        class Clock:  # Every real second counts as five minutes.
            monotonic = staticmethod(lambda: time.monotonic() * 300)

            def __getattr__(self, name):
                return getattr(time, name)

        class Lines(workers.queue.Queue):
            def get(self, block=True, timeout=None):
                return super().get(block, timeout / 300)

        shipped = workers.read_lanes(workers.LANES)[0]
        limits = {**shipped, "first_step_seconds": 3000, "silent_seconds": 600}
        self.extra = "16"  # Eight real seconds: 2400 on the clock.
        with mock.patch.object(workers, "time", Clock()), mock.patch.object(workers.queue, "Queue", Lines):
            result = self.run_task("slow", limits=limits)
            alone = self.attempt("slow", limits)  # Without a caller's time there is no limit either.
        self.assertEqual([row["outcome"] for row in result["attempts"]], ["done"])
        self.assertEqual(alone[0], "done")

    def test_a_lane_that_falls_silent_after_long_work_is_still_cut(self):
        result = self.run_task("slow_then_stall", "good")
        self.assertEqual([(row["outcome"], row["message"]) for row in result["attempts"]],
                         [("closed", "Hat ilerlemedi"), ("done", "bitti")])

    def test_the_callers_deadline_cuts_working_lanes_without_resting_them(self):
        result = self.run_task("endless", "good", limits={**LIMITS, "stop_at": time.time() + 3})
        self.assertEqual([row["outcome"] for row in result["attempts"]], ["too_long"])
        self.assertEqual(workers.lane_state(workers.state_dir(self.root)), {})

    def test_the_callers_time_cuts_a_lane_that_never_pauses_and_one_that_is_silent(self):
        for mode in ("flood", "stall"):
            started = time.monotonic()
            with self.subTest(mode=mode):
                self.assertEqual(self.attempt(mode, left=1.0), ("too_long", "Görevi verenin süresi doldu"))
                self.assertLess(time.monotonic() - started, 6)

    def test_a_lane_that_talks_but_changes_nothing_is_closed_and_the_next_one_works(self):
        result = self.run_task("endless", "good", limits={**LIMITS, "idle_seconds": 2})
        self.assertEqual([(row["outcome"], row["message"]) for row in result["attempts"]],
                         [("idle", "Hat konuştu ama 2 saniyedir hiçbir dosyayı değiştirmedi"), ("done", "bitti")])
        self.assertEqual(workers.lane_state(workers.state_dir(self.root)), {})  # The lane itself is not shut.

    def test_a_lane_that_changes_a_file_now_and_then_is_not_closed(self):
        with mock.patch.object(workers, "last_change", side_effect=workers.last_change) as looked:
            result = self.run_task("writer", limits={**LIMITS, "idle_seconds": 3})
        self.assertEqual([row["outcome"] for row in result["attempts"]], ["done"])
        self.assertTrue(1 <= looked.call_count <= 4, looked.call_count)  # Not at every line.

    def test_the_first_step_and_the_silence_have_limits_of_their_own(self):
        for mode, first, silent, said in (("stall", 9, 2, "Hat ilerlemedi"), ("silent", 2, 9, "Hat ilk adımı atmadı")):
            started = time.monotonic()
            with self.subTest(mode=mode):
                self.assertEqual(self.attempt(mode, {**LIMITS, "first_step_seconds": first, "silent_seconds": silent}),
                                 ("closed", said))
                self.assertLess(time.monotonic() - started, 7)

    def test_idle_time_counts_from_the_last_change_and_needs_no_new_line(self):
        for mode, idle in (("once", 4), ("stall", 2)):
            started = time.monotonic()
            with self.subTest(mode=mode):
                self.assertEqual(self.attempt(mode, {**LIMITS, "silent_seconds": 9, "idle_seconds": idle})[0], "idle")
                self.assertLess(time.monotonic() - started, 7)

    def test_a_file_dated_in_the_future_does_not_keep_a_talking_lane_open(self):
        later = time.time() + 365 * 86400
        for path in (self.repo / "kod.txt", self.repo):
            os.utime(path, (later, later))
        self.assertEqual(self.attempt("endless", {**LIMITS, "idle_seconds": 2})[0], "idle")

    def test_a_lane_that_said_it_is_done_keeps_its_work_until_it_exits(self):
        self.assertEqual(self.attempt("late", {**LIMITS, "idle_seconds": 2})[0], "done")
        self.assertEqual(self.attempt("late", left=2)[0], "done")
        started = time.monotonic()
        self.assertEqual(self.attempt("noisy", left=2), ("closed", "Hat ilerlemedi"))  # It never exits.
        self.assertLess(time.monotonic() - started, 8)

    def test_a_changed_file_is_progress_even_after_it_said_it_is_done(self):
        self.assertEqual(self.attempt("done_and_work")[0], "done")
        self.assertEqual(self.attempt("done_and_work", left=1), ("closed", "Hat ilerlemedi"))  # Not past the caller's time.

    def test_a_copy_that_cannot_be_read_does_not_cost_the_lane_its_work(self):
        self.extra, started = "8", time.monotonic()
        with mock.patch.object(workers, "last_change", side_effect=lambda tree: None) as looked:
            self.assertEqual(self.attempt("slow", {**LIMITS, "idle_seconds": 1})[0], "done")
        self.assertGreater(looked.call_count, 1)
        self.assertLessEqual(looked.call_count, time.monotonic() - started)  # Once in `idle_seconds`, not at every line.

    def test_one_failed_look_does_not_end_the_watch(self):
        real, looks = workers.last_change, []

        def fails_once(tree):
            looks.append(tree)
            return None if len(looks) == 1 else real(tree)

        with mock.patch.object(workers, "last_change", fails_once):
            self.assertEqual(self.attempt("endless", {**LIMITS, "idle_seconds": 2})[0], "idle")
        self.assertEqual(len(looks), 2)

    def test_saying_again_that_it_is_done_is_not_progress(self):
        for mode, idle, outcome in (("done_again", 60, "closed"), ("done_and_talk", 2, "idle")):
            started = time.monotonic()
            with self.subTest(mode=mode):
                self.assertEqual(self.attempt(mode, {**LIMITS, "idle_seconds": idle})[0], outcome)
                self.assertLess(time.monotonic() - started, 7)

    def test_a_lane_that_only_talked_does_not_get_the_same_task_again(self):
        with mock.patch.object(workers, "pause_until", side_effect=AssertionError("Bekledi")):
            result = self.run_task("endless", limits={**LIMITS, "idle_seconds": 2}, step=workers.work_until_open)
        self.assertEqual((result["status"], len(result["attempts"])), ("stuck", 1))
        path = workers.state_dir(self.root) / result["id"] / "run.json"
        workers.life.save(path, {**result, "status": "waiting"})
        lanes = [{"id": "0-endless", "adapter": "fcc", "model": "good"}]
        self.assertEqual(workers.resume(self.root, LIMITS, lanes, step=workers.work)[0]["status"], "stuck")

    def test_a_lane_cut_only_by_time_is_tried_again_on_resume(self):
        result = self.run_task("limit")
        path = workers.state_dir(self.root) / result["id"] / "run.json"
        lanes = [{"id": name, "adapter": "fcc", "model": "good"} for name in ("reddeden", "yavas")]
        result["attempts"] = [{**result["attempts"][0], "lane": "reddeden", "outcome": "denied"},
                              {**result["attempts"][0], "lane": "yavas", "outcome": "too_long"}]
        workers.life.save(path, result)
        resumed = workers.resume(self.root, LIMITS, lanes)[0]
        self.assertEqual((resumed["status"], resumed["lane"]), ("review", "yavas"))

    def test_stuck_task_returns_to_the_caller_instead_of_repeating(self):
        with mock.patch.object(workers, "pause_until", side_effect=AssertionError("Bekledi")):
            result = self.run_task("endless", limits={**LIMITS, "stop_at": time.time() + 3}, step=workers.work_until_open)
        self.assertEqual((result["status"], len(result["attempts"])), ("stuck", 1))
        lanes = [{"id": "0-endless", "adapter": "fcc", "model": "good"}]
        self.assertEqual(workers.resume(self.root, LIMITS, lanes), [])

    def test_only_a_markdown_task_inside_the_project_is_sent(self):
        for name in ("gorev.md", ".env"):
            (self.repo / name).write_text("Görev", encoding="utf-8")
        outside = self.repo.parent / "disari.md"
        outside.write_text("gizli", encoding="utf-8")
        self.assertEqual(workers.read_task(self.repo / "gorev.md", self.repo), "Görev")
        for path in (outside, self.repo / ".env", self.repo / ".." / "disari.md"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                workers.read_task(path, self.repo)

    def test_stopping_a_lane_stops_its_child_processes(self):
        self.run_task("child", "good")
        time.sleep(3)
        self.assertFalse(Path(self.extra).exists())

    def test_no_open_lane_waits_and_resume_continues(self):
        result = self.run_task("limit")
        self.assertEqual(result["status"], "waiting")
        self.assertGreater(result["retry_at"], time.time())
        lanes = [{"id": "yeni", "adapter": "fcc", "model": "good"}]
        self.assertEqual(workers.resume(self.root, LIMITS, lanes)[0]["status"], "review")
        self.assertEqual(workers.resume(self.root, LIMITS, lanes), [])

    def test_closed_lanes_are_waited_out_without_a_caller(self):
        def pause(moment):  # While the controller sleeps, the lane's rest ends and it opens.
            self.assertGreater(moment - time.time(), 800)
            self.fake.write_text(FAKE.replace('mode = sys.argv[1]', 'mode = "good"'), encoding="utf-8")
            workers.lane_state(workers.state_dir(self.root), lambda state: state["0-limit"].update(until=0))

        with mock.patch.object(workers, "pause_until", pause):
            result = self.run_task("limit", step=workers.work_until_open)
        self.assertEqual([row["outcome"] for row in result["attempts"]], ["closed", "done"])

    def test_shutdown_leftover_is_replaced_on_resume(self):
        result = self.run_task("good")
        path = Path(result["worktree"]).parent / "run.json"
        result["status"] = "running"
        result["attempts"][0]["outcome"] = "running"
        workers.life.save(path, result)
        lanes = [{"id": "a", "adapter": "fcc", "model": "good"}]
        resumed = workers.resume(self.root, LIMITS, lanes)[0]
        self.assertEqual([row["outcome"] for row in resumed["attempts"]], ["interrupted", "done"])
        self.assertFalse(Path(result["worktree"]).exists())

    def test_active_task_is_not_resumed_twice(self):
        result = self.run_task("limit")
        folder = workers.state_dir(self.root)
        with workers.assurance.file_lock(folder / result["id"] / "run.lock"):
            self.assertEqual(workers.resume(self.root, LIMITS, [{"id": "a", "adapter": "fcc", "model": "good"}]), [])

    def test_skip_and_no_change_result(self):
        result = self.run_task("good", "idle", skip=["0-good"])
        self.assertEqual((result["status"], result["lane"]), ("no_changes", "1-idle"))
        with self.assertRaises(ValueError):
            self.run_task("good", skip=["yok"])

    def test_close_removes_only_worker_files(self):
        result = self.run_task("good")
        workers.close(self.root, result["id"])
        self.assertFalse(Path(result["worktree"]).exists())
        self.assertEqual(self.git("branch", "--list", "worker/*"), "")
        self.assert_project_untouched()
        with self.assertRaises(ValueError):
            workers.close(self.root, "../proje")

    def test_uncommitted_project_and_bad_task_are_refused(self):
        with self.assertRaises(ValueError):
            workers.start(self.root, self.repo, "x" * workers.TASK_LIMIT, [], LIMITS, [])
        (self.repo / "kod.txt").write_text("yeni")
        with self.assertRaises(ValueError):
            self.run_task("good")
        self.assertEqual(self.calls, [])

    def test_the_running_model_gets_only_its_own_note(self):
        sent = []
        real = self.launch

        def launch(lane, prompt, scratch):
            sent.append(prompt)
            return real(lane, prompt, scratch)

        lanes = [{"id": "a", "adapter": "fcc", "model": "limit", "not": "Birinci modele."},
                 {"id": "b", "adapter": "fcc", "model": "good", "not": "İkinci modele."}]
        with mock.patch.object(workers, "launch", launch):
            record = workers.start(self.root, self.repo, "Görev", (), LIMITS, lanes, step=workers.work)
        self.assertEqual((record["status"], record["lane"], len(sent)), ("review", "b", 2))
        for text, own, other in zip(sent, ("Birinci", "İkinci"), ("İkinci", "Birinci")):
            self.assertTrue(text.endswith("Görev\n\n" + own + " modele."))
            self.assertNotIn(other, text)
        self.assertEqual(record["task"], "Görev")  # The note never becomes part of the job itself.


class Configuration(unittest.TestCase):
    def read(self, *lanes, limits=LIMITS):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lanes.json"
            path.write_text(json.dumps({"limits": limits, "lanes": list(lanes)}), encoding="utf-8")
            return workers.read_lanes(path)

    def test_a_lane_file_from_an_older_version_still_loads(self):
        lane = {"id": "a", "adapter": "zen", "model": "opencode/x-free"}
        old = {name: value for name, value in LIMITS.items() if name != "idle_seconds"}
        self.assertEqual(self.read(lane, limits={**old, "total_seconds": 1800})[0], {**old, "idle_seconds": 1800})
        self.assertEqual(workers.read_lanes(workers.LANES)[0]["idle_seconds"], 1800)
        for broken in ({**LIMITS, "idle_seconds": 0}, {"idle_seconds": 5}, None):
            with self.subTest(limits=broken), self.assertRaises(ValueError):
                self.read(lane, limits=broken)

    def test_shipped_order(self):
        _, lanes = workers.read_lanes(workers.LANES)
        adapters = [lane["adapter"] for lane in lanes]
        self.assertEqual(adapters, sorted(adapters, key=["fcc", "zen", "antigravity"].index))

    def test_paid_model_is_refused(self):
        for adapter, model in (("zen", "opencode/deepseek-v4.1-flash"), ("fcc", "open_router/z-ai/glm-5.3"),
                               ("fcc", "opencode_zen/x"), ("codex", "sol")):
            with self.subTest(model=model), self.assertRaises(ValueError):
                self.read({"id": "a", "adapter": adapter, "model": model})

    def test_zen_key_from_fcc_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            environment = {key: value for key, value in os.environ.items() if key != workers.ZEN_KEY}
            for text in (json.dumps(json.dumps(["anahtar"])), '["anahtar"]', "anahtar", '"anahtar"'):
                path.write_text("BASKA=1\n" + workers.ZEN_KEY + "=" + text + "\n", encoding="utf-8")
                with self.subTest(text=text), mock.patch.object(workers, "FCC_ENV", path), \
                        mock.patch.dict(os.environ, environment, clear=True):
                    self.assertEqual(workers.zen_key(), "anahtar")

    def test_commands_keep_limits_and_drop_the_goal_identity(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(workers, "executable", lambda name, *_: name), \
                mock.patch.object(workers, "check_opencode_limits"), mock.patch.object(workers, "ensure_fcc"), \
                mock.patch.dict(os.environ, {workers.goal.ENV: "x", workers.ZEN_KEY: "gizli"}):
            for lane in workers.read_lanes(workers.LANES)[1]:
                argv, env = workers.launch(lane, "Görev", Path(folder))
                self.assertNotIn(workers.goal.ENV, env)
                self.assertNotIn("gizli", argv)
                self.assertFalse({"--auto", "--dangerously-skip-permissions"} & set(argv))
                if lane["adapter"] == "antigravity":
                    settings = json.loads(Path(argv[argv.index("--settings") + 1]).read_text(encoding="utf-8"))
                    self.assertIn("command(*)", settings["permissions"]["deny"])
                    self.assertIn("--sandbox", argv)
                if lane["adapter"] == "zen":
                    self.assertIn("--standalone", argv)

    def test_missing_or_loosened_opencode_limits_stop_the_lane(self):
        rules = [{"action": action, "resource": resource, "effect": "deny"}
                 for action, resource in sorted(workers.OPENCODE_DENIED)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "opencode.jsonc"
            with mock.patch.object(workers, "OPENCODE_CONFIG", path):
                with self.assertRaises(ValueError):
                    workers.check_opencode_limits()
                path.write_text("// not\n" + json.dumps({"permissions": rules}), encoding="utf-8")
                workers.check_opencode_limits()
                for changed in (rules[1:], [*rules, {"action": "shell", "resource": "*", "effect": "allow"}]):
                    path.write_text(json.dumps({"permissions": changed}), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        workers.check_opencode_limits()

    def test_gateway_starts_only_when_closed_and_only_for_this_computer(self):
        server = mock.Mock(**{"poll.return_value": None})
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(workers, "executable", lambda name, *_: name), \
                mock.patch.object(workers.subprocess, "Popen", return_value=server) as popen, \
                mock.patch.object(workers, "stop_tree") as stop:
            with mock.patch.object(workers, "fcc_ready", return_value=True):
                workers.ensure_fcc(Path(folder), {})
            popen.assert_not_called()
            with mock.patch.object(workers, "fcc_ready", side_effect=[False, True]):
                workers.ensure_fcc(Path(folder), {"HOST": "0.0.0.0"})
            self.assertEqual(popen.call_args.kwargs["env"]["HOST"], "127.0.0.1")
            stop.assert_not_called()
            server.poll.return_value = 1
            with mock.patch.object(workers, "fcc_ready", return_value=False), self.assertRaises(ValueError):
                workers.ensure_fcc(Path(folder), {})
            stop.assert_called_once()

    def test_events(self):
        cases = ((b"metin", None), (json.dumps({"type": "step_start"}), None),
                 (json.dumps({"event": "step_update", "step_update": {"step_type": "user_input"}}), None),
                 (json.dumps({"event": "step_update", "step_update": {"step_type": "tool"}}), "progress"),
                 (json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ok"}}), "done"),
                 (json.dumps({"event": "result", "result": {"status": "SUCCESS", "denied_actions": [1]}}), "denied"),
                 (json.dumps({"event": "result", "result": {"status": "ERROR"}}), "error"))
        for line, expected in cases:
            with self.subTest(line=line):
                self.assertEqual(workers.read_event(line)[0], expected)


if __name__ == "__main__":
    unittest.main()
