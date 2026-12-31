"""The map of the project: right about every line it names, new for every session, and seen by nothing that watches the files."""
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import goal
import goal_roles
from lifecycle import review_evidence, storage
import project_inputs
import project_map
import project_repairs
import project_versions
import test_plan_files as plain
from test_project_roles import only_own_tests
import write_guard

GUIDE = "---\nzorluk: zor\n# alan\n---\n# Kılavuz\ngiriş\n```\n# örnek\n```\n## Kurulum\nadım\n### Ayrıntı\nbilgi\n## Kullanım\nson\n"
CODE = '''import os

LIMIT = 3


@staticmethod
def ilk():
    """
class Sahte:
    """
    return 1


async def ikinci():
    pass


class Kasa:
    def topla(self):
        return "\\d"
'''
SCRIPT = """import x from "x";
export async function cek(
  yol,
) {
  return `${yol}`;
}

const kisa = (a) => a + 1;
export const cizim = ({ a, b }) => {
  if (a) {
    return "}";
  }
};
class Sepet
{
  ekle() { return "{}"; }
}
function belirsiz() {
  const metin = `
satır başında`;
  return metin;
}
baslat();
"""


class MapCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve()
        self.git("init", "-q")
        storage.prepare_submissions(self.repo)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=u", "-c", "user.email=u@localhost", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def rows(self):
        project_map.write(self.repo)
        return [row for row in (self.repo / project_map.PATH).read_text(encoding="utf-8").split("\n\n", 2)[2].splitlines() if row]

    def parts(self, name):
        """What stands on the lines the map gives for each part of a file; only the first line where it gives no last one."""
        lines, found = (self.repo / name).read_text(encoding="utf-8").split("\n"), {}
        for row in self.rows():
            place, _, label = row.partition(" | ")
            if place.startswith(name + ":"):
                first, _, last = place.removeprefix(name + ":").partition("-")
                found[label] = (lines[int(first) - 1:int(last or first)], bool(last))
        return found


