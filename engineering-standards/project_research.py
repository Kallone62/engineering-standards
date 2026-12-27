"""Look at the web for the planner: one cheap session finds open source code and maps what is where.

Pages and downloads are other people's words. The session therefore works in a folder of its own, and the engine
carries nothing but the cleaned sources and a checked map into the project.
"""
import ipaddress
import os
from pathlib import Path
import re
import shutil
import socket
from string import Template
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import zipfile
import zlib

import assurance
from clean_session import WEB_TOOLS
import goal
from goal_roles import RESEARCHER, heard
from lifecycle.review_evidence import linked
import plan_files
from project_escalation import AGENTS, EQUALS, note_limit
from project_inputs import existing_files, researching, template
from project_plan import MAP, SOURCES, StaleDecisions, decision_rows, path_in, sha_file
from project_workers import kept_private
from review_session import AGY_RESEARCH_MODEL, RESEARCH_ORDER

# Claude and Antigravity are held to the engine's commands. Codex cannot be: its shell has an open network and reads this
# computer. The user accepted that for the time Claude is full (2026-12-24) and then said that any tool may do the research
# (2026-12-24), so it also follows one that fails; its writes, its result and the map are still held to the same checks.
NAME = "sonnet"
HARNESS = AGENTS[NAME][0]
LANES = {HARNESS: AGENTS[NAME], "codex": AGENTS[EQUALS[NAME]], "antigravity": ("antigravity", AGY_RESEARCH_MODEL)}
PLACE = {HARNESS: "Claude'da", "codex": "Codex'te", "antigravity": "Antigravity'de"}
CODEX_RULE = ("Kabukta yalnız yukarıdaki indirme komutunu ve kendi klasöründeki dosyaları okuyan komutları çalıştır; ağa "
              "başka bir komutla çıkma, bu klasörün dışındaki hiçbir dosyayı okuma.")
# Antigravity has no tool that opens a page, lists a folder or searches in it.
AGY_RULE = ("Sayfa açan aracın yok: okuyacağın sayfayı da yukarıdaki komutla indir. Dosyayı read_file ile, tam yolunu vererek oku. "
            "Şu iki komut da açık; ilki indirdiğin klasördeki dosyaları, ikincisi bir sözcüğün geçtiği satırları numarasıyla gösterir:\n"
            "{fetch} --bak <ad>\n{fetch} --bak <ad> <sözcük>")
SCHEMA = assurance.string_schema(["not"])
# Agents load these as instructions as soon as they read something beside them.
INSTRUCTIONS = ("agents.md", "agents.override.md", "claude.md", "claude.local.md", "gemini.md", ".claude", ".cursor",
                ".cursorrules", "copilot-instructions.md")
NO_RESEARCH = "Araştırmasız sürdürmek için run --no-research."
WAY_OUT = "Aynı run komutu araştırmayı yeniden dener. " + NO_RESEARCH
NAT64 = ipaddress.ip_network("64:ff9b::/96")  # The last four bytes are an ordinary address behind a translator.
# 6to4 and local translators carry an inner address too; older Pythons call them global.
WRAPPED = tuple(map(ipaddress.ip_network, ("2002::/16", "64:ff9b:1::/48")))


def checked(host, port):
    """The addresses of a name, refused if any of them leads anywhere but the open web."""
    found = [place[0] for *_, place in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    for ip in map(ipaddress.ip_address, found):
        ip = getattr(ip, "ipv4_mapped", None) or (ipaddress.ip_address(int(ip) & 0xffffffff) if ip in NAT64 else ip)
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "is_site_local", False)
                or any(ip in net for net in WRAPPED)):
            raise ValueError(f"yerel ağ adresi indirilmez: {host}")
    return found


def public(address):
    """Refuse an address that leads anywhere but the open web; the certificate then ties the name to its server."""
    parts = urlsplit(address)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("yalnız https:// adresi indirilir")
    checked(parts.hostname, parts.port or 443)


def reach(place, *rest):
    """Connect to a name through an address checked just now, so the name cannot be pointed elsewhere in between."""
    for ip in checked(*place):
        try:
            return socket.create_connection((ip, place[1]), *rest)
        except OSError as exc:
            failed = exc
    raise failed


