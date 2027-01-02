# Project Engine — kararlardan ürün teslimine

Project Engine, Markdown kararlarından projeye özgü bir iş sırası ve Goal Engine hedefleri çıkarır. Bir iş, Goal Engine’in doğrulanmış tamamlanma makbuzuyla ilerler. Lifecycle kontrolleri, bağımsız inceleme ve hafıza mevcut mekanizmalarla yürür.

## Önce kullanıcıyı anlamak

Karar belgeleri kullanıcıyla yapılan sohbetten çıkar. Konuşan ortak bu sohbeti [project-understanding.md](../engineering-standards/project-understanding.md) yönergesine göre yürütür ve kararları orkestratöre verir. Claude ve Codex ana oturumları yönergenin yerini oturum başında öğrenir. Orkestratör her işe, kararlardan ve tercihlerden yalnız o işi etkileyenleri nedenleriyle aktarır. İşi yapan niyeti anlayıp kararlar içinde en iyi yolu seçer; kararı değiştirecek bir öneriyi uygulamaz, kaydına yazar. `init`, geri anlatım, tahmin sınavı ve örnek adımları `project.py understand` ile kapanmadan yeni proje kurmaz. Geri anlatım, karar belgesindeki `## Açılar` bölümü projeyi `project_angles.py` içindeki her açıdan tanımlamadan başlamaz: tanım kullanıcının birebir sözüne dayanır, işle ilgisi olmayan açı nedeniyle yazılır ama çekirdek açılar atlanamaz, güncel durum bakılan dosyaları gösterir. Motor sözün ve dosyanın varlığına bakar. Sözün açıyla ilgisini, tanımın o sözden çıkıp çıkmadığını ve bu ürüne ait olup olmadığını, "bu işte yok" nedenini, motorun açtığı, komut ve web erişimi olmayan ayrı bir oturum okur (`project_angle_review.py`): önce araçsız Claude, limiti doluysa salt okunur Codex. "Bu işte yok" satırı varsa denetçiye kullanıcının bu konuşmalardaki bütün mesajları gider. Olumsuz hükümde, denetçi sonuç vermediğinde veya iki limit de doluyken geri anlatım başlamaz. Denetçinin gördüğü değişmedikçe hüküm geçerlidir, reddedilen satır aynı tanım ve sözle yeniden okunmadan reddedilir; `init` model çağırmaz. Bu okuma denetim modundan bağımsızdır, `kapali` modda da yapılır. Bölüm sonradan değişirse geri anlatım yeniden yapılır. Aynı belgelerdeki tek `## Şekil` bölümü de geri anlatımdan önce hazır olmalıdır (`project_shape.py`): ürünü baştan sona anlatan bir iki paragraf ve kullanıcının ürünü anlatan sıfatları, her biri birebir sözüyle. Paragrafın ürünün tek ana fikriyle başlaması, kullanıcının bugün bunun yerine ne kullandığı ve ne eksik olursa ürünü kullanmayacağı yönergeyle sorulur, kodla aranmaz. Motor sözlerin varlığına açılardaki yoldan bakar. Açıların denetçisi bölümü aynı okumada görür: her sıfatın tanımı gösterdiği sözden çıkıyor mu, paragraf kullanıcıya söylemediği bir şey atfediyor mu? Üslup ve ürün yorumu ona sorulmaz. Hüküm açılarınkiyle aynı yerde ve aynı kuralla saklanır. Denetçi bölümü okumaya başlamadan önce onaylanmış geri anlatım geçerli kalır, çünkü o metni kullanıcının kendisi onayladı; sonraki geri anlatımda okunur. Onaylanan metin kullanıcının anlama kaydında saklanır ve onay ona bağlıdır: bölüm değişirse geri anlatım yeniden yapılır. Bölüm en çok 3000 harftir; uzunu kesilmez, yeniden yazdırılır. Bölüm paragraflardan ve ardından gelen maddelerden oluşur; başka satır, kod bloğu ve denetlenmeyen `Sözü:` kabul edilmez. Kurulu projede bölüm geri bildirim turunda değişirse `project.py plan` sözleri kullanıcının konuşma kayıtlarında ve ham geri bildiriminde yeniden arar; var olan bölümün silinmesini kabul etmez. Planlama oturumu kapanınca aynı denetçi değişen bölümü okur, reddederse plan nedeniyle geri döner. Ürün ya da güncelleme bitince motor "Şekil değişti, yeni hâlini anlat" der; kullanıcının `told` veya `accept` cevabı yeni metinle birlikte anlatım kaydında (`anlatilan`) saklanır. Bu, ayrı bir durak değildir. Bölümü olmayan eski onay geçerli kalır; bölüm sonradan eklenirse geri anlatım yeniden yapılır. Adımların ilk ikisinde kullanıcının, adımın başladığı oturumda ondan sonra yazdığı son mesaja bakar. O mesaj yalnız kesin onay sözü değilse proje yarım onaylı kurulur: ilk ürün işi prototip olur ve sorusu sonraki bütün işleri bekletir. Bu soru, prototip bittikten sonra kullanıcıdan proje klasöründe veya kurulumda kayıtlı konuşma klasörlerinde bir mesaj gelmeden cevaplanmış sayılmaz; motor mesajın içeriğine bakmaz. Soru sonradan değişirse eski yanıt geçersizdir.

## Başlatma ve geçerli onaylar

`init` ve `run` harness’i açmadan önce mühendislik hafızasını eşitler. Motor origin kimliğini, özel depoya erişimi, yerel ve uzak geçmişi ve uzak `main` ucunu denetler. Gönderilecek onaylı commit yoksa Git gönderim yolunu `--dry-run` ile yoklar. Denetim başarısızsa komut nedeni bildirir. Hafıza deposunun fetch ve push origin adreslerini, `main` dalını ve Git/GitHub kimlik bilgilerini denetleyip aynı komutu yeniden çalıştır. Uçlar eşleştiğinde yalnız izlenmeyen kavram notlarının bulunması kurulumu engellemez.

İnceleyici bir öğrenim notuna gerçekten ihtiyaç olduğunu saptarsa ve Stop isteğinde ne sunulan not ne de commit referansı varsa yerleşik Codex inceleyicisi bu engeli `learning.missing_note_reference` olarak bildirebilir. Aynı mekanik kanıtla ardışık turlarda bu engelin yinelenmesi veya önceki engelin kimliğiyle hâlâ giderilmediğinin doğrulanması `stalled` üretir. Gerekçeli bir `none` teslimi geçerlidir.

Ortak standartları kur veya güncelle. Proje kendi Git çalışma kopyasında olmalı. Yeni bir projede `git init` yeterli. Native CLI kimliğini ve hook güven onayını tamamla.

Bir harness sohbetinde karar dosyalarını gösterip projeyi başlatmasını isteyebilirsin. Orkestratör, verilen yetki ve süre içinde kurulu `project.py` komutunu proje kökünde çalıştırabilir. Goal Engine ayrı native CLI turları açar. Native CLI deneme işaretini hook’lara ilettiğinde, host aynı oturum kimliğini kullansa bile yönetilen denemenin kaydı üst sohbetten ayrı tutulur. Üst sohbet, yürütme bitene kadar aynı çalışma kopyasına yazmamalı. Yönetilen bir turdan ikinci bir Goal Engine yürütücüsü başlatılamaz. Host iç içe CLI çalıştırmayı reddederse yürütme durur ve mevcut izinler geçerlidir.

```powershell
$engine = "$HOME/.engineering-standards/engineering"
python "$engine/project.py" init --decisions ./kararlar --minutes 120
```

`init` ve `run`, ilk turdan önce kurulum boyunca korunan dosyaları ve native CLI yolunu denetler. Çalıştırılabilir dosyayı `--executable` ile seçebilirsin. Windows’ta Codex için PATH ve ardından `%LOCALAPPDATA%\OpenAI\Codex\bin\<sürüm>\codex.exe` aranır. Korunan dosya değişmiş veya taşınmışsa `status` dosya adını gösterir. Dosyayı eski haline getir ya da projeyi yeniden kur.

