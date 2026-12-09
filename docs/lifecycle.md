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

Değişen projede onaylı kontrol yoksa başarılı kapanış kaydı oluşmaz. Kontroller gerçek çalışma kopyasında, shell kullanılmadan, her biri 10 saniye üst süreyle çalışır. Uzun süren kontroller mevcut CI'da ayrıca yürütülmelidir. Kapanış kanıtı HEAD, index, izlenen ve yok sayılmayan dosyaların içeriklerine bağlıdır. Alt modül ve sembolik bağlantı içeren veya boyut sınırını aşan ağaçlar bu yöntemle doğrulanmış sayılmaz. Yok sayılan dosyalar, dış servisler, çalıştırma ortamı ve bağımsız incelemenin semantik doğruluğu bu hash ile kanıtlanmaz.

Her tur başında ortak hafıza motoru ilgili concepts notlarını seçer. Hook yalnız aday kimliklerini ve doğrulama durumlarını verir. Ajan, seçilen notların kaynaklarını ve kısa alıntılarını `memory-recall --turn TURN_TOKEN` komutuyla araç çıktısı olarak alır. Alıntı, seçilen sürümün eşleşen bölümünden alınır. Arama dizinindeki metin o sürümde bulunamazsa not gövdesinin başı kullanılır. Seçimden sonra değişen veya silinen bir not kullanılamıyor olarak işaretlenir. Hedefli yeni bir arama için `memory-recall QUERY` kullanılabilir. Model mevcut görevden elde edilen öğrenimleri (kullanıcıdan ve AI'nın deneyiminden) değerlendirir, yeni veya güncellenen notu motorla kaydeder ve tur token'ıyla `reflect` çağırır. Yeni öğrenim yoksa gerekçe verir. Kapanış denetimi ilgili notun gerçekten değiştiğini, motor tarafından okunabildiğini ve son proje sürümüne ait değerlendirmeyi denetler. Bu kayıt içerik doğruluğunun, muhakemenin veya bağımsız denetçinin kanıtı değildir. Ham konuşmalar state'e kaydedilmez. Aynı işletim sistemi yetkilerine sahip ajan bu yerel state'i değiştirebilir; güvenlik sandbox'ı değildir.

Gerekli kontrol eksikse ilk Stop dönüşünde devam isteği verilir. Devam turunda tekrar denetlenir; sonsuz döngü kurulmaması için ikinci başarısızlık yerel state'te unverified kalır. Kesilen tur doğrulanmış sayılmaz. Birden fazla workspace veya bilinmeyen oturum kimliği olan hook otomatik kapsam seçmez. Aynı harness oturumunda eşzamanlı kullanıcı turları desteklenmez. Gerçek istemci hook teslimi ve izinleri her harness'ta ayrıca sınanmalıdır. Private hafızanın otomatik Git senkronizasyonu yalnız gözden geçirilip turda belirtilen not sürümlerini commit eder; aşağıdaki güvence sözleşmesini izler.

Son kapanış durumlarını incelemek için proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" status` çalıştır. `verified` yerel mekanik kontrollerin geçtiğini ifade eder, bağımsız semantik doğruluk veya başarı garantisi değildir.

Devre dışı bırakma: aynı proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" disable`.

Kaynak araştırması: [Coding Constitution doğrulama kapısı](https://github.com/pdewost/coding-constitution/tree/6d3006f6c16c1c62e974f4585b345fdd24bc4494/_skills/verify_gate) değişiklik sürümüne bağlı doğrulama ve bağımsız attestation ayrımı için incelendi. Burada dış denetim altyapısı kopyalanmadı; mevcut mekanizmalar sade biçimde genişletildi.

## Paket yapısı

`lifecycle.py` eski CLI girişidir. İşlevler `engineering-standards/lifecycle/` paketindedir; aynı API `import lifecycle` ile kullanılabilir.

| Modül | Sorumluluk |
|---|---|
| `models.py` | Durum sabitleri, şema ve bağlam sözleşmeleri |
| `storage.py` | Git, dosyalar, proje politikası, hafıza ve kalıcı kayıtlar |
| `state_machine.py` | Tur başlangıcı, öğrenim ve devam geçişleri |
| `gates.py` | Kapanış ve doğrulama kapıları |
| `runner.py` | Harness olaylarının yönlendirilmesi |
| `cli.py` | Mevcut komut satırı arayüzü |
| `evaluation.py` | Ölçüm, teşhis ve değerlendirme |
| `campaigns.py` | İyileştirme kampanyaları ve yayın gözlemleri |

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