class Pinned(HTTPSHandler):
    def do_open(self, connection, request, **options):
        def pinned(host, **given):
            link = connection(host, **given)
            link._create_connection = reach
            return link
        return super().do_open(pinned, request, **options)


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, address):
        public(address)
        return super().redirect_request(request, response, code, message, headers, address)


def quiet(name):
    return name + ".kaynak" if name.casefold() in INSTRUCTIONS else name


def tidy(folder):
    """Nothing among the sources may speak to an agent as its instructions, or point out of the folder."""
    for place, folders, files in os.walk(folder):
        for name in [*folders, *files]:
            path = Path(place) / name
            if linked(path.lstat()):
                raise ValueError(f"indirilenler arasında bağlantı var: {path.relative_to(folder).as_posix()}")
            # A .gitignore at the top would decide what Git sees of all the sources.
            hidden = Path(place) == folder and name.casefold() == ".gitignore"
            target = path.with_name(name + ".kaynak" if hidden else quiet(name))
            if target != path:
                if target.is_dir():
                    shutil.rmtree(target)
                target.unlink(missing_ok=True)  # Outside Windows a folder cannot replace a file.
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
    # Only this download's own names are changed: another one may still be writing beside it.
    name = "/".join(map(quiet, name.split("/")))
    saved, skipped = {}, []

    def save(entry, source):
        entry = "/".join(map(quiet, entry.split("/")))
        key = entry.casefold()
        if key in saved:  # Two names that are one file on Windows.
            return skipped.append(entry)
        try:
            path = path_in(base, f"{SOURCES}/{entry}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as target:
                saved[key] = path
                shutil.copyfileobj(source, target)
        except (OSError, ValueError):  # A name this computer cannot hold, or one that points elsewhere.
            if key in saved:
                saved.pop(key).unlink(missing_ok=True)
            skipped.append(entry)
    with tempfile.TemporaryFile() as data:
        # The address comes from the command line on purpose: it is https only, has no query, and every connection
        # goes to an address checked to be on the open web. No proxy: it would resolve the name out of our sight.
        with build_opener(ProxyHandler({}), Redirects(), Pinned()).open(Request(address, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:  # NOSONAR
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
                for path in saved.values():
                    path.unlink()
                raise ValueError(f"arşiv şifreli ya da bozuk, hiçbir dosyası alınmadı: {exc}") from exc
        else:
            data.seek(0)
            save(name, data)
    print(f"{len(saved)} dosya indi: {SOURCES}/{name}"
          + (f". Atlanan {len(skipped)}: {', '.join(skipped[:20])}" if skipped else ""))


def look(folder, _, name, word=""):
    """List the files below a name among the sources, or the lines that hold a word."""
    base = Path(folder).resolve()
    top = path_in(base, f"{SOURCES}/{name}")
    if not top.exists():
        raise ValueError(f"{SOURCES}/{name} yok")
    for path in sorted([top] if top.is_file() else (path for path in top.rglob("*") if path.is_file())):
        if not path.resolve().is_relative_to(base):  # Behind a link that leads out of the folder.
            continue
        shown = path.relative_to(base).as_posix()
        if not word:
            print(shown)
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if word.casefold() in line.casefold():
                print(f"{shown}:{number}: {line.strip()[:300]}")


def due(repo, state):
    """Research runs before a planning turn that asks for it, unless the last map is still whole."""
    if not researching(state):
        return False
    try:
        plan_files.mapped(repo, state)
    except ValueError:
        return True
    return False


def with_antigravity(root, repo, state, paths):
    """The project's own tools, and Antigravity for its research where the user let the decisions out to a free lane.

    A project the user keeps on one tool is researched by that tool alone."""
    if not state.get("orchestrator") or kept_private(root, repo, state):
        return paths
    try:
        return {**paths, "antigravity": goal.native_path("antigravity")}
    except (OSError, ValueError):
        return paths  # The research goes on without it.


class NoResult(ValueError):
    """This tool brought no acceptable map; another one may."""


def researcher(repo, state, paths, failed=()):
    """The first installed tool that is open and has not failed. When all are full, the one that opens first."""
    full = state.setdefault("limitler", {})
    lanes = [name for name in RESEARCH_ORDER if name in paths and name not in failed]
    for name in lanes:
        # Claude says that it is full only when it refuses a session; the others can be asked.
        if name != HARNESS and full.get(name, 0) <= time.time():
            note_limit(state, name, repo, 0)
        if full.get(name, 0) <= time.time():
            return LANES[name]
    return LANES[min(lanes, key=full.get)] if lanes else None


def decisions(repo):
    """Neither revise nor init takes a changed decision while a planning turn is open, so say what does work."""
    try:
        return [row["path"] for row in decision_rows(repo)]
    except StaleDecisions as exc:
        raise ValueError(f"Araştırma yapılamadı, karar dosyası kayıttan farklı: {str(exc).partition(': ')[2]}. Dosyayı eski hâline "
                         "getirip run çalıştır; değişikliği bu planlama bitince revise ile ver.") from exc


def move(source, target):
    """An editor or a virus scanner may hold a folder for a moment."""
    for pause in (.2, .5, 1):
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(pause)
    os.replace(source, target)


def install(base, repo, state):
    """Put the new sources in place of the old ones; the folder in the project is always a whole one."""
    shelf, sheet = path_in(repo, SOURCES), path_in(repo, MAP)
    fresh, old = (shelf.with_name(shelf.name + end) for end in (".yeni", ".eski"))
    for left in (fresh, old):  # An earlier run may have been cut off here.
        if left.exists():
            shutil.rmtree(left)
    fresh.mkdir(parents=True)
    try:
        # Git, the review package and the tools that follow Git leave the folder out without a change to the product's
        # files. No download can replace this file: tidy has renamed any of that name.
        (fresh / ".gitignore").write_text("*\n", encoding="utf-8")
        shutil.copytree(base / SOURCES, fresh, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
        if shelf.exists():
            move(shelf, old)
        try:
            move(fresh, shelf)
        except OSError:
            if old.exists():
                os.replace(old, shelf)
            raise
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    if sheet.exists() and sha_file(sheet) != state.get("harita"):  # Someone else wrote it; it is theirs to throw away.
        number, kept = 1, sheet.with_name("HARITA.onceki.md")
        while kept.exists():
            number += 1
            kept = sheet.with_name(f"HARITA.onceki-{number}.md")
        os.replace(sheet, kept)
    shutil.copyfile(base / MAP, sheet)
    return sha_file(sheet)


def session(agent, executable, system, prompt, folder, timeout, fetch):
    harness, model = agent
    if harness == "codex":
        return assurance.codex_call(executable, f"{system}\n\n{prompt}", SCHEMA, timeout=timeout, model=model, folder=folder,
                                    web=True)
    if harness == "antigravity":
        # Its shell on Windows is PowerShell, so nothing that PowerShell would expand or run may stand in an argument.
        name = '"?[A-Za-z0-9._/-]+"?'
        return assurance.agy_call(executable, prompt, SCHEMA, timeout=timeout, model=model, system=system, folder=folder, writes=MAP,
                                  commands=[re.escape(fetch).replace("\\ ", " ") + rest for rest in (
                                      f' "?https://[A-Za-z0-9._~/%@:+=-]+"? {name}', f" --bak {name}", f" --bak {name} {name}")])
    # The rule names the map's full path (//c/... on Windows): a relative one stops matching after the agent's first cd.
    drive, _, rest = (folder / MAP).as_posix().rpartition(":")
    return assurance.claude_call(executable, prompt, SCHEMA, timeout=timeout, model=model, system=system, folder=folder,
                                 tools="Read,Write,Edit,Grep,Glob,Bash," + WEB_TOOLS,
                                 allowed=[*WEB_TOOLS.split(","),
                                          f"Edit(/{'/' + drive.lower() if drive else ''}{rest})", f"Bash({fetch} *)"])


def refuse_strays(given, base, *places):
    after = existing_files(base)
    strayed = sorted(name for name in given.keys() | after.keys() if given.get(name) != after.get(name)
                     and name != MAP and not name.startswith(places))
    if strayed:
        raise NoResult("Araştırma oturumu kaynak klasörü ve harita dışına yazdı, sonuç alınmadı: "
                         f"{', '.join(strayed[:20])}. {WAY_OUT}")


def gather(root, repo, state, paths, deadline, store, failed):
    """Bring a checked map and its sources into the project, or say why there is none.

    `failed` belongs to the whole run: a tool that brought nothing is not tried again after a wait for another one."""
    agent = researcher(repo, state, paths, failed)
    while True:
        try:
            return gather_with(agent, root, repo, state, paths, deadline, store)
        except NoResult as exc:
            failed.append(agent[0])
            agent = researcher(repo, state, paths, failed)
            if agent is None:
                raise
            print(f"{exc} Sıradaki araç deneniyor.", flush=True)
            if state["limitler"].get(agent[0], 0) > time.time():
                return store(root, repo, state)  # The caller waits until it opens.


def gather_with(agent, root, repo, state, paths, deadline, store):
    """One tool's research, in a folder of its own.

    A session cut off by a full subscription leaves nothing behind but the time it opens again."""
    harness, started = agent[0], time.time()
    full = harness == "codex" and state.get("limitler", {}).get(HARNESS, 0) > time.time()
    print(f"Araştırma {PLACE[harness]} sürüyor" + (": Claude aboneliği dolu." if full else "."), flush=True)
    # The limit reader finds refused sessions by this folder name.
    with tempfile.TemporaryDirectory(prefix="engineering-review-", ignore_cleanup_errors=True) as folder:
        base = Path(folder).resolve()
        names = decisions(repo)
        for name in names:
            path_in(base, name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path_in(repo, name), path_in(base, name))
        (base / SOURCES).mkdir(parents=True)
        given = existing_files(base)
        fetch = " ".join([f'"{Path(sys.executable).as_posix()}" -B', *(f'"{path.as_posix()}"' for path in (Path(__file__).resolve(), base))])
        if harness != HARNESS and os.name == "nt":
            fetch = "& " + fetch  # Their shell is PowerShell, where a quoted path alone is only a text.
        system = Template(template("project-research.md")).substitute(
            fetch=fetch, sources=SOURCES, map=MAP, unfit=plan_files.UNFIT) + heard(RESEARCHER)
        if harness == "codex":
            system += "\n" + CODEX_RULE
        if harness == "antigravity":
            system += "\n" + AGY_RULE.format(fetch=fetch)
        prompt = "Ürünün karar dosyaları:\n" + "\n".join("- " + name for name in names)
        for last in (False, True):
            limit = goal.time_left(deadline) / 2  # The plan needs the rest.
            try:
                answer = session(agent, paths[harness], system, prompt, base, limit, fetch)
            except (OSError, ValueError) as exc:
                if note_limit(state, harness, repo, started):
                    return store(root, repo, state)
                raise NoResult(f"Araştırma oturumu tamamlanmadı: {exc}. {WAY_OUT}") from exc
            refuse_strays(given, base, SOURCES + "/")
            decisions(repo)  # A map of the old decisions is of no use.
            try:
                tidy(base / SOURCES)
            except (OSError, ValueError) as exc:
                raise NoResult(f"Araştırmanın sonucu alınmadı, {exc}. {WAY_OUT}") from exc
            try:
                found = plan_files.read_map(base)
                break
            except ValueError as exc:
                if note_limit(state, harness, repo, started):
                    return store(root, repo, state)
                if last:
                    raise NoResult(f"Araştırma geçerli bir harita vermedi. {exc} Oturumun notu: {answer.get('not', '')[:500]} "
                                     f"{WAY_OUT}") from exc
                prompt += f"\n\n{MAP} kabul edilmedi, indirilenler yerinde duruyor. Yalnız şunları düzelt: {exc}"
        try:
            state["harita"] = install(base, repo, state)
            state["harita_notu"] = answer["not"].strip()  # Its answer to the questions; the planner reads it.
        except OSError as exc:
            raise ValueError(f"Araştırma bitti ama sonucu projeye alınamadı: {exc}. {SOURCES} klasörünü kullanan programı "
                             f"kapatıp run çalıştır. {NO_RESEARCH}") from exc
    store(root, repo, state)
    try:
        plan_files.mapped(repo, state)
    except ValueError as exc:  # The next turn would find no map either and open one session after another.
        raise ValueError(f"Araştırma bitti ama haritası projede geçerli değil. {exc} {WAY_OUT}") from exc
    print(f"Araştırma bitti: {len(found)} kaynak, {MAP}", flush=True)


if __name__ == "__main__":
    goal.configure_cli_output()
    try:
        (look if sys.argv[2:3] == ["--bak"] else download)(*sys.argv[1:])
    except (OSError, ValueError, TypeError) as error:
        sys.exit(f"İndirilemedi: {error}")
