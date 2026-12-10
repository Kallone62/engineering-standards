# Seçme ve birleştirme

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### D — Üstün ve tamamlayıcı parçaları seçerek birleştir

Karşılaştırma sonucunda her işlev için en uygun gerçekleştirmeyi seç. Bir projeyi temel almak faydalıysa al; diğer projelerin sisteme uygun üstün veya eksik tamamlayan parçalarını ekle. Temel seçimin kullanılabilir özelliklerini gereksiz yere kaybetme; gerekli özelliklerin birleşimini koru.

**Birleştirme (merge) ilkesi:** Projelerin bütün kodunu körlemesine birleştirme. İhtiyaçlarımızla uyumlu işlevleri, algoritmaları ve gerçekleştirmeleri tek tutarlı sistemde birleştir. Aynı sorumluluğu üstlenen bileşenler birbirini gereksiz yere tekrar etmesin; birbirini tamamlayan bileşenlerin veri ve iş arayüzleri açık olsun.

Bir parçayı kullanmanın uygun yolları arasında mevcut kütüphaneyi bağımlılık olarak almak, ince adaptörle bağlamak, ilgili lisanslı kodu taşımak, gerekli bir patch/fork uygulamak veya incelenmiş yöntemi mevcut mimaride gerçekleştirmek vardır. Bunlar zorunlu bir sıralama değildir. İlgili işlevi, lisansı, bakım yükünü, güvenilirliği ve entegrasyon maliyetini değerlendirerek en sade uygun yolu seç.

Gerekli özellikler arasında ortaya çıkan uyumsuzluklar ve gerçek ödünleşimler görünür olmalıdır. Teknik veya lisans kaynaklı sınırlamalar gizlenmemelidir. Önceliğimiz mevcut yazılım birikiminden mümkün olduğunca yararlanmak ve gereksiz özgün geliştirmeden kaçınmaktır. Bununla birlikte mevcut çözümlerden yararlanmak sistemin toplam kalitesini, sadeliğini veya sürdürülebilirliğini olumsuz etkilememelidir.


<!-- end excerpt -->