Hook’ların çalıştığının kanıtı ilk gerçek turun makbuzudur. Makbuz açılmamışsa motor ikinci turu başlatmadan durur. Codex’te `/hooks` ile güncel tanımları inceleyip güveni yenile. `install.py update` hook tanımını değiştirdiğinde ilgili harness’ı bildirir. [Codex hook güveni](https://learn.chatgpt.com/docs/hooks)

Aynı hedefin art arda iki doğrulanmamış turunda aynı kontroller aynı ileti ve aynı çıktıyla düşerse motor `stalled` durumunda durur. Projedeki başka dosyaların değişmesi bu koşulu sıfırlamaz. `project.py status` çıktısındaki `son_durum.reason` hangi kontrol için kullanıcının müdahalesi gerektiğini gösterir. unittest veya pytest çıktısında yalnız özet satırındaki test süresi değişiyorsa motor art arda üçüncü turda durur. Çıktının başka bir yeri değişirse motor çalışmayı sürdürür. Çıktısı her turda başka bir nedenle değişen (geçici ad, saat, başka araçların süreleri), hatanın yerini test adı ya da proje dosyası satırıyla göstermeyen veya 64 KB'ı aşan kontrolde takılma çıktıdan anlaşılmaz; aynı kontrol altı tur üst üste kırmızı kalırsa ürün işi durmadan [güçlü modele](#her-işin-modeli-ve-takılan-iş) geçer. Ürün işi kullanıcısına gelmeden önce [yükseltme sırasından](#her-işin-modeli-ve-takılan-iş) geçer.

Bağımsız inceleme aynı açık bulguyu veya aynı engel gerekçesini art arda bildirirse motor ilgili mekanik kanıtı karşılaştırır. Engel ve kanıt aynı kaldığında `stalled` gerekçesi aynı yükseltme sırasına girer. Giderilmiş bir bulgu, değişen mekanik kanıt veya önceki engelin yerini alan farklı bir bulgu yeni değerlendirmeye izin verir.

Kurulum incelemesinde `mechanical_evidence.project_setup` alanı Project Engine’in proje dışında tuttuğu, hedefe bağlı kayıttan üretilir. İlk kurulumda özgün yollar, dosyaların uzunluk ve SHA-256 değerleri (bağlantılarda hedef yol) ile güncel karşılaştırmanın sonucu gönderilir. AGENTS.md için özgün baytlar önek olarak doğrulanır ve güncel dosyanın özeti ayrıca verilir. Eklenen metnin uygunluğunu inceleyici değerlendirir. Kurulum ve revizyonda karar kayıtları kullanıcının girdileriyle karşılaştırılır. Revizyonda önceki iş sözleşmelerinin özetleri ve doğrulanmış bulgu sicili de inceleyiciye ulaşır.

`--decisions` birden fazla Markdown dosyası veya klasör alır. Proje içindeki kararlar yerinde kalır. Dışarıdaki kararlar `alinan-kararlar/` klasörüne özgün adlarıyla alınır. Windows’ta geçersiz karakterler düzeltilir, ad çakışırsa kısa bir ek kullanılır. Kaynak yolu ve SHA-256 kaydedilir. Sonraki değişiklikleri proje içindeki kopyada yap. İlk kurulumda kaydedilmiş dosyalar aynı yolda ve içerikte kalmalı. Mevcut `AGENTS.md` dosyasında gerekirse sona kısa bir yönlendirme eklenebilir. Denetim yer ve içerik değişikliğini saptadığında kurulum kapanmaz. İşletim sistemi düzeyindeki yazma izinleri mevcut harness kurallarına bağlıdır.

Bu çağrı kurulumu doğrular ve kalan süreyle ürün hedeflerine geçer. Mevcut onaylı `engineering/checks.json` aynen kullanılır. Yeni projede `init`, proje sözleşmesi kontrolünü ve karar kaydını mevcut lifecycle onay işlemiyle etkinleştirir. Kurulum ajanı ürün kontrol komutlarını proje kaydındaki `urun_kontrolleri` alanına yazabilir. Project Engine kendi yönettiği politikaya bu komutları ancak kayıt, bağımsız inceleme dahil doğrulanmış kurulum veya revizyon makbuzuyla birebir eşleştiğinde ekler. Sonradan değişen kontrol listesi yeniden `revise` ile doğrulanır. `status` başlangıç çağrısını, uygulanan politika özetlerini ve ürün kontrol onayının makbuzunu gösterir.

Tek araçla yürüyen yeni projede (`--harness codex` veya `claude`) aynı aracın kurulu native sürümü, ayrı ve salt okunur bir bağımsız oturum için sabitlenir; işi onaylayanın farklı model olması gerekmez. Claude denetçisi `sonnet` ile yalnız proje dosyalarını ve web sayfalarını okur, dosya yazamaz, komut çalıştıramaz; kontrolleri motor çalıştırır ve sonuçlarını ona verir. Web erişimi, daha önce kurulmuş Claude denetçili projelerde de geçerlidir. Başka bir inceleyici istersen ilk çağrıda `--reviewer` ile proje dışındaki native Codex veya Claude executable'ını ya da lifecycle uyumlu Python adaptörünü belirt. Diğer harness’larda mevcut politika bir inceleyici sağlamıyorsa aynı seçenek gerekir. Mevcut politika onaysız, değişmiş veya inceleyicisi eksikse, ya da onaylı bir ürün kontrolü sunmuyorsa, o politikanın yetkili lifecycle yapılandırması tamamlanmadan ilgili iş ilerleyemez. [Lifecycle kullanımı](lifecycle.md) · [Bağımsız güvence](lifecycle/assurance.md)

### Codex veya Claude güncellendiğinde

Aşağıdaki kural, motorun kendisinin seçtiği Claude denetçisi için de aynen geçerlidir. `automatic_codex` alanı iki araçta da motorun otomatik seçimini gösterir.

17 Aralık 2026’daki denemede Codex güncellemesi `bin/79f2a96ec42073e9` klasörünü kaldırıp `bin/f97869c762977708` klasörünü oluşturdu. Bu yüzden sabitlenmiş inceleyiciye erişilemedi. Artık kurulumda Project Engine’in kendisinin seçtiği Codex silinirse veya aynı yoldaki dosyanın SHA-256 özeti değişirse, kullanıcının olağan `run` çağrısı ya da yarım kalan kurulumu sürdüren `init` güncel Codex’i ilk ajan turundan önce bulup onaylar. Ek işlem gerekmez. Codex bulunamazsa kurulumu kontrol edip projeyi yeniden sürdürün.

`status` çıktısındaki `onaylar` bölümünde ilk kurulumun `automatic_codex` alanı seçim kaynağını gösterir. Her `reviewer_repin` olayı kullanıcı çağrısını, önceki ve yeni politika özetlerini, `old_reviewer` ve `new_reviewer` içinde iki dosyanın yollarını ve SHA-256 özetlerini saklar. Hedef aynı kimlikle sürer. Ürün kontrolleri henüz onaylanmadan çalışma ağacı değişmişse kurulum hedefi yeni sürümde tekrar doğrulanır.

`--reviewer` ile seçilen dosyalar, dışarıdan yönetilen politikalar ve seçim kaynağı kaydedilmemiş eski kurulumlar otomatik değiştirilmez. Kullanıcı aynı Codex yolunu açıkça seçmiş olabileceğinden yol tek başına seçim kaynağını kanıtlamaz. Bu durumda onaylanan dosyayı aynı konuma geri yükleyin.

## Proje kendi düzenini seçer

Project Engine depo kökündeki `.engineering-project.json` dosyasını bulur. Bu kayıt, makinenin işleyeceği ilişkileri ve belgelerin yollarını taşır. Spec ve devir belgelerinin içeriğini projeye göre düzenle. Bir ürün belgesi birden fazla işin sözleşmesini taşıyabilir. İş doğrudan bir belgeye ya da `bolum` alanıyla Markdown başlığının altındaki metne bağlanabilir. Devir metni de `devir_bolumu` ile aynı belgeden seçilebilir. ICM örnekleri, bilginin tek evi, göreve doğrudan yönlendirme, sorumluluğa göre düzen, küçük bağlam ve çalışma kuralları ile ürünün ayrımı için isteğe bağlıdır.

Aşağıdaki makine kaydı, ortak bir ürün belgesinden yararlanan küçük bir projeyi örnekler. Dosya adlarını ve iş kimliklerini projeye göre seç.

```json
{
  "kayitlar": {
    "sorular": "Kullanıcının karar bekleyen soruları.json",
    "bulgular": "kanıt/bulgular.json",
    "bulgu_girdileri": "kanıt/inceleme notları.json",
    "sistem_kararlari": "tasarım/Teknik seçimler.json",
    "devir": "Ürün.md",
    "devir_bolumu": "Ürünü açma",
    "duzeltmeler": "kanıt/onarım"
  },
  "sira": [
    {
      "id": "Özet",
      "spec": "Ürün.md",
      "bolum": "Özet görünümü",
      "hedef": "işler/özet.json",
      "sahiplik": ["src/özet.ps1"],
      "karar_atiflari": ["Kullanıcının tercihleri.md"]
    },
    {
      "id": "Teslim kontrolü",
      "spec": "Ürün.md",
      "bolum": "Teslim kontrolü",
      "hedef": "işler/teslim.json",
      "tur": "son-denetim",
      "denetim": "tam"
    }
  ]
}
```

Örnek, `init` tarafından eklenen `kararlar` dizisinin üstüne eklenir. Karar kayıtları proje göreli `path`, `sha256` ve varsa dış `source` taşır. Bağlı işlerde `karar_atiflari` kullanılır. Gerekçeli kapsam dışı kararlar kökteki `kapsam_disi` nesnesinde yol ve gerekçe olarak kaydedilir. `depends_on` diğer işlerin kimliklerini, `sahiplik` sorumlu olunan dosya yollarını belirtir. Hedef dosyası mevcut Goal Engine’in `objective`, `constraints` ve `acceptance_criteria` sözleşmesini kullanır.

Kurulum ajanı `kayitlar.sistem_kararlari` yolunu seçer ve devir belgesinden bu dosyaya atıf verir. JSON listesinde her teknik kararın benzersiz `id`, `konu`, `karar`, `gerekce` ve etkilediği sıra kimliklerini içeren `hedefler` listesi bulunur. Dayanak olarak `karar_atiflari` içinde kayıtlı kullanıcı dosyalarının yolları veya `ilkeler` içinde mühendislik ilkeleri verilir. İkisi birlikte kullanılabilir. `elenen_secenekler` nesnesinde anahtar seçeneği, değer ret gerekçesini belirtir. Seçenek yoksa boş nesneyle birlikte `secenek_yok_gerekcesi` yazılır.

`init` ve `revise` kapanışında en az `proje_duzeni` ve `is_bolumu` konularının gerekçeleri bulunur. İnceleyici doğrulanan yolu ve kararları `mechanical_evidence.project_setup.system_decisions_verified` içinde görür. İş ajanı, ürünü veya sonraki işleri etkileyen seçimini kendi iş kaydına yazar. Önceki kararlara `dayandigi_kararlar`, yerini aldığı kararlara `gecersiz_kildigi` kimlik listesiyle bağlanır. Her iki ilişki de döngüsüz olmalıdır. Motor sıra eşitlemesinde doğruladığı kararların özetlerini proje dışında saklar. Sonraki kontroller eski satırların silinmesini, taşınmasını veya değiştirilmesini reddeder. Bu kaydı içermeyen eski projeler `status`, `run` ve `check` ile sürdürülebilir. İlk revizyonda kayıt eklenir.

`urun_kontrolleri` listesi mevcut lifecycle biçimini kullanır. Her kontrol `name`, `argv` ve isteğe bağlı `timeout_seconds` taşır. Onay mevcut kontrol ve inceleme kurallarına tabidir. Kayıt, makbuzun Git kapsamına girmeli. Kontroller proje kökünde, mevcut lifecycle çalıştırıcısının izinleriyle çalışır.

Soru, bulgu girdisi ve bulgu sicili ayrı JSON kayıt listeleridir. Boş listeler `[]` olabilir. Bir soru `id`, `hedefler`, `engelleyici`, `secenekler` ve varsa `yanit` ile işlere bağlanır. `secenekler` anahtarları proje tarafından seçilir ve değerleri ürün sonuçlarını anlatır. Bulgu girdisi `id`, `spec` (işin kimliği), `kusur` ve `kanit` taşır. Henüz bitmemiş bir işe yazılan bulgu koşuyu durdurmaz; o iş bitene kadar girdi listesinde bekler, sonra düzeltme işine dönüşür. Sicildeki düzeltme bağını ve açık/kapalı durumu Project Engine günceller. Düzeltme dosyalarının dizini verilmezse sistem bunları sicilin yanına ekler.

## Çalıştırma ve geri bildirim

```powershell
python "$engine/project.py" check
python "$engine/project.py" run --minutes 180
python "$engine/project.py" status
python "$engine/project.py" answer "bakis-01_prototip" "devam"
python "$engine/project.py" delegate
python "$engine/project.py" revise --feedback-text 'Özet ekranında toplamı da göster.'
```

`check`, hedefin geçerliliğini, bağlı belgenin veya bölümün varlığını ve boş olmadığını, belirgin şablon işaretlerini, sahipliği, bağımlılıkları, karar kapsamını ve bulgu bağlantılarını doğrular. Çıkış kodları 0 geçerli durum, 1 sözleşme hatası, 2 engelleyici açık soru, 3 değişen karar dosyasıdır. `--lifecycle`, açık soruları bildirmeye devam eder ve sıraya alınmayı bekleyen geçerli bulgu girdilerinin alımına izin verir. Bağımsız işler açık bir soruya rağmen doğrulanarak ilerleyebilir.

`run` bekleyen kurulum ya da ürün işlerini sürdürür. Projenin `.claude/settings.json` dosyasında izin listesi varsa ve klasöre Claude Code'da güven verilmemişse hiçbir oturum açmadan durur ve ne yapacağını söyler; güveni yalnız kullanıcı verir, motor `~/.claude.json` dosyasını yalnız okur. Codex'in çalışacağı projede de aynı biçimde durur: `~/.codex/config.toml` içinde proje klasörü (worktree'de ana çalışma kopyası) `trust_level = "trusted"` değilse Codex salt okunur açılır. Üst klasöre verilen güven sayılmaz; dosyanın başında bütün klasörler için `sandbox_mode` ya da `default_permissions` ayarlıysa güven aranmaz; klasör için açıkça `untrusted` yazılıysa kum havuzu açık olsa da onay beklenebileceği için yine durur. Bağımlılıkları tamamlanmış ilk kaydı mevcut Goal Engine’e verir ve kalan toplam süreyi aktarır. `goal.py pause` etkin turdan sonra duraklatır. Windows'ta her işin ardından, o iş sürerken başlamış ve hâlâ port dinleyen süreçleri adı ve portuyla yazar; hiçbirini kapatmaz. Kesintiden sonra motor önceki oturumdan yaşayan süreç kalıp kalmadığına kendisi bakar: bilgisayarın yeniden başladığı kesinse (saate değil, açılış sayacına ve çalışma süresine bakar) ya da Windows'ta o oturuma bağlanabilecek süreç yoksa kendiliğinden sürdürür; varsa adını, süreç numarasını ve portunu söyleyip durur. Anlayamadığında (Windows dışında yeniden başlatma yoksa, saat arada değiştirildiyse ya da oturum eski sürümle başladıysa) süreçlerin durduğunu doğrulayıp `--confirm-idle` eklemeni ister. `revise` aynı kurulum yolunu kullanır ve süre varsa ürün işlerine geçer. Yeni süre vermediysen son kalan bütçeyi kullanır. Bütçesiz hazırlanan revizyonu `run` başlatır. [Goal Engine kullanımı](goal-engine.md)

`answer <kimlik> <yanıt>` kullanıcının açık bir soruya verdiği yanıtı motorun okuduğu yere yazar ve planı yeniler; ayrıca `plan` çalıştırmak gerekmez. Kabul edilmeyen yanıtta dosyalar eski hâlinde kalır. Bakış sorusunda `duzelt` yanıt olarak alınmaz, çünkü sonraki işleri başlatırdı; komut `revise --feedback-text` yolunu söyler. Elle yazılacaksa `yanit: <seçenek>` satırı dosyanın başındaki iki `---` satırının arasına girer ve ardından `plan` çalıştırılır; başka yere ya da `yanıt` diye yazılmış cevapta `plan` durup söyler.

Geri bildirimi sohbette doğrudan verebilirsin. `revise --feedback-text` metni `alinan-geri-bildirim/` altında tarihli bir Markdown kaydına alır ve `revise --feedback <dosya>` ile aynı yoldan işler. Boş metin reddedilir.

Tepki, sıfat listesini büyütür. Planlayan, geri bildirimdeki her yeni sözü ilgili karar belgesine kullanıcının sözüyle ekler, geçersiz kıldığı eski sözü çıkarır; ham geri bildirim dosyası da karar kaydı olarak kalır ve onu hiçbir ajan değiştiremez: bu turun ya da önceki turların ham dosyası açılıştakinden farklıysa `plan`, `check` ve inceleme kanıtı hata verir, `plan` aslını arşive yazıp yerini söyler. Motor her planlama oturumu açılmadan önce belgelerin o anki hâlini hatırlar; böylece kullanıcının tur sürerken belgeye kendi yazdığı da kaybolmaz. Her hâlin ne zaman yazıldığını da saklar: tur başında, planlama oturumunda, oturum dışında ya da oturum kesildiği için belirsiz. Oturum açıkken belgeyi elle değiştirme: o ara yazılan, planlayanın metni sayılır ya da hiç görülmez. Değişen her hâl `project.py plan` sırasında `proje/karar-arsivi/<tarih>-<özet>-<ad>` olarak aynen saklanır ve silinmez. Bağımsız inceleyici bu turda gelen bütün geri bildirimleri `project_setup.feedback`, belgelerin bütün önceki hâllerinin yolunu `project_setup.previous_decisions` içinde görür ve belgeden başka söz çıkıp çıkmadığına bakar. Tur kapalıyken ham dosya değişmiş veya silinmişse `revise` hata verir; değişikliği kullanıcı yaptıysa değişen dosyaların hepsini birlikte verir (`revise --feedback <dosya> <dosya>`), silineni önce aynı adla yeniden yazar. Yalnız satır sonu değişmişse (Git'in yeniden yazdığı dosya) dosya değişmiş sayılmaz. `--feedback-text` metni tek tip satır sonuyla (LF) kaydedilir; dosya olarak verilen geri bildirimin baytları aynen kalır, içinde karışık satır sonu varsa ve Git onu yeniden yazarsa değişmiş sayılır ve `--feedback` ile yeniden verilir. Verilen dosyalardan biri alınamıyorsa `revise` hiçbir şey yazmadan durur. Tur kapalıyken silinen karar belgesi aynı adla yeniden yazılmadan `revise` başlamaz; değişen karar belgesi o hâliyle alınır, adı kullanıcıya söylenir ve kanıtta `changed_outside_turn` altında görünür. Bu kayıttan önce `--feedback` ile verilmiş, `alinan-geri-bildirim/` dışındaki dosyalar ham olarak tanınmaz. Proje dışından verilmiş bir geri bildirimin yeni hâli aynı dış dosyayla alınmaz: proje içindeki kopyası güncellenir ve o kopya verilir. Karar belgesi ve arşivi bir işin `Yazar` listesinde olamaz. Tur açıkken belgelerin tam metni motorun proje dışındaki durum kaydında da durur; belgeden çıkarılan gizli bir bilgi ise arşivde kalır, oradan elle temizlenmelidir. Karar belgesine yalnız böyle bir tur yazabilir: ilk kurulumda, motorun kendi yeniden planlamasında ve iş oturumlarında değişen belge eskisi gibi `revise` ister. Kullanıcı belgeyi yerinde düzeltip `revise --feedback <o belge>` dediyse söz zaten belgededir, arşiv yazılmaz; elle değiştirmeden önceki hâl motorda yoktur. `plan_ozeti` olmayan eski biçimli projede ve ilk planı henüz kabul edilmemiş projede geri bildirim yalnız ayrı karar dosyası olarak kalır.

### Her işin modeli ve takılan iş

Projenin tek orkestratörü vardır. Projeyi böler, her işin `zorluk` değerini ve işi yapacak modeli (`yapan`) seçer, takılan işi yeniden planlar. Kullanıcıya model sorulmaz. İşi yapanlar orkestratörün araç ailesinden olmak zorunda değildir: Opus, zor işi Astra'ya verebilir.

```powershell
python "$engine/project.py" init --decisions ./kararlar --orchestrator opus --minutes 120
```

| Rol | Seçenekler | Yazılmazsa |
|---|---|---|
| Orkestratör (`--orchestrator`) | `opus`; karmaşık projede `fable`; `astra` | `opus` |
| Zor iş, düzeltme, denetim (`yapan`) | `astra`, `opus` | `astra` |
| Kolay ve orta iş (`yapan`) | `sol`, `sonnet`; ekran işi değilse önce ücretsiz model yapar, reddedilirse bunlar devralır | `sol` |

Seçim sonraki `run` ve `revise` çağrılarında korunur. `--orchestrator` ile hem Claude hem Codex kurulu, girişi yapılmış ve hook'ları güvenilir olmalıdır; bağımsız inceleyici verilmezse kurulu Codex seçilir. `--harness` ise projeyi baştan sona tek araçla yürütür ve `yapan` alanını kullanmaz: Codex'te Astra ve Sol, Claude'da Opus ve Sonnet; Antigravity kendi varsayılan modeliyle.

Motor araçların izinlerini değiştirmez. Claude başsız çalışırken izin soramadığı için projede kullanıcının verdiği yazma ve kontrol komutu izinleri bulunmalıdır; yoksa dosya yazamaz. Örnek `.claude/settings.json`:

```json
{"permissions": {"defaultMode": "acceptEdits", "allow": ["Bash(python *)", "PowerShell(python *)"]}}
```

Takılan (`stalled`) iş şu sırayla yükselir:

1. Kolay veya orta işi güçlü model sürdürür.
2. Güçlü model de takılırsa orkestratör engelin tamamını görerek işi düzeltir, yeniden böler veya engel gerçekten bir ürün tercihiyse soru kaydına yazar.
3. Yeni plandan sonra hiçbir iş tamamlanmadan yine takılırsa motor durur ve nedeni kullanıcıya bildirir. Kurulum veya yeniden planlama takılırsa da böyledir.

Denetçinin aracı üst üste üç denemede aynı hatayı verirse iş bu sıraya girmez: ne güçlü model ne yeni plan aracı düzeltir. Motor `blocked` ile durur ve hatanın kendisini kullanıcıya yazar ([ayrıntı](goal-engine.md#yürütme-sözleşmesi)).

Aynı kontrol altı tur üst üste kırmızı kalan iş, çıktısı her turda değişse de güçlü modele geçer; sayım sonra yeniden başlar. Bu ne durdurmadır ne de işi yeniden plana gönderir: her turda azalan hata da aynı kontrolü kırmızı bırakır ve kaydından ayırt edilemeyebilir. Bilinen sınır: güçlü modelde de çıktısı değişerek kırmızı kalan iş süre bitene kadar dönebilir. Planlama turunda ve tek başına `goal.py` hedefinde yükselecek yer olmadığı için bu sayım yapılmaz.

Takılan iş bir düzeltmeyse ve başka bir işin kendisi bekletilmeyen ve buna bağlı olmayan düzeltmesi açıksa, 2. adımdan önce o yapılır, sonra takılan düzeltme sürer. Takılan düzeltme o kusuru kendisi bildirdiyse 1. adım da atlanır. Beklenen düzeltme, başlamış olsun olmasın, kullanıcının yanıtını bekliyorsa ve bu arada başka bir iş bitmediyse takılan düzeltme yeniden denenmeden bekler. Kontrol kırmızı kaldıkça hiçbir düzeltme kapanmaz.

### Herkes yalnız kendi işine gerekeni bilir

Motor her oturumu rolüyle açar. Hook o role ait bağlamı verir:

| Rol | Başlangıçta aldığı |
|---|---|
| Orkestratör (kurulum, yeniden planlama) | Üç ortak belgenin tamamı, kararlar, proje kayıtları |
| İşi yapan | Görev Ajanı İlkeleri, kendi hedefi ve iş sözleşmesi; diğer iki ortak belge verilmez |
| Bağımsız denetçi (kurulum, iş, ara ve son denetim) | Hedefin tamamı, kanıtlar, kendi kısa yönergesi ve Görev Ajanı İlkeleri; diğer iki ortak belge ve onlardan alınan kural kartları verilmez |
| Ara ve son denetimi yapan | Orkestratörle aynı geniş görünüm; bütün kararlar |

- Orkestratör iş sözleşmesini kısa yazar: neyi ve neden, ne isteniyor, ne istenmiyor. Yöntemi işi yapan seçer. Ürünün görünüşünü belirleyen iş tasarım kararının tamamını okur.
- İşi yapana karar belgelerinin tamamı gitmez: kendi iş dosyasındaki sözleri, `Kullanıcının sözleri` bölümünün gösterdiği yerleri ve belgelerin yolunu "gerekirse oku" diye görür. Karar belgesinde `## Şekil` bölümü varsa ürünün bütününü anlatan bu kısa metin her ürün ve düzeltme işine, taslağı yazan ücretsiz modele, işin denetçisine, son denetime, hazırlama döngüsünün düzeltme işine ve günü yaşayana aynen gider. Bu, kararların tamamını okutmak değildir; projenin kalanını okumama kuralı sürer. Şekle uyan, kullanıcının istemediği küçük bir özelliği yalnız planı yazan orkestratör katabilir; bütün kararları ve işlerin bağını o görür. İş dosyasının başına `katki: evet` koyar ve PLAN.md'nin `## Katkılar` bölümünde işi kimliğiyle anar; biri eksikse ya da ilk plandan sonra yeni bir işe konursa plan derlenmez. İşaretsiz işte, kararlarda olmayan ve kullanıcının göreceği yeni bir özelliği kurulum denetçisi uyumsuzluk sayar. Etiketi olmayan eski plan aynen derlenir; motor bu bölümü ilk plan kabul edilip işler başlarken bir kez basar, `status` çıktısında `planin_katkilari` altında gösterir, cevap beklemez; revizyonda ve düzeltmede katmaz. Ürün işini yapan yeni özellik eklemez, önerisini kaydına yazar; sözleşmesinin içinde, kararların sustuğu görünüş ve davranış ayrıntısında serbesttir ve katkısını kaydına yazar. İşin denetçisi ve son denetim bu ayrıntıyı kusur saymaz, sözleşmede olmayan yeni özelliği sayar. Ayrıntı serbestliği düzeltme işine, hazırlama döngüsüne ve günü yaşayana gitmez. Karşılayamadığı sözü kaydına yazıp yazmadığı ona sorulur; denetçi işin dosyasındaki sözlerle çıktıyı sözleşme ölçütünde karşılaştırır. Önceki planlarda iş dosyası sözleri taşımıyorsa davranış aynı kalır: başlıksız gösterilen belge ekran işine bütün olarak gider, diğer iş sözleşmesinin okuttuğu belgeyi okur.
- İşi yapan, yaptığını ve düşüncesini kendisi yazar. Kayıt devir belgesinin yanındaki `is-kayitlari/` klasöründe, işin adıyla durur. Uzunluğuna sınır yoktur, olduğu gibi sonrakine geçer; işi yapana, sonrakinin ondan neyi görebileceği [sorulur](#her-rol-işine-sorularla-bakar).
- Her tamamlanan işten sonra orkestratör kısa bir çağrıyla uyanır. Planı ve o işin kaydını okur, denetim yapmaz. İsterse proje dosyalarını okuyabilir; bu görevi değildir. Dosya yazamaz, web'e çıkamaz. Claude'da komut aracı yoktur; Codex dosyaları salt okunur kum havuzundaki komutla okur. Sıradaki işi seçer veya planı düzeltmeye karar verir. Kararları `status` çıktısında `orkestrator_kararlari` altında görünür.
- Çağrı en çok 10 dakika sürer; yanıtsız kalırsa yazılı plan sürer. Cevap bekleyen bir denetçi sorusu varsa tam planlama turu açılır.
- Denetçi hatayı işi yapana döndürür. İşin niyetinden şüphelenirse `kind: question` ile orkestratöre sorar. Soru işi reddettirmez. Orkestratör cevabı kararlarda arar; yalnız gerçek bir ürün tercihi kullanıcıya gider.
- `--harness antigravity` ile yürüyen projede bu kısa çağrı yapılmaz, yazılı sıra izlenir.

Bağımsız inceleme ayrı bir oturumda, işi yapanın beyanını kanıt saymadan ve kendi bakış açısıyla yapılır. İnceleyenin farklı bir model olması şart değildir.

Projeler ayrı klasörlerde birbirinden bağımsız yürür. Yalnız öğrenim hafızası ortaktır; iki proje aynı anda kaydederse ikincisi sırasını bekler.

### Aranan şeyin yeri haritadan bulunur

İşi yapan, ara ve son denetimi yapan ve onların denetçileri, neyin hangi dosyada ve hangi satırlarda olduğunu `.engineering-submissions/PROJE-HARITASI.md` dosyasından görüp yalnız o satırları okur. Haritayı ajan yazmaz; motor onu işi yapanın oturumunu ve ardından denetçinin oturumunu açmadan hemen önce dosyalardan yeniden üretir (`project_map.py`), model çağrılmaz. Üretilemezse iş haritasız sürer.

- Her dosyanın yolu ve satır sayısı yazılır. Markdown'da başlıkların, Python'da üst düzey fonksiyon ve sınıfların, süslü parantezli dillerde (JavaScript, TypeScript, Go, Rust, Java, Kotlin, C#, PHP, Swift, Dart) satır başındaki tanımların satır aralığı eklenir. Tanımın bittiği satır kesin değilse yalnız başladığı satır yazılır; öteki dillerde yalnız yol ve satır sayısı, ikili ya da 1 MB'tan büyük dosyada yol ve boyut vardır.
- Git'in yok saydığı ve gizli adlı dosyalar girmez. İndirilen kaynakların kendi haritası vardır (`proje/HARITA.md`). Motorun ürettikleri, karar arşivi ve ekran görüntüleri klasör başına tek satırdır.
- Harita metne gömülmez ve Git'e girmez; parmak izini, denetim paketini, sahiplik denetimini ve güncelleme ekranını etkilemez. Bilinen sınırlar: işi yapan çalışırken değiştirdiği dosyanın satırları kayabilir. Dizgi veya yorum içindeki örnek kod tanım sanılabilir. Altı çizilerek yazılmış Markdown başlığı listelenmez. Klasörleri Git'e bakmadan gezen bir ürün kontrolü haritayı da okur; böyle bir kontrol nokta ile başlayan klasörleri atlamalıdır.

### Kullanıcının hiçbir sözü yolda kaybolmaz

Karar belgesi ürünün kullanıcının zihnindeki şeklini onun sözleriyle anlatır. Orkestratör her işe bunun o işe düşen parçasını onun sözleriyle verir, ajanın çıkarımını öyle olduğunu belirterek verir, hiçbir işe vermediği sözü PLAN.md'de nedeniyle söyler. Bunun için bir işaret, etiket veya söz sayısı kuralı yoktur.

- Planlama oturumu bağımsız incelemeden geçip kapanınca, işler başlamadan önce motor ayrı, araçsız bir oturum açar (`project_words_review.py`). Bu oturumu planı yazan ajan açmaz, çünkü Codex'in kum havuzunda ağ kapalı olabilir. Okuma `init`, `revise` ve motorun kendi yeniden planlaması için aynıdır.
- Oturum karar belgelerinin tamamını, PLAN.md'yi, iş dosyalarını ve soruları anlamı için okur ve tek soruya bakar: kullanıcının hangi sözü hiçbir işe ulaşmamış ve planda nedeni de söylenmemiş? Yalnız kayıpları değil, her söz için onu taşıyan işi, soruyu veya PLAN.md'yi ve dayandığı cümleyi döndürür; taşıyanı bulunmayan söz bulgudur. Bir işin belgenin tamamını okutması sözü taşıdığı anlamına gelmez. Ajanın çıkarımının ulaşmaması bulgu değildir.
- Karar belgesini yazan ortak, kullanıcının sözünü tırnak içinde aynen yazar, onun yerine tamamladığını ayrı bir başlıkta ajanın tamamladığını söyleyerek toplar. Kod bunu ayrıştırmaz: aynı oturuma ikisinin ayırt edilip edilemediği de sorulur. Cevap planı geri çevirmez, çünkü belgeyi planı yazan ajan değil, kullanıcıyla konuşan ortak ayırır.
- Bulgu varsa planlama turu bitmemiş sayılır ve aynı hedef yeni turda sürer; planı yazan ajan sözleri alıntısı, belgesi ve nedeniyle önceki turun kanıtında görür. Sözü ilgili işe yazar ya da neden dışarıda kaldığını PLAN.md'de söyler. Üç turda düzelmeyen plan durur ve sözler `son_durum` nedeninde görünür; `run` bir tur daha dener.
- Kod yalnız denetçinin kanıtına bakar. Kayıp denen söz karar belgelerinde birebir geçmiyorsa denetçiden bir kez daha birebir kopyası istenir; yine geçmiyorsa plan kabul edilmez ve hüküm saklanmaz. Satır sonu, boşluk, harf büyüklüğü ve noktalama fark sayılmaz.
- Hüküm, sorunun ve denetçiye gösterilenlerin özetiyle motorun proje dışındaki kaydında durur. Bunlar değişmedikçe yeniden sorulmaz; bir sorunun `yanit` alanı ve PLAN.md'nin Durum bölümü değişiklik sayılmaz.
- Oturum açı denetçisinin yoluyla açılır: sırayla Claude, Codex ve Antigravity denenir. Kurulu olmayan, limiti dolu olan ya da başka bir nedenle (hata, süre) sonuç vermeyen araç sırasını sonrakine bırakır. Sonuç veren yoksa ve dolu bir araç varsa motor ilk açılanı bekler; açılması on iki saatten uzaksa durur. Dolu araç da yoksa ya da okuma süreye sığmadıysa plan kabul edilmez ama biten planlama turu korunur: `run` yalnız okumayı yineler.
- Okuma süreye sığmazsa karar belgeleri planın tamamıyla birlikte tek tek okunur ve sonuçlar birleşir. Bu okumalarda denetçi öteki karar belgelerini görmez; sözü sonradan başka bir belgede değişmişse eskisini de kayıp sayabilir. Tek başına da sığmayan belgenin adı iletide yazar. Okuma projenin süre bütçesine bakmaz: her oturum en çok 300 saniyedir, belge başına okuma en çok (belge sayısı + 1) × 300 saniye sürer.
- Okuma sonuç vermediği için bekleyen ya da üç rette duran plana kullanıcı `revise` ile söz ekleyebilir. Planlama turu başka bir nedenle yarım kaldıysa (süre bitti, oturum kesildi) veya plan kabul edilmiş ama kapanış kesilmişse önce `run` gerekir. Aynı planlama turu onun sözüyle yeniden açılır ve yeni plan yine okunur.
- `project.py plan` hiçbir yerde denetçi açmaz; elle çalıştırıldığında da yalnız derler ve denetler. Bir sorunun cevabını işlemek bu yüzden okumaya takılmaz. İş sözleşmesini değiştiren plan zaten planlama turu ister ve orada okunur.
- Önceden kurulmuş proje bu okumadan bir sonraki planlama turunda geçer. Bitmiş işler yeniden yapılmaz. PLAN.md ve iş dosyası olmayan, elle yazılmış eski kayıtlar okunmaz; motorun bir kez okuduğu proje hep okunur. Bu okuma denetim modundan bağımsızdır.

### Bağımsız denetimin üç modu

```powershell
python "$engine/project.py" run --review-mode orta --minutes 180
```

| Mod | Bağımsız denetçiye giden |
|---|---|
| `kapali` | Hiçbir iş. Ürünün kendi testleri ve kontrolleri yine çalışır |
| `orta` (varsayılan) | Ekran işleri, hassas işler, ücretsiz modelin yazdığı işler ve bitmiş ürünün son denetimi |
| `max` | Her iş |

- Seçim `init`, `run` ve `revise` ile yapılır, sonraki çağrılarda korunur ve projenin dışında saklanır. Yönetilen bir ajan oturumu bu komutu çalıştıramaz; plan dosyaları modu değiştirmez.
- Orkestratör müşteri veya işletme verisini ayıran, para, kimlik veya güvenlik içeren işe `hassas: evet`, diğerlerine `hassas: hayir` yazar. Etiket yoksa iş denetlenir; etiketten önce kurulmuş planlar bu yüzden eskisi gibi her işi denetler.
- `ekran: hayir` yazılmış olsa da `.html`, `.css`, `.jsx`, `.tsx`, `.vue`, `.svelte` gibi bir ekran dosyası sahiplenen iş `orta` modda denetlenir. `.js` ve `.ts` dosyasının ekran olup olmadığı uzantıdan anlaşılmadığı için orada etiket geçerlidir.
- `.engineering-project.json` içindeki etiketler iş dosyasındakinden farklıysa proje durur ve `project.py plan` çalıştırılmasını söyler.
- `denetim: standart|tam` iş etiketi doğrulamanın ağırlığıdır; işin denetçiye gidip gitmeyeceğini mod belirler.
- Düzeltme işi, düzelttiği işin etiketlerini taşır ve `orta` modda her zaman denetlenir.
- Denetlenmeyecek iş, kendi dosyaları ve kaydı dışında bir proje dosyasını değiştirdiyse denetimsiz kapanmaz, denetçiye gider. `kapali` modda gitmez; değişen dosyalar yalnız kayda yazılır. Karşılaştırma işin başındaki dosya özetleriyledir; Git'in yok saydığı dosyalar görülmez.
- Denetçiye giden değişiklik paketi yalnız denetlenen işindir: iş başlarken dosyaların hâli saklanır, denetçi o zamandan beri değişen satırları alır. Kurulum, düzeltme, gün ve son denetim oturumlarında da aynıdır. Bütün ürüne bakan ölçütlerde denetçi projeyi kendi okuma izniyle listeleyip açar.
- Bekletilen iş sürdürülünce, o beklerken başka işlerin değiştirdiği dosyalar pakete girmez; işin kendisinin de dokunduğu dosya girer. Onaylanmadan bırakılan işin ve yarıda bırakılan gün oturumunun değişiklikleri, bir denetçi onları görüp işi kabul edene kadar kayıtta kalır: aynı kimlikle yeniden açılan işin, o iş planda yoksa ya da denetlenmeden bittiyse sonraki yeni işlerin paketine girer. Denetlenmeyen iş bu kaydı kapatmaz. Kayıt, başlamış ve bekletilen bir işin paketine sonradan eklenmez; sonraki yeni işi bekler. Bitişte kayıtta hâlâ böyle bir değişiklik varsa son denetim yeniden açılır; `kapali` modda bitiş özeti bunu bir satırla söyler.
- Denetlenmeyen işin ölçütleri `pass` değil `denetlenmedi` olarak kaydedilir. `status` çıktısında `denetlenmeyen_isler` altında, bitiş özetinde `bağımsız denetimden geçmedi` notuyla görünür. Mod sonradan yükseltilirse bitmiş iş yeniden denetlenmez, bu notu taşımayı sürdürür.
- Plan her modda denetlenir: motorun kendi çalıştıracağı kontrol komutları o incelemeyle onaylanır. Denetlenmeyen işin ortak hafızaya yazdığı öğrenim notu da paylaşılmadan önce ayrıca incelenir.

### Planlamada açık kaynak araştırması

```powershell
python "$engine/project.py" init --decisions ./kararlar --no-research --minutes 120
```

`--research` açıkken planlama turundan önce ayrı bir araştırma oturumu çalışır, orkestratör onun haritasından planlar:

1. Araştırma ajanı ürünün karar dosyalarını okur, webde açık kaynak çözümler arar, işe yarayabilecek kodu `proje/.kaynaklar/` altına indirir ve `proje/HARITA.md` dosyasına işlev işlev neyin hangi dosyada ve satırda olduğunu yazar. Neyin alınacağını söylemez. Yönergesi [project-research.md](../engineering-standards/project-research.md) içindedir.
2. Motor haritayı denetler ve kaynaklarla birlikte projeye alır.
3. Orkestratör web almaz. Haritayı okur, neyin alınacağına karar verir ve `proje/PLAN.md` içindeki `## Araştırma` bölümüne baktığı kaynakları yazar (tam `https://` adresiyle; en az bir tane), her birinde okunan dosya veya bölüm ve ne alındığı ya da neden alınmadığı. Alınmayan kaynaklar sistem kararlarının `elenen_secenekler` alanına geçer. Kaynağın düzeni planın bölünüşüyle çelişirse plan geçerlidir.

- Yeni projede açıktır; bu seçenekten önce kurulmuş projede kapalıdır. Seçim `init`, `run` ve `revise` ile yapılır, korunur ve `status` çıktısında `arastirma` olarak görünür.
- Bir planlama turu başladığı andaki seçimle biter; açmak bir sonraki planlamadan geçerlidir. Kapatmak süren turda da hemen geçerlidir ve o tur için kalıcıdır.
- Kaynak sayısına ve haritanın uzunluğuna sınır yoktur; plan denetçisine seçimlerin gerçekten okunmuş çözümlere dayanıp dayanmadığı, araştırma ajanına ve haritayı okuyan orkestratöre, planlayıcının ondan neyin nerede olduğunu anlayıp kararı kendisi verip veremeyeceği [sorulur](#her-rol-işine-sorularla-bakar). En az bir kaynak indirilmiş olmalıdır. İndirilen her kaynakta en az bir yerel dosya bulunur; gösterilen dosya `proje/.kaynaklar/` altında yoksa ya da satır dosyada yoksa harita reddedilir. Ajan bir kez düzeltir.
- Motor haritanın özetini kendi kaydında tutar. Harita yoksa, sonradan değiştiyse, PLAN.md haritada olmayan bir kaynağı anıyorsa ya da hiçbir dosyası indirilmemiş bir kaynağı 'alındı' yazıyorsa plan reddedilir.
- Araştırma oturumu proje dışında geçici bir klasörde, karar dosyalarının kopyasıyla çalışır; kendi klasöründe kaynaklar ve harita dışına yazarsa ya da bu sırada projedeki karar dosyaları değişirse sonuç alınmaz. Karar dosyası değiştiyse eski hâline getirilip `run` çalıştırılır, değişiklik planlama bitince `revise` ile verilir. Projedeki diğer dosyalarda çalışmak serbesttir. Claude ve Antigravity'de salt okuma işleri dışında çalıştırabildiği tek program motorun indirme komutudur: yalnız `https`, yalnız dış ağ (her yönlendirmede yeniden bakılır), sorgu dizgisi yok.
- Karar dosyaları araştırma oturumuna gider, arama sorgusuna karar metni girmesini yönerge engeller.
- Oturum başarısız olursa ya da ikinci denemede de geçerli harita vermezse sıradaki araç boş bir klasörde baştan başlar; sonuç vermeyen araç o `run` boyunca yeniden denenmez. Kalanlar doluysa ilk açılan beklenir; hiçbiri kalmazsa tur nedenini söyleyip durur, araştırmasız plana geçilmez. Aynı `run` yeniden dener; `run --no-research` araştırmayı kapatır.
- `--orchestrator` ile yürüyen projede sıra Antigravity (`gemini-4-neon-high`), Claude (`sonnet`), Codex'tir (`sol`); motor kurulu ve limiti dolu olmayan ilk aracı seçer ve hangisinde sürdüğünü yazar. Bu sıra ile denetçilerin sırası yalnız `review_session.py` içindeki `RESEARCH_ORDER` ve `READER_ORDER` satırlarında durur. Antigravity isteğe bağlıdır; kurulu değilse araştırma Claude'dan başlar. Karar dosyalarının kopyası araştıran araca gittiği için ücretsiz hatlara kapalı projede (müşteri listesinde, listesi olmayan kurulumda ya da `--no-workers` ile) Antigravity kullanılmaz; araştırmayı yalnız Claude ve Codex yapar. Kullanıcının sözlerini ve planı okuyan denetçiler için de kural aynıdır: Claude ve Codex cevap veremezse böyle bir projede Antigravity açılmaz, adım nedenini söyleyip durur. `--harness` ile tek araçla yürüyen projede araştırmayı yalnız o araç yapar, doluysa beklenir. Claude'un dolu olduğu ancak bir oturumu reddedince öğrenilir; Codex'inki kendi oturum kayıtlarından, Antigravity'ninki model oturumu açmayan `agy usage --json` komutundan okunur. Kurulu olanların hepsi doluysa önce açılan beklenir; bekleme bütçeden düşmez; 12 saatten uzun sürecekse tur durur ve `run` ile sürer. Limitle kesilen oturum başarısız sayılmaz, yarım haritası alınmaz, yeniden açılır.
- Antigravity'de kişisel kuralları, hook'ları, skill'leri ve bağlayıcıları kapatan bir seçenek yoktur; hepsi kullanıcı klasöründe durduğu için oturuma boş ve geçici bir kullanıcı klasörü verilir. Giriş bilgisi işletim sisteminin kasasındadır, kopyalanmaz. Araç listesi motorun yazdığı ajan tanımıyla sınırlıdır ve her araç çağrısı motorun hook'undan geçer: yalnız kendi klasörünü okur, yalnız haritayı yazar, yalnız motorun indirme, listeleme ve arama komutlarını çalıştırır. Hook iç hatada da reddeder. Hiç başlamazsa Antigravity'nin kendi izin kuralları başka komutu ve klasör dışını yine durdurur, klasörün içine yazmayı durdurmaz; kaynaklar ve harita dışına yazılan sonuç alınmaz. Adında KEY, SECRET, TOKEN veya PASSWORD geçen ortam değişkenleri oturuma verilmez. Sayfa açan aracı yoktur, sayfayı da indirme komutuyla alır. Denetçi olarak açılınca cevabı veren `finish` dışındaki her çağrı aynı hook'ta reddedilir.
- Codex tek komuta sınırlanamaz: kabuğunun ağı açıktır (yerel ağ da) ve bilgisayardaki dosyaları okuyabilir; yalnız indirme komutunu kullanması yönergeyle istenir, kodla zorlanmaz. Kullanıcı bunu önce Claude'un dolu olduğu süre için kabul etti, sonra araştırmayı hangi aracın yaptığının fark etmediğini söyledi; Codex bu yüzden en sondadır. Yazması kendi geçici klasörüyle sınırlıdır, kullanıcının bağlayıcıları ve eklentileri kapalıdır; sonuç Claude'dakiyle aynı denetimlerden geçer.
- Revizyonda ve yeniden planlamada harita ile gösterdiği dosyalar yerindeyse yeniden araştırılmaz. Yeni araştırma için `proje/HARITA.md` dosyasını silip `revise` çalıştır; yeni indirilenler `proje/.kaynaklar/` içindeki eskilerin yerine geçer. Motorun yazmadığı ya da sonradan değiştirilmiş bir harita üstüne yazılmaz, `proje/HARITA.onceki.md` (doluysa numaralı) adıyla saklanır. Araştırma biter ama harita projede geçerli sayılmazsa tur yeni oturum açmadan durur.
- `proje/.kaynaklar/` kendi `.gitignore` dosyasıyla Git'in dışındadır: commit'e, sahiplik karşılaştırmasına ve denetçinin değişiklik paketine girmez; başka bir bilgisayara da Git ile taşınmaz. Harita Git'te kalabilir; kaynaksız ya da kayıtsız gelen harita ilk planlama turunda bir kez yeniden araştırılıp değiştirilir. Adının noktayla başlaması pytest, unittest ve TypeScript gibi araçların onu taramasını önler; nokta klasörlerini ve `.gitignore` dosyasını dikkate almayan araçta ürünün kendi ayarı gerekir. Projeye alınmadan önce ajanların talimat diye yüklediği adlara (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.claude`, `.cursor` gibi) `.kaynak` eklenir, `.git` klasörleri alınmaz, bağlantı bulunursa sonuç reddedilir.
- 'Alındı' denen her kaynak, onu kullanacak işin dosyasında `## Kaynak` bölümüyle gider: adres, alınan kod (kod bloğu, alıntı ya da indirilen dosyayı harfi harfine gösteren `dosya: proje/.kaynaklar/<yol>` satırı; başka klasör kabul edilmez) ve düz yazıyla neden alındığı. Alınan koda uzunluk sınırı yoktur. Adres, kod veya neden eksikse, gösterilen dosya yoksa veya kaynak hiçbir işe verilmemişse plan reddedilir. Nedenin biçimi serbesttir; işin neyi neden yapacağının dosyadan anlaşılıp anlaşılmadığı planlayana ve plan denetçisine sorulur. Motor bu bölümü işi yapana aynen verir; ücretsiz modelin kopyasına yalnız o işe gösterilen indirilmiş dosyaları ekler. Araştırma tur ortasında kapatılsa da iş dosyasındaki bölüm işe gider; yalnız biten işin ve planlama turu dışında kabul edilmiş işin sözleşmesi kendiliğinden değişmez.
- Web'i araştırma oturumu ve Claude denetçisi alır; işi yapan, araştırma kapalıyken de almaz. İş dosyasında `araclar: web` yazan yeni plan reddedilir; önceden kurulmuş projedeki böyle bir iş web'siz sürer. Claude ve Codex işlerinde web araçları kapatılır; işçi komut çalıştırabildiği için bu bir ağ engeli değildir.
- Kurulum ve güncelleme, motor çalışmazken yapılır.
- Güncellemeden önce yarım kalmış kurulum `init` ile değil `run` ile sürdürülür; yönerge metni değiştiyse `init` girdilerin değiştiğini söyleyip durur.
- Eski biçimli projede (`plan_ozeti` olmayan kayıt) araştırma denetlenemez; `revise` bunu tur açmadan söyler.
- Motor haritanın ve planın biçimine, yolların varlığına bakar; kaynağın söyleneni gerçekten içerip içermediğine plan denetçisi indirilen kopyadan ya da web'den bakar.

### Her rol işine sorularla bakar

Bir kural soruya çevrilebiliyorsa motor sayı saymaz, ilgili role soruyu sorar. Bütün sorular `goal_roles.py` içindeki `QUESTIONS` listesindedir: kimlik, soran roller, soru. Yeni soru tek satırla eklenir ve o rolün oturumlarına kendiliğinden gider; yalnız bazı işlere uyan sorunun koşulu yönergeyi kuran yerdedir.

| Rol | Soruyu nerede görür | Cevabı nereye gider |
|---|---|---|
| Planlayan orkestratör | Kurulum ve yeniden planlama hedefinin yalnız planlayana seslenen sınırında; harita sorusu yalnız araştırma açıkken, tepki sorusu yalnız kullanıcının geri bildiriminde, değişikliğin yalnız etkilenen işlere dokunup dokunmadığı yalnız revizyonda | Hayır dediği yeri planda düzeltir, tepki turunda karar belgesindeki eksiği tamamlar; haritayı düzeltmez, hayırsa neyin eksik kaldığı PLAN.md içinde düz cümle |
| Kısa uyanan orkestratör | Yönergesinin sonunda; kalan planın hâlâ amaca giden en iyi yol olup olmadığı yalnız cevaplanan her üçüncü uyanışta (`project_orchestrator.py` içindeki `DIRECTION_EVERY`), kullanıcının bütün kararlarıyla birlikte | Kararının nedeni; yanıtsız kalan uyanış sayılmaz, soru sonrakinde yine sorulur |
| Araştırmacı | Yönergesinin sonunda | Oturumun notu; motor onu haritayla birlikte saklar ve planlayana veri olarak gösterir |
| İşi yapan | Yönergesinin sonunda, ücretsiz modelde görev metninin sonunda | Hayırsa iş kaydı |
| Açıların denetçisi | Yönergesinin sonunda | Hayır olan satır `dayanaksiz` hükmü ve gerekçesiyle geri döner |
| Sözlerin denetçisi | Yönergesinin sonunda | Ayırt edemediği yerler `run` çıktısında ve `status` içinde `ayirt_edilemeyen_sozler` alanında; planı durdurmaz |
| Günü kullanıcının yerine yaşayan | Hedefinin sınırları arasında | Hayırsa gün kaydı |
| Hazırlama döngüsünde ürüne özel soruları çıkaran | Yönergesinin sonunda | Hayır olan soru listeden çıkar |
| Hazırlama döngüsünün denetçisi | Yönergesinin sonunda | Hayır olan bulgu listeden çıkar |
| Planı denetleyen | Kurulum hedefinin yalnız denetçiye seslenen sınırında; kaynak sorusu yalnız araştırma açıkken | Ret eşiğini geçen kusur bulgu, gerisi `findings` notu |
| İşi denetleyen, evet ya da hayır | Ürün ve düzeltme işlerinin kabul ölçütleri arasında; ekran sorusu yalnız ekran işinde | Her soruya kanıtıyla `goal_results` içinde |
| İşi denetleyen, açık uçlu | İşin ve denetimlerin yalnız denetçiye seslenen sınırında; ürünün kararlara uymayan yeri yalnız son denetimde sorulur | Ret eşiğini geçen kusur bulgu, gerisi `findings` notu |

- Kurulumda, işlerde ve denetimlerde çalışan oturum `Bağımsız inceleme:` ile başlayan sınırları, denetçisi de `Planlayana:` ile başlayanı görmez.
- İşi yapan, denetçinin ölçüt olan sorularını kendi hedefindeki ölçütlerde baştan görür; ücretsiz model de.
- `surum_farki` yalnız bir güncellemenin karşılaştırmasını üreten işin ve onun düzeltmesinin ölçütüdür; başka iş, planlayan ve ücretsiz model onu görmez. Güncelleme kapanınca kimseye verilmez.
- Ölçüt yalnız iyi cevabı "evet" olan sorudur. "Güvenmeyi engelleyen bir şey var mı" gibi sorular ölçüt olsaydı kusurlu işi geçirirdi; onlar açık uçlu sorulur ve cevapları tek başına reddetmez.
- Denetçinin cevabı evetse ölçüt geçer, hayırsa kalır. Kanıtı boş cevap kabul edilmez. "Hayır" kanıtıyla bulgu olur ve genel hükmü olumlu olsa da işi geri döndürür; işi yapan bulguyu aynı oturumda ve sonraki turda görür. Açık kalan bulgu takılma kuralına girer.
- Denetçiye gitmeyen işte bu sorulara kimse cevap vermez; işi yapan yine görür.
- Dosya uzunluğu için sayı sınırı yoktur. Denetçi, bir sonraki ajanın işin dokunduğu kodda aradığını rahatça bulup değiştirebileceğine bakar.
- Güncellemeden önce başlamış iş kayıtlı hedefiyle sürer. Bitmiş işler yeniden açılmaz.

### Ekran işi kullanıcının kendi sözleriyle yapılır

Orkestratör her işe `ekran: evet` veya `ekran: hayir` yazar; yazmazsa plan derlenmez. Bu etiketten önce kurulmuş projelerin işleri olduğu gibi sürer. Ekran işinde:

- İş dosyasındaki `## Kullanıcının sözleri` bölümü, görünüş ve kullanım sözlerinin hangi karar dosyasının hangi bölümünde olduğunu ve varsa örnek görselleri gösterir. Motor bu metni özetlemeden işi yapana ve bağımsız denetçiye verir. Örnek görsel proje klasöründe olmalıdır.
- İşi yapana playwright açılır; Claude Code'da kullanıcı düzeyinde playwright bağlantısı yoksa plan derlenmez. Codex'e aynı bağlantı yalnız o oturum için verilir.
- Kabul ölçütü: ekran telefon ve bilgisayar genişliğinde, ürünün her dilinde açıldı, görüntüsüne bakıldı ve sözlerle karşılaştırıldı. Görüntüler iş kayıtlarının yanındaki `ekran-goruntuleri/<iş>/` klasöründe durur.
- Motor görüntüleri kapanışta her denetim modunda kendisi de denetler: telefon (320-480) ve bilgisayar (1024 ve üstü) genişliğinde birer PNG bulunmalı, ikisi de işin dosyalarındaki son değişiklikten yeni olmalı (testler ve `.md` dosyaları sayılmaz). Genişlik dosyanın kendisinden okunur. Eksikse iş tamamlanmaz ve ajana neyin eksik olduğu söylenir. Motor görüntünün içeriğine ve ürünün bütün dillerinin çekilip çekilmediğine bakmaz.
- Denetçi ürünü tarayıcıda açamaz. Kaydedilen görüntülere bakar, neyi göremediğini raporuna yazar. Görüntü dosyasını da açamıyorsa bunu söyler ve koddan değerlendirir.
- Ekran işinde bulunan kusurun düzeltmesi aynı sözleri ve aynı ölçütü taşır.

Ekran olmayan iş de `## Kullanıcının sözleri` bölümüyle karar dosyasındaki yeri gösterebilir; motor sözleri işi yapana ve denetçiye aynen verir. Zorunlu değildir, orkestratöre tercih edilen yol olarak söylenir. Görüntü, tarayıcı ve ekran ölçütü bu işe gelmez. Bölüm önceden kabul edilmiş bir işte duruyorsa ancak yeni bir planlama turunda geçerli olur; biten iş değişmez.

### Kolay ve orta işleri ücretsiz modeller yapar

Ayrıca izin gerekmez; varsayılan açıktır. Projenin dosyaları dış sağlayıcılara gittiği için müşteri projeleri ayrılır. Müşteri adlarını `~/.engineering-standards/customer-projects.txt` dosyasına, her satıra bir ad gelecek şekilde yaz (`#` ile başlayan satır açıklamadır). Bu adlardan biri proje klasörünün yolunda, git uzak adresinde veya karar belgelerinde geçiyorsa ücretsiz modeller kullanılmaz. Liste dosyası yoksa müşteri projesi ayırt edilemez ve hiçbir projede kullanılmaz; müşterin yoksa boş dosya yeterlidir. Güncelleme bu dosyaya dokunmaz.

Motor yalnız bu üç yere bakar. Adı hiçbirinde geçmeyen müşteri projesinde `--no-workers` ver. Müşteri projesinde kullanmak için kullanıcının açık onayıyla `--workers` ver. İki seçim de sonraki çağrılarda korunur.

- Kurulum ajanı işleri ICM mantığıyla böler: tek sorumluluk, tam yollu girdiler, çıktısı sonraki işin girdisi, geçmeden önce kontrol. Böylece sohbeti görmeyen bir model yalnız sözleşmeyi ve girdilerini okuyarak işi yapabilir.
- Kurulum ajanı zor işi çekirdeğe indirir. Aynı düzeni izleyen sayfalar, çeviriler ve küçük davranışlar ayrı kolay veya orta işlerdir. Sınanması komut gerektiren iş yalnız bu yüzden zor sayılmaz; kontrolleri motor çalıştırır.
- Kurulum ajanı her işe `zorluk` alanında `kolay`, `orta` veya `zor` yazar. Alan yoksa iş zor sayılır.
- Ekran işi ücretsiz modele verilmez; `zorluk` ne olursa olsun baştan ana ajan yapar.
- Diğer kolay ve orta ürün işlerinde motor işi [işçi hatlarına](workers.md) yaptırır. İşçi, o anki dosyaların ayrı bir kopyasında çalışır. Gizli dosyalar (`.env*`, `credentials.json`, `secrets.yaml`, `token.json`, servis hesabı dosyaları, `*.pem` ve `*.key` gibi anahtarlar, `*.tfstate`, `.npmrc`; `secrets/`, `.envs/`, `.env.d/`, `.env-files/` ve `.kube/` klasörlerinin tamamı, `src/secrets/` gibi kaynak kodu klasörleri dahil; tam liste `project_workers.py` içindeki `PRIVATE` ve `PRIVATE_FOLDERS`) kopyaya girmez, işçi bu adlarla dosya yazarsa ürüne alınmaz. Sahiplik listesinde böyle bir dosya olan işi baştan ana ajan yapar. `.env.example` ve `secrets.example.json` gibi örnek dosyalar ile `secrets.py` gibi kaynak kodu gizli sayılmaz. Adı bu listeye uymayan gizli dosyalar `.gitignore` içinde olmalıdır.
- Projeye yalnız işin `sahiplik` listesindeki dosyalar alınır. Bu sırada değişmiş bir dosyanın üstüne yazılmaz.
- Ücretsiz modelin işi doğrudan aynı kapıya gider: onaylı kontroller ve bağımsız inceleme. Geçerse iş biter, Sol veya Sonnet hiç açılmaz. Geçmezse onlar ret gerekçesini görerek işi düzeltir. Makbuz ve bağımsız inceleme kuralları değişmez.
- Kaydını ücretsiz model kendisi yazar. Dosyayı yazmadıysa kapanış iletisi aynen kayıt olur.
- Bütün hatlar kapalıysa, model takılırsa veya taslak alınamazsa işi ana ajan yapar. İşçiye kalan sürenin en çok yarısı verilir.
- `status` çıktısındaki `isci_taslaklari` her taslağın sonucunu, modelini, denenen hatları ve alınan dosyaları gösterir.

### Modele göre iş metni

Her işi yapan modelin kısa bir notu vardır: `model-astra.md`, `model-opus.md`, `model-sol.md`, `model-sonnet.md`. Önce ücretsiz modele giden işler için tek ortak not `model-ucretsiz.md` kullanılır; hangi hattın çalışacağı plan yazılırken bilinmez. O modele özel cümleyi motor, hattı seçtiği anda `worker_lanes.json` içindeki `not` alanından ekler; sıradaki hatta geçilince cümle de değişir. Orkestratör yalnız verdiği işlerin notlarını okur ve o işte gereken bir iki noktayı sözleşmeye kendi sözüyle katar. Notlar sağlayıcıların resmî kılavuzlarından çıkarılmıştır; kaynak, sürüm ve tarih dosyanın sonundadır. Yeni bir model kullanılmaya başlanınca notu kaynağından yenilenir.

### Harcama

Düzeltme işi hafif modelle başlar, takılırsa yükselir. Orkestratör başlamamış işe küçük bilgiyi plan turu açmadan not olarak ekletir; not kısaltılmadan gider; kabul ölçütü değişmez.

### Turlar: önce prototip

Plan ürünün parçalarına değil, hâllerine göre turlara ayrılır. İlk tur, kullanıcının yönü görebileceği en küçük bütün ürünle biter; görünüş ve kapsam kaba kalabilir, sonradan değiştirmesi pahalı temel baştan doğru kurulur. İnce kurallar ve ağır doğrulama sonraki turlardadır.

- Prototip işi `gosterim` alanında engelleyici bir sorunun kimliğini taşır. Sorunun `soru` alanı kullanıcıya ürünü nasıl açacağını, neye bakacağını ve neyin bilerek kaba olduğunu anlatır. Soru, prototipin öncesinde kalmayan bütün işleri hedefler.
- Birden çok ürün işi olan planda bu alan veya sorunun bağları eksikse kurulum ve revizyon geçmez. Kural gelmeden önce kabul edilmiş planlar çalışmaya devam eder.
- Prototip kapanınca motor `owner_question` ile durur ve soruyu yazar. Kullanıcı beklediği yönü gördüyse yanıtı soru kaydına yazılır ve `run` sürdürür; görmediyse `revise --feedback-text` kalan turları yeniden planlar. Onaylanmış prototip yeniden yapılmaz.
- Orkestratör, yönün yeniden değişebileceği sonraki bir turun son işine de `gosterim` verebilir.

#### Günü kullanıcının yerine yaşayan görevli

Varsayılan olarak her durak kullanıcıya sorulur. Kullanıcı işleyişi denemeyi devrederse `project.py delegate` bir kez çalıştırılır; devir proje durumunda kalır, sonraki duraklarda da geçerlidir ve `delegate --stop` ile geri alınır.

- **Hangi durak.** Yalnız iş dosyasının baştaki alanlarında `bakis: gun` yazan ve bir planlama turunun ilk yeni bakışı olmayan durak devredilir. Kurulumda da sonraki her planlama turunda da yeni ya da sorusu değişmiş bakışların ilki yön sorusu sayılır; etiketi ne olursa olsun kullanıcıya sorulur. Kullanıcının geri bildirimiyle açılan turda buna yeniden yapılacak ve henüz yapılmamış bakışlar da girer, soruları aynı kalsa bile: yeni yönü önce o görür. Etiketsiz durak ve motorun hangi turda kabul edildiğini bilmediği durak da ona sorulur. Bakışların kaydını tutmayan eski sürümde kabul edilmiş planda `delegate`, tek planlama turu geçtiyse kaydı kendisi çıkarır: ilk bakış yön sorusudur. Birden çok tur geçtiyse hangi bakışın yön sorusu olduğu bilinmez; devir sonraki planlama turundan sonra işler. Devredilebilecek durak yoksa `delegate` bunu nedeniyle söyler.
- **Görevli.** Yapılacak başka iş kalmayınca ayrı bir oturum ürünü gerçek tarayıcıda açar, kararları okur ve sorudaki günü yaşar. Yalnız `gun-<iş>` kaydına, görüntülerine ve bulgu girdisine yazabilir. Günü ürünün geçici bir veri kopyasıyla yaşar; ürün buna izin vermiyorsa gerçek veriyi değiştirecek adımı atmaz ve göremedikleri arasında söyler. Motor kapanışta ürün dosyalarının, Git'in yok saydıkları dahil, değişmediğine (yok sayılanlarda yalnız başta var olanlar; `node_modules` gibi araç klasörleri ve günlükler dışında; 5000 dosyayı aşan klasör, toplam 500 MB'a sığmayan en büyük dosyalar ve okunamayan dosya değişmiş sayılmaz, özette bakılamadığı söylenir), kaydın `Yaşadıklarım` ve `Göremediklerim` bölümlerine ve iki genişlikte görüntüye kendisi bakar. Bağımsız denetim seçili moda uyar.
- **Sonra.** Motor kullanıcının adına yanıt yazmaz; durağı yaşanmış sayıp sürer. Bulgular gün bitene kadar bekler, sonra olağan düzeltme yoluna girer; düzeltmeden sonra gün yeniden yaşanmaz; ürüne son denetim bakar. İş baştan yapılırsa ya da soru değişirse gün yeniden yaşanır.
- **Yaşanamazsa.** Tarayıcı bağlantısı yoksa, görevli takılırsa, aynı dosyalar iki oturum üst üste ya da herhangi dosyalar üç oturum üst üste değişmiş bulunursa ya da bir kontrol üç oturum üst üste geçmezse soru nedeniyle birlikte kullanıcıya döner. Engel giderilince `delegate` yeniden çalıştırılırsa gün yeniden denenir.
- **Anlatım.** Ürün hazır özetinde yaşanan günler, kayıtlarının yeri ve görevlinin göremedikleri yer alır; `status` içinde `gun_devri` ve `yasanan_gunler` alanlarındadır.

Kurulumda plan ve kayıtlar denetlenir. Kontrol komutları için güvenli çalışmaları ve doğru davranışı hedeflemeleri aranır; ürün yokken kontrolün kaçırabileceği durumlar kurulumu reddettirmez. Kararlara uygunluk işlerin kapanışında ve son denetimde ürünün kendisinde aranır.

`standart` işlerde mevcut onaylı kontroller ve [modun gerektirdiği](#bağımsız-denetimin-üç-modu) bağımsız inceleme uygulanır. `tam` işlerde ek doğrulamanın türünü işin gereksinimleri belirler. Ara denetimler ihtiyaç varsa sıraya eklenir. Son denetim bütün işler ve düzeltmeler bittikten sonra çalışır. Önceki tamamlanmış bir işe ilişkin bulgu, bulgu girdisinden veya `[spec:<kayıt kimliği>]` ile bağlanmış bağımsız `finding_review.new` kanıtından alınır. Düzeltme işi kendi kanıt dosyasını ve düzelttiği işin dosyalarını değiştirebilir; `sahiplik` alanında yalnız kanıt dosyası yazar, öteki dosyaları motor hem işi yapana hem denetçiye söyler. Düzeltmenin yeniden üretim testi önce kırmızı, sonra yeşil olmalı. Açık bulgu kaldığında teslim özeti oluşmaz. Temiz son denetimden sonra özet, tamamlanan işleri ve kayıtta işaretlenen devir metnini gösterir.

Son denetim, gerekçeli kapsam dışı kararlar hariç kayıtlı her karar dosyasını gerçek ürünün gözlenen davranışıyla karşılaştırır. Her dosya, yolundan türetilen bir `karar_…` kabul ölçütüyle bağımsız makbuza bağlanır. Bir ölçüt eksikse, geçmediyse veya kanıt yetersizse ürün hazır sayılmaz. Uyumsuzluklar mevcut bulgu ve düzeltme akışına girer. Karar karşılaştırmasının sonucu, açık sınırlar ve kullanıcının ürünü nasıl açacağı devirde ayrıca doğrulanır. Önceden tamamlanmış bir son denetim yeni ölçütlerle yeniden çalışır.

Ürün kullanıcıya anlatılınca tur `project.py told --answer "<onun sözü>"` ile kapanır. Kullanıcı isterse her ekran ya da ana akış için "kafamdaki bu", "yeni fikir" veya "bu benim değil" der; konuşan ortak bunları aynı komutta `--label "<etiket>" "<ekran>" "<sözü>"` ile verir. Motor her etiketin sözünü ürün bittikten sonra yazdığı mesajlarda bütün kelimeler olarak arar (bir söz birkaç ekrana dayanak olabilir), sayıları kendisi çıkarır ve proje kaydına yazar; `status` çıktısında `uyum` altında sürüm sürüm görünür. Aynı ürün için yeniden verilen etiketler öncekinin yerine geçer, geri alınan güncellemeninki silinmez. Motor sözün etiketi gerçekten anlatıp anlatmadığına bakmaz. Etiketsiz de kapanır.

### Güncelleme: eski ve yeni yan yana

Bitmiş bir ürüne verilen tepki (`revise`) bir güncelleme açar (`project_versions.py`). Güncelleme, kullanıcı eski ve yeni sonucu yan yana görüp cevap vermeden bitmiş sayılmaz. Yeni üründe ve prototip turunda karşılaştırma yoktur.

- **İşaret.** `revise` açılırken motor dosyaların o anki hâlini hiçbir dalda olmayan bir commit olarak `refs/project-engine/` altında, kendi kaydıyla birlikte saklar. Dala commit atmaz; kullanıcının dalına, index'ine ve geçmişine dokunmaz. "Olmadı" ile açılan yeni turda işaret aynı kalır.
- **Kanıt.** Planlayan PLAN.md'nin `## Karşılaştırma` bölümüne eski sonucun dosyasını, yeni sonucun dosyasını ve ikisinin üretildiği aynı girdiyi yazar: ekranda iki görüntü, otomasyonda iki çıktı. Dosyaları üretmek işin görevidir. Motor iki tarafın bulunduğunu, yeninin bu turda üretildiğini ve önceden duran eskinin değişmediğini hem işin hem turun kapanışında denetler; eksikse kapanmaz. Gösterilecek sonuç yoksa `- yok: neden` yazılır ve kullanıcıya bu nedenle yine sorulur. Yeni güncellemede bölüm yeniden yazılır; onaylanmış önceki güncellemedekiyle aynıysa plan reddedilir. "Olmadı" turunda aynı kalabilir. Eski sonuç güncellemeden önce yoktuysa sayfa "bu turda üretildi" der. Eski plan biçimindeki projede (`plan_ozeti` yok) bölüm istenmez, soru yine sorulur.
- **Soru.** İşler ve son denetim bitince motor `proje/uretilen/karsilastirma.html` sayfasını yazar, `owner_question` ile durur ve güncellemenin tamamı için tek soru sorar:

```bash
python "$engine/project.py" accept --answer "<son mesajının tamamı>"      # tamam
python "$engine/project.py" revise --feedback olmadi.md          # olmadı: beğenmediği yeni bir tepkidir, tur sürer
python "$engine/project.py" rollback --answer "<son mesajının tamamı>"    # eskiye dön
```

`accept` ve `rollback` yalnız kullanıcının sayfa hazır olduktan sonra yazdığı son mesajın tamamını kabul eder; mesajın bir parçası yetmez. Aynı söz ürünün anlatılmasını da kapatır.

- **Geri alma** yalnız bu komutla olur. Güncelleme bitmeden de çalışır (tur durmuş, takılmış ya da "olmadı" turu sürüyorken): söz, son `revise` çağrısından sonraki son mesajın tamamıdır; turu açan mesaj sayılmaz. Motor geri alınacak sahipsiz değişiklikleri önceden adıyla yazar; yarım kalmış oturum varsa `--confirm-idle` ister ve o hedefi kapatır. Dosyaları bayt bayt, karar belgelerini, tepki arşivini, onaylı kontrolleri ve motorun kaydını işaretli hâle döndürür; güncellenmiş hâl `refs/project-engine/` altında kalır.
  - İçeriği yeni işarette birebir durmayan ya da güncellemeden önce Git'in yok saydığı bir dosyayı silecek veya üstüne yazacaksa başlamaz ve dosyayı adıyla söyler. Güncelleme açıldıktan sonra dala commit girdiyse de başlamaz ve çıkış yolunu yazar.
  - Açık bir dosya yüzünden yarıda kalırsa kalan dosyayı nedeniyle söyler; aynı komut kaldığı yerden sürer. O bitene kadar `run`, `revise` ve `accept` çalışmaz.
  - Onaylı kontroller yalnız onayı motor verdiyse kendiliğinden geri döner. Güncelleme sırasında motorun dışında onaylandılarsa geri alma başlamaz, soruda da nedeni ve yolu yazar. Kontrol dosyası `revise` öncesinde de onaysızsa o hâliyle döner; motorun güncellemede verdiği onay da geri gider, `run` dosyayı yine reddeder. Kullanıcının elle verdiği onay korunur.
  - Git'in yok saydığı dosyalar ve gizli adlar (`.env*`, `*.env`, `*credentials*.json`, `*.pem`, `*.key` gibi; kaynak ve belge uzantıları dışında bütün `secrets.*` ve `credentials.*`; tam liste `project_versions.py` içinde) saklanmaz ve geri gelmez. Bunlardan değişenler, bir de hiçbir işin dosyası olmayan değişiklikler, soruda ve geri alma çıktısında adıyla yazılır. `node_modules` gibi yeniden üretilen klasörlere bakılmaz.
  - `revise` öncesinde elle değiştirilmiş karar belgesi o hâliyle kalır; motor o belge için yeniden `revise` ister.

## Beğenilen ürünü son kullanıma hazırlamak

İşler ürünü kullanıcının beğendiği hâle getirir. Hazırlama döngüsü bunun üstüne gelir: tek bir işin değişikliğine değil bütün ürüne bakar ve kullanıcı başlatınca kendiliğinden yürür.

```powershell
python "$engine/project.py" loop guvenlik --minutes 240
python "$engine/project.py" loop temiz-kod --minutes 240
python "$engine/project.py" loop --close
```

1. Motor ürünün son commit'inden, ürün klasörünün dışında ayrı bir kopya kurar. Kopyada yalnız git'in izlediği dosyalar vardır: `.env`, veritabanı, yok sayılan hiçbir şey yoktur; ürüne geri gönderecek bağlantısı da yoktur. Herkes bu kopyada çalışır.
2. Bir ajan kopyaya bakıp o ürüne özel soruları çıkarır; bunlar profilin sabit sorularına eklenir. Her soru, yalnız okuyan ayrı bir denetime gider.
3. Bulguların hepsi tek işçiye verilir. İşçi kopyada düzeltir. Kontroller tutmazsa iki kez daha dener.
4. Kopyada elenmeyen düzeltmeyi motor ürüne yazar, ürünün kendisinde dener ve tutarsa tek commit olarak kaydeder. Tutmayan düzeltme ürünün geçmişine hiç girmez; kopya atılır ve yenisi kurulur. Yeniden deneyen işçi önceki denemenin neden tutmadığını kısaltılmadan görür. Kopyada koşan kontrolün tam çıktısını okuyabilir; ürünün kendisinde koşan kontrolünkini göremez, çünkü o çıktı kopyaya alınmayan veriyi içerebilir. Birden çok bulgu birlikte denendiyse sonra tek tek denenir, yalnız ürünü bozan bulgu geride kalır.
5. Gidermek görünüşü ya da davranışı değiştirecekse işçi yapmaz: soru, projenin soru kaydına hiçbir işi bekletmeyen bir soru olarak yazılır ve döngü sürer. Kullanıcı yapılmasını isterse `revise --feedback-text` ile yazar.
6. Denetimler yeniden bakar. Düzeltilecek bulgu kalmayınca döngü biter ve bulunanı, düzeltileni, sorulanı ve düzeltilemeyeni söyler. Aynı bulgu üç denetimde çıkarsa döngü durur.

**Kontroller nerede koşar.** Kopyadaki kontrol ön elemedir: kopyada geçmeyen düzeltme ürüne hiç değmez. Kopyada elenemeyen düzeltme kısa süre ürüne yazılır ve commit'ten önce bütün kontroller ürünün kendisinde koşar; tutmazsa dosyalar yedekten geri döner. Kopyada baştan çalışmayan kontrol (paket, `.env` ya da veri istiyorsa) orada atlanır; adı açılışta söylenir.

**Düzeltme denenirken bu projede commit atma, dal değiştirme, aynı dosyaları kaydetme.** Öteki dosyalarda çalışmak serbesttir. Yine de olursa motor kendi commit'ini atmaz ve ne olduğunu söyler:

- Kontrol geçti ama düzeltmenin yazdığı bir dosya bu arada değişti: motor aynı kontrolü kopyada koşturur. Kopyada da aynı içerik çıkıyorsa değiştiren programdır (biçimlendirici gibi) ve o hâl commit edilir. Çıkmıyorsa bütün dosyalar eski hâline döner, denenen hâl `saklanan` klasörüne alınır; tek bulguysa kullanıcıya kalır, birlikte denenen bulgular tek tek yeniden denenir. Yalnız üründe çalışabilen bir biçimlendirici de bu yüzden tanınamaz.
- Kontrol tutmadı ya da kanca reddetti: dosyalar eski hâline döner. Deneme sırasında değişen içerik `saklanan` klasörüne alınır, yeri o anda yazılır, motor onu silmez.
- Motor yarıda kesildikten sonra dosyayı kullanıcı değiştirdi: dosya yerinde kalır, döngü durur ve adını söyler. Denemenin öteki dosyaları geri alınır; denenen hâlleri `saklanan` klasörüne konur, adları ve yeri yazılır.
- Commit kancası ya da kullanıcı, commit'e denenenden farklı bir şey koymuş (kanca `git add` yapıyorsa): commit kalır. Fark yalnız düzeltmenin dosyalarındaysa motor ürünün kontrollerini commit'teki hâlde bir kez daha koşar. Geçerse bulgu giderilmiş sayılır; o anki ileti ve özet hangi dosyaların farklı olduğunu söyler. Geçmezse, kontrol koşamazsa ya da commit'e başka bir dosya girmişse bulgu "giderildi" sayılmaz, döngü durur ve dosyaları söyler.
- Kullanıcı deneme sırasında aynı dosyaları değiştirip commit etti: o dosyalara dokunulmaz, denemenin gerisi geri alınır, döngü durur. İçlerinde denenen düzeltmeden parçalar olabilir; motor geri aldığı dosyaları ve denenen hâllerinin yerini söyler. Aynı komut düzeltmeyi yeni hâlin üstünde yeniden yaptırır.
- Kullanıcı geçmişi değiştirdi (`git reset`, `commit --amend` gibi): motor eski hâlin üstüne kurulmuş düzeltmeyi kaydetmez, durur ve bunu söyler; aynı komut onu yeni hâlin üstünde yeniden yaptırır.
- Kullanıcının commit'i denemeyi içine almış: hangi dosyaları yeniden kaydetmesi gerektiği yazar; döngü kapatılırsa özet de yazar.

**Ürüne aktarma.** Ürüne yalnız motor yazar:

- Yalnız işçinin değiştirdiği dosyalar aktarılır. İşçinin kopyada attığı commit'lere, dallara ve `stash`'lere bakılmaz; kopyada kullanıcının `stash`'i de yoktur.
- Dosyalar tek hamlede yerine konur, yarım dosya kalmaz. Eski hâlleri yedeklenir; yedek, bütün dosyalar geri dönmeden silinmez.
- Kullanıcı aynı dosyayı düzeltme hazırlanırken değiştirdiyse aktarma durur ve dosyayı söyler. Kendi değişikliğini commit edip aynı komutu verince düzeltme onun üstünde yeniden yapılır.
- Motor izlenen hiçbir dosyayı git'ten çıkarmaz. Düzeltmenin eklediği yok sayma kuralı izlenen dosyalara uyuyorsa özet onları adıyla söyler: hâlâ git'tedirler, çıkarmak kullanıcının işidir.
- Gizli adlı dosya (`.env*`, `*.pem`, `secrets/` gibi; ücretsiz modellere gitmeyenlerle aynı liste, `project_workers.py` içindeki `is_private`), projede yok sayılan yol, git'in iç dosyaları, bağlar ve bağlı klasörlerin içi aktarılmaz; özet adlarını ve düzeltmenin bu yüzden eksik olabileceğini yazar.
- Düzeltme ancak kullanıcının yapabileceği bir şey istiyorsa (izlenen gizli dosyayı git'ten çıkarmak gibi) bulgu "giderildi" sayılmaz; özet "Bunu kendin yapmalısın" diye söyler.
- Projenin kayıtlarını (kararlar, iş dosyaları, plan) değiştiren ve `.gitignore` kuralı silen ya da daraltan düzeltme kabul edilmez; kural eklenebilir.
- Projenin kendi commit kancası commit'i reddederse dosyalar eski hâline döner ve döngü nedenini söyleyip durur.

**Başlama, durma, kapatma.**

- Döngü yalnız `run` ile bitmiş, commit edilmiş ve kontrollerinden geçen üründe başlar. Git submodule olan projede ve `--harness antigravity` ile yürüyen projede açılmaz. Açık bir güncelleme (süren `revise`, cevap bekleyen karşılaştırma, yarım geri alma) varken de açılmaz. Bir döngü açıkken başka döngü, `run`, `init`, `revise`, `accept`, `rollback` ve `plan` çalışmaz. Döngüden sonraki güncellemeyi geri almak döngünün düzeltmelerini korur.
- Duran döngü aynı komutla sürer. Ürünün kontrolleri o anda geçmiyorsa işçi çalıştırmadan yeniden durur ve bunu söyler. Süre bittiyse işçi kopyada kaldığı yerden devam eder; oturum yarıda kesildiyse ya da kopya yoksa ürünün son commit'inden yeni kopya kurulur ve o düzeltme baştan yapılır.
- `loop --close` açık döngüyü her duruştan kapatır, git çalışmasa da. Aktarılmış düzeltmeler kalır, yarım kalan iş kopyayla birlikte silinir, denenen düzeltme üründen geri alınır. Geri alınamayan dosya varsa (salt okunur, dolu disk) yine kapatır, ama hangi dosyaların yarım kaldığını ve yedeklerinin yerini söyler. Özet, bakılamayan soruları da yazar. Motorun okuyamadığı döngü kaydı (eski sürümden kalmış ya da bozuk) sürdürülmez; `loop --close` onu ürüne dokunmadan kapatır ve neyin bilinmediğini söyler. Commit atıldıktan sonra sürüm kaydı kilitli kaldıysa özet commit atmamanı söyler; kilidi kaldırıp yeniden `loop --close` vermek ya da yeni döngü açmak hazırlık alanını düzeltir.
- Motor yalnız kendi kurduğu ve kaydettiği kopyayı siler. Bir program kopyayı kullanıyorsa özet yerini söyler, sonraki döngü yeniden dener.
- Bir denetçi bile gidermenin ürünü değiştireceğini söylerse bulgu kullanıcıya sorulur; işçi, sorulanların listesini "dokunma" diye görür. Önceki bir döngüde sorulmuş ve "Yapılsın" denmemiş bulgu işçiye gitmez; cevabını bekleyen soru her özetin sonunda yeniden yazar.
- Döngü ürünü değiştirdiği için sonraki `run` son denetimi yeniden yapar. Açık döngü `status` çıktısında `hazirlama_dongusu`, bitenler `biten_donguler` altındadır.
- Çıkış kodları: 0 temiz bitti, duraklatıldı ya da kapatıldı; 1 durdu ya da düzeltilemeyen bulguyla bitti; 2 bitti ve kullanıcıya soru var.

**Bilinen sınırlar.**

- Tasarım kazayı önler, kötü niyeti değil: kabuk kullanabilen işçi, bilgisayardaki tam yolu bilirse ürünün gerçek klasörüne ulaşabilir. İşçiye bu yol söylenmez; ortam değişkenlerinden ve kopyanın git kayıtlarından da çıkarılır.
- Üründe koşan kontrolün düzeltme dışındaki dosyalara yazdıkları (veritabanı, çıktı dosyası) motorun işi değildir; izlenmez ve geri alınmaz.
- Kopya, motorun durum klasörünün altındadır; o klasördeki kayıtlar ürünün yolunu içerir. İşçi kendi klasörünün üstüne çıkıp onları okursa yolu öğrenir.
- Git'e girmeyen `.claude/settings.local.json` kopyada yoktur. İşçinin yazma ve komut izinleri kullanıcı düzeyinde ya da git'teki `.claude/settings.json` içinde olmalıdır.
- Claude Code ve Codex güveni klasöre bağlar; ürüne verilen güven kopyada geçmez. Kopyaya güven gerekiyorsa (`run` ile aynı koşullar) döngü hiçbir oturum açmadan durur ve kopyanın yolunu söyler. Kullanıcı güveni orada bir kez verir; sonraki kopyalar aynı yere kurulur.
- Harf büyüklüğüne bakmayan dosya sisteminde (Windows) yalnız adının harfi değişen dosyanın yeni adı aktarılmaz; içerik değişikliği aktarılır.
- `goal.py pause` ürün klasöründen verilince kopyada çalışan işçiyi duraklatmaz; döngü süresi bitince ya da komut kesilince durur.
- Paketleri kurulu olmayan kopyada ürünü açamayan işçi, ekran işi olan üründe görüntü alamaz ve düzeltmesi kabul edilmez.

Yeni döngü kod değildir: [loop-profiles.json](../engineering-standards/loop-profiles.json) dosyasına `konu`, her ürüne sorulan `sorular` ve ürüne özel soruları çıkaran ajana sorulan `urune_ozel` alanlarıyla bir profil eklenir ve kurulum güncellenir.

## Kaynaklar

ICM’den sınırlı bağlam ve yol gösterici örnekler uyarlandı. Önceki ürün belgeleri yerinde yeniden kullanılabilir. [ICM kaynağı](https://github.com/RinDig/icm-architect/tree/8bc2f5610d3843b3ffa31a142effe6b6337fef3c) · [MIT bildirimi](../engineering-standards/project-icm-license.txt)
