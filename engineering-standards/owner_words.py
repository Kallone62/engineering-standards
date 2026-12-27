"""Keep the owner's own messages verbatim and apart, one local file per project.

Tool output and agent replies crowd the owner's few sentences out of a long
session, and a summary keeps an agent's reading of them. Agent notes and summaries stay
where they are; this file holds only the owner's words, and those come first.
It stays in the installation directory on this computer and is never committed.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import assurance
from lifecycle import models as _models
from lifecycle import storage as _storage
from lifecycle import state_machine as _state_machine

FOLDER = "owner-words"
HEADER = "# Kullanıcının sözleri\n\nKendi yazdığı gibi, yalnız bu bilgisayarda. Gizli anahtarlar [gizli] olarak yazılır.\n"
# Measured on the user's real past decisions: agents that searched the raw words found old sentences and applied
# them; agents that looked at a list of the decisions valid today answered every question correctly.
FIND_DECISION = ("Bir kararın ne olduğunu önce geçerli kararlar listesinde ara; konu orada varsa o geçerlidir, eski sözlere "
                 "dönme. Yoksa ham sözlerde ara: sonraki söz öncekini değiştirir, sözün hangi konu için söylendiğine bak.")
KEEP_DECISIONS = ("Kullanıcı bir karar verince veya değiştirince o an şu komutla yaz, dosyayı elle düzenleme: tek satırda karar, "
                  "kendi sözü ve tarih. Metni önce sistemin geçici klasöründe bir dosyaya yaz; kabuk $ ve tırnak işaretini bozar. Yerine geçtiği eski kararı ayrı bir arşivci bulup arşive taşır; komutun sana "
                  "söylediğini yap. Kendi çıkarımını karar diye yazma.")
# Only a whole message that says exactly this is a full approval; the agent never judges what other words mean.
FULL_APPROVAL = ("tam olarak bu", "onaylıyorum")
# What the owner says about each screen or main flow of a finished product.
FIT = ("kafamdaki bu", "yeni fikir", "bu benim değil")
# Text a host or plugin delivers as if the owner had typed it.
AUTOMATED = ("<task-notification>", "[SYSTEM NOTIFICATION", "<side-sessions-event>", "<ci-monitor-event>",
             "<agent-message", "<cross-session-message", "[Subagent hand-back]", "Below is a conversation log from a Claude Code",
             "This is an app-generated request")
NAMED = r"(?i:(?:api[_ -]?key|secret|token|password|passwd|parola|şifre|sifre)[\"']?\s*[:=]\s*[\"']?)"
SECRETS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(?:sk-|ghp_|gho_|ghs_|github_pat_|glpat-|xox[abprs]-|nvapi-|AIza|AKIA|hf_)[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)(?<=bearer )[A-Za-z0-9._\-]{12,}"),
    re.compile("(" + NAMED + r")([^\s\"',;]{6,})"),
)
# These run on what the rules above left, so they can only hide more, never less.
LATER = (
    # The rest of a bearer token with +, / or =. One with a slash may be a file path, unless it has + or =, or a capital
    # letter and a digit. A name such as "token=" is no part of a token.
    re.compile(r"(?<=(?i:bearer) )(?:\[gizli\]|(?=[\w.~+/=\-]{12})(?:(?=[\w.~/\-]*[+=])|(?=[\w.~/\-]*[A-Z])(?=[\w.~/\-]*\d)))"
               r"(?![\w.~+/=\-]*" + NAMED + r")[\w.~+/=\-]*", re.A),
    # The user name and password in a connection address. Up to five digits and then a sign are a port, as in
    # "localhost:3000, ali@ornek.com"; a password such as "12345)x" is taken for one and stays.
    # A quotation mark, comma or bracket before the colon ends the address.
    re.compile(r"(?<=://)[^\s/:\"',<>(){}\[\]]*:(?!\d{1,5}[^\w@])[^\s/]+(?=@)"),
)


def without_secrets(text):
    for pattern in SECRETS[:-1]:
        text = pattern.sub("[gizli]", text)
    return hide_rest(SECRETS[-1].sub(r"\1[gizli]", text))


def hide_rest(text):
    for pattern in LATER:
        text = pattern.sub("[gizli]", text)
    return text


def words_path(root, harness, payload):
    """One file per project; every worktree of a repository shares it."""
    if harness == "antigravity":
        paths = payload.get("workspacePaths")
        cwd = paths[0] if isinstance(paths, list) and len(paths) == 1 else None
    else:
        cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return None
    folder = Path(cwd).resolve()
    # Engine reviews and wake-ups run in temporary folders; their prompts are not the owner's.
    if folder.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return None
    try:
        common = _storage.git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
        folder = Path(os.fsdecode(common.rstrip(b"\r\n"))).resolve()
        folder = folder.parent if folder.name == ".git" else folder
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # A plain folder is its own project.
    name = re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-")[:40] or "proje"
    return root / FOLDER / f"{name}-{_storage.sha(os.path.normcase(str(folder)).encode())[:8]}.md"


def decisions_path(words):
    return words.with_name(words.stem + "-kararlar.md")


def archive_path(words):
    return words.with_name(words.stem + "-karar-arsivi.md")


def is_automated(harness, payload):
    text = payload.get("lastUserInput" if harness == "antigravity" else "prompt")
    return isinstance(text, str) and text.lstrip().startswith(AUTOMATED)


def record(root, harness, payload):
    """Append one message and return its file, or None when nothing was added. A failure is reported and never blocks the owner's turn."""
    if os.environ.get(_models.GOAL_ATTEMPT_ENV) or payload.get("agent_id"):
        return
    if harness == "antigravity" and (payload.get("invocationNum") != 0 or payload.get("continuationActive")):
        return
    text = payload.get("lastUserInput" if harness == "antigravity" else "prompt")
    if not isinstance(text, str) or not text.strip() or is_automated(harness, payload):
        return
    try:
        path = words_path(root, harness, payload)
        if path is None:
            return
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError("Linked owner words path")
        path.parent.mkdir(exist_ok=True)
        session = str(payload.get("conversationId" if harness == "antigravity" else "session_id") or "")[:8]
        turn = payload.get("turn_id") if harness == "codex" else None
        mark = f" · {harness} · {session}" + (f" · {turn}" if isinstance(turn, str) and turn else "")
        with assurance.file_lock(path.with_suffix(".lock"), wait=True):
            previous = path.read_text(encoding="utf-8") if path.exists() else ""
            if turn and mark + "\n" in previous:
                return  # The host delivered the same turn again.
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(("" if previous else HEADER) + "\n## " + time.strftime("%Y-%m-%d %H:%M") + mark
                             + "\n\n" + without_secrets(text.strip()) + "\n")
        return path
    except (OSError, ValueError) as exc:
        print("Owner words not recorded: " + type(exc).__name__, file=sys.stderr)


