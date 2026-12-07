# Mühendislik yaşam döngüsü

Global kurulumdaki `lifecycle.py`, yalnız açıkça etkinleştirilen Git çalışma kopyalarında otomatik hafıza araması ve kapanış denetimi yapar. Kişisel Beyin bağlarına dokunmaz. Projeye özgü kararlar proje kayıtlarında, genellenebilir teknik öğrenimler ayrı private engineering-memory deposunda tutulur.

PowerShell, ilgili proje dizininde:

```powershell
python "$HOME/.engineering-standards/engineering/lifecycle.py" enable
```

Projenin geçerli test komutları `engineering/checks.json` içinde belirlenebilir. Örnek (yalnız örnektir, gerçek projenin test komutu kullanılmalı):

```json
{"checks":[{"name":"unit tests","argv":["python","-m","unittest","discover","-v"]}]}
```

Komutlar incelendikten sonra aynı proje dizininde:

```powershell
python "$HOME/.engineering-standards/engineering/lifecycle.py" enable --approve-checks
```

Değişen projede onaylı kontrol yoksa başarılı kapanış kaydı oluşmaz. Kontroller gerçek çalışma kopyasında, shell kullanılmadan, her biri 10 saniye üst süreyle çalışır. Uzun süren kontroller mevcut CI'da ayrıca yürütülmelidir. Kapanış kanıtı HEAD, index, izlenen ve yok sayılmayan dosyaların içeriklerine bağlıdır. Alt modül ve sembolik bağlantı içeren veya boyut sınırını aşan ağaçlar bu yöntemle doğrulanmış sayılmaz. Yok sayılan dosyalar, dış servisler, çalıştırma ortamı ve bağımsız incelemenin semantik doğruluğu bu hash ile kanıtlanmaz.

