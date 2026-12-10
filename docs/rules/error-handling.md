# Hata giderme

Tetikleyici: Hata, kök neden veya yanlış başarı.

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız karşılaşılan sorunların kök nedenlerinin giderilmesi, mevcut sistemin gerekli özelliklerinin korunması ve çözümün yeterliliğinin doğrulanmasıdır. Gereksiz değişiklikler ve yalnızca geçici başarı sağlayan çözümlerden kaçınılmalıdır.

### Güvenli başarısızlık (fail closed)

Amacımız, sistemin başarısız, eksik veya doğrulanamayan koşullarda yanlış başarı üretmemesi ve güvenliğini, veri bütünlüğünü ve bağlayıcı sınırlarını korumasıdır. Kritik bir önkoşulun sağlandığı doğrulanamıyorsa sağlanmış varsayılmamalı; riskli veya geri döndürülemez işlemler güvenli olmayan koşullarda gerçekleşmemelidir. Kritik bir güvence açığını yalnızca bilinen sınırlama olarak kaydetmek, kabul koşulunu karşılamaz. Yetki ve kaynak sınırları içinde giderilemeyen, kullanıcı kararı gerektiren engeller açıkça bildirilir; onaysız biçimde kabul edilmiş sayılmaz. Uygun hata davranışını ve güvence mekanizmalarını AI belirler.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız, karşılaşılan hatalardan yalnızca mevcut düzeltmeyi değil, gelecekte benzer hataları önleyecek kalıcı mühendislik bilgisi elde etmektir. Doğrulanan hataların kök nedenleri ve ilgili hata sınıfları yeniden kullanılabilir biçimde kaydedilmeli; aynı hata sınıfının bağlantılı bileşenlerde bulunma ihtimali değerlendirilmelidir. Mümkün olan hatalar, tekrar ortaya çıktığında bunu tespit edebilen kalıcı regresyon kontrolleriyle güvenceye alınmalıdır. Düzeltmenin gerçek hatayı giderdiği ve kontrolün ilgili hatayı ayırt edebildiği kanıtlanmalıdır. Uygun hata bilgisinin gelecekteki görevlerde ve diğer projelerde kullanılabilmesi sağlanmalı; gereksiz kayıt veya test tekrarından kaçınılmalıdır. Bu birikimin nasıl tutulacağını, aktarılacağını ve uygulanacağını orkestratör belirler.
<!-- end excerpt -->

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
- **Başarısız görevlerin toparlanması — kök nedene dayalı problem çözme:** [Üç soru](#2-üç-soru) ve [orkestrasyon](#4-orkestrasyon) ilkeleri hata giderme için de geçerlidir. Amacımız yalnızca başarısız olan görevi tamamlamak değil, başarısızlığa neden olan koşulları anlamak ve ortadan kaldırmaktır. Aynı sorunun tekrar yaşanma ihtimali mümkün olduğunca azaltılmalı, mevcut sistemin geçerli özellikleri korunmalı ve çözümün yeterliliği kanıtlarla doğrulanmalıdır. Başarısızlık nedeninin anlaşılması ve giderilmesi için kullanılacak yöntemi AI belirler. Giderilemeyen veya doğrulanamayan sorunlar açıkça belirtilir. Kod geliştirmede bu yaklaşım [gerçekleştirme ve doğrulama döngüsünde](kod-muhendisligi-ilkeleri.md#e--gerçekleştir-doğrula-ve-yeniden-karşılaştır) zaten tanımlanmıştır.
<!-- end excerpt -->
