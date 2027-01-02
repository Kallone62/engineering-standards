"""The research session: its own folder, a checked map, and the subscription limits every session obeys."""
from contextlib import chdir
from email.message import Message
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import tracemalloc
import unittest
from unittest.mock import patch
from urllib.request import AbstractHTTPHandler, HTTPSHandler, ProxyHandler
from urllib.response import addinfourl
import zipfile

import clean_session
import lifecycle as life
from lifecycle.review_evidence import capture
import project_research as research
from project_inputs import existing_files, verify_existing
from project_plan import MAP, QUEUE, SOURCES, sha_file
from project_workers import capture_tree
import review_session
from test_plan_files import DOWNLOADED, MAP as TEXT, PLANNING

CODE = SOURCES + "/kasa/src/toplam.js"


class Desk(unittest.TestCase):
    """A project and research sessions whose work is made up."""

    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.git("init", "-q")
        self.write("karar.md", "Kasa tutsun.\n")
        self.write("urun.py", "x = 1\n")
        self.write(QUEUE, json.dumps({"kararlar": [{"path": "karar.md", "sha256": sha_file(self.repo / "karar.md"), "source": None}]}))
        self.state = {key: value for key, value in PLANNING.items() if key != "harita"}
        self.stored, self.prompts, self.limits, self.agents, self.systems = [], [], [], [], []
        self.enterContext(patch.object(research, "note_limit", return_value=False))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text, base=None):
        path = (base or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def work(self, folder, text=TEXT):
        self.assertTrue(folder.name.startswith("engineering-review-"))  # Where usage_limits looks for a refused session.
        self.assertEqual((folder / "karar.md").read_text(encoding="utf-8"), "Kasa tutsun.\n")
        for name, body in DOWNLOADED.items():
            self.write(name, body, folder)
        self.write(MAP, text, folder)

    def gather(self, *steps, paths=None, failed=None):
        """Each step is what one session does in its folder."""
        steps, self.failed = list(steps), [] if failed is None else failed

        def session(agent, executable, system, prompt, folder, timeout, fetch):
            self.assertEqual(executable, agent[0] + ".exe")
            self.agents.append((agent[0], bool(fetch)))
            self.prompts.append(prompt)
            self.systems.append(system)
            self.limits.append(timeout)
            steps.pop(0)(folder)
            return {"not": "kısa not"}
        paths = paths or {name: name + ".exe" for name in (("claude", "codex") if self.state.get("orchestrator") else ("claude",))}
        with patch.object(research, "session", side_effect=session):
            research.gather(self.repo, self.repo, self.state, paths, time.monotonic() + 60,
                            lambda *args: self.stored.append(dict(args[2])), self.failed)
        self.assertLess(max(self.limits), 30.001)  # Half of the minute; the plan needs the rest. A clock that stood still rounds a hair above.
        self.assertEqual(steps, [])

    def nothing_came(self):
        self.assertFalse((self.repo / "proje").exists())
        self.assertNotIn("harita", self.state)


class Research(Desk):
    def test_the_map_and_the_sources_arrive_and_the_product_never_sees_the_code(self):
        self.assertTrue(research.due(self.repo, self.state))
        self.gather(self.work)
        self.assertFalse(research.due(self.repo, self.state))
        self.assertEqual((self.stored[-1]["harita"], self.stored[-1]["harita_notu"]), (PLANNING["harita"], "kısa not"))
        self.assertTrue((self.repo / CODE).is_file())
        self.assertIn(MAP, self.git("status", "--porcelain", "-uall"))
        self.assertNotIn(".kaynaklar", self.git("status", "--porcelain", "-uall"))
        self.assertNotIn(CODE, existing_files(self.repo))  # What ownership is compared with.
        version = life.fingerprint(self.repo)
        package = capture(self.repo, "unborn", version)
        self.assertEqual(package["status"], "complete_with_omissions")  # Without a snapshot nobody knows when they were made.
        self.assertEqual({row["path"] for row in package["changes"]}, {QUEUE, "karar.md", "urun.py", MAP})
        self.write(CODE, "baska\n")
        self.assertEqual(life.fingerprint(self.repo), version)
        self.git("add", "-A")
        self.assertNotIn(".kaynaklar", self.git("ls-files"))

    def test_a_free_model_gets_the_sources_its_job_was_given_and_no_other(self):
        self.gather(self.work)
        given = [SOURCES + "/kasa/[id].js", SOURCES + "/kasa/.env.example", SOURCES + "/depo/" + "k" * 120 + "/" + "m" * 120 + ".js"]
        for name in (*given, SOURCES + "/kasa/i.js"):  # The last is what [id].js would mean as a pattern.
            path = str(self.repo / name)
            path = Path("\\\\?\\" + path if os.name == "nt" else path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        # The folder's own cleanup cannot remove a long name where Windows has long paths switched off.
        deep = str(self.repo / SOURCES / "depo" / ("k" * 120))
        self.addCleanup(shutil.rmtree, "\\\\?\\" + deep if os.name == "nt" else deep)
        names = lambda*wanted: self.git("ls-tree", "-r", "--name-only", "-z", capture_tree(self.repo, wanted)).split("\0")
        for wanted in ([], [CODE], *([name] for name in given)):
            with self.subTest(wanted):
                self.assertEqual([name for name in names(*wanted) if name.startswith(SOURCES)], wanted)
        self.assertEqual(self.git("ls-files"), "")

    def test_research_is_repeated_only_when_the_map_is_no_longer_whole(self):
        self.gather(self.work)
        for off in ({**self.state, "research": False}, {**self.state, "setup": None}):
            self.assertFalse(research.due(self.repo, off))
        for name in (MAP, CODE):
            data = (self.repo / name).read_bytes()
            (self.repo / name).unlink()
            self.assertTrue(research.due(self.repo, self.state))
            (self.repo / name).write_bytes(data)
        self.write(MAP, TEXT + "\n")
        self.assertTrue(research.due(self.repo, self.state))

    def test_a_session_that_wrote_anything_else_is_refused(self):
        def elsewhere(folder):
            self.work(folder)
            self.write("proje/PLAN.md", "plan", folder)
        with self.assertRaisesRegex(ValueError, "dışına yazdı.*proje/PLAN.md.*--no-research"):
            self.gather(elsewhere)
        self.nothing_came()

    def test_the_user_may_work_on_the_project_meanwhile_but_not_change_what_was_researched(self):
        def edit(name):
            def step(folder):
                self.work(folder)
                self.write(name, "yeni\n")
            return step
        with self.assertRaisesRegex(ValueError, "kayıttan farklı: karar.md.*eski hâline.*run çalıştır.*bitince revise"):
            self.gather(edit("karar.md"))
        self.nothing_came()
        with self.assertRaisesRegex(ValueError, "eski hâline"):  # Changed before the session: none is opened.
            self.gather()
        self.write("karar.md", "Kasa tutsun.\n")
        self.gather(edit("urun.py"))
        self.assertIn("harita", self.state)

    def test_whatever_way_it_came_nothing_speaks_to_an_agent_or_opens_the_sources_to_git(self):
        loud = ("AGENTS.md", "agents.override.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md", ".claude/a.json", ".cursor/rules/a.md",
                ".cursorrules", ".github/copilot-instructions.md")

        def step(folder):
            self.work(folder)
            for name in loud:
                self.write(f"{SOURCES}/kasa/{name}", "talimat", folder)
            self.write(SOURCES + "/kasa/.git/config", "[core]", folder)
            self.write(SOURCES + "/.gitignore", "*** x\n!*\n", folder)
        self.gather(step)
        found = {path.relative_to(self.repo / SOURCES / "kasa").as_posix() for path in (self.repo / SOURCES / "kasa").rglob("*") if path.is_file()}
        self.assertEqual(found, {"src/toplam.js", "AGENTS.md.kaynak", "agents.override.md.kaynak", "CLAUDE.md.kaynak", "CLAUDE.local.md.kaynak",
                                 "GEMINI.md.kaynak", ".claude.kaynak/a.json", ".cursor.kaynak/rules/a.md", ".cursorrules.kaynak",
                                 ".github/copilot-instructions.md.kaynak"})
        self.assertNotIn(".kaynaklar", self.git("status", "--porcelain", "-uall"))

    def test_new_sources_take_the_place_of_the_old_whatever_their_letters(self):
        (self.repo / "Proje").mkdir()  # The user's own folder; on Windows it is the same one.
        for name in ("Kasa/src/eski.js", ".gitignore"):
            self.write(f"{SOURCES}/{name}", "eski")
        self.gather(self.work)
        self.assertFalse(research.due(self.repo, self.state))
        found = {path.relative_to(self.repo / SOURCES).as_posix() for path in (self.repo / SOURCES).rglob("*") if path.is_file()}
        self.assertEqual(found, {".gitignore", *(name.removeprefix(SOURCES + "/") for name in DOWNLOADED)})
        self.assertEqual({path.name for path in (self.repo / "proje").iterdir()}, {".kaynaklar", "HARITA.md"})
        tree = capture_tree(self.repo, [CODE])
        self.assertIn(".kaynaklar/kasa/src/toplam.js", self.git("ls-tree", "-r", "--name-only", tree))

    def test_sources_that_cannot_be_brought_in_leave_the_old_ones_whole(self):
        self.gather(self.work)
        (self.repo / MAP).unlink()

        def half(source, target, **options):
            self.write("yarim.js", "x", Path(target))
            raise OSError("disk dolu")
        with patch.object(research.shutil, "copytree", side_effect=half), self.assertRaisesRegex(ValueError, "disk dolu.*kapatıp run çalıştır.*--no-research"):
            self.gather(self.work)
        self.assertTrue((self.repo / CODE).is_file())
        self.assertFalse(list(self.repo.rglob("yarim.js")))
        self.assertTrue(research.due(self.repo, self.state))

    def test_a_folder_held_by_another_program_is_waited_for_and_never_lost(self):
        self.gather(self.work)
        real, tries = os.replace, []

        def held(name, times):
            def replace(source, target):
                if Path(source).name == name and len(tries) < times:
                    tries.append(name)
                    raise PermissionError("klasör açık")
                real(source, target)
            return replace
        for name in (".kaynaklar", ".kaynaklar.yeni"):
            for times, passes in ((2, True), (99, False)):
                (self.repo / MAP).unlink(missing_ok=True)
                self.write(SOURCES + "/kasa/eski.js", "eski")
                tries.clear()
                with self.subTest(name=name, passes=passes), patch.object(research.time, "sleep") as slept, \
                        patch.object(research.os, "replace", side_effect=held(name, times)):
                    if passes:
                        self.gather(self.work)
                    else:
                        with self.assertRaisesRegex(ValueError, "klasör açık.*kapatıp run çalıştır.*--no-research"):
                            self.gather(self.work)
                        self.assertLessEqual(sum(call.args[0] for call in slept.call_args_list), 2)
                    self.assertTrue((self.repo / CODE).is_file())
                    self.assertEqual((self.repo / SOURCES / "kasa/eski.js").exists(), not passes)
                    self.assertEqual([path.name for path in (self.repo / "proje").glob(".kaynaklar*")], [".kaynaklar"])

    def test_what_a_cut_off_run_left_is_cleared_first(self):
        for left in (".kaynaklar.yeni", ".kaynaklar.eski"):
            self.write(f"proje/{left}/artik.js", "x")
        self.gather(self.work)
        self.assertEqual([path.name for path in (self.repo / "proje").glob(".kaynaklar*")], [".kaynaklar"])
        self.assertFalse(list(self.repo.rglob("artik.js")))

    def test_a_map_the_engine_did_not_write_is_kept_aside(self):
        for number, name in enumerate(("HARITA.onceki.md", "HARITA.onceki-2.md"), 1):
            self.write(MAP, f"kullanıcının {number}. haritası")
            before = existing_files(self.repo)
            self.gather(self.work)
            self.assertEqual((self.repo / "proje" / name).read_text(encoding="utf-8"), f"kullanıcının {number}. haritası")
            del before[MAP]
            verify_existing(self.repo, before)
        (self.repo / CODE).unlink()
        self.gather(self.work)  # The engine's own map needs no copy.
        self.assertEqual(len(list((self.repo / "proje").glob("HARITA*"))), 3)

    def test_an_older_name_gives_way_and_a_renamed_folder_is_still_looked_into(self):
        def step(folder):
            self.work(folder)
            for name in (".claude/alt/CLAUDE.md", ".claude.kaynak", "b/.claude/yeni", "b/.claude.kaynak/eski", "b/AGENTS.md", "b/AGENTS.md.kaynak/eski"):
                self.write(f"{SOURCES}/{name}", "x", folder)
        self.gather(step)
        found = {path.relative_to(self.repo / SOURCES).as_posix() for path in (self.repo / SOURCES).rglob("*") if path.is_file()}
        self.assertEqual({name for name in found if "claude" in name or "AGENTS" in name},
                         {".claude.kaynak/alt/CLAUDE.md.kaynak", "b/.claude.kaynak/yeni", "b/AGENTS.md.kaynak"})

    def test_sources_that_cannot_be_cleaned_are_refused_with_the_way_out(self):
        with patch.object(research.os, "replace", side_effect=PermissionError("dosya açık")), \
                self.assertRaisesRegex(ValueError, "dosya açık.*--no-research"):
            self.gather(lambda folder: (self.work(folder), self.write(SOURCES + "/AGENTS.md", "x", folder)))
        self.nothing_came()

    def test_a_folder_named_like_the_ignore_file_does_not_stop_the_engine_from_writing_its_own(self):
        def step(folder):
            self.work(folder)
            self.write(SOURCES + "/.gitignore/a", "x", folder)
        self.gather(step)
        self.assertNotIn(".kaynaklar", self.git("status", "--porcelain", "-uall"))

    def test_a_link_among_the_sources_is_refused_and_not_followed(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (outside / "gizli.txt").write_text("gizli", encoding="utf-8")

        def step(folder):
            self.work(folder)
            link = folder / SOURCES / "disari"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
            else:
                link.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "bağlantı var: disari"):
            self.gather(step)
        self.nothing_came()
        self.assertTrue((outside / "gizli.txt").exists())

    def test_a_wrong_map_is_corrected_once_and_then_the_turn_stops(self):
        wrong = lambda folder: self.work(folder, TEXT.replace("toplam.js:2", "toplam.js:9"))
        self.gather(wrong, self.work)
        self.assertIn("böyle bir satır yok", self.prompts[1])
        self.assertIn("harita", self.state)
        del self.state["harita"]
        (self.repo / MAP).unlink()
        for empty in (wrong, lambda folder: None):
            with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi.*kısa not.*--no-research"):
                self.gather(empty, empty)
            self.assertFalse((self.repo / MAP).exists())
            self.assertNotIn("harita", self.state)

    def test_a_session_cut_off_by_its_limit_is_neither_a_failure_nor_a_half_map(self):
        def cut(folder):
            self.work(folder)
            raise ValueError("Independent Claude session failed")
        with self.assertRaisesRegex(ValueError, "tamamlanmadı"):
            self.gather(cut)
        half = lambda folder: self.work(folder, TEXT[:60])
        with patch.object(research, "note_limit", return_value=True) as noted:
            self.gather(cut)
            self.gather(half)
        self.assertEqual([call.args[1] for call in noted.call_args_list], ["claude", "claude"])
        self.nothing_came()
        self.assertEqual(len(self.stored), 2)  # The time the subscription opens is kept.

    def test_the_session_gets_the_web_one_command_and_one_file_to_write(self):
        folder, calls = self.repo / "masa", []
        folder.mkdir()

        def run(argv, **options):
            calls.append((argv, options["cwd"]))
            return subprocess.CompletedProcess(argv, 0, b'{"structured_output": {"not": ""}}', b"")
        with patch.object(review_session.subprocess, "run", side_effect=run):
            research.session(("claude", "sonnet"), "cli", "yönerge", "istek", folder, 9, "indir")
        (argv, place), = calls
        self.assertEqual((place, argv[argv.index("--model") + 1]), (folder, "sonnet"))
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Write,Edit,Grep,Glob,Bash," + clean_session.WEB_TOOLS)
        rules = argv[argv.index("--allowedTools") + 1:]
        self.assertEqual((rules[:2], rules[3:]), (["WebSearch", "WebFetch"], ["Bash(indir *)"]))
        self.assertTrue(rules[2].startswith("Edit(//") and rules[2].endswith("/masa/proje/HARITA.md)"), rules[2])


def archive(*names, body="x"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as made:
        for name in names:
            made.writestr(name, body)
    return data.getvalue()


class Download(unittest.TestCase):
    """The real command against a made-up web: only the connection and the name lookup are replaced."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "masa"
        self.folder.mkdir()
        self.web, self.asked, self.names = {}, [], {}
        self.enterContext(patch.object(HTTPSHandler, "https_open", self.answer))
        self.enterContext(patch.object(research.socket, "getaddrinfo",
                                       side_effect=lambda host, port, **_: [(0, 0, 0, "", (self.names.get(host, "93.184.216.34"), port))]))
        self.said = self.enterContext(patch("builtins.print"))

    def test_a_connection_goes_only_to_an_address_checked_just_now(self):
        with patch.object(research.socket, "create_connection", return_value="hat") as made:
            self.assertEqual(research.reach(("ornek.org", 443), 60, None), "hat")
        made.assert_called_once_with(("93.184.216.34", 443), 60, None)
        self.names["ornek.org"] = "127.0.0.1"  # The name was pointed elsewhere after the address was first checked.
        with patch.object(research.socket, "create_connection") as made, \
                self.assertRaisesRegex(ValueError, "yerel ağ adresi indirilmez: ornek.org"):
            research.reach(("ornek.org", 443))
        made.assert_not_called()

        class Link:
            def __init__(self, host):
                self.host = host
        with patch.object(AbstractHTTPHandler, "do_open", side_effect=lambda factory, request: factory("ornek.org")):
            self.assertIs(research.Pinned().do_open(Link, None)._create_connection, research.reach)
        with patch.object(research, "build_opener", wraps=research.build_opener) as built:
            self.get(b"x")
        self.assertTrue(any(isinstance(handler, research.Pinned) for handler in built.call_args.args))
        self.assertTrue(any(isinstance(handler, ProxyHandler) and not handler.proxies for handler in built.call_args.args))

    def test_every_address_of_a_name_must_be_on_the_open_web(self):
        several = lambda *ips: patch.object(research.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (ip, 443)) for ip in ips])
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::1", "::ffff:127.0.0.1", "::ffff:224.0.0.1",
                   "64:ff9b::7f00:1", "64:ff9b:1::7f00:1", "2002:7f00:1::", "fec0::1", "::127.0.0.1", "fd00:ec2::254"):
            with self.subTest(ip), several("93.184.216.34", ip), self.assertRaisesRegex(ValueError, "yerel ağ adresi indirilmez"):
                research.checked("ornek.org", 443)
        for ip in ("93.184.216.34", "::ffff:8.8.8.8", "2606:4700:4700::1111", "64:ff9b::808:808"):
            with self.subTest(ip), several(ip):
                self.assertEqual(research.checked("ornek.org", 443), [ip])
        refuse = lambda place, *rest: (_ for _ in ()).throw(OSError("kapalı")) if place[0] == "93.184.216.34" else "hat"
        with several("93.184.216.34", "1.1.1.1"), patch.object(research.socket, "create_connection", side_effect=refuse):
            self.assertEqual(research.reach(("ornek.org", 443)), "hat")  # The next address is tried.

    def answer(self, request):
        self.asked.append(request.full_url)
        body, headers = self.web[request.full_url], Message()
        if isinstance(body, str):
            headers["Location"] = body
        reply = addinfourl(io.BytesIO(b"" if isinstance(body, str) else body), headers, request.full_url, 302 if isinstance(body, str) else 200)
        reply.msg = ""
        return reply

    def get(self, body, name="depo", address="https://site.org/a"):
        self.web[address] = body
        research.download(str(self.folder), address, name)
        return self.said.call_args.args[0]

    def files(self):
        return {path.relative_to(self.folder).as_posix() for path in self.folder.rglob("*") if path.is_file()}

    def test_it_lands_in_the_given_folder_wherever_the_agent_stands(self):
        (self.folder / "proje").mkdir()
        with chdir(self.folder / "proje"):
            self.get(b"kod", "depo/a.py")
        self.assertEqual(self.files(), {SOURCES + "/depo/a.py"})
        self.assertFalse(self.command().startswith("&"))
        self.assertEqual(self.command(codex=True).startswith('& "'), os.name == "nt")  # PowerShell only prints a quoted path.

    def command(self, codex=False):
        """The agent is told, and allowed, the command with the full path of its folder."""
        told, state = [], {"orchestrator": "opus", "limitler": {"claude": time.time() + 60}} if codex else {}
        with patch.object(research, "session", side_effect=lambda *args: told.append(args) or {"not": ""}), \
                patch.object(research, "decision_rows", return_value=[]), patch.object(research, "note_limit", return_value=False), \
                self.assertRaises(ValueError):
            research.gather(self.folder, self.folder, state, {"claude": "", "codex": ""}, time.monotonic() + 60, None, ["claude"] if codex else [])
        _, _, system, _, folder, _, fetch = told[0]
        self.assertIn(fetch + " https://", system)
        self.assertTrue(fetch.endswith(f' "{folder.as_posix()}"'), fetch)
        self.assertEqual(research.CODEX_RULE in system, codex)
        return fetch

    def test_an_archive_is_unpacked_without_leaving_the_folder(self):
        said = self.get(archive("depo-HEAD/src/a.py", "depo-HEAD/AGENTS.md", "depo-HEAD/.git/config", "depo-HEAD/../../../../kacak.py",
                                "depo-HEAD/README.md", "depo-HEAD/readme.md"))
        self.assertEqual({name.casefold() for name in self.files()}, {f"{SOURCES}/depo/{name}" for name in ("src/a.py", "agents.md.kaynak", "readme.md")})
        self.assertIn("3 dosya indi", said)
        self.assertRegex(said, "Atlanan 3: .*readme.md")
        self.assertFalse(list(self.folder.parent.rglob("kacak.py")))

    def test_every_file_left_out_of_an_archive_is_named(self):
        said = self.get(archive("d/a.py", *(f"d/.git/{number}" for number in range(30))))
        self.assertIn("Atlanan 30: ", said)
        self.assertIn("depo/.git/29", said)

    def test_a_broken_or_locked_archive_is_an_ordinary_error(self):
        whole, locked = archive("d/a", body="x" * 500), bytearray(archive("d/a"))
        for mark, place in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            locked[locked.find(mark) + place] |= 1
        start = whole.find(b"d/a") + 3
        two = archive("d/saglam", "d/b", body="x" * 500)
        second = two.rfind(b"d/b", 0, two.find(b"PK\x01\x02")) + 3
        for body in (bytes(locked), whole[:start] + b"\xff\xff\xff" + whole[start + 3:], two[:second] + b"\xff\xff\xff" + two[second + 3:]):
            with self.assertRaisesRegex(ValueError, "arşiv şifreli ya da bozuk"):
                self.get(body)
            self.assertEqual(self.files(), set())  # No map can show a file that was cut short.

    def test_a_file_that_could_not_be_written_whole_is_neither_counted_nor_kept(self):
        real = research.shutil.copyfileobj

        def full(source, target):
            real(source, target)
            if str(getattr(target, "name", "")).endswith("b.py"):
                raise OSError("disk dolu")
        with patch.object(research.shutil, "copyfileobj", side_effect=full):
            said = self.get(archive("d/a.py", "d/b.py"))
        self.assertRegex(said, "^1 dosya indi.*Atlanan 1: depo/b.py")
        self.assertEqual(self.files(), {SOURCES + "/depo/a.py"})

    def test_a_download_leaves_alone_what_another_one_is_still_writing(self):
        other = self.folder / SOURCES / "baska/AGENTS.md"
        other.parent.mkdir(parents=True)
        other.write_text("yazılıyor", encoding="utf-8")
        self.assertIn("depo/CLAUDE.md.kaynak", self.get(b"x", "depo/CLAUDE.md"))
        self.assertEqual(self.files(), {SOURCES + "/baska/AGENTS.md", SOURCES + "/depo/CLAUDE.md.kaynak"})

    def test_a_large_archive_does_not_fill_the_memory(self):
        body = archive("d/buyuk.bin", body=b"\0" * (64 << 20))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.get(body)
        self.assertLess(tracemalloc.get_traced_memory()[1], 8 << 20)
        self.assertEqual((self.folder / SOURCES / "depo/buyuk.bin").stat().st_size, 64 << 20)

    def test_it_reaches_only_the_open_web_at_every_step(self):
        self.names.update({"yerel.org": "127.0.0.1", "ev.org": "192.168.1.1", "bulut.org": "169.254.169.254", "alti.org": "::1",
                           "esli.org": "::ffff:10.0.0.1",
                           "cogul.org": "224.0.0.1", "ceviri.org": "64:ff9b::7f00:1"})
        for address in ("http://site.org/a", "file:///C:/Windows/win.ini", "https://site.org/a?q=karar",
                        *(f"https://{name}/a" for name in self.names)):
            with self.subTest(address), self.assertRaises(ValueError):
                self.get(b"x", address=address)
        self.assertEqual(self.asked, [])
        for number, target in enumerate(("http://site.org/b", *(f"https://{name}/a" for name in self.names))):
            with self.subTest(target), self.assertRaises(ValueError):
                self.get(target, address=f"https://site.org/yon{number}")
        self.assertEqual(self.asked, [f"https://site.org/yon{number}" for number in range(8)])
        self.web["https://site.org/son"] = b"x"
        self.get("https://site.org/son", "son.txt", "https://site.org/ilk")
        self.names["acik.org"] = "64:ff9b::808:808"
        self.get(b"x", "acik.txt", "https://acik.org/a")
        self.assertEqual(self.files(), {SOURCES + "/son.txt", SOURCES + "/acik.txt"})

    def test_a_name_may_not_leave_the_sources(self):
        for name in ("../a", "C:/a", ".git/a"):
            with self.subTest(name), self.assertRaises(ValueError):
                self.get(b"x", name)
        self.assertEqual(self.files(), set())


if __name__ == "__main__":
    unittest.main()
