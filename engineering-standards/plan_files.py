"""Turn the orchestrator's plain plan into the records the engine checks.

The plan follows ICM: one screen that points to the jobs, and one file per job that holds
everything about it. Each fact is written once, by the orchestrator, for a reader. The queue,
goals, ownership, questions and the final audit are derived from it and never written by hand.
"""
from itertools import groupby
from pathlib import PurePosixPath
import re
import shlex
import sys

from clean_session import BROWSER, DOCS, WEB, connectors
import goal
import project_shape
from project_inputs import ARCHIVE, archive_decisions, deciding, renew_decisions, researching, write_json
from project_plan import (MAP, QUEUE, SOURCES, check, decision_rows, document, markdown_heading, markdown_lines, path_in, questions, queue_rows,
                          read, read_json, record_paths, registry, saved_paths, sha_file, source_path)

PLAN, JOBS, QUESTIONS, MADE = "proje/PLAN.md", "proje/isler", "proje/sorular", "proje/uretilen"
FINAL = "son-denetim"
TIME = re.compile(r"\((\d+) sn\)\s*$")
WORDS, IMAGES = "Kullanıcının sözleri", (".png", ".jpg", ".jpeg", ".webp", ".gif")
FIELDS = {"ekran", "hassas", "zorluk", "once", "kararlar", "yapan", "dusunme", "denetim", "araclar", "skiller", "bakis", "katki"}
LISTS = {"once": "depends_on", "kararlar": "karar_atiflari", "araclar": "araclar", "skiller": "skiller"}
RESEARCH, EXCERPT, COMPARISON, OWN = "Araştırma", "Kaynak", "Karşılaştırma", "Katkılar"
SOURCE = re.compile(r"`([^`]+)` *\| *`([^`]*[^`\s][^`]*)` *\| *(al[ıi]n(?:d|mad)[ıi]) *: *(.+)", re.I)
ADDRESS = re.compile(r"https?://(?:www\.)?((?:[\w-]+\.)+[^\W\d][\w-]*)(?::\d+)?((?:/[^\s?#<>]*)?)(?:[?#]\S*)?", re.I)
RAW_FILES = "raw.githubusercontent.com"
CODE_HOSTS = ("github.com", RAW_FILES, "gitlab.com", "bitbucket.org", "codeberg.org")
NOT_OWNERS = ("topics", "orgs", "search", "explore", "marketplace", "trending", "collections", "sponsors", "features", "users")
SOURCE_FORM = ("Her kaynak ayrı satırda: '- `https://...` | `okunan dosya veya bölüm` | alındı: ne' ya da "
               "'... | alınmadı: neden'.")
UNFIT = "İşe yaramayanlar"
MAP_ENTRY = re.compile(r"- `([^`]+?)(?::(\d+)(?:-\d+)?)?` *\| *[^|]*[^|\s] *\| *\S.*")
AUDIT = """# Son denetim

Bitmiş ürünü ilk kez gören biri gibi aç, kullan ve kullanıcının kararlarıyla karşılaştır. Ürünü değiştirme.
Sonucu, açık sınırları ve ürünü açma yolunu proje/PLAN.md dosyasındaki Durum bölümüne en çok on satırla yaz.
"""


def bare(text):
    """A word without its emphasis and letter case; Turkish has two letters i, and folding İ leaves its dot behind."""
    return text.strip(" .`*_\"'").casefold().replace("ı", "i").replace("\u0307", "")


def is_answer(key):
    return bare(key) == "yanit"


def misplaced_answer(lines):
    """Whether the body holds an answer. Spelled otherwise the line may be prose about the product, unless it names a choice."""
    pairs = [found.groups() for line in lines if (found := re.match(r"\s*([-*+] +)?([^:]*):(.*)", line))]
    choices = {bare(key) for bullet, key, _ in pairs if bullet}
    return any(is_answer(key) and (key.strip() == "yanit" or bare(value) in choices) for _, key, value in pairs)


def split(repo, name):
    """The labels above a file and the file itself."""
    text = read(repo, name)
    found = re.match(r"---\r?\n(.*?)\r?\n---\r?\n(.*)", text, re.S)
    labels = {}
    for line in (found[1] if found else "").splitlines():
        key, colon, value = line.partition(":")
        if line.strip() and not colon:
            raise ValueError(f"{name}: baştaki satır 'alan: değer' olmalı: {line}")
        if value.strip():
            if is_answer(key) and key.strip() != "yanit":
                raise ValueError(f"{name}: 'yanit' alanı '{key.strip()}' diye yazılmış; motor yalnız 'yanit' yazımını okur.")
            labels[key.strip()] = value.strip()
    body = found[2] if found else text
    # Left there it would be read as nothing or as one more choice, and the question would stay open.
    if misplaced_answer([line for line, outside in markdown_lines(body) if outside]):
        raise ValueError(f"{name}: 'yanit' satırı dosyanın başındaki iki `---` satırının arasına yazılır.")
    return labels, body


