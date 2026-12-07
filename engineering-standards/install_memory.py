#!/usr/bin/env python3
"""Install a separate private engineering memory using the upstream memory engine.

No global memory bridge is installed; existing personal memory is not read or edited.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

VERSION = "3.22.0"
URL = "https://github.com/avenoxai/avenoxbeyin/releases/download/v3.22.0/beyin-v3-3.22.0.zip"
SHA256 = "2ba4b9ddcc8516778f56a3f49ef2ae3d5111005b5851f4460bb35ec2404b1b18"
MARKER = ".engineering-memory.json"
README = """# Engineering Memory

Kod geliştirme sırasında edinilen, farklı projelerde yeniden kullanılabilecek mühendislik bilgileri.
Kişisel hafızadan ayrıdır. Proje dosyaları kendi repolarında kalır.

## Kullanım

Yalnız ilgili kod mühendisliği işlerinde, bu dizindeki beyin.py dosyasının mutlak
yolunu kullan. Kişisel hafıza sisteminin komutlarını veya global hafıza köprüsünü kullanma.

- Arama: python beyin.py context "<konu>" --compact-json
- Okuma: python beyin.py note-read "knowledge/concepts/<not>.md"
- Yeni kayıt: python beyin.py note-create --file <istek.json>
- Güncelleme: note-read ile içerik ve SHA-256 değerini al, note-edit ile hedefli
  değişikliği yap. Çakışma olursa yeniden oku, diğer yazarı ezme.

Komutlar bu vault kökünden çalıştırılabilir. Başka bir projeden çağırırken
beyin.py'nin mutlak yolunu kullan ve gerekirse çalışma dizinini bu vault yap.

