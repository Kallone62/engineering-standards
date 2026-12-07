# Ortak Agentic Engineering Standardı — kurulum paketi v0.1

Üç ortak mühendislik belgesinin tek ana kaynağı bu reponun [docs/](docs/) klasörüdür. Başka projelere yerel, Git ile sürümlenebilir kopyaları kurulur. Standartların değişiklikleri bu merkezi repoda yönetilir. İlk belge sürümleri: AI v0.16, kod v0.4, görev ajanı v0.1.

## Kullanım

Gereksinimler: Python 3.10+ ve ana kaynağı indirmek için Git. Python harici paketleri, API anahtarları veya sürekli çalışan servis gerekmez. Windows örneğinde Python komutu sistemde `py -3` ise `python` yerine onu kullan.

Ana kaynağı bir kez indir:

```sh
git clone https://github.com/Kallone62/engineering-standards.git
cd engineering-standards
```

Mevcut hedef projenin kök klasörünü belirt:

```sh
python engineering-standards/install.py install "C:/Projeler/ornek-proje"
python engineering-standards/install.py verify "C:/Projeler/ornek-proje"
```

Kurulan dosyalar:

- `engineering/`: üç mühendislik belgesi ve içerik hash'lerini tutan manifest.json.
- `AGENTS.md`: Antigravity ve Codex için başlangıç talimatı.
- `CLAUDE.md`: Claude Code için eşdeğer başlangıç talimatı.
- Varsa kökteki `AGENTS.override.md`: Codex'in öncelikli dosyası da güncellenir.

Mevcut başlangıç dosyalarının kendi içerikleri korunur; yalnızca işaretli standart bloğu yönetilir. Değiştirilmiş standart belgeleri/blokları ve çakışan sahipsiz dosyalar ezilmez. Hedef proje dosyalarını incele ve kendi Git reposunda commit et. Projeye özgü kurallar ve takip dosyaları mevcut yerlerinde kalır. Betik kaynak repo dışında yalnızca belirtilen hedefe yazar; Git commit veya push işlemi yapmaz.

## Güncelleme

Merkezi repoda değişiklikleri incele ve kullanmak istediğin sürümü checkout et (örneğin mevcut main için `git pull --ff-only`). Ardından:

```sh
python engineering-standards/install.py update "C:/Projeler/ornek-proje"
python engineering-standards/install.py verify "C:/Projeler/ornek-proje"
```

Yükseltme açık bir işlemdir; uzak repodaki değişiklikler projelere kendiliğinden uygulanmaz. Yerel değişiklik nedeniyle hata alırsan farkları incele ve doğru sürümü belirle; betik bunları zorla silmez. Verify kurulu manifest ile belge ve blokların bütünlüğünü kontrol eder; en yeni uzak sürümün kurulu olduğunu veya bir modelin kurallara uyduğunu kanıtlamaz. Her dosya ayrı olarak güvenli değiştirilir; tüm kurulum bir dosya sistemi işlemi olarak atomik değildir. Beklenmedik I/O kesintisinde Git farkını incele.

Ajans Operasyonu reposundaki mevcut standart kopyaları, proje içi bağlantılar korunması için `docs/` altında kalır. Ajansın bu mevcut düzenindeki güncellemeler merkezi sürümden kontrollü olarak `docs/` belgelerine aktarılır; genel kurulum betiği bu eski düzeni otomatik dönüştürmez. Yeni projeler `engineering/` düzenini kullanır.

## Harness ve bağlam

Başlangıç dosyası üç belgenin metnini her ajana doğrudan enjekte etmez. Ana ajana oturum başlangıcında belgelerin tamamını okuma, alt ajana yalnız görev kapsamını kullanma talimatı verir. Belgelerin hangi bölümlerinin alt ajanlara gerçekten ulaştığını orkestratör doğrulamalıdır. Bazı harness'lar alt ajanlara başlangıç kurallarını otomatik miras bırakabilir; bu bir izolasyon garantisi değildir.

Proje kökünü çalışma alanı olarak aç. Mevcut global, alt klasör, GEMINI.md, .agents/rules veya .claude kurallarıyla olası çelişkileri değerlendir; betik bunları değiştirmez ya da anlamsal olarak denetlemez. Mevcut proje takip kayıtları yoksa ana ajan bunları ortak ilkelere uygun biçimde oluşturmalıdır. Yeni oturumda üç belgenin okunduğunu, alt göreve yalnız gerekli bağlamın verildiğini ve önceki sohbet olmadan devralmayı gerçek harness üzerinde doğrula. Bu teknik kabul henüz canlı test edilmemiştir.

Kaynaklar: [Antigravity kuralları](https://antigravity.google/docs/rules/), [Codex başlangıç talimatları](https://developers.openai.com/cookbook/examples/gpt-5/codex_prompting_guide), [Claude Code](https://code.claude.com/docs/en/overview).

## Test

```sh
cd engineering-standards
python -m unittest -v
```

Testler geçici örnek projelerde kurulum, güncelleme, doğrulama, tekrar çalıştırma ve çakışma korumasını kontrol eder. İlk yerel çalıştırmada 10 test geçti (Linux); Windows ve canlı harness testleri açık.