def sections(text):
    result, title = {}, None
    for line, outside in markdown_lines(text):
        heading = markdown_heading(line) if outside else None
        if heading and heading[0] <= 2:
            title = heading[1]
            result[title] = []
        elif title is not None:
            result[title].append(line)
    return {key: "\n".join(lines).strip() for key, lines in result.items()}


def bullets(text):
    """List items; an indented line continues the item above it."""
    items = []
    for line in text.splitlines():
        found = re.match(r"[-*] +(.*)", line)
        if found:
            items.append(found[1].strip())
        elif items and line.strip():
            items[-1] += " " + line.strip()
    return items


def need(name, parts, title):
    if not parts.get(title):
        raise ValueError(f"{name}: '## {title}' bölümü eksik veya boş.")
    return parts[title]


def paths(name, text):
    found = [item for line in bullets(text) for item in re.findall(r"`([^`]+)`", line)[:1]]
    if not found:
        raise ValueError(f"{name}: Yazar bölümünde her dosyayı '- `yol`' biçiminde yaz.")
    return found


def files(repo, folder):
    base = path_in(repo, folder)
    return sorted(f"{folder}/{path.name}" for path in base.glob("*.md")) if base.is_dir() else []


def question(name, key, labels, text, targets, free=False):
    """A question holds up its jobs. Only one that a finishing loop asked may say that it holds up none."""
    options = {}
    for item in bullets(text):
        choice, colon, result = item.partition(":")
        if colon:
            options[choice.strip()] = result.strip()
    body = "\n".join(line for line in text.splitlines() if not re.match(r"[-*] ", line)).strip()
    if len(options) < 2 or not body:
        raise ValueError(f"{name}: soruyu yaz, ardından en az iki seçeneği '- ad: kullanıcının göreceği sonuç' biçiminde ver.")
    return {"id": key, "hedefler": targets, "engelleyici": not (free and labels.get("engelleyici") == "hayir"), "soru": body, "secenekler": options,
            "yanit": labels.get("yanit")}


def yes_or_no(name, labels, key, meaning):
    value = labels.get(key, "").replace("ı", "i")
    if value not in ("evet", "hayir"):
        raise ValueError(f"{name}: baştaki alanlara '{key}: evet' veya '{key}: hayir' yaz. {meaning}")
    return value == "evet"


def own_words(repo, name, parts, decisions):
    """The job points at the user's own words instead of retelling them; a screen always does."""
    words, pictures = [], []
    for item in bullets(parts.get(WORDS, "")):
        found = re.match(r"`([^`]+)`\s*(?::\s*(.+))?$", item)
        if not found:
            raise ValueError(f"{name}: {WORDS} satırı '- `karar yolu`: Bölüm başlığı' veya '- `görsel yolu`' olmalı: {item}")
        path, section = found.groups()
        if path.lower().endswith(IMAGES):
            if not path_in(repo, path).is_file():
                raise ValueError(f"{name}: örnek görsel bulunamadı: {path}")
            pictures.append(path)
        elif path not in decisions:
            raise ValueError(f"{name}: {WORDS} yalnız kayıtlı karar dosyasını gösterebilir: {path}")
        else:
            document(repo, path, section)
            words.append([path, section])
    if not words:
        raise ValueError(f"{name}: '## {WORDS}' bölümüne bu işe düşen sözlerin yerini "
                         "'- `karar yolu`: Bölüm başlığı' biçiminde yaz.")
    return {"sozler": words, "ornekler": pictures}


def may_point(kept, state):
    """Before jobs without a screen could point at the words, their section said nothing; such a job stays as it was accepted."""
    return not kept or "sozler" in kept or bool((state or {}).get("setup")) and kept.get("durum") != "tamamlandi"


def labelled(repo, name, labels, parts, decisions, required=False):
    """What the job file says about the screen and the review; the registry may say nothing else."""
    row = {}
    if required or "ekran" in labels:
        row["ekran"] = yes_or_no(name, labels, "ekran", "Kullanıcının göreceği veya dokunacağı bir şey yapan iş ekran işidir.")
    if "hassas" in labels:
        row["hassas"] = yes_or_no(name, labels, "hassas", "Yazılmazsa iş hassas sayılır ve denetlenir.")
    if "katki" in labels and yes_or_no(name, labels, "katki", "Kullanıcının istemediği, senin kattığın özelliği yapan iş katkıdır."):
        row["katki"] = True  # Said only when it is so: a plan from before the label keeps its records.
    return {**row, **(own_words(repo, name, parts, decisions) if row.get("ekran") else {})}


def browser_tools(name, row):
    known = connectors()
    if BROWSER not in known:
        raise ValueError(f"{name}: ekran işini yapan ürünü tarayıcıda açmalı ama Claude Code'da kullanıcı düzeyinde "
                         f"{BROWSER} bağlantısı yok. Bağlantı eklenince yeniden çalıştır.")
    tools = row.get("araclar", [DOCS] if DOCS in known else [])
    return list(dict.fromkeys([*tools, BROWSER]))


