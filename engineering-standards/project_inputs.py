"""Capture owner inputs and prepare the fixed installation/revision objective."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import stat
from string import Template

import goal
import lifecycle as life
from clean_session import menu
from hook_runtime import read_text
from project_plan import QUEUE, decision_rows, path_in, registry, sha_file, windows_name_reserved

RUNTIME = Path(__file__).resolve().parent
IMPORTED_DECISIONS = "alinan-kararlar"
RISK = ("Standart kapanmış parçalarda doğrulanmamış hata kalmış olabilir. Dayandığın davranışı "
        "kullanmadan önce gözle ve önceki tamamlanmış spec'te bulduğun kusuru bulgu olarak kaydet.")
REVIEW = ("Bağımsız inceleme: önceki tamamlanmış bir spec'te gözlenen kusuru yapılandırılmış "
          "finding_review.new alanına yaz. description başlangıcında [spec:<kayıt kimliği>] ile ilgili "
          "spec kimliğini belirt. Aktif hedefe ait bağlayıcı bulgular için mevcut protokolü uygula. "
          "İşi yapanın kaydındaki düşünce kullanıcının niyetinden farklı görünüyor ama bir ölçütü bozmuyorsa kusur yazma: "
          "kind question ile 'Bunu böyle düşünmüş, ama şöyle mi yapmak istiyorduk?' diye sor. Soru orkestratöre gider, "
          "işi reddettirmez. Öncelik çalışan üründür: davranışı, güvenliği, veriyi veya bir ölçütü bozmayan kod temizliği "
          "önerisi ret nedeni değildir. Ret, gerçek kullanımda oluşabilecek ve ürünü, veriyi, güvenliği veya bir ölçütü "
          "bozan kusur içindir. Normal çalışmada nasıl oluşacağını gösteremediğin varsayımsal durumu findings alanına not et, "
          "ret nedeni yapma.")


def template(name):
    path = RUNTIME / name
    body = read_text(path)
    manifest = RUNTIME / "manifest.json"
    if manifest.exists() or manifest.is_symlink():
        record = json.loads(read_text(manifest))
        if life.sha(body.encode("utf-8")) != record.get(name + "_sha256"):
            raise ValueError(f"Kurulu proje şablonu değişmiş veya eksik: {name}")
    return body


def write_json(repo, name, value):
    path = path_in(repo, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    life.save(path, value)


def write_once(repo, name, content):
    path = path_in(repo, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def save_feedback_text(repo, text):
    if not text.strip():
        raise ValueError("Geri bildirim metni boş olamaz.")
    date = datetime.now(timezone.utc).date().isoformat()
    name = f"alinan-geri-bildirim/{date}-{secrets.token_hex(4)}.md"
    write_once(repo, name, text if text.endswith("\n") else text + "\n")
    return path_in(repo, name)


def sources(paths):
    files = set()
    for entry in paths:
        if any(part.is_symlink() for part in (entry.absolute(), *entry.absolute().parents)):
            raise ValueError(f"Bağlantılı karar kaynağı: {entry}")
        path = entry.resolve(strict=True)
        if path.is_dir():
            files.update(item for item in path.rglob("*") if item.suffix.lower() == ".md" and not item.is_dir())
        elif path.is_file() and path.suffix.lower() == ".md":
            files.add(path)
        else:
            raise ValueError(f"Karar veya geri bildirim .md dosyası olmalı: {entry}")
    if not files:
        raise ValueError("En az bir Markdown karar dosyası gerekli")
    return sorted(files, key=lambda p: p.as_posix())


def portable_decision_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name)
    return "_" + name if windows_name_reserved(name) else name


def external_decision_path(item, occupied):
    name = portable_decision_name(item.name)
    stem, extension = os.path.splitext(name)
    token = life.sha(os.fsencode(str(item)))[:8]
    number = 1
    while name.casefold() in occupied:
        suffix = token if number == 1 else f"{token}-{number}"
        name = f"{stem}-{suffix}{extension}"
        number += 1
    occupied.add(name.casefold())
    return f"{IMPORTED_DECISIONS}/{name}"


def capture(repo, paths, *, existing=(), update=False):
    rows = {row["path"]: dict(row) for row in existing}
    by_origin = {row["source"]: row["path"] for row in rows.values() if row.get("source") is not None}
    occupied = None
    for item in sources(paths):
        if item.is_symlink() or item.resolve() != item or not item.is_file():
            raise ValueError(f"Bağlantılı veya düzensiz karar dosyası: {item}")
        data = item.read_bytes()
        data.decode("utf-8-sig")
        source = None
        digest = life.sha(data)
        if item.is_relative_to(repo):
            name = item.relative_to(repo).as_posix()
            source = rows.get(name, {}).get("source")
        else:
            source = str(item)
            name = by_origin.get(source)
            is_new = name is None
            if is_new:
                if occupied is None:
                    folder = path_in(repo, IMPORTED_DECISIONS)
                    folder.mkdir(exist_ok=True)
                    occupied = {entry.name.casefold() for entry in folder.iterdir()}
                    occupied.update(Path(path).name.casefold() for path in rows
                                    if Path(path).parent.as_posix().casefold() == IMPORTED_DECISIONS)
                name = external_decision_path(item, occupied)
            target = path_in(repo, name)
            if is_new or not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as handle:
                    handle.write(data)
            elif sha_file(target) != digest:
                raise ValueError(f"Alınmış kararın proje içindeki tek kopyasını güncelle: {name}")
        if name in rows and not update and rows[name]["sha256"] != digest:
            raise ValueError("Kararlar değişti, revise gerekir: " + name)
        rows[name] = {**rows.get(name, {}), "path": name, "sha256": digest, "source": source}
    if len({name.casefold() for name in rows}) != len(rows):
        raise ValueError("Karar yolları Windows üzerinde çakışıyor")
    for name, row in rows.items():
        path = path_in(repo, name)
        if update:
            path.read_bytes().decode("utf-8-sig")
            row["sha256"] = sha_file(path)
    return list(rows.values())


def _record_existing(repo, path, baseline):
    if path.is_symlink() or path.resolve() != path:
        baseline[path.relative_to(repo).as_posix()] = ["link", str(path.resolve())]
        return False
    info = path.stat()
    if stat.S_ISREG(info.st_mode):
        baseline[path.relative_to(repo).as_posix()] = ["file", info.st_size, sha_file(path)]
    elif not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Mevcut dosya güvenle doğrulanamıyor: {path.relative_to(repo)}")
    return True


def existing_files(repo):
    """Snapshot content without copying existing files or descending into links."""
    baseline = {}
    if (repo / ".git").exists():
        raw = life.git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            path = repo / os.fsdecode(entry).rstrip("/")
            if not path.is_symlink() and not path.exists():
                continue
            _record_existing(repo, path, baseline)
        return baseline

    def unreadable(error):
        raise error

    for directory, folders, files in os.walk(repo, onerror=unreadable):
        folder = Path(directory)
        for name in [*folders, *files]:
            path = folder / name
            if name.casefold() == ".git":
                if name in folders:
                    folders.remove(name)
                continue
            if not _record_existing(repo, path, baseline) and name in folders:
                folders.remove(name)
    return baseline


def verify_existing(repo, baseline):
    for name, original in baseline.items():
        path = repo / name
        if original[0] == "link":
            unchanged = (path.is_symlink() or path.resolve() != path) and str(path.resolve()) == original[1]
        else:
            _, size, digest = original
            unchanged = (path.resolve() == path and not path.is_symlink() and path.is_file()
                         and (path.stat().st_size == size or
                              (name.casefold() == "agents.md" and path.stat().st_size > size))
                         and sha_file(path, prefix=size) == digest)
        if not unchanged:
            raise ValueError(f"Kurulum mevcut dosyayı değiştirdi veya taşıdı: {name}. "
                             "Bu dosya kurulumdan önce vardı ve sonradan değişti. "
                             "Projenin kullanıcısı olarak eski haline getirin ya da projeyi yeniden kurun.")


def setup_definition(action, feedback, *, mode=None):
    mode = mode or ("Kararları oku ve ürün projesini kur." if action == "init"
                    else f"Kullanıcının {feedback} dosyasındaki geri bildirimini uygula. Planı ve hedefleri güncelle.")
    constraints = Template(template("project-bootstrap.md")).substitute(
        mode=mode, runtime=RUNTIME.as_posix(), desk=menu(), registry=QUEUE, action=action,
        risk=RISK, review=REVIEW)
    return goal.spec({"objective": mode, "constraints": [constraints],
                      "acceptance_criteria": {
                          "project_check": "project.py check --lifecycle geçiyor. Bekleyen ürün soruları kayıtlı.",
                          "traceability": "Kararlar, iş sırası, spec'ler ve Goal Engine hedefleri uyumlu.",
                          "product_checks": "Kayıttaki ürün kontrol komutları ve çağırdıkları kod bağımsız olarak incelendi: "
                                            "mevcut izinler ve yaşam döngüsü sınırları içinde çalışıyor ve sınadıkları "
                                            "davranış kararlardan geliyor. Ürün henüz yokken kontrolün yakalamadığı "
                                            "durumlar ret nedeni değildir. Kararlara uygunluk, işler ve son denetim "
                                            "kapanırken ürünün kendisinde aranır.",
                          "handoff": "Başka bir ajan dosyalardan tek başına devralabiliyor."}})


def prepare_inputs(repo, action, paths):
    record = registry(repo) if path_in(repo, QUEUE).exists() else {}
    existing = decision_rows(repo, verify=action == "init", record=record) if record else []
    if action == "init":
        entries = capture(repo, paths, existing=existing)
        if existing and entries != existing:
            raise ValueError("Kuruluma kayıtlı kararlar korunur. Yeni girdi için revise kullan.")
        feedback = None
    else:
        source = paths[0].resolve(strict=True)
        if not source.is_file():
            raise ValueError("Geri bildirim bir Markdown dosyası olmalı")
        entries = capture(repo, paths, existing=existing, update=True)
        feedback = (source.relative_to(repo).as_posix() if source.is_relative_to(repo)
                    else next(row["path"] for row in entries if row["source"] == str(source)))
    if not existing or entries != existing:
        record["kararlar"] = entries
        if action == "init":
            write_once(repo, QUEUE, json.dumps(record, ensure_ascii=False) + "\n")
        else:
            write_json(repo, QUEUE, record)
    return setup_definition(action, feedback)
