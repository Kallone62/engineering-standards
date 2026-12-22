# Yaşam döngüsü — yayın ve kampanya yetkisi

[Yaşam döngüsü dizini](../lifecycle.md)

<a id="section-10"></a>

### Kalıcı yetki, gerçek oracle ve CI kontrollü otomatik yayınlama

Bu sürüm `independent_eval.py` ve `autonomy.py` bileşenlerini de merkezi kurulum ve manifest kapsamına alır. Bağımsız oracle, adaydan ayrı sabit kodla gerçek baseline ve candidate Python runtime'larını ayrı geçici süreçlerde çalıştırır. Geliştirme ve doğrulama kümelerinin her birinde altı vaka vardır. İki küme de not sınıflandırmasını, izinli dosya kapsamını, native token sayaçlarını, sayaç farklarını ve onaylı kontrol şemasını sınar. Geliştirme kümesindeki baskı vakası önceki revizyonun başarılı incelemesinin yeni revizyon için reddedildiğini, doğrulama kümesindeki baskı vakası ise yalnızca mock kanıtının gerçek kabul koşulunu karşılamadığını denetler. Oracle'ın içeriği hash ile dondurulur. Her manifest, kendi kümesindeki güncel vakaların tamamını sabit içerik özetleriyle içermelidir. Vaka çıkarılmış bir manifest, dosya adı ve SHA-256 özeti geçerli olsa bile reddedilir. Aynı vaka üç kez çalıştırılır; kararsız sonuç, yeni regresyon veya iki kümede de tekrarlanabilir fail→pass olmaması adayı engeller. Bunlar sabit, açık regresyon oracle'larıdır, saklı model performans benchmark'ı veya istatistiksel anlamlılık kanıtı değildir. Deterministik regresyon kümeleri yeniden kullanılabilir; Caliper'ın istatistiksel saklı küme tüketim kuralı değişmez. Kapsam dışı hata/performans için yeni bağımsız oracle veya gerçek Caliper/Harbor deneyi gerekir. `-I` ve worktree OS güvenlik sandbox'ı değildir.

Yetkili kullanıcının bir kez hazırladığı dış JSON politika ile `lifecycle.py improvement-authorize POLICY.json` kullanılır. Kaynak repo yaşam döngüsü önce etkinleştirilmeli, mevcut bağımsız reviewer, karar kayıtları ve onaylı kontroller bulunmalıdır. Politika alanları:

```json
{
  "schema": 1,
  "expires_at": 0,
  "max_campaigns": 5,
  "max_seconds": 1800,
  "ci_seconds": 1800,
  "allowed_paths": ["engineering-standards/observations.py"],
  "proposer": {"kind":"codex","path":"<native Codex mutlak yolu>","sha256":"<SHA256>"},
  "gh": {"path":"<native gh mutlak yolu>","sha256":"<SHA256>"},
  "github_repository":"OWNER/engineering-standards",
  "remote_url":"https://github.com/OWNER/engineering-standards.git",
  "branch":"main",
  "publish":true,
  "install":true
}
```

Elle JSON hazırlamak yerine kaynak repo kökünden bir kez `lifecycle.py improvement-setup --days N --max-campaigns N --campaign-seconds N --ci-seconds N --publish --install` kullanılabilir. Native Codex ve gh PATH üzerinden bulunur veya `--codex` / `--gh` ile mutlak yol verilir. Bu komut yalnız yoksa özel olarak ignore edilen yerel checks.json, derleme kontrolü, mevcut bağlayıcı karar dosyaları ve fresh read-only Codex reviewer yapılandırmasını oluşturur; mevcut onaysız config'i ezmez. Oluşturulan derleme kontrolü `engineering-standards/` altındaki paket modüllerini de kapsar. Gerçek model erişimini garanti etmez. Elle politika için yer tutucuları ve expires_at Unix saniyesini gerçek, yetkilendirilmiş değerlerle değiştir. Rakamlar örnektir, kullanıcının bütçe kararı değildir. Her kampanya bir geri alınamaz yerel bütçe slotu tüketir; aynı politika yeniden oluşturulamaz, `improvement-revoke` ile açıkça sona erdirilir. Süre/deneme sayısı sınırı vardır; sağlayıcı token/ücret sınırı ayrıca sağlayıcıda uygulanmalıdır. Varsayılan kurulum kapsamı yalnız `observations.py` yoludur; bağlayıcı belgeler, güvence, test, kurulum ve yayınlama kodları ayrı denetimli geliştirmedir. Kaynak repo dışındaki projeler global değiştirme yetkisi kazanmaz.

