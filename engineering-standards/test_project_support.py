"""Shared test support for Project Engine commands and fake Goal Engine receipts."""
import json
import os
from unittest.mock import patch

import clean_session
import goal
import owner_words
from project_inputs import begin_understanding, close_understanding, write_json
from project_plan import sha_file
from project_angles import ANGLES, CURRENT, TITLE
import project_angle_review
import project_shape


def angles_section(quote, file, **lines):
    """The owner's words support every angle; a named line replaces its own, and None leaves it out."""
    rows = {name: f"Bu projede {name} belli. Sözü: \"{quote}\"" for name in ANGLES}
    rows = {**rows, CURRENT: f"`{file}`", **lines}
    shape = f"\n## {project_shape.TITLE}\nBir bakışta özet.\n\n- kısa. Sözü: \"{quote}\"\n"
    return shape + f"\n## {TITLE}\n" + "".join(f"- {name}: {line}\n" for name, line in rows.items() if line is not None)


def angle_reader(**refused):
    """The independent reader without a model: accepts every angle but the named ones, given as verdict and reason."""
    def answer(repo, prompt, schema, **options):
        names = schema["properties"]["hukumler"]["items"]["properties"]["aci"]["enum"]
        return {"hukumler": [dict(zip(("aci", "hukum", "gerekce"), (name, *refused.get(name, ("uygun", ""))))) for name in names]}
    return patch.object(project_angle_review, "ask", side_effect=answer)


def own_codex(folder):
    """The user's own Codex says nothing about the tests; here it may write wherever it works."""
    folder.mkdir(exist_ok=True)
    (folder / "config.toml").write_text('sandbox_mode = "workspace-write"\n', encoding="utf-8")
    return patch.object(clean_session, "codex_home", return_value=folder)


class ProjectTestSupport:
    def isolate_harness_fixture(self):
        self.enterContext(patch("assurance.synchronize", return_value={"status": "synced"}))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(goal.ENV, None)
        # The real one lists the processes of this computer.
        self.enterContext(patch("session_watch.leftovers", return_value=None))
        # These fixtures are no Git repository; what an update adds is tested in test_project_versions with a real one.
        self.enterContext(patch("project.open_update"))
        self.wake = self.enterContext(patch("project_orchestrator.ask", return_value={
            "plan": "surdur", "siradaki": [], "neden": "Plan sürüyor."}))
        # The reader of a finished plan, without a model: every word reached a job.
        self.words = self.enterContext(patch("project_words_review.ask", return_value={"sozler": [
            {"soz": "Özet göstersin.", "belge": "x.md", "dayanak": "Özet.", "tasiyan": "proje/PLAN.md"}]}))
        self.codex_config = self.enterContext(own_codex(self.root / ".codex"))() / "config.toml"
        self.reviewer = self.root / "reviewer.py"
        self.reviewer.write_text("# Independent reviewer fixture, not executed.\n", encoding="utf-8")
        self.native_executable = self.root / ("codex.exe" if os.name == "nt" else "codex")
        self.native_executable.write_bytes(b"Native harness fixture, not executed.\n")

    def understood(self, *decisions):
        """The owner fully approved the telling and the guesses, and needs no example."""
        words = self.root / "owner-words" / "proje.md"
        words.parent.mkdir(exist_ok=True)
        # Real words are never kept for a project in the temporary directory, where this fixture lives.
        self.enterContext(patch.object(owner_words, "words_path", return_value=words))
        self.enterContext(angle_reader())
        message = "\n## 2026-01-01 10:00 · claude · abcdef12\n\nonaylıyorum\n"
        words.write_text(message.replace("onaylıyorum", "özet göstersin bana"), encoding="utf-8")
        if f"## {TITLE}" not in decisions[0].read_text(encoding="utf-8"):
            with decisions[0].open("a", encoding="utf-8") as handle:
                handle.write(angles_section("özet göstersin", decisions[0].relative_to(self.repo).as_posix()))
        for step in ("anlatim", "tahmin", "ornek"):
            begin_understanding(self.root, self.repo, step, decisions)
            with words.open("a", encoding="utf-8") as handle:
                handle.write(message)
            close_understanding(self.root, self.repo, step, "onaylıyorum", None)

    def seen_prototype(self, rows, questions):
        """Plans with several product jobs need a first round; here the owner has already looked at it."""
        if sum("sahiplik" in row for row in rows) > 1:
            rows[0]["gosterim"] = "Yön"
            write_json(self.repo, questions, [{"id": "Yön", "engelleyici": True, "soru": "Özete bak.",
                                               "hedefler": [row["id"] for row in rows[1:]],
                                               "secenekler": {"Devam": "Sürer.", "Değişsin": "Yenilenir."},
                                               "yanit": "Devam"}])
        return rows

    def status_report(self, output):
        for line in reversed(output.splitlines()):
            if not line.lstrip().startswith("{"):
                continue
            try:
                report = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(report, dict) and "status" in report:
                self.assertIsInstance(report.get("reason"), str, output)
                return report
        self.fail(f"Project Engine did not print a JSON status record:\n{output}")

    @staticmethod
    def is_setup_attempt(native):
        return "project_check" in native["spec"]["acceptance_criteria"]

    def version(self, repo):
        return goal.json_hash({file.relative_to(repo).as_posix(): sha_file(file)
                               for file in repo.rglob("*") if file.is_file()})

    def receipt(self, native, *, completed=True, finding=None, outcomes=None, omitted=()):
        native["attempt"] = goal.json_hash([native["goal_id"], len(native["history"])])
        binding = {key: native[key] for key in ("goal_id", "attempt", "spec_sha256")}
        version = self.version(self.repo)
        independent = {"request_sha256": "d" * 64, "response_sha256": "e" * 64,
                       "evidence": {"independent": "control", "learning": "learning"},
                       "goal_results": {key: {"status": (outcomes or {}).get(
                           key, "pass" if completed else "fail"),
                                              "evidence": "fixture"}
                                        for key in native["spec"]["acceptance_criteria"] if key not in omitted}}
        proof = {"independent_evidence": independent} if native.get("review") is not False else {"unreviewed": True}
        if finding:
            independent["finding_review"] = {"new": [finding], "prior": []}
        row = goal.evaluate_receipt(native, {"status": "verified", "verified_version": version,
                                           "local_verified_version": version, "sync": {"status": "synced"},
                                           "goal_binding": binding, **proof}, version)
        row["receipt_identity"] = {**binding, "nonce": "f" * 64}
        return row