def job(repo, name, old, decisions):
    labels, text = split(repo, name)
    unknown = labels.keys() - FIELDS - {"yanit"}
    if unknown:
        raise ValueError(f"{name}: bilinmeyen alan: {', '.join(sorted(unknown))}")
    key, parts = PurePosixPath(name).stem, sections(text)
    title = next((heading[1] for line, outside in markdown_lines(text) if outside
                  and (heading := markdown_heading(line)) and heading[0] == 1), "")
    purpose = title.partition(" - ")[2].strip()
    if not purpose:
        raise ValueError(f"{name}: ilk başlık '# {key} - işin tek cümlelik amacı' olmalı.")
    need(name, parts, "İş")
    row = {"id": key, "spec": name, "bolum": "İş", "hedef": f"{MADE}/{key}.json", "zorluk": labels.get("zorluk", "zor"),
           "neden": need(name, parts, "Neden"), "sahiplik": paths(name, need(name, parts, "Yazar"))}
    row.update({field: labels[field] for field in ("yapan", "dusunme", "denetim") if field in labels})
    row.update({target: [item.strip() for item in labels[field].split(",") if item.strip()]
                for field, target in LISTS.items() if field in labels})
    if WEB in row.get("araclar", []) and WEB not in old.get(key, {}).get("araclar", []):
        raise ValueError(f"{name}: işi yapana web verilmez; araclar alanından web'i çıkar, işin gerektirdiği dış bilgiyi iş "
                         "dosyasına yaz.")
    # Jobs planned before the screen label keep running without it.
    row.update(labelled(repo, name, labels, parts, decisions, required="ekran" in old.get(key, {"ekran": None})))
    if row.get("ekran"):
        row["araclar"] = browser_tools(name, row)
    if "bakis" in labels and (labels["bakis"] != "gun" or not parts.get("Göster")):
        raise ValueError(f"{name}: baştaki alanda yalnız 'bakis: gun' yazılabilir ve iş dosyasında Göster bölümü bulunmalı.")
    done = bullets(need(name, parts, "Bitti"))
    target = goal.spec({"objective": purpose, "constraints": [],
                        "acceptance_criteria": {f"bitti_{number}": item for number, item in enumerate(done, 1)}})
    return row, target, (labels, parts.get("Göster"))


def before(rows, key):
    """The job and everything it waits for."""
    seen, pending = set(), [key]
    while pending:
        name = pending.pop()
        if name in rows and name not in seen:
            seen.add(name)
            pending.extend(rows[name].get("depends_on", []))
    return seen


def origin(address):
    """What makes two addresses one source: the repository on a code host, the page elsewhere. Empty when it is no address."""
    found = ADDRESS.fullmatch(address)
    if not found:
        return ""
    host, parts = found[1].casefold(), [part for part in found[2].casefold().split("/") if part]
    if host in CODE_HOSTS:
        if len(parts) < 2 or parts[0] in NOT_OWNERS:
            return ""
        host, parts = "github.com" if host == RAW_FILES else host, parts[:2]
    return "/".join([host, *parts]).removesuffix(".git")


def research(plan):
    """What was read before planning, as the alternatives of the decisions it led to, and the address of each source
    something was taken from. Only the trace can be checked here."""
    if RESEARCH not in plan:
        raise ValueError(f"{PLAN}: planlamada araştırma açık ama '## {RESEARCH}' bölümü bulunamadı; başlık satırı tam olarak "
                         f"'## {RESEARCH}' olmalı. {SOURCE_FORM}")
    taken, rejected, sources, nothing = [], {}, {}, False

    def reject(name, reason):
        rejected[name] = "; ".join(dict.fromkeys(filter(None, (rejected.get(name), reason))))
    for item in bullets(plan[RESEARCH]):
        if scratch := re.fullmatch(r"hi[çc]biri *: *(.+)", item, re.I):
            nothing = True
            reject("İncelenen kaynaklardan parça almak", scratch[1])
            continue
        found = SOURCE.fullmatch(item)
        source = origin(found[1].strip()) if found else ""
        if not source:
            raise ValueError(f"{PLAN}: {RESEARCH} bölümünde okunamayan satır: {item}. {SOURCE_FORM}")
        sources.setdefault(source, "")
        name = f"{found[1].strip()} ({found[2].strip()})"
        if "mad" in found[3].casefold():
            reject(name, found[4])
        else:
            taken.append(f"{name}: {found[4]}")
            sources[source] = found[1].strip()
    if not sources:
        raise ValueError(f"{PLAN}: '## {RESEARCH}' bölümünde okunan hiçbir kaynak yok. {SOURCE_FORM}")
    if bool(taken) == nothing:
        raise ValueError(f"{PLAN}: {RESEARCH} bölümünde ya en az bir kaynak 'alındı' olmalı ya da hiçbirinden bir şey "
                         "alınmadıysa '- hiçbiri: neden sıfırdan yazıldığı' satırı bulunmalı; ikisi birlikte olmaz.")
    if rejected:
        return {"elenen_secenekler": rejected}, sources
    return {"elenen_secenekler": {}, "secenek_yok_gerekcesi": "İncelenen her kaynaktan parça alındı. " + "; ".join(taken)}, sources


