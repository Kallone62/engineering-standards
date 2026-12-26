"""The angles a new project is described from, so that no generic product is built on an unasked assumption.

One section of the decision documents describes the project once from every angle. A description stands on the
owner's own words; an angle that does not apply says why, and the current state names the files that were read.
"""
import re

import owner_words
from project_inputs import project_file, sources
from project_plan import markdown_heading, markdown_lines

TITLE = "Açılar"
CURRENT = "güncel durum"
# The only list. project-understanding.md repeats it for the reader and a test keeps the two equal.
ANGLES = {
    "sebep": "istemesinin nedeni ve bağlı olduğu amaç",
    "örnek": "gösterdiği görsel ya da benzer bir şey",
    "sınır": "verdiği örneğin kapsamın kendisi ya da yalnız örnek oluşu",
    "uç": "herkesin yaptığından ayrıldığı yer",
    "olmayacak": "görünce 'bu değil' diyeceği şey",
    "bitti ölçüsü": "bakıp 'tamam' diyeceği şey, sayı ve miktar dahil",
    "kullanan": "ürünü kullanan kişi, kullandığı an ve ekran, kalıba uymayan istisnalar",
    "şimdi": "bulunulan aşama ve şimdi konuşulmayanlar",
    "dokunma": "aynen kalacaklar ve eskisinden ne kadar uzaklaşılacağı",
    CURRENT: "önceki kararlar ve güncel sürüm; kullanıcıya sorulmaz, ajan kendisi bakar",
    "olgu": "yalnız onun bildiği adres, sayı, ad gibi bilgiler; yazılmazsa ajan uydurmuş olur",
    "teslim": "çıktının biçimi, aracı ve kullanıcının ne kadar el süreceği",
    "kim yapar": "kararı ya da işi üstlenen: kullanıcı, ajan, sistem veya ürünü kullanan personel",
    "sözlük": "işin ana kelimelerinin onun ağzındaki tam anlamı",
    "ses": "metnin kimin ağzından ve hangi tonda olduğu",
}
# No project is without these. The guide names them too, under the same test.
CORE = ("sebep", "olmayacak", "bitti ölçüsü", "kullanan", "teslim")
ABSENT = "bu işte yok"
# Only a colon and a reason skip an angle; a description may begin with the same three words.
ABSENT_LINE = re.compile(ABSENT + r"\s*(?::(.*)|\W*)")
QUOTED = re.compile(r"(.*?)\s*\bSözü:\s*[\"“](.*)[\"”][\s.…!?,;]*")
FORMAT = (f"Her açı '## {TITLE}' bölümünde bir satırdır: '- açı: projenin o açıdan tanımı. Sözü: \"kullanıcının birebir sözü\"', "
          f"'- açı: {ABSENT}: nedeni' veya '- {CURRENT}: `baktığın dosya`'. Satır girintisiz '- ' ile başlar, "
          "uzunsa alt satırda girintiyle sürer.")


