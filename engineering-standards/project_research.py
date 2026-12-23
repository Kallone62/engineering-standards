"""Look at the web for the planner: one cheap session finds open source code and maps what is where.

Pages and downloads are other people's words. The session therefore works in a folder of its own, and the engine
carries nothing but the cleaned sources and a checked map into the project.
"""
import ipaddress
import os
from pathlib import Path
import shutil
import socket
from string import Template
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile
import zlib

import assurance
from clean_session import WEB_TOOLS
import goal
from lifecycle.review_evidence import linked
import plan_files
from project_escalation import AGENTS, note_limit
from project_inputs import existing_files, researching, template
from project_plan import MAP, SOURCES, StaleDecisions, decision_rows, path_in, sha_file

# Only Claude can be held to one command; Codex would read the web with an open shell and network.
HARNESS, MODEL = AGENTS["sonnet"]
SCHEMA = assurance.string_schema(["not"])
# Agents load these as instructions as soon as they read something beside them.
INSTRUCTIONS = ("agents.md", "agents.override.md", "claude.md", "claude.local.md", "gemini.md", ".claude", ".cursor",
                ".cursorrules", "copilot-instructions.md")
WAY_OUT = "Aynı run komutu araştırmayı yeniden dener; araştırmasız sürdürmek için run --no-research."


