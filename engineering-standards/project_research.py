"""Look at the web for the planner: one cheap session finds open source code and maps what is where.

Pages and downloads are other people's words. The session therefore works in a folder of its own, and the engine
carries nothing but the sources and a checked map into the project.
"""
import io
from pathlib import Path
import shutil
from string import Template
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

import assurance
from clean_session import WEB_TOOLS
import goal
import plan_files
from project_escalation import note_limit, pick_agent
from project_inputs import existing_files, researching, template
from project_plan import MAP, SOURCES, decision_rows, path_in, sha_file

# It reads many pages and decides nothing hard. A project led by an orchestrator may use its equal in the other tool.
RESEARCH, ROW = "@arastirma", {"zorluk": "kolay", "yapan": "sonnet"}
SCHEMA = assurance.string_schema(["not"])
FETCH = f'"{Path(sys.executable).as_posix()}" -B "{Path(__file__).resolve().as_posix()}"'
# Agents load files with these names as instructions as soon as they read something beside them.
INSTRUCTIONS = ("agents.md", "agents.override.md", "claude.md", "claude.local.md", ".claude")
WAY_OUT = "Aynı run komutu araştırmayı yeniden dener; araştırmasız sürdürmek için run --no-research."


def download(address, name):
    """Save a page, a file or an unpacked archive among the sources. Nothing in it is run."""
    if not address.startswith("https://"):
        raise ValueError("Yalnız https:// adresi indirilir")
    base = Path.cwd().resolve()
    path_in(base, f"{SOURCES}/{name}")
    with urlopen(Request(address, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
        data = response.read()
    files = {name: data}
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = {item.filename: archive.read(item) for item in archive.infolist() if not item.is_dir()}
        # A repository's archive holds everything in one folder named after its version.
        nested = len({entry.partition("/")[0] for entry in files}) == 1 and all("/" in entry for entry in files)
        files = {f"{name}/{entry.partition('/')[2] if nested else entry}": body for entry, body in files.items()}
    saved, skipped = 0, []
    for entry, body in files.items():
        entry = "/".join(part + ".kaynak" if part.casefold() in INSTRUCTIONS else part for part in entry.split("/"))
        try:
            path = path_in(base, f"{SOURCES}/{entry}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            saved += 1
        except (OSError, ValueError):  # A name this computer cannot hold, or one that points elsewhere.
            skipped.append(entry)
    print(f"{saved} dosya indi: {SOURCES}/{name}" + (f". Atlanan: {', '.join(skipped[:20])}" if skipped else ""))


def due(repo, state):
    """Research runs before a planning turn that asks for it, unless the last map is still whole."""
    if not researching(state):
        return False
    try:
        plan_files.mapped(repo, state)
    except ValueError:
        return True
    return False


def researcher(repo, state, harness):
    agent = pick_agent(repo, state, RESEARCH, ROW, harness)
    if agent[1] is None:
        raise ValueError(f"{harness} araştırma oturumu açamıyor. {WAY_OUT}")
    return agent


def session(agent, executable, system, prompt, folder, timeout):
    harness, model = agent
    if harness == "codex":
        return assurance.codex_call(executable, system + "\n\n" + prompt, SCHEMA, timeout=timeout, model=model, folder=folder)
    # The rule names the map's full path (//c/... on Windows): a relative one stops matching after the agent's first cd.
    drive, _, rest = (folder / MAP).as_posix().rpartition(":")
    return assurance.claude_call(executable, prompt, SCHEMA, timeout=timeout, model=model, system=system, folder=folder,
                                 tools="Read,Write,Edit,Grep,Glob,Bash," + WEB_TOOLS,
                                 allowed=[*WEB_TOOLS.split(","), f"Edit(/{'/' + drive.lower() if drive else ''}{rest})",
                                          f"Bash({FETCH} *)"])


def changed(before, after):
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def gather(root, repo, state, agent, executable, deadline, store):
    """Bring a checked map and its sources into the project, or say why there is none.

    A session cut off by a full subscription leaves nothing behind but the time it opens again."""
    product, started = existing_files(repo), time.time()
    # The limit reader finds refused Claude sessions by this folder name.
    with tempfile.TemporaryDirectory(prefix="engineering-review-", ignore_cleanup_errors=True) as folder:
        base = Path(folder).resolve()
        names = [row["path"] for row in decision_rows(repo)]
        for name in names:
            path_in(base, name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path_in(repo, name), path_in(base, name))
        (base / SOURCES).mkdir(parents=True)
        given = existing_files(base)
        system = Template(template("project-research.md")).substitute(
            fetch=FETCH, sources=SOURCES, map=MAP, unfit=plan_files.UNFIT, limit=plan_files.MAP_CHARS)
        prompt = "Ürünün karar dosyaları:\n" + "\n".join("- " + name for name in names)
        for last in (False, True):
            limit = goal.time_left(deadline) / 2  # The plan needs the rest.
            try:
                answer = session(agent, executable, system, prompt, base, limit)
            except (OSError, ValueError) as exc:
                if note_limit(state, agent[0], repo, started):
                    return store(root, repo, state)
                raise ValueError(f"Araştırma oturumu tamamlanmadı: {exc}. {WAY_OUT}") from exc
            strayed = changed(product, existing_files(repo)) + [
                name for name in changed(given, existing_files(base)) if name != MAP and not name.startswith(SOURCES + "/")]
            if strayed:
                raise ValueError("Araştırma sırasında kaynak klasörü ve harita dışında dosya değişti, sonuç alınmadı: "
                                 f"{', '.join(strayed[:20])}. {WAY_OUT}")
            try:
                found = plan_files.read_map(base)
                break
            except ValueError as exc:
                if note_limit(state, agent[0], repo, started):
                    return store(root, repo, state)
                if last:
                    raise ValueError(f"Araştırma geçerli bir harita vermedi. {exc} Oturumun notu: {answer.get('not', '')[:500]} "
                                     f"{WAY_OUT}") from exc
                prompt += f"\n\n{MAP} kabul edilmedi, indirilenler yerinde duruyor. Yalnız şunları düzelt: {exc}"
        shelf = path_in(repo, SOURCES)
        shelf.mkdir(parents=True, exist_ok=True)
        # Git, the review package and the tools that follow Git leave the folder out without a change to the product's files.
        (shelf / ".gitignore").write_text("*\n", encoding="utf-8")
        shutil.copytree(base / SOURCES, shelf, dirs_exist_ok=True)
        shutil.copyfile(base / MAP, path_in(repo, MAP))
    state["harita"] = sha_file(path_in(repo, MAP))
    store(root, repo, state)
    print(f"Araştırma bitti: {len(found)} kaynak, {MAP}", flush=True)


if __name__ == "__main__":
    goal.configure_cli_output()
    try:
        download(*sys.argv[1:])
    except (OSError, ValueError, TypeError, zipfile.BadZipFile) as error:
        sys.exit(f"İndirilemedi: {error}")