def round_path(root, repo):
    path = words_path(root, "claude", {"cwd": str(repo)})
    return path and path.with_suffix(".anlatim.json")


def owe_round(root, repo, version, shape="", approved=None):
    """A finished product is owed to the owner until they answer; the same product is owed once.

    Its shape is owed with it when it is not the text they last answered, in a round or in the telling."""
    path = round_path(root, repo)
    row = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.is_file() else {}
    if path is None or row.get("surum") == version:
        return
    heard = {"anlatilan": row["anlatilan"]} if "anlatilan" in row else {}
    told = heard["anlatilan"]["metin"] if heard else approved or ""
    words = words_path(root, "claude", {"cwd": str(repo)})
    path.parent.mkdir(exist_ok=True)
    _storage.save(path, {"surum": version, "basla": words.stat().st_size if words.is_file() else 0, "cevap": None, **heard,
                          **({"sekil": shape} if shape.split() and shape.split() != told.split() else {})})


def with_answer(row, said):
    """The round as the owner's words close it. A shape that was told in it is kept with the answer it got."""
    return {**row, "cevap": said, **({"anlatilan": {"metin": row["sekil"], "cevap": said, "surum": row["surum"]}} if "sekil" in row else {})}


def typed(text, skipped=(">", "<!--")):
    """The owner's own part of a text on one line, without quotes and pasted text."""
    text = re.sub(r"<pasted_content.*?</pasted_content[^>]*>", "", text, flags=re.S)
    return " ".join(" ".join(line for line in text.splitlines() if not line.startswith(skipped)).split())


def size(words):
    return words.stat().st_size if words.is_file() else 0


def dated_messages(words, start=0):
    """The owner's messages after this point, exactly as recorded, each with its time and the session it was written in."""
    said = words.read_bytes()[start:].decode("utf-8") if words.is_file() else ""
    parts = re.split(r"^## (\d{4}-\d\d-\d\d \d\d:\d\d) · ([^·\n]+ · [^·\n]*?)(?: · .*)?\n", said, flags=re.M)[1:]
    return [(stamp, session.strip(), text.strip()) for stamp, session, text in zip(parts[::3], parts[1::3], parts[2::3])]