def read_map(base):
    """The sources of a research map and whether each was downloaded. Everything wrong is told at once, because its
    author gets one correction."""
    text, wrong, missing, shown, section = read(base, MAP), [], {}, set(), ""
    for line in filter(str.strip, text.splitlines()):
        if heading := re.fullmatch(r"## +(.*\S)\s*", line):
            section = heading[1] if heading[1] == UNFIT else origin(heading[1].strip("`<>"))
            if not section:
                wrong.append(f"başlık bir kaynak adresi değil: {line}")
            elif section != UNFIT:
                missing.setdefault(section, {"yerel dosya gösteren madde"})
        elif section == UNFIT and (found := re.fullmatch(r"- `([^`]+)` *: *\S.*", line)) and origin(found[1]):
            missing.setdefault(origin(found[1]), set())
        elif section in missing and (found := MAP_ENTRY.fullmatch(line.rstrip())):
            missing[section].discard("yerel dosya gösteren madde")
            shown.add(section)
            if not found[1].startswith(SOURCES + "/"):
                wrong.append(f"{SOURCES}/ dışında yol: {found[1]}")
            elif not (path := source_path(base, found[1])) or not path.is_file():
                wrong.append(f"dosya yok: {found[1]}")
            elif found[2] and not 1 <= int(found[2]) <= len(path.read_bytes().splitlines()):
                wrong.append(f"dosyada böyle bir satır yok: {found[1]}:{found[2]}")
        elif not line.startswith("# "):
            wrong.append(f"okunamayan satır: {line[:200]}")
    wrong += [f"{source}: eksik {', '.join(sorted(parts))}" for source, parts in missing.items() if parts]
    if not shown:
        wrong.append("indirilen hiçbir kaynak gösterilmiyor")
    if wrong:
        raise ValueError(f"{MAP}: " + "; ".join(wrong[:30]) + ".")
    return {source: source in shown for source in missing}


def mapped(repo, state):
    """The sources of the map as the research session left it; nobody else may write one."""
    path = path_in(repo, MAP)
    if not path.is_file() or sha_file(path) != state.get("harita"):
        raise ValueError(f"Planlamada araştırma açık ama araştırma oturumunun yazdığı {MAP} yok ya da sonradan değişti.")
    return read_map(repo)


def from_map(repo, state, sources):
    """The planner has no web, so it cannot have read a source the map does not show."""
    known = mapped(repo, state)
    unknown = sources.keys() - known.keys()
    if unknown:
        raise ValueError(f"{PLAN}: {RESEARCH} bölümündeki kaynak {MAP} içinde yok: {', '.join(sorted(unknown))}. "
                         "Yalnız haritadaki kaynakları yaz.")
    absent = [address for source, address in sources.items() if address and not known[source]]
    if absent:
        raise ValueError(f"{PLAN}: {MAP} bu kaynaktan indirilmiş dosya göstermiyor, kodu alınamaz: {', '.join(absent)}.")


def addresses(text):
    """Every address in a text, bare, quoted, emphasised or in a Markdown link."""
    found = [*re.findall(r"https?://[^\s`<>|'’\"“”\[\]()]+", text), *re.findall(r"https?://[^\s`<>|'’\"“”\[\]]+", text)]
    return {origin(address.rstrip(".,;:!?*_)")) for address in found} | {origin(address) for address in found}


LICENCE = re.compile(r"\b(?:MIT|ISC|CC0|Unlicense|(?:Apache|BSD|MPL|[AL]?GPL)(?:[- ]?v?[\d.]+)?(?:-Clause)?)\b(?:[ -](?:lisans\w*|[Ll]icen[sc]e))?")


def says_why(line):
    """Whether a line has words of its own besides an address, a file, a licence and the label before them."""
    if line.lstrip().startswith((">", "#")) or re.match(r"(?:[-*] +)?dosya *:[^`]*$", line, re.I):
        return False
    text = re.sub(r"`[^`]*`|\[[^\]]*\]\(https?://\S*|https?://\S+", " ", line)
    text = LICENCE.sub(" ", text)
    return bool(re.search(r"[^\W\d_]", text)) and not re.search(r":[\W_]*$", text)