Onaydan sonra hook yalnız bu kaynak repodaki yetkili çalışma oturumuna kalan bütçeyi ve `improvement-auto REQUEST.json` arayüzünü aktarır. İstek `origin, objective, hypothesis, evidence, signal` alanlarını içerir; reaktif signal tam mevcut sinyal kimliği, araştırma için null'dır. Her kampanya için yeni kullanıcı onayı gerekmez; kapsam, kaynaklar, oracle, Git hedefi ve bütçe mevcut politika ile belirlenir. Uzun deneyler hook içinde çalıştırılmaz. Kullanıcı tarafından yetkilendirilmiş ajan/runner işi yürütür. Dış ortam yazma yetkisi yoksa başarısızlık bildirilir; sandbox yetkisi genişletilmez.

Yöntem evrimi için kullanıcı mevcut `improvement-authorize POLICY.json` akışında `allowed_paths` alanına açıkça `engineering-standards/methods.py` ekler ve bağımsız Harbor paketlerini sabitler. Mevcut kayıtlı yetki kapsamı kendiliğinden genişlemez. Etkin yetki değişecekse mevcut revoke ve authorize akışı kullanılır. Örnek yöntem isteği aşağıdadır.

```json
{"origin":"research","objective":"...","hypothesis":"...","evidence":["..."],"signal":null,"evaluation_kind":"harbor","method_target":"verification"}
```