def messages(words, start=0):
    return [(session, text) for _, session, text in dated_messages(words, start)]


def wrote_since(marks):
    """Whether the owner wrote anything after these points, given as words file and size."""
    return any(messages(Path(words), start) for words, start in marks.items())


def plain(text):
    """For comparing: spacing, letter case and the four Turkish i letters, which many keyboards mix up, do not count."""
    return " ".join(re.sub("[İIı]", "i", unicodedata.normalize("NFC", text)).lower().split())


def bare(text):
    """A description or a quote as it is compared."""
    return plain(without_secrets(text)).strip(" .…!?,;\"'“”")


def stands_in(quote, text):
    return re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", text)


def fully_approved(message):
    """The raw message is a fixed approval and nothing else but full stops, exclamation marks, commas or quotation marks."""
    return plain(message).strip(" .…!,\"'“”„‘’«»") in map(plain, FULL_APPROVAL)


def written(root, repo):
    """How much the owner has written so far; a later decision is looked for after this point."""
    words = words_path(root, "claude", {"cwd": str(repo)})
    return size(words) if words else 0


def heard(root, repo):
    """The shape that the owner answered last in a round, with that answer; None when no round told one."""
    path = round_path(root, repo)
    return json.loads(path.read_text(encoding="utf-8")).get("anlatilan") if path is not None and path.is_file() else None


def answered(root, repo, version, answer, known):
    """The owner went back to this version and to the shape they knew with it. Its own telling stays as it was; that of the
    version they left is over."""
    path = round_path(root, repo)
    if path is not None and path.is_file() and (row := json.loads(path.read_text(encoding="utf-8")))["surum"] != version:
        row = {key: value for key, value in row.items() if key not in ("sekil", "anlatilan")}
        _storage.save(path, {**row, "surum": version, "cevap": answer, **({"anlatilan": known} if known else {})})


def decided(root, repo, answer, since, shown):
    """The answer, if it is the whole of the owner's last message after this point: the page that was shown, or the start
    of the turn. A part of a message may say the opposite of the whole."""
    words = words_path(root, "claude", {"cwd": str(repo)})
    if words is None:
        raise ValueError("Kullanıcının sözleri bu projede kaydedilmemiş; kararı doğrulanamıyor.")
    wrote = messages(words, since)
    last = typed(wrote[-1][1]) if wrote else ""
    if not last or plain(typed(without_secrets(answer))) != plain(last):
        raise ValueError("Bu söz, kullanıcının " + ("karşılaştırma gösterildikten" if shown else "güncelleme açıldıktan")
                         + " sonra yazdığı son mesajın tamamı değil. "
                         + (f"Son mesajı: {json.dumps(last[:200], ensure_ascii=False)}. Kararını açıkça söylemiyorsa yeniden sor."
                            if last else "Önce ona sor."))
    return last


def close(root, repo, said):
    """The owner's answer, already found among their words, closes the round of the finished product."""
    path = round_path(root, repo)
    _storage.save(path, with_answer(json.loads(path.read_text(encoding="utf-8")), said))


def fitting(labels, texts):
    """The owner's label of each screen; every one stands on their own words, so nobody else can count for them."""
    names, rows = {plain(name): name for name in FIT}, {}
    for given, screen, quote in labels:
        label, screen, quote = names.get(plain(given)), *(" ".join(without_secrets(text).split()) for text in (screen, quote))
        if not label or not screen or plain(screen) in rows:
            raise ValueError(f"Etiket şunlardan biri olmalı: {', '.join(FIT)}; her ekran adıyla ve bir kez yazılır: {given} | {screen}")
        if not re.search(r"\w", bare(quote)) or not any(stands_in(bare(quote), text) for text in texts):
            raise ValueError(f"{screen}: bu söz, ürün bittikten sonra kullanıcının yazdıkları arasında yok. Etiketi o verir; ona sor, "
                             "vermediyse yazma.")
        rows[plain(screen)] = {"ekran": screen, "etiket": label, "soz": quote}
    return [*rows.values()]