def check_excerpt(name, text, wanted):
    """A job that builds on someone's code holds what it needs of it, or says where in the project it was saved."""
    lines = list(markdown_lines(need(name, sections(text), EXCERPT)))
    parts = [kind for kind, run in groupby(lines, lambda item: "kod" if not item[1] else ">" if item[0].startswith(">") else "")
             if kind and any(line.strip(" >") and not line.lstrip().startswith(("```", "~~~")) for line, _ in run)]
    prose = "\n".join(line for line, outside in lines if outside)
    saved = saved_paths(prose)
    missing = [f"kaynağın adresi ({address})" for source, address in wanted.items() if source not in addresses(prose)]
    if len(parts) + len(saved) < len(wanted):
        missing.append("alınan kısım (her kaynak için çitli kod bloğu, '>' ile alıntı ya da 'dosya: proje içi yol')")
    if not any(map(says_why, prose.splitlines())):
        missing.append("neden alındığı (kendi sözünle; adres, dosya yolu ve kod nedeni söylemez)")
    if missing:
        raise ValueError(f"{name}: '## {EXCERPT}' bölümünde eksik: {'; '.join(missing)}.")


def handed_out(repo, sources, rows):
    """What was taken reaches the job that builds it, as text in its own file. Finished jobs are left as they are."""
    texts = {name: read(repo, name) for name in files(repo, JOBS)}
    given = {name: {source: address for source, address in sources.items() if address and source in addresses(text)}
             for name, text in texts.items()}
    lost = [address for source, address in sources.items() if address and not any(source in row for row in given.values())]
    if lost:
        raise ValueError(f"{PLAN}: 'alındı' denen kaynak hiçbir işe verilmemiş: {', '.join(lost)}. Parçayı yazacak işin {JOBS} "
                         f"altındaki dosyasına '## {EXCERPT}' bölümüyle adresini, alınacak kısmı ve nedenini yaz.")
    finished = {row["spec"] for row in rows if row.get("durum") == "tamamlandi"}
    for name in sorted(given.keys() - finished):
        # Research may have replaced the sources of a job whose plan no longer names them.
        for path in saved_paths(sections(texts[name]).get(EXCERPT, "")):
            if not source_path(repo, path):
                raise ValueError(f"{name}: '## {EXCERPT}' bölümündeki dosya {SOURCES}/ altında bulunamadı: {path}. "
                                 "Yolu haritadaki gibi, harfi harfine yaz; kaynak artık kullanılmıyorsa bölümü sil.")
        if given[name]:
            check_excerpt(name, texts[name], given[name])


def studied_sources(plan, state):
    """Only a planning turn that was asked for research is refused without it."""
    if researching(state):
        return research(plan)[0]
    if state.get("research") and not state.get("setup"):
        try:
            return research(plan)[0]
        except ValueError as exc:
            if RESEARCH in plan:  # The accepted decisions stay as they are.
                print(f"Uyarı: {RESEARCH} bölümü okunamadığı için kararlara işlenmedi. {exc}", file=sys.stderr)
    return None


def comparison(repo):
    """What the owner will see side by side after an update: the old file, the new file and the input both were made from;
    or why nothing can be shown. The last part says what is wrong with the section."""
    plan = sections(read(repo, PLAN)) if path_in(repo, PLAN).is_file() else {}
    pairs, reason, wrong = [], "", []
    for item in bullets(plan.get(COMPARISON, "")):
        if found := re.fullmatch(r"`([^`]+)` *\| *`([^`]+)` *\| *(\S.*)", item):
            pairs.append([*found.groups()])
        elif found := re.fullmatch(r"yok *: *(\S.*)", item, re.I):
            reason = found[1]
        else:
            wrong.append(item)
    if wrong or bool(pairs) == bool(reason):
        return pairs, reason, (f"{PLAN}: bu tur bitmiş ürünün güncellemesi; '## {COMPARISON}' bölümünde ya '- `eski dosya` | `yeni dosya` | "
                               "aynı girdi' satırları ya da tek '- yok: neden' satırı olmalı."
                               + (f" Okunamayan: {'; '.join(wrong)}" if wrong else ""))
    return pairs, reason, ""


def contributions(repo):
    """What the planner added without being asked, as it tells the owner; empty when it added nothing or says nothing."""
    return sections(read(repo, PLAN)).get(OWN, "") if path_in(repo, PLAN).is_file() else ""