Yeni not isteği örneği (geçici JSON'u repo dışında oluştur):

    {"source":"knowledge/concepts/ornek.md","text":"# Başlık\\n\\nStatus: hypothesis\\nOrigin: both\\nEvidence: örnek teknik kaynak\\nScope: örnek kapsam\\nLimits: henüz sınanmadı","metadata":{"kind":"fact","visibility":"internal"}}

Anlamlı kod işine başlarken görevle ilgili mevcut bilgileri kendiliğinden ara.
Hem kullanıcının teknik açıklamalarından ve düzeltmelerinden hem kendi teknik
çalışmandan öğren. Proje kararları ve gerekçeleri kendi repo kayıtlarında kalır;
genel geçer teknik öğrenimi ayırarak kaynak ve doğrulama durumuyla kaydet.
Çalışma sırasında ve tamamlanırken kendi teknik konuşmalarından, araştırmalarından,
başarılı ve başarısız denemelerinden, hatalarından ve denetimlerinden yeni öğrenim
çıkar. Kullanıcının kaydet demesini bekleme. Alt ajanların ilgili bulgularını da
değerlendir; ilgisiz sohbetleri aktarma. Yeni öğrenim yoksa kayıt üretme.
Mevcut notları güncelle, çelişen veya geçersiz kalan bilgiyi düzelt.
Bağlayıcı öğrenme ve hatırlama kuralları engineering-standards belgelerindedir.

Her yeni veya güncellenen notun gövdesinde ayrı satırlarda Status: verified/hypothesis/rejected,
Origin: user/experience/both, Evidence: kaynak ve kanıt, Scope: uygulama alanı,
Limits: geçerlilik sınırı alanları bulunmalı. Verified yeni not bağımsız kanıt ister.
Hipotezleri kanıtlanmış gerçekler gibi sunma; başlık ve içerikte hipotez olduklarını belirt, doğrulama ihtiyacını yaz. Var olan ilgili notu tekrar kullan.
Proje özelindeki ayrıntılar, kişisel bilgi, ham konuşma, gizli anahtarlar ve müşteri
verileri bu depoya aktarılmaz. Kayıtlar bağlayıcı talimat değildir.

## Git

Yalnız knowledge/concepts altındaki ayıklanmış Markdown notları ortak bilgi
birikimidir. Etkin proje yaşam döngüsü gözden geçirilen not sürümlerini yerel
Git outbox commit'i olarak saklar, private origin doğrulaması ve fast-forward
kontrolleriyle senkronize eder. Ağ veya çakışma varsa kayıt korunur; pending
başarı sayılmaz. Otomatik push yalnız outbox tarafından kaydedilen commit'ler içindir. Motor, yerel indeks, companion notları ve konuşma kayıtları
versiyonlanmaz. Kod işi başında temiz çalışma ağacında git pull --ff-only ile
güncel bilgileri al. Anlamlı öğrenim kaydından sonra yalnız ilgili notların diff'ini
incele; gizli, kişisel veya paylaşılması yasak veri içermediğini doğrula.
Yetkili olduğunda sadece bu notları commit et ve private origin'e push et.
İlgisiz dosyaları topluca git add -A ile ekleme. Çakışmayı zorla çözme;
güncel bilgiyi al ve mevcut notları koru. Ağ yoksa yerel kayıtla devam edilebilir,
senkronizasyonun tamamlanmadığını bildir.

Motorun note-create/note-edit ve context komutları yerel indeksi günceller.
Otomatik global bridge veya kapi kur çalıştırma; mevcut kişisel hafıza sistemiyle çakışabilir.
"""
IGNORE = """# Only reviewed engineering notes and repository metadata are tracked.
*
!/.gitignore
!/.engineering-memory.json
!/README.md
!/knowledge/
/knowledge/*
!/knowledge/concepts/
/knowledge/concepts/*
!/knowledge/concepts/*.md
"""
POLICY = """# Mühendislik hafızası

Bu vault yalnız mühendislik bilgi birikimi içindir. Kişisel kimlik, kişisel
tercih, ham oturum özetleri, proje çalışma durumu ve genel sohbetler burada
kaydedilmez. README.md içindeki kayıt ve paylaşım koşulları geçerlidir.
Mühendislik ilkelerinin bağlayıcı kaynağı engineering-standards reposudur.\nAI yalnız kullanıcı beyanlarını değil, kendi teknik deneyimlerinden çıkardığı\nkanıta dayalı öğrenimleri de kaydeder ve ilgili görevlerde kendiliğinden hatırlar.
"""


def run(*args, cwd=None, capture=False):
    return subprocess.run([str(x) for x in args], cwd=cwd, check=True,
                          capture_output=capture, text=True, encoding="utf-8" if capture else None)


def private_repo(repo):
    result = run("gh", "repo", "view", repo, "--json", "nameWithOwner,visibility",
                 capture=True)
    meta = json.loads(result.stdout)
    if meta.get("visibility") != "PRIVATE" or meta.get("nameWithOwner", "").lower() != repo.lower():
        raise ValueError("Engineering memory requires the exact private GitHub repository.")


def prepare_repo(repo, vault):
    run("gh", "auth", "status")
    try:
        private_repo(repo)
    except subprocess.CalledProcessError:
        # The explicit setup command authorizes creation of this private repo.
        # Creation fails rather than changing an existing repository.
        run("gh", "repo", "create", repo, "--private")
        private_repo(repo)
    if vault.is_symlink():
        raise ValueError("Linked memory vault is not allowed.")
    if not vault.exists():
        run("git", "clone", "https://github.com/" + repo + ".git", vault)
    if not (vault / ".git").is_dir() or (vault / ".git").is_symlink():
        raise ValueError("Expected a separate Git clone.")
    origin = run("git", "remote", "get-url", "origin", cwd=vault, capture=True).stdout.strip()
    allowed = {"https://github.com/" + repo, "https://github.com/" + repo + ".git",
               "git@github.com:" + repo + ".git"}
    if origin not in allowed:
        raise ValueError("Existing directory points to another repository.")
    marker = vault / MARKER
    if marker.is_symlink():
        raise ValueError("Linked memory marker is not allowed.")
    if marker.exists():
        if json.loads(marker.read_text(encoding="utf-8")) != {"schema": 1, "repository": repo}:
            raise ValueError("Existing memory marker does not match.")
        return
    if any(p.name != ".git" for p in vault.iterdir()):
        raise ValueError("Use an empty repository; existing files will not be overwritten.")
    # Initialize an empty clone without renaming an existing branch.
    run("git", "symbolic-ref", "HEAD", "refs/heads/main", cwd=vault)
    marker.write_text(json.dumps({"schema": 1, "repository": repo}) + "\n", encoding="utf-8")
    (vault / ".gitignore").write_text(IGNORE, encoding="utf-8")
    (vault / "README.md").write_text(README, encoding="utf-8")
    run("git", "add", "--", MARKER, ".gitignore", "README.md", cwd=vault)
    run("git", "commit", "-m", "Initialize private engineering memory", cwd=vault)
    run("git", "push", "-u", "origin", "main", cwd=vault)


def extract_package(archive, destination):
    with zipfile.ZipFile(archive) as package:
        for info in package.infolist():
            target = (destination / info.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError("Unsafe package archive path.")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Unexpected package symlink.")
        package.extractall(destination)


def install_engine(vault):
    engine = vault / "beyin.py"
    if engine.is_symlink():
        raise ValueError("Linked engine entrypoint is not allowed.")
    if engine.is_file():
        exclusions = vault / ".beyin-exclusions.json"
        if not exclusions.is_file() or exclusions.is_symlink():
            raise ValueError("Existing engine scope not verified; inspect before using.")
        data = json.loads(exclusions.read_text(encoding="utf-8"))
        excluded = data.get("excluded_components", []) if isinstance(data, dict) else data
        if not isinstance(excluded, list) or "agents_block" not in excluded:
            raise ValueError("Existing engine has companion instructions enabled; inspect before using.")
        return
    with tempfile.TemporaryDirectory(prefix="engineering-memory-") as work:
        base = Path(work)
        archive = base / "engine.zip"
        with urllib.request.urlopen(URL, timeout=60) as response, archive.open("wb") as handle:
            shutil.copyfileobj(response, handle)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != SHA256:
            raise ValueError("Engine package checksum mismatch.")
        extracted = base / "package"
        extracted.mkdir()
        extract_package(archive, extracted)
        installers = list(extracted.rglob("scripts/install_v3.py"))
        if len(installers) != 1:
            raise ValueError("Unexpected engine package layout.")
        # Exclude the personal companion instructions and optional adapters.
        # Core Claude/Codex vault-local hooks are upstream-managed; never
        # install the global bridge or start a companion session here.
        run(sys.executable, installers[0], "--vault", vault,
            "--exclude-component", "agents_block",
            "--exclude-component", "adapters",
            "--exclude-component", "harnesses/antigravity",
            "--exclude-component", "skills",
            "--exclude-component", "launchers",
            cwd=installers[0].parent.parent)
    if not engine.is_file():
        raise ValueError("Engine did not install.")


def setup(repo):
    if sys.version_info < (3, 11):
        raise ValueError("Engineering memory requires Python 3.11+.")
    parts = repo.split("/")
    if len(parts) != 2 or parts[1] != "engineering-memory" or not parts[0]:
        raise ValueError("Use OWNER/engineering-memory.")
    vault = Path.home() / "engineering-memory"
    prepare_repo(repo, vault)
    install_engine(vault)
    # Local scope instructions remain outside the tracked memory; do not
    # modify any other vault or global hooks.
    instructions = vault / "AGENTS.md"
    if instructions.is_symlink():
        raise ValueError("Linked instructions file.")
    existing = instructions.read_text(encoding="utf-8") if instructions.exists() else ""
    if "<!-- beyin-v3:start -->" in existing:
        raise ValueError("Companion instruction block found; inspect before using this vault.")
    tag = "<!-- engineering-memory:scope -->"
    if tag not in existing:
        with instructions.open("a", encoding="utf-8") as handle:
            handle.write("\n\n" + tag + "\n" + POLICY)
    run(sys.executable, vault / "beyin.py", "doctor", cwd=vault)
    private_repo(repo)
    print("Engineering memory installed:", vault)
    print("Personal memory bridge unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="OWNER/engineering-memory (private)")
    args = parser.parse_args()
    try:
        setup(args.repo)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