Her istek, yetki politikasında izin verilen yöntem dosyası kapsamında tek bir aile seçer. `method_target` içermeyen istekler gözlem dosyasına yönelik mevcut akışı kullanır. Yöntem kampanyasında Harbor yoksa deterministik değerlendirmeye geçilmez. Kabul koşulları için [bağımsız yöntem doğrulamasına](improvement.md#bağımsız-doğrulama-altında-teknik-yöntemlerin-geliştirilmesi) bak.

Olumlu aday önce mevcut bağımsız adoption incelemesi ve yerel onaylı kontrollerden geçer. Daha sonra, yerel kabul henüz yapılmadan, tam commit SHA ile ayrı `engineering-validation-<SHA>` uzak dalına gönderilir. GitHub CLI yalnız yetkilendirilmiş repo ve test.yml workflow'undan aynı SHA ve dal için push çalışmasını okur. Windows ve Ubuntu job'larının başarıları bulunmadan ana dal ilerletilmez. Ardından onay, kaynak sürümü ve karar kanıtları yeniden kontrol edilir; yerel adoption kapısı ancak bu durumda tamamlanır. Temel uzak dalın SHA'sı tekrar kontrol edilir ve yalnız doğrulanmış aday ilerletilir. Doğrulama dalı yalnız kendi SHA'sına eşleşen lease ile temizlenir. CI süre içinde tamamlanmazsa `improvement-release CAMPAIGN_ID` ile aynı aday devam ettirilebilir; yeni model kampanyası başlatılmaz. Yerel ve uzak sürüm ayrımı kaydedilir. Başarısız yayın ayrı release-error kaydı alır; hook bunu otomatik tekrar kuyruğuna koymaz. Hata giderildikten sonra aynı adayın açık release çağrısıyla devam edilebilir; kalan doğrulama dalı yalnız kendi SHA'sı doğrulanarak temizlenir. GitHub erişimi ve gerçek sağlayıcı yetkileri kullanıcı ortamında gereklidir.

Yayın başarıyla doğrulanırsa ve politika global kuruluma izin veriyorsa mevcut `install.py update --global` çağrılır. Kurucu normal işlem sırasında yalnız değiştirdiği ve hâlâ kendi yazdığı içeriğe sahip dosyaları hata halinde önceki haline döndürür; eşzamanlı dış değişikliği ezmez. Ani süreç/power kaybı tam çok-dosyalı atomiklik sağlamaz; verify ve önceki Git sürümünden update ile kurtarma mümkündür. Yayınlandı ancak kurulum başarısız durumları açıkça ayrılır; otomatik force reset veya uzak geri alma yapılmaz.

Yeni kod gerçek GitHub, Codex ve yerel Windows uygulaması entegrasyonu için yetkili çalışma ortamına ihtiyaç duyar; birim testleri canlı uzak yayınlama yerine sınır, bütçe ve CI sonucu ayrımını doğrular. Kaynak ve yöntem: önceki SkillOpt-Sleep bütçe/aday hazırlama, A-Evolve worktree, Ouroboros tetikleme, bağımsız doğrulama ve Karpathy autoresearch sabit oracle yaklaşımı. Yeni üçüncü taraf runtime bağımlılığı eklenmedi.

Yayınlama ve öğrenme bağlantısı: Kampanya makbuzu artık `published-<id>.json` içindeki GitHub yayını, CI kimliği, başarısız kurulum ve başarıyla kaydedilen global kurulum durumlarını aynı öğrenme değerlendirmesine taşır. Yeni yayın kayıtları kampanya sonucu ve yerel kabul SHA-256 değerlerine de bağlanır; eski kayıtlar kampanya, aday, temel sürüm ve CI kimlikleriyle eşleştirilir. Yerel kabul daha önce öğrenilmiş olsa bile yayın veya kurulum durumu değiştiğinde yeni makbuz tekrar değerlendirilir. Kapanışta bütün makbuz yeniden oluşturularak yalnız incelenmiş sürüm işlenmiş sayılır. Yayın/kurulum kaydı geçmişteki olayın kanıtıdır; mevcut canlı performansın kanıtı değildir. Ham plan, yol, patch veya konuşma içeriği makbuza aktarılmaz.

<a id="section-15"></a>

### Kampanya geçmişinin yeni kararlarda kullanılması

Kaynak repo oturumuna son kampanyaların doğrulanmış kimlikleri ve durumları eklenir. Ajan, önceki hedefleri, hipotezleri ve sonuç ayrıntılarını gerektikçe `improvement-history` komutunun araç çıktısından okur. Öğrenim değerlendirmesi tamamlanan kampanyalar da bu geçmişte yer alır. Yeni bir model çağrısı veya depolama katmanı oluşturulmaz. `lifecycle.py improvement-history` etkin projenin sınırlı geçmişini okur; `--objective "HEDEF"` boşluk ve büyük/küçük harf normalleştirmesiyle aynı hedef metninin kayıtlarını arar. Bu eşleşme semantik eşdeğerlik kanıtı değildir. En fazla son 60 kayıt incelenir; çıktı en fazla 20 sonuçtur. Plan ve sonuç kimlikleri mevcut makbuzlarla doğrulanır; yalnız sınırlı hedef/hipotez, sürüm, durum ve kanıt kimlikleri sunulur. Ham kanıt, adaptör yolları veya konuşmalar aktarılmaz. Başarısızlık yeni denemeyi yasaklamaz; önceki hipotez ve deneyin koşulları değerlendirilir. Yayın ve kurulum durumu tarihsel kayıttır, canlı başarı kanıtı değildir.

Kaynak fikir: [Ouroboros post-task promotion](https://github.com/razzant/ouroboros/blob/c6a01aca3ebe1a1c8610069fdcaf578fbfc17b97/ouroboros/post_task_evolution.py#L277-L340) ve [objective fingerprint](https://github.com/razzant/ouroboros/blob/c6a01aca3ebe1a1c8610069fdcaf578fbfc17b97/ouroboros/evolution_fingerprint.py). Bağımsız gerçekleştirim; mevcut kabul kapısı, yetki ve bütçe sınırları değişmez.

<a id="section-19"></a>

### Önceden öngörülen gelişim ile gözlenen sonuçların karşılaştırılması

AHE [evaluate_changes](https://github.com/china-qijizhifeng/agentic-harness-engineering/blob/182ea06e578df7b1d503eca537503c1e4c5a8a58/evolve.py#L2247-L2340) yaklaşımının yalnızca eksik öngörü geri bildirimi mevcut deney motoruna uyarlanır. İsteğe bağlı `development_predictions` alanı onaylanan kampanya planında ve standing isteklerinde en fazla 24 bilinen geliştirme görevi kimliği hash'ini `improve`, `unchanged` veya `regress` yönüyle bağlar. Caliper ve deterministik durumda görev adı SHA-256'sı, Harbor için önceki karşılaştırılabilir development satırının task_id_sha256 değeri kullanılır. Kimlik bilinmiyorsa tahmin uydurulmaz. Alan planın mevcut hash'ine dahildir; yeni model çağrısı gerekmez. Yalnız ölçülebilen development sonuçlarıyla beklenen yön karşılaştırılır; eksik, kıyaslanamayan veya kararsız oracle sonucu unknown kalır. Öngörü dışı iyileşme ve gerilemeler ayrıca sayılır. Geri bildirim sonuç kaydında ve öğrenme makbuzunda saklanır. Geçmiş kampanyaların ayrıntıları `improvement-history` çıktısında görünür. Holdout tahmini veya görev kimliği bu mekanizmaya girmez. Öngörülerin gerçekleşmesi kabul koşullarını değiştirmez ve nedensel etki ispatı değildir.

Onaylı açık kabul kriterleri üretim yapan modele tur başlangıcında ve native bağlam yenilemesinde mevcut politika üzerinden gösterilir. Böylece yeni kapanış koşulları üreticiye gizli kalmaz. Politika okunamıyorsa bağlam yenilemesinde açıkça bilinmeyen olarak belirtilir; mevcut kapanış doğrulaması değişmez. Uçtan uca lifecycle testi aynı hash-bağlı harici denetçiyle genel pass içinde başarısız bir kriterin teslimi engellediğini, gerçek çıktı düzeltildiğinde teslimin doğrulandığını ve kriterin bağlam yenilemesinde korunduğunu sınar.

#### Kampanya rezervasyonu, kilit ve doğrulama dalı

Onaylı planın kapsamı, temiz temel sürümü, sinyal geçerliliği ve karar dosyaları doğrulandıktan sonra, kalıcı onay yazılmadan hemen önce bütçe slotu ayrılır. Başlatılan veya rezervasyon sonrası çökme nedeniyle sonucu belirsiz kalan kampanyaların slotları kendiliğinden iade edilmez. Standing run, goal ve hafıza senkronizasyonu aynı işletim sistemi dosya kilidi mekanizmasını kullanır; kilit dosyasının varlığı tek başına aktif işlem anlamına gelmez. Süreç kapandığında işletim sistemi kilidi bırakır. Eski sürümden kalan `standing-run.lock` dizini otomatik silinmez: eski süreçlerin durduğu doğrulandıktan sonra sahibi kurtarır. Windows [`_locking` sözleşmesine](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/locking?view=msvc-170) göre `LK_NBLCK` çakışmada beklemeden hata verir ve dosya sonrasındaki baytlar da kilitlenebilir; bu nedenle kilit dosyasına tekrar tekrar bayt yazılmaz. Kesin CI reddinde yalnız aynı aday SHA'sına bağlı doğrulama dalı lease denetimiyle temizlenir. Başka sürümdeki dal silinmez. CI devam ediyorsa veya GitHub kanıtına geçici olarak erişilemiyorsa dal korunur. GitHub API hatası, zaman aşımı, bozuk veya eksik yanıt sonrasında yetkili süre içinde yeniden denenir. Süre dolduğunda aynı aday `improvement-release CAMPAIGN_ID` ile sürdürülebilir. Uzak temizliğin başarısızlığı ayrı engel olarak bildirilir.
