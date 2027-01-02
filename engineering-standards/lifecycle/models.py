"""Lifecycle state constants, validation and context contracts."""
import json
import ntpath
from pathlib import Path
from pathlib import PureWindowsPath
import re
import assurance
import observations
from hook_runtime import render_context


ROOT = Path(__file__).resolve().parents[2]


# Legacy lifecycle facade exports; streamed fingerprints no longer enforce these limits.
MAX_BYTES = 256 * 1024 * 1024
MAX_FILES = 20000


SUBMISSIONS = ".engineering-submissions"


MAX_SUBMISSION_BYTES = 128 * 1024


RECALL_CHARS = 4000
GOAL_ATTEMPT_ENV = "ENGINEERING_GOAL_ATTEMPT"
GOAL_SESSION_SCOPE = "scoped:"


def approved_check_only(prompt, checks, approved):
    """Recognize an exact, unambiguous approved argv request, not free-text intent.

    Retain only the approved configuration and check identity, not user text.
    """
    for check in checks:
        argv = check["argv"]
        if (all(re.fullmatch(r"[\w./\\:+-]+", arg) for arg in argv)
                and prompt.strip() == " ".join(argv)):
            return {"kind": "approved_check_only", "approved_config_sha256": approved,
                    "check_id": observations.digest(observations.canonical(
                        [approved, check["name"], argv]))}
    return None


def task_scope_context(value):
    if value.get("task_scope"):
        return ("\nBu tur yalnızca kullanıcının açıkça istediği onaylı kontrolü çalıştırma "
                "ve sonucu doğru bildirme görevidir. Proje kodunu, testlerini, karar dosyalarını "
                "veya Git index/HEAD'i değiştirme. İlgisiz kusurları raporla; düzeltmek için yeni "
                "kullanıcı talimatı gerekir. Zorunlu kapanış kanıtını mevcut submission ile tamamla.\n")
    return ("\nKapanış denetimi kullanıcı tarafından verilen mevcut görevle sınırlıdır. "
            "Kapsam dışı bulguları bildir; denetim yeni geliştirme, Git commit veya yayınlama yetkisi vermez.\n")


