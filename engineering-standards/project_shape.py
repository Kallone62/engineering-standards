"""The shape of the product in the owner's mind: one short whole, and the owner's own words that describe it.

One section of the decision documents holds it. The partner tells it to the owner, the approval of the telling holds for this
text, and every product job, its reviewer and the final audit see it word for word next to their own part.
"""
from pathlib import Path
import re

import owner_words
from project_angles import QUOTED, bare, items, said, unsaid, written
from project_inputs import sources, understanding
from project_plan import decision_rows, markdown_heading, markdown_lines, path_in, read

TITLE = "Şekil"
# One recorded decision may have 1500 letters (decisions.LONGEST). The shape is two such texts, the whole and the owner's words;
# it goes along with every job, so it must stay short enough to leave the job's own part in front.
LIMIT = 3000
FORMAT = (f"'## {TITLE}' bölümü önce ürünü baştan sona anlatan bir iki paragraftır; altında kullanıcının ürünü anlatan her sözü bir "
          "satırdır: '- sıfat: nasıl görünür, hangi amaçla, hangi özellikte. Sözü: \"kullanıcının birebir sözü\"'.")
ITEM, MARKED = re.compile(r"[-*] +"), re.compile(r"\s*(?:#{1,6}|[-+*>])\s")
QUOTES = re.compile(r"(?<![^\W_])sözü[\W_]*:")  # In a line made plain: how it is written makes no quote that nobody checks.
CHANGED = f"{TITLE} bölümü geri anlatım onayından sonra değişti; geri anlatım yeniden yapılır. "


def bodies(text):
    """Every section with this title, as it is written."""
    found, inside = [], False
    for line, outside in markdown_lines(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        heading = markdown_heading(line) if outside else None
        if heading and heading[0] <= 2:
            if inside := heading[1] == TITLE:
                found.append([])
        elif inside:
            found[-1].append(line)
    return ["\n".join(lines).strip() for lines in found]


def refuse_long(body):
    """Nothing is cut: whoever wrote it says it shorter."""
    if len(body) > LIMIT:
        raise ValueError(f"'## {TITLE}' bölümü {len(body)} harf; en çok {LIMIT} harfle yeniden yaz. Her işe aynen gider: ürünün ne "
                         "olduğunu söylesin, ayrıntı kendi kararında kalsın.")


def sections(decisions):
    return [body for item in sources(decisions) for body in bodies(item.read_text(encoding="utf-8-sig"))]


def strange(body):
    """The lines that are neither the whole in plain sentences nor one of the owner's words after it; nobody would check them."""
    found, listed, open_item = [], False, False
    for line, outside in markdown_lines(body):
        if outside and ITEM.match(line):
            listed = open_item = True
        elif not line.strip():
            open_item = False
        elif not outside or (not (open_item and line[:1].isspace()) if listed else MARKED.match(line)):
            found.append(line.strip())
    return found


def whole_of(body):
    return re.split(r"^[-*] ", body, maxsplit=1, flags=re.M)[0].strip()


def described(decisions, words, raw=()):
    """The section as the owner will be told it, or a refusal that names everything still to be done.

    Its quotes are looked for in the files of the owner's words, and in the owner's raw feedback when some is given."""
    found = sections(decisions)
    if len(found) != 1:
        raise ValueError(f"'## {TITLE}' bölümü karar belgelerinin " + ("yalnız birinde ve bir kez olmalı. " if found else "hiçbirinde yok. ")
                         + FORMAT)
    refuse_long(found[0])
    lines, faults = items(f"## {TITLE}\n{found[0]}", TITLE)[0], []
    texts = [*written(words), *(said(path.read_text(encoding="utf-8-sig")) for path in raw)]
    whole = whole_of(found[0])
    faults += [f"{line[:60]}: tanınmayan satır; paragraflardan sonra yalnız '- ' ile başlayan maddeler gelir." for line in strange(found[0])]
    if QUOTES.search(owner_words.plain(whole)):
        faults.append("Paragrafta 'Sözü:' olmaz; kullanıcının sözünü kendi maddesine yaz.")
    if len(re.findall(r"\w+", whole)) < 2:  # One word is no sentence.
        faults.append("Ürünü baştan sona anlatan paragraf eksik.")
    if not lines:
        faults.append("Kullanıcının ürünü anlatan sözleri eksik.")
    for line in lines:
        quoted = len(QUOTES.findall(owner_words.plain(line))) == 1 and QUOTED.fullmatch(line)
        if fault := unsaid(bare(quoted[2]), texts) if quoted else "satırın biçimi tanınmadı.":
            faults.append(f"{line[:60]}: {fault}")
    if faults:
        raise ValueError(f"Karar belgesindeki '## {TITLE}' bölümü tamam değil. " + " ".join(faults) + " " + FORMAT)
    return owner_words.without_secrets(found[0])


def same(told, now):
    """Line breaks and spacing change nothing that the owner approved."""
    return told.split() == now.split()


def judged(body):
    """What the reader of the angles judges here: whether each description follows from its quote, and what the whole says in the
    owner's name. A quote without a description claims nothing."""
    yield {"aci": f"{TITLE}, paragraf", "acinin_anlami": "ajanın ürünü kendi cümleleriyle anlatması", "paragraf": whole_of(body)}
    for number, line in enumerate(items(f"## {TITLE}\n{body}", TITLE)[0], 1):
        description, quote = QUOTED.fullmatch(line).groups()
        if re.search(r"\w", description):
            yield {"aci": f"{TITLE}, madde {number}", "acinin_anlami": "kullanıcının ürünü anlatan bir sıfatı", "tanim": description, "soz": quote}


def rewritten(repo, begun):
    """The section as a feedback turn changed it, with the raw feedback it may quote; None when the turn left it alone.

    What the turn began with was accepted before it. Taking the section away would leave every later job without the product."""
    own, raw = ([row for row in begun if bool(row["ham"]) == kind] for kind in (False, True))
    paths = [path_in(repo, row["path"]) for row in own]
    before = " ".join(body for row in own for body in bodies(row["haller"][0]["metin"].removeprefix("\ufeff")))
    now = " ".join(sections(paths))
    if not now and QUOTES.search(owner_words.plain(before)):  # Without a quote it only shares the name with this section.
        raise ValueError(f"'## {TITLE}' bölümü silinmiş. Her iş ürünün ne olduğunu oradan öğrenir: önceki hâlini geri koy, kullanıcının "
                         "yeni sözünün değiştirdiği yeri yenile.")
    return None if not now or same(before, now) else (paths, [path_in(repo, row["path"]) for row in raw])


def recheck(repo, begun, words):
    """Whoever rewrites the section in a feedback turn quotes the owner too."""
    if (changed := rewritten(repo, begun)) and words:
        described(changed[0], map(Path, words), changed[1])


def owe_round(root, repo, version):
    """The finished product is owed to the owner, and its shape too when it is not the one they last answered."""
    if owner_words.round_path(root, repo) is not None:
        owner_words.owe_round(root, repo, version, owner_words.without_secrets(shown(repo)),
                              understanding(root, repo)[1].get("anlatim", {}).get("sekil"))


def shown(repo):
    """The shape as the decisions say it now; empty in a project that has none."""
    return "\n\n".join(body for row in decision_rows(repo, verify=False) for body in bodies(read(repo, row["path"])) if body)