def items(text, title=TITLE):
    """The list items of every section with this title. Only indented lines continue an item; code blocks hold none."""
    found, open_item = [], False
    for line, outside in markdown_lines(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        heading = markdown_heading(line) if outside else None
        if heading and heading[0] <= 2:
            if inside := heading[1] == title:
                found.append([])
        elif not found or not inside:
            continue
        elif outside and (item := re.match(r"[-*] +(.*)", line)):
            found[-1].append(item[1].strip())
            open_item = True
            continue
        elif outside and open_item and line[:1].isspace() and line.strip():
            found[-1][-1] += " " + line.strip()
            continue
        open_item = False
    return found


def skipped(value):
    """The match when the line says that the angle does not apply; its first group is the reason."""
    return ABSENT_LINE.fullmatch(owner_words.plain(value))


def bare(text):
    """A description or a quote as it is compared."""
    return owner_words.plain(owner_words.without_secrets(text)).strip(" .…!?,;\"'“”")


def said(message):
    return owner_words.plain(owner_words.typed(message))


def stands_in(quote, text):
    return re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", text)


def written(words):
    """Everything the owner wrote in these files, as it is compared."""
    return [said(text) for file in words for _, text in owner_words.messages(file)]


def unsaid(quote, texts):
    """What is wrong with a quote; empty when the owner wrote it."""
    if not re.search(r"\w", quote):  # An empty quote would be found in every message.
        return "tanımın dayandığı kullanıcı sözünü yaz."
    if not any(stands_in(quote, text) for text in texts):
        return ("bu söz kullanıcının mesajlarında yok. Birebir sözünü yaz; başka bir klasörde açılmış oturumda söylediyse "
                "adımı `--conversation <o klasör>` ile başlat, hiç söylemediyse ona sor.")
    return ""


def fault(repo, name, value, texts):
    """What is wrong with one line; empty when it stands on what it claims."""
    absent = skipped(value)
    if name == CURRENT:
        files = re.findall(r"`([^`]+)`", value)
        if owner_words.plain(value).startswith(ABSENT) or not files:
            return f"{name}: kullanıcıya sorulmaz ve atlanmaz; kendin bak, baktığın dosyaların proje içindeki yollarını `yol` biçiminde yaz."
        try:
            for file in files:
                project_file(repo, file, "Güncel durum için gösterilen dosya")
        except ValueError as exc:
            return f"{name}: {exc}."
        return ""
    if absent:
        if name in CORE:
            return (f"{name}: bu açı atlanamaz; projeyi bu açıdan tanımlayan cümleni ve dayandığı kullanıcı sözünü yaz, "
                    "böyle bir sözü yoksa ona sor.")
        if re.search(r"\bsözü:\s*[\"“]", absent[1] or ""):
            return f"{name}: hem '{ABSENT}' hem kullanıcının sözü yazılmış; yalnız birini bırak."
        return "" if re.search(r"\w", absent[1] or "") else f"{name}: bu işte neden olmadığını yaz."
    found = QUOTED.fullmatch(value)
    if not found:
        return f"{name}: satırın biçimi tanınmadı."
    description, quote = map(bare, found.groups())
    if not re.search(r"\w", description):
        return f"{name}: projeyi bu açıdan tanımlayan kendi cümleni yaz."
    return f"{name}: {wrong}" if (wrong := unsaid(quote, texts)) else ""


def described(repo, decisions, words):
    """The line of every angle, or a refusal that names everything still to be done."""
    found = [section for item in sources(decisions) for section in items(item.read_text(encoding="utf-8-sig"))]
    if len(found) != 1:
        raise ValueError(f"'## {TITLE}' bölümü karar belgelerinin " + ("yalnız birinde ve bir kez olmalı. " if found else "hiçbirinde yok. ")
                         + "Açılar: " + ", ".join(ANGLES) + ". " + FORMAT)
    texts = written(words)
    names = {owner_words.plain(name): name for name in ANGLES}
    rows, faults = {}, []
    for item in found[0]:
        label, _, value = item.partition(":")
        if label.startswith("**"):  # The guide lists the angles in bold; the colon may be inside.
            label, value = label.strip("*"), value.removeprefix("**")
        name = names.get(owner_words.plain(label))
        if name is None or name in rows:
            faults.append(f"{label}: " + ("tanınmayan açı." if name is None else "birden fazla satır."))
            continue
        rows[name] = value.strip()
        faults.append(fault(repo, name, rows[name], texts))
    if missing := [name for name in ANGLES if name not in rows]:
        faults.insert(0, "Eksik açılar: " + ", ".join(missing) + ".")
    if faults := [text for text in faults if text]:
        raise ValueError(f"Karar belgesindeki '## {TITLE}' bölümü tamam değil. " + " ".join(faults) + " " + FORMAT)
    return rows


def absent(rows):
    return [name for name, value in rows.items() if skipped(value)]
