# Engineering Standards

AI ile geliştirdiğim kendi projelerimde ortak bir mühendislik anlayışı oluşturmak için hazırladığım ilkeler. Amacım AI'ya bir işi nasıl yapacağını dayatmak yerine ne istediğimi, neden istediğimi ve hangi sınırlar içinde çalışması gerektiğini anlatmak.

Kendi projelerimde kullanmak için geliştirdim ama isteyen kullanabilir, geliştirilmesine katkıda bulunabilir.

## İlkeler

- [AI mühendislik ilkeleri](docs/ai-muhendislik-ilkeleri.md)
- [Kod mühendisliği ilkeleri](docs/kod-muhendisligi-ilkeleri.md)
- [Görev ajanı ilkeleri](docs/gorev-ajani-ilkeleri.md)

## Kurulum

Claude Code, Antigravity ve Codex'te bütün projelerim için bu şekilde kuruyorum. Git ve Python 3.10+ gerekli.

PowerShell:

```powershell
cd $HOME

if (!(Test-Path "engineering-standards")) {
    git clone https://github.com/Kallone62/engineering-standards.git
}

cd engineering-standards
git pull --ff-only
python engineering-standards/install.py install --global
python engineering-standards/install.py verify --global
python -m unittest discover -s engineering-standards -v
```

Güncellemek için:

```powershell
cd "$HOME/engineering-standards"
git pull --ff-only
python engineering-standards/install.py update --global
```

Kurulumdan sonra kullandığın uygulamaları yeniden başlat.

### Projelerde tam çalışma döngüsünü etkinleştirme

Global kurulum üç uygulamaya ortak ilkeleri ve hook'ları kurar. Otomatik mühendislik hafızası, öğrenme kaydı, proje kararlarının denetimi ve gelişmiş kapanış doğrulaması ise yalnızca ayrıca etkinleştirilmiş Git projelerinde çalışır. Global `verify` çıktısı bu özelliklerin proje için etkin olduğunu göstermez.

Önkoşullar:

- Ev dizininde, kendi README'sine göre kurulmuş ayrı ve özel `engineering-memory` deposu bulunmalı. Kişisel `beyin` deposu kullanılmaz. GitHub CLI (`gh`) kurulu ve özel hafıza deposuna erişim için yetkilendirilmiş olmalı.
- Projenin `engineering/checks.json` dosyasında gerçek teknik kontroller (`checks`: `name` ve `argv` alanlarına sahip komutlar), mevcut karar/takip dosyaları (`assurance.decision_records`: proje köküne göre yollar) ve bağımsız inceleyici (`assurance.reviewer`: proje dışındaki mutlak `path`, dosyanın SHA-256 değeri `sha256`, gerekirse `kind`: `python` veya `codex`) tanımlanmalı. Komutları ve inceleyiciyi onaylamadan önce incele; boş veya yapay başarı kontrolleri kullanma.

Her yazılım projesinin kök dizininde bir kez:

```powershell
$lifecycle = Join-Path $HOME ".engineering-standards/engineering/lifecycle.py"
python $lifecycle enable --approve-checks
python $lifecycle status
```

`status` sonucunda `enabled: true` ve `checks_approved: true` görülmeli. Proje kontrolleri veya inceleyici yapılandırması değişirse yeniden inceleyip aynı etkinleştirme komutuyla onayla.

Hafıza bağlantısını kontrol etmek için:

```powershell
python $lifecycle sync-memory
```

`status: synced` hafıza senkronizasyonunu doğrular. Ardından gerçek bir mühendislik görevi çalıştır ve `python $lifecycle status` ile son çalışma kaydında `status: verified`, dolu bir `verified_version` ve başarılı hafıza senkronizasyonu bulunduğunu doğrula. Bunlar yoksa tam çalışma döngüsü doğrulanmış sayılmaz.

Proje bazlı açık onay, ilgisiz Git depolarının ve kişisel hafızanın otomatik çalışma döngüsüne alınmaması için korunur.
