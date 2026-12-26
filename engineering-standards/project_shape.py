"""The shape of the product in the owner's mind: one short whole, and the owner's own words that describe it.

One section of the decision documents holds it. The partner tells it to the owner, the approval of the telling holds for this
text, and every product job, its reviewer and the final audit see it word for word next to their own part.
"""
import re

import owner_words
from project_angles import QUOTED, bare, items, unsaid, written
from project_inputs import sources
from project_plan import decision_rows, markdown_heading, markdown_lines, read

TITLE = "Şekil"
# One recorded decision may have 1500 letters (decisions.LONGEST). The shape is two such texts, the whole and the owner's words;
# it goes along with every job, so it must stay short enough to leave the job's own part in front.
LIMIT = 3000
FORMAT = (f"'## {TITLE}' bölümü önce ürünü baştan sona anlatan bir iki paragraftır; altında kullanıcının ürünü anlatan her sözü bir "
          "satırdır: '- sıfat: nasıl görünür, hangi amaçla, hangi özellikte. Sözü: \"kullanıcının birebir sözü\"'.")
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


def described(decisions, words):
    """The section as the owner will be told it, or a refusal that names everything still to be done."""
    found = [body for item in sources(decisions) for body in bodies(item.read_text(encoding="utf-8-sig"))]
    if len(found) != 1:
        raise ValueError(f"'## {TITLE}' bölümü karar belgelerinin " + ("yalnız birinde ve bir kez olmalı. " if found else "hiçbirinde yok. ")
                         + FORMAT)
    refuse_long(found[0])
    lines, texts, faults = items(f"## {TITLE}\n{found[0]}", TITLE)[0], written(words), []
    if not re.search(r"\w", re.split(r"^[-*] ", found[0], maxsplit=1, flags=re.M)[0]):
        faults.append("Ürünü baştan sona anlatan paragraf eksik.")
    if not lines:
        faults.append("Kullanıcının ürünü anlatan sözleri eksik.")
    for line in lines:
        quoted = QUOTED.fullmatch(line)
        if fault := unsaid(bare(quoted[2]), texts) if quoted else "satırın biçimi tanınmadı.":
            faults.append(f"{line[:60]}: {fault}")
    if faults:
        raise ValueError(f"Karar belgesindeki '## {TITLE}' bölümü tamam değil. " + " ".join(faults) + " " + FORMAT)
    return owner_words.without_secrets(found[0])


def same(told, now):
    """Line breaks and spacing change nothing that the owner approved."""
    return told.split() == now.split()


def shown(repo):
    """The shape as the decisions say it now; empty in a project that has none."""
    return "\n\n".join(body for row in decision_rows(repo, verify=False) for body in bodies(read(repo, row["path"])) if body)
