# Mühendislik yaşam döngüsü

Global kurulumdaki `lifecycle.py`, yalnız açıkça etkinleştirilen Git çalışma kopyalarında otomatik hafıza araması ve kapanış denetimi yapar. Mevcut kişisel hafıza bağlantılarına dokunmaz. Projeye özgü kararlar proje kayıtlarında, genellenebilir teknik öğrenimler ayrı private engineering-memory deposunda tutulur.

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

Değişen projede onaylı kontrol yoksa başarılı kapanış kaydı oluşmaz. Kontroller gerçek çalışma kopyasında shell kullanılmadan çalışır; sabit adet veya iç zaman aşımı tavanı yoktur. İhtiyaç halinde onaylı checks.json kontrolüne pozitif `timeout_seconds` eklenebilir. Native hook'un dış çalışma bütçesi kurulumda `--hook-timeout` ile seçilebilir. Kapanış kanıtı HEAD, index, izlenen ve yok sayılmayan dosyaların içeriklerine bağlıdır. Dosya içerikleri sabit bellekli parçalar halinde hash'lenir; önceki 20.000 dosya ve 256 MiB proje tavanı doğrulamayı durdurmaz. Alt modül ve sembolik bağlantı içeren ağaçlar ayrı doğrulama gerektirir. Yok sayılan dosyalar, dış servisler, çalıştırma ortamı ve bağımsız incelemenin semantik doğruluğu bu hash ile kanıtlanmaz.

