# Gerçekleştirme ve güvenli hata

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### E — Gerçekleştir, doğrula ve yeniden karşılaştır

Seçilen parçaları mevcut sistemde çalışır hâle getir. Gerekli arayüz, bağlam, veri, bağımlılık ve çalışma mekanizmalarını tamamla. Bir bileşenin repoya eklenmiş olması, ilgili işlevin çalıştığını göstermez.

Amacımız, mevcut sistemin gerekli özelliklerinin korunması, seçilen gerçekleştirmelerin üstünlüklerinin birleşik sistemde kaybolmaması ve entegrasyon sonucunda yeni sorunlar oluşmamasıdır. Sistemin bütün gereksinimleri karşıladığı ve gerçek çalışma davranışının amaç ve tasarımla uyumlu olduğu gerçek kanıtlarla doğrulanmalıdır. Bileşen düzeyindeki başarı sistem düzeyindeki başarının yerine geçmez; desteklenen çalışma ortamlarında yeniden kurulabilirlik ve ilgili bütünsel davranış doğrulanmalıdır. Entegrasyon, uç durumlar, hata davranışı, güvenlik, performans ve işlev kapsamına ilişkin geçerli kabul koşulları da bu beklentiye dahildir. Doğrulama yöntemini AI belirler.

Amacımız karşılaşılan sorunların kök nedenlerinin giderilmesi, mevcut sistemin gerekli özelliklerinin korunması ve çözümün yeterliliğinin doğrulanmasıdır. Gereksiz değişiklikler ve yalnızca geçici başarı sağlayan çözümlerden kaçınılmalıdır.

### Güvenli başarısızlık (fail closed)

Amacımız, sistemin başarısız, eksik veya doğrulanamayan koşullarda yanlış başarı üretmemesi ve güvenliğini, veri bütünlüğünü ve bağlayıcı sınırlarını korumasıdır. Kritik bir önkoşulun sağlandığı doğrulanamıyorsa sağlanmış varsayılmamalı; riskli veya geri döndürülemez işlemler güvenli olmayan koşullarda gerçekleşmemelidir. Kritik bir güvence açığını yalnızca bilinen sınırlama olarak kaydetmek, kabul koşulunu karşılamaz. Yetki ve kaynak sınırları içinde giderilemeyen, kullanıcı kararı gerektiren engeller açıkça bildirilir; onaysız biçimde kabul edilmiş sayılmaz. Uygun hata davranışını ve güvence mekanizmalarını AI belirler.


<!-- end excerpt -->
