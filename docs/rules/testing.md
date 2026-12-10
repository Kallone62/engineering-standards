# Test ve bağımsız doğrulama

Tetikleyici: Test yazma, kabul, regresyon ve bağımsız doğrulama.

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız, mevcut sistemin gerekli özelliklerinin korunması, seçilen gerçekleştirmelerin üstünlüklerinin birleşik sistemde kaybolmaması ve entegrasyon sonucunda yeni sorunlar oluşmamasıdır. Sistemin bütün gereksinimleri karşıladığı ve gerçek çalışma davranışının amaç ve tasarımla uyumlu olduğu gerçek kanıtlarla doğrulanmalıdır. Bileşen düzeyindeki başarı sistem düzeyindeki başarının yerine geçmez; desteklenen çalışma ortamlarında yeniden kurulabilirlik ve ilgili bütünsel davranış doğrulanmalıdır. Entegrasyon, uç durumlar, hata davranışı, güvenlik, performans ve işlev kapsamına ilişkin geçerli kabul koşulları da bu beklentiye dahildir. Doğrulama yöntemini AI belirler.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız yalnızca testlerin geçmesi değil, doğrulama mekanizmalarının gerçekten doğru ve yanlış sonuçları ayırt edebilmesidir. İlgili hata ve sınır koşulları, yanlış başarı ihtimalleri ve kritik korumaların çalışmadığı durumlar da değerlendirilmelidir. Beklenen sonuçların doğruluğu, test edilen uygulamadan bağımsız dayanaklarla belirlenebilmelidir; uygulama ve testlerin aynı hatalı varsayımı paylaşması önlenmelidir. Kritik kontrollerin korudukları koşul ihlal edildiğinde bunu tespit ettiği kanıtlanmalıdır.

Doğrulama kanıtları teslim edilecek gerçek sürüme ve ilgili çalışma koşullarına ait olmalıdır. Sonradan yapılan değişikliklerden etkilenen kanıtlar yeniden doğrulanır. Çalıştırılmamış, boş, atlanmış veya sonuçları doğrulanamayan kontroller başarı sayılmaz. Kabul kriterleri, beklenen sonuçlar ve kalite kontrolleri sırf uygulamanın başarılı görünmesi için değiştirilemez veya gevşetilemez. Meşru değişiklik ihtiyaçları mevcut karar ve yetki sınırları içinde ele alınır. Doğrulama kapsamını ve yöntemini orkestratör belirler.
<!-- end excerpt -->

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
- **Bağımsız doğrulama — kanıta dayalı denetim:** [Farklı bakış açıları](#uzmanlaşmanın-gerekçesi-farklı-bakış-açıları) ve [üç soru](#2-üç-soru) ilkeleri doğrulama için de geçerlidir. Denetleyene gerçek çıktı, kaynak, çalışma sonuçları ve uygulanabilir testlere erişim sağla. Üreticinin beyanını tek başına kabul kanıtı sayma; kabul kriterlerine göre doğrula. Kanıtların teslim edilen son çıktıya ve geçerli çalışma koşullarına ait olması gerekir. Eksik, atlanmış veya doğrulanamayan kontroller başarılı sayılmaz. Başarı elde etmek için bağlayıcı kabul koşulları veya denetimler gevşetilemez.
<!-- end excerpt -->
