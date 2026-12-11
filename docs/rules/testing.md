# Doğrulamanın doğrulanması

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### Doğrulamanın doğrulanması

Amacımız yalnızca testlerin geçmesi değil, doğrulama mekanizmalarının gerçekten doğru ve yanlış sonuçları ayırt edebilmesidir. İlgili hata ve sınır koşulları, yanlış başarı ihtimalleri ve kritik korumaların çalışmadığı durumlar da değerlendirilmelidir. Beklenen sonuçların doğruluğu, test edilen uygulamadan bağımsız dayanaklarla belirlenebilmelidir; uygulama ve testlerin aynı hatalı varsayımı paylaşması önlenmelidir. Kritik kontrollerin korudukları koşul ihlal edildiğinde bunu tespit ettiği kanıtlanmalıdır.

Negatif kontrolün beklenen nedenle başarısız olduğunu doğrula. Testler birbirinin sonucunu etkilememeli. Her iddiayı doğrudan ilgili kanıtla destekle.

Doğrulama kanıtları teslim edilecek gerçek sürüme ve ilgili çalışma koşullarına ait olmalıdır. Sonradan yapılan değişikliklerden etkilenen kanıtlar yeniden doğrulanır. Çalıştırılmamış, boş, atlanmış veya sonuçları doğrulanamayan kontroller başarı sayılmaz. Kabul kriterleri, beklenen sonuçlar ve kalite kontrolleri sırf uygulamanın başarılı görünmesi için değiştirilemez veya gevşetilemez. Meşru değişiklik ihtiyaçları mevcut karar ve yetki sınırları içinde ele alınır. Doğrulama kapsamını ve yöntemini orkestratör belirler.


<!-- end excerpt -->