def public(address):
    """Refuse an address that leads anywhere but the open web; the certificate then ties the name to its server."""
    parts = urlsplit(address)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("yalnız https:// adresi indirilir")
    for *_, place in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(place[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise ValueError(f"yerel ağ adresi indirilmez: {parts.hostname}")


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, address):
        public(address)
        return super().redirect_request(request, response, code, message, headers, address)


def tidy(folder):
    """No download may speak to an agent as its instructions, or point out of the folder."""
    for place, folders, files in os.walk(folder):
        for name in [*folders, *files]:
            path = Path(place) / name
            if linked(path.lstat()):
                raise ValueError(f"indirilenler arasında bağlantı var: {path.relative_to(folder).as_posix()}")
            # A .gitignore at the top would decide what Git sees of all the sources.
            if name.casefold() in INSTRUCTIONS or (Path(place) == folder and name.casefold() == ".gitignore"):
                target = path.with_name(name + ".kaynak")
                if target.is_dir():
                    shutil.rmtree(target)
                os.replace(path, target)
                if name in folders:
                    folders[folders.index(name)] = target.name


def download(folder, address, name):
    """Save a page, a file or an unpacked archive among the sources of the given folder. Nothing in it is run."""
    base = Path(folder)
    if "?" in address:
        raise ValueError("adreste ? bulunamaz")
    public(address)
    path_in(base, f"{SOURCES}/{name}")
    saved, skipped, seen = 0, [], set()

    def save(entry, source):
        nonlocal saved
        try:
            path = path_in(base, f"{SOURCES}/{entry}")
            if entry.casefold() in seen:  # Two names that are one file on Windows.
                raise ValueError(entry)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as target:
                shutil.copyfileobj(source, target)
            seen.add(entry.casefold())
            saved += 1
        except (OSError, ValueError):  # A name this computer cannot hold, or one that points elsewhere.
            skipped.append(entry)
    with tempfile.TemporaryFile() as data:
        with build_opener(Redirects()).open(Request(address, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
            shutil.copyfileobj(response, data)
        if zipfile.is_zipfile(data):
            try:
                with zipfile.ZipFile(data) as archive:
                    items = [item for item in archive.infolist() if not item.is_dir()]
                    # A repository's archive holds everything in one folder named after its version.
                    nested = (len({item.filename.partition("/")[0] for item in items}) == 1
                              and all("/" in item.filename for item in items))
                    for item in items:
                        with archive.open(item) as source:
                            save(f"{name}/{item.filename.partition('/')[2] if nested else item.filename}", source)
            except (RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
                raise ValueError(f"arşiv şifreli ya da bozuk, {saved} dosyadan sonra durdu: {exc}") from exc
        else:
            data.seek(0)
            save(name, data)
    tidy(base / SOURCES)
    print(f"{saved} dosya indi: {SOURCES}/{name}"
          + (f". Atlanan {len(skipped)}: {', '.join(skipped[:20])}" if skipped else ""))


def due(repo, state):
    """Research runs before a planning turn that asks for it, unless the last map is still whole."""
    if not researching(state):
        return False
    try:
        plan_files.mapped(repo, state)
    except ValueError:
        return True
    return False


def check_tool(state, harness):
    if not state.get("orchestrator") and harness != HARNESS:
        raise ValueError(f"Araştırma oturumu yalnız Claude ile açılır, bu proje yalnız {harness} ile yürüyor. "
                         "Araştırmasız sürdürmek için run --no-research.")


def session(executable, system, prompt, folder, timeout, fetch):
    # The rule names the map's full path (//c/... on Windows): a relative one stops matching after the agent's first cd.
    drive, _, rest = (folder / MAP).as_posix().rpartition(":")
    return assurance.claude_call(executable, prompt, SCHEMA, timeout=timeout, model=MODEL, system=system, folder=folder,
                                 tools="Read,Write,Edit,Grep,Glob,Bash," + WEB_TOOLS,
                                 allowed=[*WEB_TOOLS.split(","), f"Edit(/{'/' + drive.lower() if drive else ''}{rest})",
                                          f"Bash({fetch} *)"])


def gather(root, repo, state, executable, deadline, store):
    """Bring a checked map and its sources into the project, or say why there is none.

    A session cut off by a full subscription leaves nothing behind but the time it opens again."""
    started = time.time()
    # The limit reader finds refused sessions by this folder name.
    with tempfile.TemporaryDirectory(prefix="engineering-review-", ignore_cleanup_errors=True) as folder:
        base = Path(folder).resolve()
        names = [row["path"] for row in decision_rows(repo)]
        for name in names:
            path_in(base, name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path_in(repo, name), path_in(base, name))
        (base / SOURCES).mkdir(parents=True)
        given = existing_files(base)
        fetch = " ".join([f'"{Path(sys.executable).as_posix()}" -B', *(f'"{path.as_posix()}"' for path in (Path(__file__).resolve(), base))])
        system = Template(template("project-research.md")).substitute(
            fetch=fetch, sources=SOURCES, map=MAP, unfit=plan_files.UNFIT, limit=plan_files.MAP_CHARS)
        prompt = "Ürünün karar dosyaları:\n" + "\n".join("- " + name for name in names)
        for last in (False, True):
            limit = goal.time_left(deadline) / 2  # The plan needs the rest.
            try:
                answer = session(executable, system, prompt, base, limit, fetch)
            except (OSError, ValueError) as exc:
                if note_limit(state, HARNESS, repo, started):
                    return store(root, repo, state)
                raise ValueError(f"Araştırma oturumu tamamlanmadı: {exc}. {WAY_OUT}") from exc
            after = existing_files(base)
            strayed = sorted(name for name in given.keys() | after.keys() if given.get(name) != after.get(name)
                             and name != MAP and not name.startswith(SOURCES + "/"))
            if strayed:
                raise ValueError("Araştırma oturumu kaynak klasörü ve harita dışına yazdı, sonuç alınmadı: "
                                 f"{', '.join(strayed[:20])}. {WAY_OUT}")
            try:
                decision_rows(repo)
                tidy(base / SOURCES)
            except StaleDecisions as exc:
                raise ValueError(f"Araştırma sürerken karar dosyası değişti, sonuç alınmadı. {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"Araştırmanın sonucu alınmadı, {exc}. {WAY_OUT}") from exc
            try:
                found = plan_files.read_map(base)
                break
            except ValueError as exc:
                if note_limit(state, HARNESS, repo, started):
                    return store(root, repo, state)
                if last:
                    raise ValueError(f"Araştırma geçerli bir harita vermedi. {exc} Oturumun notu: {answer.get('not', '')[:500]} "
                                     f"{WAY_OUT}") from exc
                prompt += f"\n\n{MAP} kabul edilmedi, indirilenler yerinde duruyor. Yalnız şunları düzelt: {exc}"
        shelf = path_in(repo, SOURCES)
        shutil.copytree(base / SOURCES, shelf, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
        # Git, the review package and the tools that follow Git leave the folder out without a change to the product's files.
        (shelf / ".gitignore").write_text("*\n", encoding="utf-8")
        shutil.copyfile(base / MAP, path_in(repo, MAP))
    state["harita"] = sha_file(path_in(repo, MAP))
    store(root, repo, state)
    print(f"Araştırma bitti: {len(found)} kaynak, {MAP}", flush=True)


if __name__ == "__main__":
    goal.configure_cli_output()
    try:
        download(*sys.argv[1:])
    except (OSError, ValueError, TypeError) as error:
        sys.exit(f"İndirilemedi: {error}")
