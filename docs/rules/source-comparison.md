# Teknik karşılaştırma

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### C — İşlev ve gerçekleştirme düzeyinde karşılaştır

Projeleri yalnızca bir bütün olarak sıralama. Aynı işlevi karşılayan kod parçalarını ve yöntemleri eşdeğer girdiler ve başarı koşulları altında karşılaştır.

| Karşılaştırma boyutu | İncelenecek husus |
|---|---|
| İşlevsel kapsam | Karşılanan, kısmen karşılanan ve karşılanmayan gereksinimler |
| Yöntem | Algoritma, mimari, veri işleme, kontrol ve hata davranışı |
| Kalite | Doğruluk, güvenilirlik, gerçek çıktı ve sınır durumları |
| Performans | Gereken hız, kaynak kullanımı ve ölçeklenebilirlik |
| Entegrasyon | Mevcut kod, dil, bağımlılıklar, veri sözleşmeleri ve çalışma ortamıyla uyum |
| Güvenlik | Yetki, veri izolasyonu, güvenli hata davranışı, dış girdiler |
| Bakım | Kod kalitesi, testler, güncelleme ve yeniden kurulabilirlik |
| Lisans ve maliyet | Yeniden kullanım koşulları, bağımlılık/model/veri lisansı ve işletim maliyeti |

Mevcut sistemin ve aday çözümlerin birbirlerine göre üstünlükleri, eksiklikleri ve tamamlayıcı özellikleri karşılaştırılabilir kanıtlarla ortaya konmalıdır. Her önemli üstünlüğün, dezavantajın ve tamamlayıcı özelliğin somut gerekçesi olmalıdır. Kaynak kodu ve uygulanabilir testler gibi kanıtlarla desteklenmeyen üstünlük iddiaları kesin sonuç olarak sunulmamalı; karşılaştırmanın kanıt ve ölçüm sınırları belirtilmelidir.

Amacımız yalnızca en iyi projeyi bulmak değil, her ihtiyaç için en nitelikli gerçekleştirmeyi tespit etmektir. Bir projenin genel üstünlüğü, diğer projelerde bulunan daha üstün veya tamamlayıcı gerçekleştirmelerin gözden kaçmasına neden olmamalıdır.


<!-- end excerpt -->