def check_contributions(repo, rows, old, state):
    """What the planner adds itself is marked in its job and told in the plan: the engine shows the owner that section, and the
    reviewer takes an unmarked feature for one that no decision asked for."""
    own = {key for key, row in rows.items() if row.get("katki")}
    first = not old or (state.get("setup") or {}).get("action") == "init"  # No open turn is no first plan: nobody would be shown it.
    if not first:
        for key in own - {name for name, row in old.items() if row.get("katki")}:
            raise ValueError(f"{rows[key]['spec']}: `katki: evet` yalnız ilk planda yeni bir işe konur; bu turda kullanıcının tepkisi "
                             "yapılır. Katkıyı çıkar, istersen önerini PLAN.md'nin Bölme bölümünde söyle.")
    text = contributions(repo)
    named = {key for key in rows if re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", text)}
    if missing := own - named:
        raise ValueError(f"{PLAN}: '## {OWN}' bölümünde anılmayan katkı: {', '.join(sorted(missing))}. Kullanıcı katkını bu bölümden görür; "
                         "her biri için '- işin kimliği: ne eklediğin' satırı yaz.")
    if extra := named - own:
        raise ValueError(f"{PLAN}: '## {OWN}' bölümünde anılan ama işaretlenmemiş iş: {', '.join(sorted(extra))}. "
                         + ("Senin katkınsa iş dosyasının başına `katki: evet` yaz, değilse bölümden çıkar." if first else "Bölümden çıkar."))
    if text and not own:
        raise ValueError(f"{PLAN}: '## {OWN}' bölümü var ama hiçbir iş `katki: evet` taşımıyor. Katkıyı yapacak işi işaretleyip bölümde an; "
                         "katkın yoksa bölümü sil.")


def digest(repo):
    """The plan without its status section, which the audit fills in at the end."""
    plan = sections(read(repo, PLAN))
    plan.pop("Durum", None)
    return goal.json_hash([plan, {name: read(repo, name) for name in (*files(repo, JOBS), *files(repo, QUESTIONS))}])


def choice(entries, topic, text, targets, decisions, studied=None):
    """Verified reasons are never rewritten; a changed one replaces the last by reference."""
    last = next((entry for entry in reversed(entries) if entry["konu"] == topic), None)
    if (last and last["karar"] == text and not set(last["hedefler"]) - set(targets)
            and all(last.get(key) == value for key, value in (studied or {}).items())):
        return entries
    entry = {"id": f"{topic}-{sum(item['konu'] == topic for item in entries) + 1}", "konu": topic, "karar": text,
             "gerekce": f"Nedeni {PLAN} içinde kararla birlikte yazıldı.", "hedefler": targets, "karar_atiflari": decisions,
             **(studied or {"elenen_secenekler": {},
                            "secenek_yok_gerekcesi": "Sade planda yalnız seçilen yol ve nedeni yazılır."})}
    return [*entries, {**entry, **({"gecersiz_kildigi": [last["id"]]} if last else {})}]


def build(repo, state):
    """Everything the engine needs, worked out in memory first so a mistake writes nothing."""
    record, plan = registry(repo), sections(read(repo, PLAN))
    renew_decisions(repo, record, state)
    decisions = [row["path"] for row in decision_rows(repo, record=record)]
    if begun := deciding(state):  # Only such a turn may write the decisions, so only it can put the shape right.
        project_shape.refuse_long(project_shape.shown(repo))
        project_shape.recheck(repo, begun, state["setup"].get("soz_dosyalari"))
    for title in ("Aç", "Düzen", "Bölme"):
        need(PLAN, plan, title)
    studied = studied_sources(plan, state)
    old = {row["id"]: row for row in record.get("sira", [])}
    built = [job(repo, name, old, decisions) for name in files(repo, JOBS)]
    if not built:
        raise ValueError(f"{JOBS} altında iş dosyası yok.")
    rows = {row["id"]: row for row, _, _ in built}
    check_contributions(repo, rows, old, state)
    kept = {name.casefold() for name in decisions}
    for key, row in rows.items():
        taken = [name for name in row["sahiplik"] if name.casefold() in kept or name.casefold().startswith(ARCHIVE + "/")]
        if taken and old.get(key, {}).get("durum") != "tamamlandi":  # A finished job writes nothing any more.
            raise ValueError(f"{row['spec']}: karar belgesi veya arşivi bir işin Yazar listesinde olamaz: {', '.join(taken)}")
    if researching(state):
        sources = research(plan)[1]
        from_map(repo, state, sources)
        handed_out(repo, sources, old.values())
    for key, row in rows.items():
        text, before_now = sections(read(repo, row["spec"])).get(EXCERPT), old.get(key)
        # A contract that is finished, or already accepted outside a planning turn, does not change by itself.
        if text and (not before_now or before_now.get("kaynak")
                     or state.get("setup") and before_now.get("durum") != "tamamlandi"):
            row["kaynak"] = text
        parts = sections(read(repo, row["spec"]))
        if not row.get("ekran") and parts.get(WORDS) and may_point(before_now, state):
            row.update(own_words(repo, row["spec"], parts, decisions))
    repairs = {key: row for key, row in old.items() if row.get("tur") == "duzeltme"}
    for key, row in rows.items():  # The engine puts a repair before the jobs it holds up.
        added = [name for name in old.get(key, {}).get("depends_on", []) if name in repairs]
        if added:
            row["depends_on"] = [*row.get("depends_on", []), *added]
    outside = {}
    for item in bullets(plan.get("Kapsam dışı", "")):
        # Anything else said here is for the reader: which of the owner's words no job carries, and why.
        if (found := re.match(r"`([^`]+)`\s*:\s*(.+)", item)) and found[1] in decisions:
            outside[found[1]] = found[2]
    missing = set(decisions) - set(outside) - {name for row in rows.values() for name in row.get("karar_atiflari", [])}
    if missing:
        raise ValueError("Hiçbir işin göstermediği karar dosyası: " + ", ".join(sorted(missing)))
    asked = []
    for row, _, (labels, text) in built:
        if text:
            row["gosterim"] = "bakis-" + row["id"]
            later = [key for key in (*repairs, *rows, FINAL) if key not in before({**repairs, **rows}, row["id"])]
            asked.append({**question(row["spec"], row["gosterim"], labels, text, later), **({"bakis": labels["bakis"]} if "bakis" in labels else {})})
    loops = {key for loop in (state.get("dongu"), *state.get("donguler", [])) if loop for key in loop["bulgular"]}
    for name in files(repo, QUESTIONS):
        labels, text = split(repo, name)
        targets = [item.strip() for item in labels.get("isler", "").split(",") if item.strip()]
        asked.append(question(name, PurePosixPath(name).stem, labels, text, targets, PurePosixPath(name).stem in loops))
    checks = []
    for item in bullets(plan.get("Kontroller", "")):
        found = re.match(r"([^`:]+):\s*`([^`]+)`\s*(\(\d+ sn\))?\s*$", item)
        if not found:
            raise ValueError(f"{PLAN}: Kontroller satırı '- ad: `komut` (60 sn)' olmalı: {item}")
        argv = shlex.split(found[2])
        checks.append({"name": found[1].strip(), "argv": [sys.executable if argv[0] in ("python", "python3", "py") else argv[0],
                                                          *argv[1:]],
                       **({"timeout_seconds": int(TIME.search(found[3])[1])} if found[3] else {})})
    audit = {"id": FINAL, "spec": f"{MADE}/{FINAL}.md", "hedef": f"{MADE}/{FINAL}.json", "tur": "son-denetim", "denetim": "tam",
             "karar_atiflari": [name for name in decisions if name not in outside]}
    targets = {row["hedef"]: target for row, target, _ in built}
    targets[audit["hedef"]] = goal.spec({
        "objective": "Bitmiş ürünü aç, kullan ve kullanıcının kararlarıyla karşılaştır.", "constraints": [],
        "acceptance_criteria": {"acilis": f"Ürün {PLAN} dosyasındaki Aç bölümünün yoluyla açıldı ve ana işi yapıldı."}})
    ledger = f"{MADE}/sistem-kararlari.json"
    entries = read_json(repo, ledger) if path_in(repo, ledger).exists() else []
    everything = [*repairs, *rows, FINAL]
    for topic, title in (("proje_duzeni", "Düzen"), ("is_bolumu", "Bölme")):
        entries = choice(entries, topic, plan[title], everything, decisions, studied)
    status = lambda row: {**row, **({"durum": old[row["id"]]["durum"]} if "durum" in old.get(row["id"], {}) else {})}
    record.update(
        kayitlar={"sorular": f"{MADE}/sorular.json", "bulgular": f"{MADE}/bulgular.json",
                  "bulgu_girdileri": "proje/bulgu-girdileri.json", "sistem_kararlari": ledger, "devir": PLAN,
                  "duzeltmeler": f"{MADE}/duzeltmeler"},
        sira=[*repairs.values(), *(status(row) for row in rows.values()), status(audit)],
        kapsam_disi=outside, urun_kontrolleri=checks, plan_ozeti=digest(repo))
    return record, targets, asked, entries, audit


def compile_plan(repo, state=None):
    record, targets, asked, entries, audit = build(repo, state or {})
    archive_decisions(repo, record, state)
    path = path_in(repo, audit["spec"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(AUDIT, encoding="utf-8", newline="\n")
    for name, value in (*targets.items(), (record["kayitlar"]["sorular"], asked), (record["kayitlar"]["sistem_kararlari"], entries)):
        write_json(repo, name, value)
    for name in ("bulgular", "bulgu_girdileri"):
        if not path_in(repo, record["kayitlar"][name]).exists():
            write_json(repo, record["kayitlar"][name], [])
    write_json(repo, QUEUE, record)
    return [row["id"] for row in record["sira"]]


def with_answer(text, said):
    """The file with this answer among the labels above it, and no other."""
    end = "\r\n" if "\r\n" in text else "\n"
    found = re.match(r"---\r?\n(.*?)\r?\n(?=---\r?\n)", text, re.S)
    if not found:
        return end.join(["---", f"yanit: {said}", "---", text])
    kept = [line for line in found[1].splitlines() if line.partition(":")[0].strip() != "yanit"]
    return end.join(["---", f"yanit: {said}", *kept, text[found.end():]])


def answer(repo, key, said, state):
    """Write the owner's answer where the engine reads it and renew the records. A refused answer leaves every file as it was.

    Returns the questions that still hold up jobs."""
    record = registry(repo)
    rows, _ = queue_rows(repo, record)
    opened = questions(repo, rows)
    if key not in opened:
        raise ValueError(f"Cevap bekleyen böyle bir soru yok: {key}. Bekleyenler: {', '.join(opened) or 'yok'}.")
    look = next((row for row in rows.values() if row.get("gosterim") == key), None)
    if look and said.casefold().replace("ü", "u") == "duzelt":
        raise ValueError("Düzeltme isteği yanıt olarak yazılmaz; yazılsaydı sonraki işler başlardı. Kullanıcının neyi istediğini onun "
                         "sözüyle ver: project.py revise --feedback-text \"...\" --minutes <N>")
    if said not in opened[key]["secenekler"]:
        raise ValueError(f"{key} sorusunun seçenekleri: {', '.join(opened[key]['secenekler'])}.")
    plain, asked = record.get("plan_ozeti") is not None, record_paths(repo, record)["sorular"]
    path = path_in(repo, (look["spec"] if look else f"{QUESTIONS}/{key}.md") if plain else asked)
    # Everything compile_plan writes, byte for byte: the plan may hold an edit that nobody has compiled yet.
    folders = [path_in(repo, name) for name in (MADE, ARCHIVE)]
    written = lambda: {path, path_in(repo, QUEUE), path_in(repo, record_paths(repo, record)["bulgu_girdileri"]),
                       *(file for folder in folders for file in folder.rglob("*") if file.is_file())}
    kept = {file: file.read_bytes() for file in written() if file.is_file()}
    try:
        if plain:
            path.write_bytes(with_answer(kept[path].decode("utf-8-sig"), said).encode("utf-8"))
            compile_plan(repo, state)
        else:
            write_json(repo, asked, [{**row, "yanit": said} if row["id"] == key else row for row in read_json(repo, asked)])
        check(repo, state=state)
    except BaseException:
        for file in written() - kept.keys():
            file.unlink(missing_ok=True)
        for file, data in kept.items():
            file.write_bytes(data)
        raise
    from project_day import unlived  # It builds on this module.
    return [name for name, row in unlived(rows, questions(repo, rows), state).items() if row["engelleyici"]]


def check_words(repo, row, decisions):
    """A registry written by hand can call a job a screen without saying whose words it follows, or point nowhere."""
    words = row.get("sozler")
    if row.get("ekran") and row["ekran"] is not True or not isinstance(words, list) or not words or any(
            not isinstance(item, list) or len(item) != 2 or item[0] not in decisions for item in words):
        form = '[["karar yolu", "Bölüm başlığı"]] biçiminde'
        raise ValueError(f"{row['id']}: " + (
            f"ekran işinde (ekran: true) sozler alanına kullanıcının sözlerinin yerini {form} yaz; ekran işi değilse ekran: false yaz."
            if row.get("ekran") else f"sozler alanı kullanıcının sözlerinin yerini {form} gösterir; gösterilecek söz yoksa alanı sil."))
    for path, section in words:
        document(repo, path, section)


def verify(repo, record, state=None):
    decisions = [row["path"] for row in record["kararlar"]]
    for row in record["sira"]:
        if row.get("ekran") or row.get("sozler"):
            check_words(repo, row, decisions)
    researched = researching(state or {})
    if record.get("plan_ozeti") is None:
        if researched:
            raise ValueError(f"Planlamada araştırma açık; araştırma yalnız {PLAN} dosyasından project.py plan ile üretilen "
                             "planda denetlenir. Eski biçimdeki projede kullanıcı run --no-research ile kapatabilir.")
        return  # A project set up before this plan format keeps its own records.
    if digest(repo) != record["plan_ozeti"]:
        raise ValueError("Plan dosyaları değişti; kayıtları yenilemek için project.py plan çalıştır.")
    if researched:
        sources = research(sections(read(repo, PLAN)))[1]
        from_map(repo, state, sources)
        handed_out(repo, sources, record["sira"])
    if (state or {}).get("guncelleme") and state.get("setup"):
        from project_versions import check_plan  # It builds on this module.
        check_plan(repo, record, state)
    rows = {row["spec"]: row for row in record["sira"]}
    for name in files(repo, JOBS):
        labels, text = split(repo, name)
        said, kept = labelled(repo, name, labels, sections(text), decisions), rows.get(name, {})
        if not said.get("ekran") and sections(text).get(WORDS) and may_point(kept, state):
            said.update(own_words(repo, name, sections(text), decisions))
        if any(said.get(key) != kept.get(key) for key in ("ekran", "hassas", "sozler", "ornekler", "katki")):
            raise ValueError(f"{QUEUE} içindeki kayıt {name} dosyasındaki etiketlerden farklı. Kaydı elle değiştirme; "
                             "project.py plan çalıştır.")