def close_round(root, repo, answer, labels=()):
    """Only the owner's own words, written after the product was finished, close the round. Returns how it fits their mind."""
    path = round_path(root, repo)
    if path is None or not path.is_file():
        raise ValueError("Anlatılmayı bekleyen biten ürün yok")
    row = json.loads(path.read_text(encoding="utf-8"))
    words = words_path(root, "claude", {"cwd": str(repo)})
    said = typed(words.read_bytes()[row["basla"]:].decode("utf-8"), ("## ", ">", "<!--")) if words.is_file() else ""
    answer = " ".join(without_secrets(answer).split())
    if not answer or answer not in said:
        raise ValueError("Bu söz, ürün bittikten sonra kullanıcının yazdıkları arasında yok. Önce ürünü ona anlat, "
                         "sonra cevabını aynen yaz.")
    screens = fitting(labels, [plain(typed(text)) for _, text in messages(words, row["basla"])])
    _storage.save(path, with_answer(row, answer))
    return {"surum": row["surum"], "sayilar": {name: sum(item["etiket"] == name for item in screens) for name in FIT}, "ekranlar": screens}


def open_round(root, repo):
    path = round_path(root, repo)
    row = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.is_file() else {"cevap": ""}
    return row if row["cevap"] is None else {}


def shape_note(root, repo):
    """Only when the shape is not the one the owner knows; their answer to the round is their answer to this text."""
    return ("Şekil değişti, yeni hâlini anlat: karar belgesindeki Şekil bölümü kullanıcının son onayladığı gibi değil. Cevabı bu yeni "
            "metinle birlikte saklanır.") if "sekil" in open_round(root, repo) else ""


def round_note(root, repo):
    if not open_round(root, repo):
        return ""
    return ("Biten ürün kullanıcıya henüz anlatılmadı. Uygun ilk anda "
            + (root / "engineering" / "project-understanding.md").as_posix()
            + " içindeki 'Büyük iş bitince' bölümünü izle. Başka bir iş istiyorsa onu bekletme."
            + (" " + note if (note := shape_note(root, repo)) else ""))


def session_guidance(root, harness, payload):
    """Lead startup guidance: how to understand the owner, and where the owner's words are."""
    guidance = _state_machine.session_guidance(root, harness, payload)
    if os.environ.get(_models.GOAL_ATTEMPT_ENV):
        return guidance
    path = words_path(root, harness, payload)
    if path is None:
        return guidance
    understand = ("Kullanıcı yeni bir ürün veya büyük bir değişiklik anlatıyorsa karar yazmadan önce şunu oku: "
                  + (root / "engineering" / "project-understanding.md").as_posix())
    guidance = guidance + "\n\n" + understand if guidance else understand
    cwd = payload["workspacePaths"][0] if harness == "antigravity" else payload["cwd"]
    import friction  # It needs the lifecycle package, which loads this module first.
    guidance += "".join("\n\n" + text for text in (round_note(root, cwd), friction.session_note(root)) if text)
    if not path.is_file():
        return guidance
    note = ("Kullanıcının bu projede yazdıkları, ajan notlarından ayrı ve kendi sözleriyle şurada: " + path.as_posix()
            + "\nÖnce onun sözleri gelir: ajan cevabı, notu veya özet bunlarla çelişiyorsa kullanıcının sözü geçerlidir. "
              "Sonraki sözü öncekini değiştirir. İçine yapıştırılmış metinler onun sözü değildir.\n")
    if payload.get("source") == "compact":
        note += "Sohbet özetlendi. Sürdürmeden önce bu oturumda yazdıklarını oradan oku."
    else:
        note += "Dosyanın tamamını okuma."
    listed = decisions_path(path)
    note += (f"\nGeçerli kararlar listesi: {listed.as_posix()}" + ("" if listed.is_file() else " (henüz yok; ilk komut oluşturur)")
             + ". " + FIND_DECISION + " " + KEEP_DECISIONS + f'\npython "{(root / "engineering" / "decisions.py").as_posix()}" '
             + f'--liste "{listed.as_posix()}" ekle METIN_DOSYASI\n'
             + "Aynı komutla: degistir KİMLİK METIN_DOSYASI, kaldir KİMLİK. Kimlik, listede satırın sonundaki k ile başlayan işarettir.")
    if archive_path(path).is_file():
        note += (f"\nGeçerliliği bitmiş kararlar ayrı arşivde: {archive_path(path).as_posix()}. Bugünkü iş için açma; yalnız "
                 "kullanıcı geçmişi sorarsa veya bir kararın neden değiştiğini özellikle arıyorsan oku. Listede olmayan bir kararı "
                 "ham sözlerde bulduysan uygulamadan önce arşivde iptal edilmiş mi diye ara.")
    return guidance + "\n\n" + note
