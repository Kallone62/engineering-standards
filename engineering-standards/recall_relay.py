"""Search the engineering memory for a session whose sandbox keeps it from the index.

The session leaves only its query in the project's submission folder, which its sandbox may write and Git ignores.
The engine that started the session runs the approved read-only search outside the sandbox and answers in its own state
folder, which the session may read but not write. Each session has its own name for both, so neither parallel work nor
a request left by an interrupted session can meet another one's answer.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time

from lifecycle import models, storage

RELAY_ENV = "ENGINEERING_MEMORY_RELAY"
WAIT_SECONDS, LOOK_SECONDS = 60, 0.2


def places(root, repo, session):
    """Where a session's requests start with this name, and the folder with its answers."""
    if not re.fullmatch(r"[0-9a-f]{32}", session):
        raise ValueError("Invalid memory relay identity")
    return repo / models.SUBMISSIONS / f"recall-{session}-", storage.state_dir(root) / ("recall-" + session)


def left_by(repo, session, ending):
    """This session's own files with that ending; none when the folder is a link, which the session could point anywhere."""
    folder = repo / models.SUBMISSIONS
    if Path(os.path.realpath(folder)) != Path(os.path.realpath(repo)) / models.SUBMISSIONS:
        return []
    return [path for path in folder.glob(f"recall-{session}-*") if re.fullmatch(rf"recall-{session}-[0-9a-f]{{32}}\.{ending}", path.name)]


def ask(root, repo, query):
    """The engine's answer to one query; a search that did not happen always raises."""
    session = os.environ.get(RELAY_ENV)
    if not session:
        raise ValueError("no orchestrator serves this session")
    prefix, answers = places(root, repo, session)
    if not answers.is_dir():
        raise ValueError("the orchestrator of this session has ended")
    name = secrets.token_hex(16) + ".json"
    request, reply = prefix.with_name(prefix.name + name), answers / name
    request.parent.mkdir(exist_ok=True)
    part = request.with_suffix(".part")
    try:
        part.write_text(json.dumps({"query": query}), encoding="utf-8")  # Where nothing may be written, tempfile tries for minutes on Windows.
        os.replace(part, request)
        deadline = time.monotonic() + WAIT_SECONDS
        while not reply.is_file():
            if time.monotonic() >= deadline or not answers.is_dir():
                raise ValueError(f"the orchestrator ended or did not answer in {WAIT_SECONDS} seconds")
            time.sleep(LOOK_SECONDS)
        value = storage.load(reply)
    finally:
        for left in (part, request):
            left.unlink(missing_ok=True)
    if not isinstance(value.get("hits"), list):
        raise ValueError("the orchestrator could not search: " + str(value.get("error")))
    if value.get("query") != query:
        raise ValueError("the orchestrator answered another query")
    return value["hits"]


def answer(root, repo, request):
    """Take nothing from a request but the text of its query."""
    try:
        query = json.loads(storage.read_cli_input(request, repo, external=False).decode("utf-8"))["query"]
        if not isinstance(query, str):
            raise ValueError("Invalid memory query")
        return {"query": query, "hits": storage.recall(storage.vault_path(), query, root, read_only=True)}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        return {"error": str(exc) or type(exc).__name__}


@contextmanager
def serving(root, repo):
    """Answer one session's searches while it runs; gives the environment that lets it ask."""
    session = secrets.token_hex(16)
    prefix, answers = places(root, repo, session)
    answers.mkdir()
    ended = threading.Event()

    def serve():
        while not ended.wait(LOOK_SECONDS):
            for request in left_by(repo, session, "json"):
                name = request.name.removeprefix(prefix.name)
                if not ended.is_set() and not (answers / name).exists():
                    try:
                        storage.save(answers / name, answer(root, repo, request))
                    except OSError:
                        pass  # Tried again at the next look; without an answer the session's search fails by itself.
    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    try:
        yield {RELAY_ENV: session}
    finally:
        ended.set()
        worker.join(WAIT_SECONDS)
        shutil.rmtree(answers, ignore_errors=True)
        for request in left_by(repo, session, "(?:json|part)"):
            try:
                request.unlink(missing_ok=True)
            except OSError:
                pass  # Its name belongs to this session alone, so it cannot disturb a later one.