Her tur başında ortak hafıza motoru ilgili concepts notlarını seçer. Hook yalnız aday kimliklerini ve doğrulama durumlarını verir. Ajan, seçilen notların kaynaklarını ve kısa alıntılarını `memory-recall --turn TURN_TOKEN` komutuyla araç çıktısı olarak alır. Alıntı, seçilen sürümün eşleşen bölümünden alınır. Arama dizinindeki metin o sürümde bulunamazsa not gövdesinin başı kullanılır. Seçimden sonra değişen veya silinen bir not kullanılamıyor olarak işaretlenir. Hedefli yeni bir arama için `memory-recall QUERY` kullanılabilir. Goal Engine oturumunda sandbox dizine erişimi engellerse komut sorguyu oturumu başlatan motora iletir; motor sandbox dışında salt okunur arar ([ayrıntı](lifecycle/assurance.md#section-5)). Model mevcut görevden elde edilen öğrenimleri (kullanıcıdan ve AI'nın deneyiminden) değerlendirir, yeni veya güncellenen notu motorla kaydeder ve tur token'ıyla `reflect` çağırır. Yeni öğrenim yoksa gerekçe verir. Kapanış denetimi ilgili notun gerçekten değiştiğini, motor tarafından okunabildiğini ve son proje sürümüne ait değerlendirmeyi denetler. Bu kayıt içerik doğruluğunun, muhakemenin veya bağımsız denetçinin kanıtı değildir. Ham konuşmalar state'e kaydedilmez. Aynı işletim sistemi yetkilerine sahip ajan bu yerel state'i değiştirebilir; güvenlik sandbox'ı değildir.

Gerekli kontrol eksikse ilk Stop dönüşünde devam isteği verilir. Devam turunda tekrar denetlenir; sonsuz döngü kurulmaması için ikinci başarısızlık yerel state'te unverified kalır. Kesilen tur doğrulanmış sayılmaz. Birden fazla workspace veya bilinmeyen oturum kimliği olan hook otomatik kapsam seçmez. Aynı harness oturumunda eşzamanlı kullanıcı turları desteklenmez. Gerçek istemci hook teslimi ve izinleri her harness'ta ayrıca sınanmalıdır. Private hafızanın otomatik Git senkronizasyonu yalnız gözden geçirilip turda belirtilen not sürümlerini commit eder; aşağıdaki güvence sözleşmesini izler.

Son kapanış durumlarını incelemek için proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" status` çalıştır. `verified` yerel mekanik kontrollerin geçtiğini ifade eder, bağımsız semantik doğruluk veya başarı garantisi değildir.

Devre dışı bırakma: aynı proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" disable`.

Kaynak araştırması: [Coding Constitution doğrulama kapısı](https://github.com/pdewost/coding-constitution/tree/6d3006f6c16c1c62e974f4585b345fdd24bc4494/_skills/verify_gate) değişiklik sürümüne bağlı doğrulama ve bağımsız attestation ayrımı için incelendi. Burada dış denetim altyapısı kopyalanmadı; mevcut mekanizmalar sade biçimde genişletildi.

## Paket yapısı

`lifecycle.py` eski CLI girişidir. İşlevler `engineering-standards/lifecycle/` paketindedir; aynı API `import lifecycle` ile kullanılabilir.

| Kod | İlgili testler | İlgili belge |
|---|---|---|
| [models.py](../engineering-standards/lifecycle/models.py) — veri sözleşmeleri | [Durum ve sözleşmeler](../tests/lifecycle/test_state_machine.py), [hafıza](../tests/lifecycle/test_memory.py) | [Güvence](lifecycle/assurance.md) |
| [storage.py](../engineering-standards/lifecycle/storage.py) — Git, state ve hafıza | [Depolama](../tests/lifecycle/test_storage.py), [hafıza](../tests/lifecycle/test_memory.py) | [Güvence](lifecycle/assurance.md) |
| [state_machine.py](../engineering-standards/lifecycle/state_machine.py) — başlangıç, öğrenim, devam | [Durum geçişleri](../tests/lifecycle/test_state_machine.py), [hafıza](../tests/lifecycle/test_memory.py) | [Güvence](lifecycle/assurance.md), [Goal Engine](goal-engine.md) |
| [gates.py](../engineering-standards/lifecycle/gates.py) — kapanış ve doğrulama | [Kapılar](../tests/lifecycle/test_gates.py) | [Doğrulama](lifecycle/verification.md) |
| [runner.py](../engineering-standards/lifecycle/runner.py) — harness olayları | [Durum geçişleri](../tests/lifecycle/test_state_machine.py), [kapılar](../tests/lifecycle/test_gates.py) | [Hook sözleşmesi](hook-kaynaklari.md) |
| [cli.py](../engineering-standards/lifecycle/cli.py) — mevcut komutlar | [CLI ve facade](../engineering-standards/test_lifecycle_facade.py), [kurulum](../engineering-standards/test_install.py) | Bu dizin ve ilgili komutun konu belgesi |
| [evaluation.py](../engineering-standards/lifecycle/evaluation.py) — ölçüm ve teşhis | [Değerlendirme](../tests/lifecycle/test_evaluation.py) | [Ölçüm](lifecycle/evaluation.md) |
| [campaigns.py](../engineering-standards/lifecycle/campaigns.py) — iyileştirme ve yayın gözlemleri | [Kampanyalar](../tests/lifecycle/test_campaigns.py) | [İyileştirme](lifecycle/improvement.md), [Yetki](lifecycle/autonomy.md) |

Geliştirme sırasında görevle ilgili modülden, test grubundan ve konu belgesinden başla; diğerlerini yalnız ilgili bağımlılığı anlamak veya regresyon riskini değerlendirmek için aç. Mevcut ortak standartlar ve bağımsız doğrulama yükümlülükleri değişmez. Örneğin repo kökünden `python -m unittest tests.lifecycle.test_gates -v` yalnız kapanış kapılarının testlerini çalıştırır. `python -m unittest discover -s engineering-standards -v` eski genel keşif arayüzüyle bütün testleri çalıştırmaya devam eder.

Kapanışın mevcut yetki sınırları korunur: lifecycle komut çalıştırıcısı yalnız kullandığı salt okunur Git işlemlerini ve doğrulanmış hafıza motorunun mevcut işlemlerini kabul eder. Kullanıcı onayına ait plan, Harbor havuzu ve yetki JSON'u proje dışında; ajan tarafından hazırlanan kampanya isteği ve öğrenim JSON'u proje içinde, küçük bir normal dosya olmalıdır. Öğrenim için stdin desteği değişmez. Bunlar işletim sistemi sandbox'ı değildir.

Kurulum, eski tek dosyadan pakete geçişi yönetilen bir güncelleme olarak yapar. CLI yolları değişmez. Eski monolitik sürüme geri dönüşte yeni paket dizininin eski Python dosyasını gölgelemesi nedeniyle, eski kurucuyla doğrudan downgrade desteklenmez; eski sürümün temiz kurulumuna geçilmelidir.

Aşağıdaki başlıklar eski bağlantıları korur; ayrıntılar konu bazında ayrılmıştır.

## Dört güvence

[Ayrıntılar](lifecycle/assurance.md#section-1)

## Gerçek bağımsız inceleme ve deneyim doğrulaması

[Ayrıntılar](lifecycle/assurance.md#section-2)

## FreeHand'den uyarlanan yerel kabiliyetler

[Ayrıntılar](lifecycle/assurance.md#section-3)

## Windows kurulumu: sorun giderme

[Ayrıntılar](lifecycle/assurance.md#section-4)

## Workspace içi öğrenim teslimi

[Ayrıntılar](lifecycle/assurance.md#section-5)

## Engineering Evaluation — yerel operasyon ölçümü

[Ayrıntılar](lifecycle/evaluation.md#section-6)

## Kontrollü değerlendirme ve Engineering Improvement

[Ayrıntılar](lifecycle/improvement.md#section-7)

## Sınırlandırılmış otonom Engineering Improvement

[Ayrıntılar](lifecycle/improvement.md#section-8)

### Bütünleşik kurulum ve kampanya yaşam döngüsü

[Ayrıntılar](lifecycle/improvement.md#section-9)

### Kalıcı yetki, gerçek oracle ve CI kontrollü otomatik yayınlama

[Ayrıntılar](lifecycle/autonomy.md#section-10)

### Hata görünürlüğü ve yapılandırılmış teşhis kanıtı

[Ayrıntılar](lifecycle/evaluation.md#section-11)

### Harbor: gerçek ajan deneyleri ve AgentLens süreç değerlendirmesi

[Ayrıntılar](lifecycle/harbor.md#section-12)

### Evaluation → Improvement feedback loops

[Ayrıntılar](lifecycle/evaluation.md#section-13)

### Targeted evidence access, knowledge provenance and exceptional Stop handling

[Ayrıntılar](lifecycle/verification.md#section-14)

### Kampanya geçmişinin yeni kararlarda kullanılması

[Ayrıntılar](lifecycle/autonomy.md#section-15)

### Kaynak okuma kapsamı — gözlenen kanıt

[Ayrıntılar](lifecycle/evaluation.md#section-16)

### Açık kabul kriterlerinin ayrı doğrulanması

[Ayrıntılar](lifecycle/verification.md#section-17)

### Hata çevresindeki gözlenen işlem sırası

[Ayrıntılar](lifecycle/evaluation.md#section-18)

### Önceden öngörülen gelişim ile gözlenen sonuçların karşılaştırılması

[Ayrıntılar](lifecycle/autonomy.md#section-19)

### Native sonuçla hedefli teşhis derinleştirme

[Ayrıntılar](lifecycle/evaluation.md#section-20)

### Kalite korunarak zaman optimizasyonu (deney adayı)

[Ayrıntılar](lifecycle/harbor.md#section-21)

### Mevcut turun mekanik kapanış kanıtı

[Ayrıntılar](lifecycle/verification.md#section-22)

### Görev kapsamı ve kapanış

[Ayrıntılar](lifecycle/verification.md#section-23)

### Bağımsız incelemenin bağlamı ve ret gerekçesi

[Ayrıntılar](lifecycle/verification.md#section-24)