İlk kullanıcı mesajı/tur başında ortak hafıza motoru ilgili adayları arar; yalnız concepts notlarının kısa sonuçları bağlama veri olarak verilir. Model mevcut görevden elde edilen öğrenimleri (kullanıcıdan ve AI'nın deneyiminden) değerlendirir, yeni veya güncellenen notu motorla kaydeder ve tur token'ıyla `reflect` çağırır. Yeni öğrenim yoksa gerekçe verir. Kapanış denetimi ilgili notun gerçekten değiştiğini, motor tarafından okunabildiğini ve son proje sürümüne ait değerlendirmeyi denetler. Bu kayıt içerik doğruluğunun, muhakemenin veya bağımsız denetçinin kanıtı değildir. Ham konuşmalar state'e kaydedilmez. Aynı işletim sistemi yetkilerine sahip ajan bu yerel state'i değiştirebilir; güvenlik sandbox'ı değildir.

Gerekli kontrol eksikse ilk Stop dönüşünde devam isteği verilir. Devam turunda tekrar denetlenir; sonsuz döngü kurulmaması için ikinci başarısızlık yerel state'te unverified kalır. Kesilen tur doğrulanmış sayılmaz. Birden fazla workspace veya bilinmeyen oturum kimliği olan hook otomatik kapsam seçmez. Aynı harness oturumunda eşzamanlı kullanıcı turları desteklenmez. Gerçek istemci hook teslimi ve izinleri her harness'ta ayrıca sınanmalıdır. Private hafızanın otomatik Git senkronizasyonu yalnız gözden geçirilip turda belirtilen not sürümlerini commit eder; aşağıdaki güvence sözleşmesini izler.

Son kapanış durumlarını incelemek için proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" status` çalıştır. `verified` yerel mekanik kontrollerin geçtiğini ifade eder, bağımsız semantik doğruluk veya başarı garantisi değildir.

Devre dışı bırakma: aynı proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" disable`.

Kaynak araştırması: [Coding Constitution doğrulama kapısı](https://github.com/pdewost/coding-constitution/tree/6d3006f6c16c1c62e974f4585b345fdd24bc4494/_skills/verify_gate) değişiklik sürümüne bağlı doğrulama ve bağımsız attestation ayrımı için incelendi. Burada dış denetim altyapısı kopyalanmadı; mevcut mekanizmalar sade biçimde genişletildi.

## Dört güvence

**Bilgi:** Not gövdesinde `Status: verified|hypothesis|rejected`, `Origin: user|experience|both`, `Evidence: ...`, `Scope: ...`, `Limits: ...` ayrı satırlarda yer alır. Eski biçimsiz notlar `unclassified` adaydır; reddedilenler otomatik hatırlamaya verilmez. `verified-claim` hatırlanan notun önceki doğrulama iddiasıdır; otomatik doğruluk garantisi değildir. Yeni verified not için bağımsız bilgi kanıtı gerekir. Yapısal denetim tek başına doğruluk kanıtı değildir.

**Karar izlenebilirliği ve bağımsız doğrulama:** Mevcut `engineering/checks.json` içine isteğe göre `assurance` nesnesi eklenir: `decision_records` mevcut proje karar/takip dosyalarının repo göreli yolları, `reviewer` ise `{ "path": "<proje dışındaki mutlak Python adaptörü>", "sha256": "<adaptörün SHA-256 değeri>" }`. `enable --approve-checks` aynı yapılandırmayı onaylar. Yeni bir karar veritabanı zorunlu değildir. Değişen projede kayıt yolları ve bağımsız kanıt olmadan tam kapanış gerçekleşmez. `reflect` her turda `--decision-review "kısa gerekçe"` ister; karar kayıtları sürüme bağlanır. Karar dosyası değiştiğinde kör devir kanıtı da gerekir.

Adaptör `python -I` ile proje dışı geçici dizinde çalışır. stdin UTF-8 JSON talebinde schema, nonce, project, version, decisions (yol/hash), vault, notes (yol/hash), required (`independent`, `handoff`, `knowledge` gerektiği ölçüde) bulunur. Adaptör gerçekten bağımsız kanıtı edinmeli (örneğin dış CI, bağımsız test oracle, izole başka ajan veya kör devir testi); stdout JSON yanıtı `{"request_sha256":"<stdin ham baytlarının SHA-256 değeri>","verdict":"pass","evidence":{"independent":"<denetlenebilir kanıt referansı>","handoff":"...","knowledge":"..."}}` olmalıdır. Yalnız istenen kategoriler zorunludur. Çıkış kodu, hash, verdict, kanıt alanları ve son dosya sürümü kontrol edilir. Adaptörün gerçek bağımsızlığı, onaylanan kodun ve yetki ortamının güvenilirliğine bağlıdır; aynı OS yetkisiyle çalışan yerel ajan karşısında güvenlik sınırı değildir. Her projede hazır bağımsız adaptör kurulmuş olduğu varsayılmaz. Gerçek bağımsız kanıt yoksa unverified kalır.

**Senkronizasyon:** Başlangıçta ve kapanışta otomatik; private origin kimliği `gh` ile doğrulanır. Yalnız turda gözden geçirilmiş notların kesin sürümleri commit edilir. Git commit'leri ve .git içindeki outbox kaydı kalıcıdır. Bir OS kilidi eşzamanlı sync işlemlerini ayırır; ayrışan geçmiş, ilgisiz staged dosyalar veya outbox dışı commit'ler otomatik itilmez, force yoktur. Ağ hatası yerel öğrenimi silmez; `pending` görünür ve sonraki tur veya `python lifecycle.py sync-memory` yeniden dener. Remote HEAD doğrulanmadan `synced` denmez. Çakışma elle/orkestratörce mevcut yetkilerle uzlaştırılır; commit öncesi yazılan niyet kaydı sayesinde commit/outbox arası kesinti tam eşleşen parent ve blob hash'leriyle otomatik kurtarılır. Eşleşmiyorsa paylaşım durur. Yerel kayıt ve dağıtık paylaşım kanıtları ayrıdır.

## Gerçek bağımsız inceleme ve deneyim doğrulaması

Mevcut harici Python adaptörü yanında `reviewer: {"kind":"codex","path":"<mutlak native Codex executable yolu>","sha256":"<dosya SHA-256>"}` kullanılabilir. `enable --approve-checks` ile gözden geçirilmiş yapılandırma onaylanır. Ayrı salt okunur Codex CLI oturumu mevcut kimlik doğrulamasını kullanır; önceden açık oturumu sürdürmez, proje hook'larını çalıştırmaz ve yerel kullanıcı yapılandırmasını yüklemez. Bu seçenek, ilgili proje verisini Codex'in işlemesine izin verildiğinde kullanılmalıdır; salt okunur mod gizli veriye erişimi tek başına engellemez. Native executable gerekir; Windows .cmd shell shim kabul edilmez. Sağlayıcı erişimi, model ve CLI sürümü gerçek ortamda doğrulanır. Yoksa kapanış doğrulanmış sayılmaz.

Karar kayıtları değiştiğinde ayrı bir taze oturum önceki sohbeti ve üreticinin açıklamasını görmeden proje kayıtlarından amaç, kararlar, kısıtlar ve devam noktasını çıkarır. Sonraki bağımsız inceleme bu yeniden kurmayı ve gerçek kaynakları değerlendirir. Kod değiştiğinde, öğrenim notu kaydedildiğinde veya anlamlı teknik deneyim raporlandığında öğrenme incelemesi de istenir. `reflect --experience` gerçek denemeler, başarı/başarısızlık, kullanıcı düzeltmesi ve kaynak referanslarının kısa, ayıklanmış özetidir. Not yoksa gerekçe incelenir. Hipotezler de paylaşım öncesi kalite incelemesinden geçer; doğrulanmış iddialarda ayrıca bilgi doğrulaması gerekir. Bu, EDV ve ExpeL'den uyarlanan bir mekanizmadır, makalelerdeki tüm deney protokollerinin yeniden üretimi veya performans garantisi değildir. Kaynaklar: https://arxiv.org/abs/2606.24428 , https://arxiv.org/abs/2308.10144 , https://developers.openai.com/codex/noninteractive/ .

Kritik kapılar kontrollü mutation testleriyle sınanır: reddedilen not filtresi, eski doğrulama kanıtı, eski tur token'ı ve onaysız Git commit koruması ayrı ayrı bozulur; ilgili regresyon testi gerçekten başarısız olmalıdır. Bu seçili negatif kontroller genel mutation coverage ölçümü değildir.

## FreeHand'den uyarlanan yerel kabiliyetler

Bağlayıcı üç belge, mevcut kullanıcı kararları ve kabul koşulları önceliklidir. FreeHand bağımlılık olarak eklenmedi. Kaynaklar (MIT, incelenen commit c6dbc2f34c87cfe62bab71ac62a9408dffc6135e): [hooks](https://github.com/microsoft/FreeHand/blob/c6dbc2f34c87cfe62bab71ac62a9408dffc6135e/src/freehand/hooks.py), [calltrace](https://github.com/microsoft/FreeHand/blob/c6dbc2f34c87cfe62bab71ac62a9408dffc6135e/src/freehand/runtime/calltrace.py), [snapshots](https://github.com/microsoft/FreeHand/blob/c6dbc2f34c87cfe62bab71ac62a9408dffc6135e/src/freehand/snapshots.py), [compaction](https://github.com/microsoft/FreeHand/blob/c6dbc2f34c87cfe62bab71ac62a9408dffc6135e/src/freehand/runtime/compaction.py). Uygulama bu repo için yeniden yazıldı; FreeHand tam transkript kaydı veya çalışma döngüsü kopyalanmadı.

Global etkin projelerde mevcut PreToolUse/PostToolUse hook'ları, Claude'da ayrıca PostToolUseFailure, yerel ayıklanmış olay kaydı üretir. Araç kategorisi, eşleştirilmiş kimlik, açık hata/exit durumu, zaman ve tuzlanmış içerik hash'leri; ham komut, yanıt, konuşma saklanmaz. Kapanış ve bağımsız inceleme gözlenen başarısızlıkları ve eksik eşleşmeleri görür. Gözlenen hata varsa öğrenim incelemesi tetiklenir; özet, eşleşmeyen çağrı ve kayıt hatası durumlarını da taşır. Bu tam API trace değildir; desteklenmeyen araçlar, hook kaçakları, async işleri ve semantik doğruluk kapsanmış sayılmaz. Araçları otomatik onaylamaz, yöntem dayatmaz, mevcut izin mekanizması değişmez. Yerel metadata güvenlik sandbox'ı değildir.

Etkin tur başında en çok 2000 izlenen dosya / 128 MiB için proje başına ortak, ayrı yerel Git nesne deposunda checkpoint denenir; aynı blob/tree tekrar saklanmaz; elle `python lifecycle.py checkpoint` ile de alınabilir. İzlenmeyen dosyalar, symlink/submodule ve Git index'in ayrı staged durumu kapsam dışındadır. Dosya içeriği yerel checkpoint'te saklanır; gizli veri içeren izlenen dosyaları da içerebilir, GitHub'a otomatik gönderilmez. Boyut aşımı, yarış veya hata halinde checkpoint unavailable olur; kullanıcıya gerçek güvence olarak sunulmaz. `python lifecycle.py recover-checkpoint ID --to YENI_DIS_DIZIN` yalnız yeni, proje dışı dizine hash doğrulamalı export eder. Orijinal çalışma ağacına veya Git index'ine yazmaz. Elle seçili değişiklikler karşılaştırılıp geri alınabilir. Otomatik silme/rollback yoktur; local engineering-state gözlem dizinlerini ve ilgili projenin checkpoint manifest/nesne deposunu ihtiyaç kalmadığında kullanıcı temizleyebilir. Nesne deposu tüm o proje checkpoint'leri tarafından paylaşılır. Checkpoint bir tam yedek değildir.

Claude/Codex SessionStart compact olayı mevcut aktif tur token'ını ve karar kayıtlarını yeniden sunar; önceki sohbeti tekrar saklamaz veya modelin compaction algoritmasını değiştirmez. Antigravity'nin belgelenmiş dosya tabanlı hook protokolünde compact olayı yok; bu yol desteklenmiyor. Üç istemcide canlı hook teslimi ayrıca doğrulanmalıdır.

## Gerçek Windows kurulumu: sorun giderme

7 Aralık 2026 tarihli üç ayrı geçici Git projesiyle yapılan ilk canlı denemede ortak belge kurulumu, özel engineering-memory deposunun kurulumu ve ilk Git push, yerel Beyin 3.22.0 kurulumu, native Codex CLI ile yapılandırılmış JSON probe ve proje yaşam döngüsü etkinleştirme başarılı oldu. Bu, tam üretim doğrulaması değildir.

- Codex masaüstünde User config > Hooks ekranında managed hook'lar güven onayı bekliyor ve kapalı görünüyordu; yalnız kendi doğruladığın hook komutlarını onayla ve etkinleştir. Uygulamayı yeniden başlatmak tek başına yeterli değil. Güncellemelerden sonra tekrar kontrol et. Native CLI PATH'te bulunmayabilir; bu testte uygulamanın `app/resources/codex.exe` dosyası ile JSON probe başarılı oldu. Masaüstü uygulamasının güncellenmesi executable yolu/hash'ini değiştirebilir; yeni sürümü inceleyip reviewer yapılandırmasını yeniden onaylamak gerekir.
- Claude Code'da otomatik recall, checkpoint, sync durumu ve 21 eşleştirilmiş araç çağrısı kaydedildi. Kapanış `Project changed during checks; evidence is stale` ile reddedildi. Git status'ta izlenmeyen Python bytecode önbellekleri görüldü. Bunlar olası neden; ignore ayarından sonraki tekrar test henüz yapılmadı. Geçici test projesinde `.git/info/exclude` içine `__pycache__/` ve `*.pyc` eklendi. Gerçek projede uygun `.gitignore` kullan; kaynak dosyalarını veya anlamlı test kanıtlarını doğrulamayı geçmek için yok sayma.
- Antigravity'de ilk denemede `recent: []` görüldü. Doğru klasörün tek workspace olarak açılması, hook etkinliği ve protokol teslimi incelenmeli; kesin kök neden henüz doğrulanmadı.
- Üç ayrı proje için `status` çıktısını görev bitince tekrar kontrol et. `enabled: true` yalnız proje politikasını, `recent: []` ise kayıtlı tur olmadığını gösterir. Kapanışın verified olması, gerçek öğrenim notunun remote'a ulaşması, yeni oturumda kendiliğinden recall ve karar sürekliliği ayrıca sınanmalı.
