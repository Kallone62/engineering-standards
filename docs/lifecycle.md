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

Gerekli kontrol eksikse ilk Stop dönüşünde devam isteği verilir. Devam turunda tekrar denetlenir; sonsuz döngü kurulmaması için ikinci başarısızlık yerel state'te unverified kalır. Kesilen tur doğrulanmış sayılmaz. Birden fazla workspace veya bilinmeyen oturum kimliği olan hook otomatik kapsam seçmez. Aynı harness oturumunda eşzamanlı kullanıcı turları desteklenmez. Gerçek istemci hook teslimi ve izinleri her harness'ta ayrıca sınanmalıdır. Private hafızanın Git senkronizasyonu mevcut yetkili, gözden geçirilmiş not commit/push prosedürünü izler; hook kendiliğinden push yapmaz.

Son kapanış durumlarını incelemek için proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" status` çalıştır. `verified` yerel mekanik kontrollerin geçtiğini ifade eder, bağımsız semantik doğruluk veya başarı garantisi değildir.

Devre dışı bırakma: aynı proje dizininde `python "$HOME/.engineering-standards/engineering/lifecycle.py" disable`.

Kaynak araştırması: [Coding Constitution doğrulama kapısı](https://github.com/pdewost/coding-constitution/tree/6d3006f6c16c1c62e974f4585b345fdd24bc4494/_skills/verify_gate) değişiklik sürümüne bağlı doğrulama ve bağımsız attestation ayrımı için incelendi. Burada dış denetim altyapısı kopyalanmadı; mevcut mekanizmalar sade biçimde genişletildi.