class Lines(MapCase):
    def test_a_heading_owns_the_lines_up_to_the_next_one_of_its_level(self):
        for ends in ("\n", "\r\n"):
            self.write("kilavuz.md", GUIDE.replace("\n", ends))
            with self.subTest(ends):
                self.assertEqual(self.parts("kilavuz.md"), {
                    "# Kılavuz": (GUIDE.split("\n")[4:15], True),
                    "## Kurulum": (["## Kurulum", "adım", "### Ayrıntı", "bilgi"], True),
                    "### Ayrıntı": (["### Ayrıntı", "bilgi"], True),
                    "## Kullanım": (["## Kullanım", "son"], True)})
                self.assertIn("kilavuz.md | 15 satır", self.rows())

    def test_a_python_definition_begins_at_its_decorator_and_ends_with_its_body(self):
        self.write("kasa.py", CODE)
        parts = self.parts("kasa.py")
        self.assertEqual([*parts], ["def ilk", "async def ikinci", "class Kasa"])
        self.assertEqual((parts["def ilk"][0][0], parts["def ilk"][0][-1]), ("@staticmethod", "    return 1"))
        self.assertEqual(parts["async def ikinci"][0], ["async def ikinci():", "    pass"])
        self.assertEqual(parts["class Kasa"][0][-1], '        return "\\d"')

    def test_a_definition_in_brackets_has_a_last_line_only_where_it_is_certain(self):
        self.write("sepet.ts", SCRIPT)
        parts, lines = self.parts("sepet.ts"), SCRIPT.split("\n")
        self.assertEqual(parts, {
            "export async function cek(": (lines[1:6], True), "const kisa": ([lines[7]], True),
            "export const cizim": ([lines[8]], False), "class Sepet": (lines[13:17], True),
            "function belirsiz()": ([lines[17]], False)})

    def test_what_goes_on_after_a_closing_bracket_has_no_last_line(self):
        for name, first, rest in (
                ("a.js", "const w = promise(() => {", "  x();\n})\n  .then((r) => {\n    y();\n  });\n"),
                ("b.js", "const w = promise(() => {", "  x();\n})\n// sonra\n.then(y);\n"),
                ("a.kt", "fun son(", "    a: Int\n) =\n    a + 1\n"),
                ("b.kt", "class A(", "    val x: Int\n)\n    : B() {\n}\n"),
                ("a.java", "record P(", "    int x\n)\n    implements Q {\n}\n"),
                ("a.cs", "record P(", "    int X\n)\n    : Q {\n}\n"),
                ("a.swift", "func f(", "    a: Int\n)\n    -> Int {\n}\n"),
                ("a.rs", "fn f<T>(", "    a: T,\n) -> T\nwhere\n    T: Copy,\n{\n    a\n}\n"),
                ("b.rs", "fn f() {", '    let a = r#"\n}\n}\n"#;\n}\n'),
                ("c.rs", "fn f() {", '    let a = "{ \n}\n}\n";\n}\n'),
                ("c.kt", "fun f() {", '    val a = """\n}\n"""\n}\n'),
                ("a.ts", "export function f(", "  a: string,\n): Tip<\n  string\n> {\n  return a;\n}\n")):
            with self.subTest(name):
                self.write(name, first + "\n" + rest)
                (found,) = self.parts(name).values()
                self.assertEqual(found, ([first], False))

    def test_a_bracket_on_its_own_line_below_the_parameters_belongs_to_the_definition(self):
        text = 'record P(\n    int X\n)\n{\n    string A = "x";\n}\n'
        self.write("a.cs", text)
        self.assertEqual([*self.parts("a.cs").values()], [(text.split("\n")[:6], True)])

    def test_what_only_looks_like_a_heading_cuts_no_section(self):
        text = "# Bir\n<!--\n# yorum\n-->\nmetin <!-- a -->\n<pre>\n# ham\n</pre>\n    ```\n# örnek\n    ```\n# İki\n<!-- k1 -->\nson\n"
        self.write("a.md", text)
        lines = text.split("\n")
        self.assertEqual(self.parts("a.md"), {"# Bir": (lines[:11], True), "# İki": (lines[11:14], True)})

    def test_an_underlined_heading_leaves_the_end_of_the_sections_before_it_open(self):
        self.write("a.md", "# Bir\n## Alt\nx\n\nBaşlık\n------\nx\n## Son\nx\n\n---\n\nx\n")
        self.assertEqual({name: sure for name, (_, sure) in self.parts("a.md").items()}, {"# Bir": True, "## Alt": False, "## Son": True})
        self.write("a.md", "# Bir\n## Alt\nx\n\nBaşlık\n===\n")
        self.assertEqual({name: sure for name, (_, sure) in self.parts("a.md").items()}, {"# Bir": False, "## Alt": False})

    def test_a_file_with_more_parts_than_a_person_writes_has_only_its_own_row(self):
        for number, rows in ((project_map.PARTS, project_map.PARTS + 1), (project_map.PARTS + 1, 1)):
            self.write("a.md", "# a\n" * number)
            self.assertEqual(len(self.rows()), rows)

    def test_no_shape_of_a_large_file_takes_long(self):
        began = time.monotonic()
        for name, text in (("a.md", "# a\n" * 200_000), ("a.js", "function a() {\n}\n" * 50_000), ("a.js", "function a() {" + "{" * 99_999 + "\n" + "}\n" * 50_000),
                           ("a.js", "const " + "a" * 30_000 + " = " + "b" * 900_000)):
            project_map.contents(name, text)
        self.assertLess(time.monotonic() - began, 20)  # Each took from 12 seconds to minutes when it was read again and again.

    def test_what_is_not_understood_gives_no_lines(self):
        for name, text in (("bozuk.py", "def a(:\n"), ("stil.css", "a {\n}\n"), ("is.rb", "def a\nend\n"), ("cagri.js", "object.foo();\nrecord();\n"),
                           ("eski.md", "# a\r# b\r"), ("bos.md", "")):
            self.write(name, text)
        self.assertEqual(self.rows(), ["bos.md | 0 satır", "bozuk.py | 1 satır", "cagri.js | 2 satır", "eski.md | 1 satır",
                                       "is.rb | 2 satır", "stil.css | 2 satır"])

    def test_a_binary_or_very_large_file_has_only_its_size(self):
        self.write("resim.png", b"\x89PNG\0\1")
        self.write("latin.md", "# ş".encode("cp1254"))
        self.write("dev.md", "# a\n" * (project_map.LARGE // 4 + 1))
        self.assertEqual(self.rows(), [f"dev.md | {project_map.LARGE + 4} bayt", "latin.md | 3 bayt", "resim.png | 6 bayt"])

    def test_a_changed_file_is_right_again_in_the_next_map(self):
        self.write("a.md", "# Bir\n## İki\nson\n")
        self.assertIn("a.md:2-3 | ## İki", self.rows())
        self.write("a.md", "# Bir\nyeni\nyeni\n## İki\nson\n")
        self.assertIn("a.md:4-5 | ## İki", self.rows())
        (self.repo / "a.md").unlink()
        self.assertEqual(self.rows(), [])

    def test_secret_ignored_downloaded_and_derived_files_are_not_described(self):
        self.write(".gitignore", "yerel/\n")
        for name in (".env", "ayar/credentials.json", "sunucu.pem", "yerel/not.md", "proje/.kaynaklar/a/README.md", "proje/uretilen/son-denetim.md",
                     "proje/uretilen/duzeltmeler/a.md", "proje/karar-arsivi/x/urun.md", "proje/ekran-goruntuleri/01/390-tr.png",
                     "proje/isler/01.md", "kararlar/urun.md"):
            self.write(name, "# Başlık\n")
        self.assertEqual(self.rows(), [
            ".gitignore | 1 satır", "kararlar/urun.md | 1 satır", "kararlar/urun.md:1-1 | # Başlık", "proje/isler/01.md | 1 satır",
            "proje/isler/01.md:1-1 | # Başlık", "proje/ekran-goruntuleri/ | 1 dosya", "proje/karar-arsivi/ | 1 dosya", "proje/uretilen/ | 2 dosya"])

    def test_a_link_is_neither_followed_nor_written_through(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "disari.md"
        target.write_text("# Dışarı\n", encoding="utf-8")
        try:
            (self.repo / "bag.md").symlink_to(target)
            (self.repo / project_map.PATH).parent.mkdir()
            (self.repo / project_map.PATH).symlink_to(target)
        except OSError:
            self.skipTest("This account may not make links")
        self.assertEqual(self.rows(), [])
        self.assertEqual(target.read_text(encoding="utf-8"), "# Dışarı\n")


class Unseen(MapCase):
    def test_nothing_that_watches_the_projects_files_sees_the_map(self):
        self.write("a.md", "# Aranan\n")
        self.git("add", "a.md")
        self.git("commit", "-qm", "a")
        base, snapshot = self.git("rev-parse", "HEAD").strip(), project_versions.now(self.repo)

        def seen():
            version = review_evidence.fingerprint(self.repo)
            package = review_evidence.capture(self.repo, base, version, snapshot)
            return (version, package, project_inputs.existing_files(self.repo), project_versions.unsaved(self.repo),
                    self.git("status", "--porcelain"), self.git("grep", "--untracked", "-l", "Aranan"))
        before = seen()
        self.assertEqual((before[1]["status"], before[1]["changes"]), ("complete", []))
        project_map.write(self.repo)
        self.assertIn("Aranan", (self.repo / project_map.PATH).read_text(encoding="utf-8"))
        self.assertEqual(seen(), before)

    def test_the_ownership_guard_neither_counts_it_nor_loosens(self):
        self.write("baska.js", "1\n")
        plan = {"benim": ["a.js"], "baskasinin": {"baska.js": "02"}, "bulgular": "b.json"}
        with patch.dict(os.environ, {write_guard.FILES_ENV: json.dumps(plan)}):
            def answer(name):
                return write_guard.decide("PreToolUse", {"tool_name": "Write", "cwd": str(self.repo), "tool_input": {"file_path": name}}, self.repo)
            before = [answer(name) for name in ("a.js", "baska.js", "yeni.js")]
            project_map.write(self.repo)
            self.assertEqual([answer(name) for name in ("a.js", "baska.js", "yeni.js")], before)
            self.assertTrue(before[1])
            self.assertEqual(answer(project_map.PATH), {})


class Session(MapCase):
    def attempt(self, constraints):
        """What a session finds when it opens."""
        found = []
        state = {"approved_sha256": "a", "harness": "claude", "executable": "x", "history": [], "desk": {},
                 "spec": {"objective": "o", "constraints": constraints, "acceptance_criteria": {"a": "b"}}}

        def launch(*args, **options):
            path = self.repo / project_map.PATH
            found.append(path.read_text(encoding="utf-8") if path.is_file() else None)
            raise PermissionError
        with patch.object(goal, "approval", return_value="a"), patch.object(goal, "native_path", return_value=Path(sys.executable)), \
             patch.object(goal, "session_options", return_value=((), {})), patch.object(goal, "store"), \
             patch.object(goal.session_watch, "run", side_effect=launch), self.assertRaises(PermissionError):
            goal.run_attempt(self.repo, self.repo, state, goal.time.monotonic() + 60)
        return found[0]

    def test_every_session_that_is_told_of_the_map_finds_a_new_one(self):
        self.write("a.md", "# Bir\n")
        self.assertIsNone(self.attempt(["Başka."]))
        self.assertIn("a.md:1-1 | # Bir", self.attempt([project_map.TOLD]))
        self.write("a.md", "\n# Bir\n")
        self.assertIn("a.md:2-2 | # Bir", self.attempt([project_map.TOLD]))

    def test_a_map_that_cannot_be_written_does_not_stop_the_work(self):
        def told():
            with patch("sys.stderr", new_callable=StringIO) as said:  # A hook answers on the other one.
                self.assertIsNone(self.attempt([project_map.TOLD]))
            self.assertIn("Proje haritası yazılamadı:", said.getvalue())
        with patch.object(project_map, "described", side_effect=PermissionError("dosya açık")):
            self.write("a.md", "# Bir\n")
            told()
        (self.repo / ".git/info/exclude").write_text("", encoding="utf-8")  # The folder is no longer ignored.
        told()


@only_own_tests
class Told(plain.PlainPlan):
    def test_maker_reviewer_and_final_audit_are_told_once_and_among_the_terms_of_the_work(self):
        self.write("kararlar/urun.md", plain.DECISIONS + "## Şekil\nTek ekran.\n")
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("## Yazar", "## Kullanıcının sözleri\n- `kararlar/urun.md`: Kapsam\n## Yazar"))
        record = project_repairs.registry(self.repo)
        record["kararlar"][0]["sha256"] = plain.sha_file(self.repo / "kararlar/urun.md")
        self.write(project_repairs.QUEUE, json.dumps(record))
        plain.plan_files.compile_plan(self.repo)
        rows, locations = plain.queue_rows(self.repo)[0], project_repairs.registry(self.repo)["kayitlar"]
        for name in ("01_prototip", "02_rapor", "son-denetim"):
            spec = project_repairs.definition(self.repo, rows[name], locations)
            state = {"spec": spec, "role": goal_roles.JOB if name != "son-denetim" else None, "desk": {}}
            for reviewer in (False, True):
                with self.subTest(name, reviewer=reviewer):
                    self.assertEqual(goal_roles.constraints_for(state, reviewer=reviewer).count(project_map.TOLD), 1)
        terms = project_repairs.definition(self.repo, rows["02_rapor"], locations)["constraints"]
        place = {start: next(number for number, text in enumerate(terms) if text.startswith(start))
                 for start in ("Neden:", "Ürünün bütünü", "İş sözleşmesi", project_map.TOLD, project_repairs.OWN_WORDS)}
        self.assertEqual([*place.values()], sorted(place.values()))
        self.assertEqual(place[project_repairs.OWN_WORDS], len(terms) - 1)


if __name__ == "__main__":
    unittest.main()
