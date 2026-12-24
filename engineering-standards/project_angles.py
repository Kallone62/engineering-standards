"""The angles a new project is described from, so that no generic product is built on an unasked assumption.

One section of the decision documents describes the project once from every angle. A description stands on the
owner's own words; an angle that does not apply says why, and the current state names the files that were read.
"""
import re

import owner_words
import plan_files
from project_inputs import project_file, sources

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
ABSENT = "bu işte yok"
ABSENT_LINE = re.compile(ABSENT + r"\b\W*(.*)", re.I)
FORMAT = (f"Her açı '## {TITLE}' bölümünde bir satırdır: '- açı: projenin o açıdan tanımı. Sözü: \"kullanıcının birebir sözü\"', "
          f"'- açı: {ABSENT}: nedeni' veya '- {CURRENT}: `baktığın dosya`'.")


def fault(repo, name, value, said):
    """What is wrong with one line; empty when it stands on what it claims."""
    absent = ABSENT_LINE.fullmatch(value)
    if name == CURRENT:
        files = re.findall(r"`([^`]+)`", value)
        if absent or not files:
            return f"{name}: kullanıcıya sorulmaz ve atlanmaz; kendin bak, baktığın dosyaların proje içindeki yollarını `yol` biçiminde yaz."
        try:
            for file in files:
                project_file(repo, file, "Güncel durum için gösterilen dosya")
        except ValueError as exc:
            return f"{name}: {exc}."
        return ""
    if absent:
        return "" if absent[1] else f"{name}: bu işte neden olmadığını yaz."
    found = re.fullmatch(r"(.*?)\s*\bSözü:\s*[\"“](.*)[\"”]", value)
    if not found:
        return f"{name}: satırın biçimi tanınmadı."
    description, quote = (owner_words.plain(owner_words.without_secrets(text)).strip(" .…!?,;\"'“”") for text in found.groups())
    if not re.search(r"\w", description):
        return f"{name}: projeyi bu açıdan tanımlayan kendi cümleni yaz."
    if description == quote:
        return f"{name}: tanım, kullanıcının sözünün kopyası; bu proje için ne demek olduğunu kendi cümlenle yaz."
    if len(re.findall(r"\S*\w\S*", quote)) < 2:
        return f"{name}: alıntı en az iki kelime olmalı."
    if not any(re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", text) for text in said):
        return (f"{name}: bu söz kullanıcının mesajlarında yok. Birebir sözünü yaz; başka bir klasörde açılmış oturumda söylediyse "
                "adımı `--conversation <o klasör>` ile başlat, hiç söylemediyse ona sor.")
    return ""


def described(repo, decisions, words):
    """The line of every angle, or a refusal that names everything still to be done."""
    texts = [re.sub(r"<!--.*?-->", "", item.read_text(encoding="utf-8-sig"), flags=re.S) for item in sources(decisions)]
    found = [parts[TITLE] for parts in map(plan_files.sections, texts) if TITLE in parts]
    if len(found) != 1:
        raise ValueError(f"'## {TITLE}' bölümü karar belgelerinin " + ("yalnız birinde olmalı. " if found else "hiçbirinde yok. ")
                         + "Açılar: " + ", ".join(ANGLES) + ". " + FORMAT)
    said = [owner_words.plain(owner_words.typed(text)) for file in words for _, text in owner_words.messages(file)]
    names = {owner_words.plain(name): name for name in ANGLES}
    rows, faults = {}, []
    for item in plan_files.bullets(found[0]):
        label, _, value = item.partition(":")
        name = names.get(owner_words.plain(label))
        if name is None or name in rows:
            faults.append(f"{label}: " + ("tanınmayan açı." if name is None else "birden fazla satır."))
            continue
        rows[name] = value.strip()
        faults.append(fault(repo, name, rows[name], said))
    if missing := [name for name in ANGLES if name not in rows]:
        faults.insert(0, "Eksik açılar: " + ", ".join(missing) + ".")
    if faults := [text for text in faults if text]:
        raise ValueError(f"Karar belgesindeki '## {TITLE}' bölümü tamam değil. " + " ".join(faults) + " " + FORMAT)
    return rows


def absent(rows):
    return [name for name, value in rows.items() if ABSENT_LINE.fullmatch(value)]