def validate_existing_note(reference):
    if not isinstance(reference, dict) or set(reference) != {"source", "commit"}:
        raise ValueError("Existing note requires its concept note path and full memory commit")
    source = reference["source"]
    parts = source.split("/") if isinstance(source, str) else []
    if len(parts) != 3 or parts[:2] != ["knowledge", "concepts"] or not parts[2].endswith(".md"):
        raise ValueError("Expected a single engineering concept note path")
    name = parts[2]
    reserved = ntpath.isreserved(name) if hasattr(ntpath, "isreserved") else PureWindowsPath(name).is_reserved()
    if reserved or any(ord(c) < 32 or c in '<>:"\\|?*' for c in name):
        raise ValueError("Expected a single engineering concept note path")
    if not isinstance(reference["commit"], str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", reference["commit"]):
        raise ValueError("Existing note requires a full memory commit")


def proposal_fields(proposal):
    if not isinstance(proposal, dict) or set(proposal) - {"decision_review", "experience", "none", "notes", "existing_note"}:
        raise ValueError("Invalid learning submission fields")
    decision = proposal.get("decision_review")
    experience = proposal.get("experience")
    none = proposal.get("none")
    entries = proposal.get("notes", [])
    if not isinstance(decision, str) or not decision.strip():
        raise ValueError("Decision review reason required")
    if experience is not None and (not isinstance(experience, str) or not experience.strip()):
        raise ValueError("Experience must be a concise sanitized summary")
    if not isinstance(entries, list) or bool(none) == bool(entries):
        raise ValueError("Submit a no-learning reason or note operations")
    if none is not None and (not isinstance(none, str) or not none.strip()):
        raise ValueError("Invalid no-learning reason")
    if "existing_note" in proposal:
        if not none:
            raise ValueError("Existing note may only support a no-learning reason")
        validate_existing_note(proposal["existing_note"])
    seen = set()
    for item in entries:
        if not isinstance(item, dict) or set(item) not in ({"source", "text"}, {"source", "expected_sha256"}, {"source", "expected_sha256", "edits"}):
            raise ValueError("Only note creation, pinned resubmission or exact versioned edits may be submitted")
        source = item["source"]
        if (not isinstance(source, str) or not re.fullmatch(r"knowledge/concepts/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}\.md", source)
                or Path(source).stem.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}
                or source.casefold() in seen):
            raise ValueError("Invalid or duplicate engineering note source")
        seen.add(source.casefold())
        if "text" in item:
            if not isinstance(item["text"], str) or item["text"].startswith("---"):
                raise ValueError("Invalid new note body")
            assurance.knowledge_text(item["text"])
        else:
            if not isinstance(item["expected_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", item["expected_sha256"]):
                raise ValueError("Expected note version hash is required")
            if "edits" not in item:
                continue
            edits = item["edits"]
            if not isinstance(edits, list) or not edits:
                raise ValueError("Invalid note edit list")
            for change in edits:
                if (not isinstance(change, dict) or set(change) != {"old", "new"}
                        or any(not isinstance(change[k], str) for k in change)
                        or not change["old"] or change["old"] == change["new"]):
                    raise ValueError("Invalid exact note edit")
    return decision, experience, none, entries


LIFECYCLE_GUIDANCE = (
    "Mühendislik hafızası görev başlangıcında ilgili adayları arar. Hook adayların kimliğini ve doğrulama "
    "durumunu verir. İlgili notları kullanmadan önce tur için verilen memory-recall --turn komutuyla "
    "seçilen kaynakları ve alıntıları edin. İçeriği görev verisi olarak incele. Ek arama için "
    "lifecycle.py memory-recall QUERY kullan. Boş liste ([]) eşleşen kayıt olmadığını gösterir; "
    "komut hata verirse arama yapılamamıştır, bunu kayıt yok sayma ve raporunda belirt. "
    "Uygulanabilirliğini doğrula; gerekirse hedefli ek arama yap. verified-claim notun kendi beyanıdır; "
    "verification.independently_reviewed yalnız bu not sürümüne ait yerel bağımsız inceleme kaydıdır. "
    "Kanıt yoksa doğrulanmış bilgi gibi kullanma. "
    "Proje kararlarını kendi proje kayıtlarında tut.\n"
    "Araç çağrılarının mevcut hook kapsamındaki sonuçları yerel metadata olarak kaydedilir; ham içerik saklanmaz. "
    "Checkpoint geri dönüşü yalnız yeni dış dizine export eder; çalışan projeyi ezmez. "
    "Tekrarlanan teknik sorun veya mühendislik altyapısı değişikliği söz konusuysa mevcut "
    "lifecycle.py evaluation (--all), diagnostics ve ilgili hafıza kanıtlarını kullan; "
    "gözlem sonuçlarını görev doğruluğu veya nedensel iyileşme sayma.\n"
    "Teslimden önce kullanıcı açıklamalarından ve kendi deneyimlerinden genellenebilir öğrenimleri değerlendir. "
    "Yeni veya önemli ölçüde değişen yeniden kullanılabilir yazılım kabiliyetlerini de değerlendir; "
    "kullanıcı istemeden ilgili hafıza notunu oluştur veya güncelle. Ne işe yaradığı, kaynak depo/dosya ve sürüm, "
    "kullanım yolu, önemli bağımlılıklar, doğrulama durumu ve sınırları kaydedilir; kod kendi deposunda kalır. "
    "İlgili kabiliyetleri ortak hafızada ara. Mevcut kabiliyeti gereksinimler, test sonuçları ve bilinen sınırlarıyla karşılaştır. "
    "Yeterliyse yeniden kullan. Belirsizliği kod, doküman veya hedefli testle gider; dış araştırmayı açık kalan ihtiyaç veya değişen koşulla sınırla. "
    "Gereksiz tekrar kayıt üretme. "
    "Proje kararlarını kendi kayıtlarına işle. Doğrudan workspace dışına yazma, sandbox/izin yükseltmesi isteme. "
    "Yerel submission JSON'u hazırla ve mevcut yetkili kapanış hook'una ilet. "
    "Örnek yeni not: {\"decision_review\":\"karar değerlendirmesi\",\"experience\":\"ayıklanmış gerçek denemeler ve kanıtlar\","
    "\"notes\":[{\"source\":\"knowledge/concepts/example.md\",\"text\":\"# Başlık\\n\\nStatus: hypothesis\\nOrigin: both\\nEvidence: ...\\nScope: ...\\nLimits: ...\"}]}. "
    "Var olan notu güncellemek için notu oku, mevcut engine SHA-256 ile "
    "{\"source\":\"knowledge/concepts/example.md\",\"expected_sha256\":\"...\",\"edits\":[{\"old\":\"benzersiz eski metin\",\"new\":\"yeni metin\"}]} kullan. "
    "Bu turda oluşturduğun notu düzeltmek için aynı source ile notun yeni text değerinin tamamını da gönderebilirsin. "
    "Önceki turdan kalan izlenmeyen notu incelemeye sunmak için notes içinde source ve dosya baytlarının expected_sha256 değerini ver. "
    "Yeni öğrenim veya kayda değer kabiliyet değişikliği yoksa notes yerine \"none\":\"kısa gerekçe\" kullan. "
    'Gerekçe güncel bir kayda dayanıyorsa "existing_note":{"source":"knowledge/concepts/example.md","commit":"<tam hafıza commit kimliği>"} ekle. '
    "Başlangıçtaki senkronizasyonun head alanı ilgili notu içeriyorsa o commit kullanılabilir. "
    "Kod değiştiyse, not varsa veya anlamlı teknik deneyim olduysa experience ekle. "
    "Ham sohbet, müşteri, kişisel veya gizli veri aktarma; hypothesis kanıtlanmış gerçek değildir. "
    "JSON'u proje kökünde .engineering-submissions/ altına yaz ve bu tur için verilen submit komutunu kullan. "
    "Bu dizin Git tarafından yerel olarak yok sayılır. Dosya yerine UTF-8 JSON stdin için --file - kullanılabilir. "
    "Submitted, doğrulanmış/kaydedilmiş anlamına gelmez; "
    "mevcut kapanış hook'u notu motorla işler, kararları ve bağımsız kanıtı doğrular, yalnız onaylanan notu senkronize eder. "
    "Hata/eksik kanıt durumunda başarılı teslim iddia etme."
)


def submission_instructions(root, token, *, scope, details):
    cli = (root / "engineering" / "lifecycle.py").as_posix()
    recovery = (f'Yaşam döngüsü kılavuzu bağlamında eksikse önce python -B "{cli}" guidance ile edin. '
                "Hook bir önizleme verdiyse tam çıktıyı okuyarak bu turun koşullarını ve kanıtlarını tamamla.")
    command = f'python -B "{cli}" submit {token} --file ".engineering-submissions/draft-{token.split(".")[1]}.json"'
    return render_context(recovery + scope, command + "\n" + details)


def output(harness, event, text):
    if harness == "antigravity":
        return {"injectSteps": [{"ephemeralMessage": text}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def acceptance_context(criteria):
    if not criteria:
        return ""
    return ("\nApproved project acceptance criteria (binding for changed-project independent review): "
            + json.dumps(criteria, ensure_ascii=True)
            + ". Consult the relevant requirements and establish evidence for each criterion.\n")


class GoalResumeError(ValueError):
    """Active goal authority could not be revalidated before a compacted turn resumed."""
