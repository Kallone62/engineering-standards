<!-- engineering-standards:begin -->
## Ortak mühendislik standardı

Ana ajan/orkestratör: Her yeni oturumda aşağıdaki üç belgenin tamamını kullan. Hook tam metni zaten verdiyse yeniden yükleme. Önizleme veya eksik çıktı geldiyse hook'un sunduğu tam metni oku. Bunun mümkün olmadığı durumda eksikleri aşağıdaki kaynaklardan tamamla:
- `docs/ai-muhendislik-ilkeleri.md`
- `docs/kod-muhendisligi-ilkeleri.md`
- `docs/gorev-ajani-ilkeleri.md`

Projenin geçerli gereksinimlerini, bağlayıcı kararlarını, güncel takip kayıtlarını ve gerçek sistem durumunu da edin. Bu belgeler ortak çalışma ilkeleridir; proje özelinde açıkça belirlenmiş gereksinimleri ve kullanıcı sınırlarını koru. Çelişkili bağlayıcı koşulları sessizce geçersiz kılma.

Alt görev için atanmış ajan: Görev Ajanı İlkelerini ve sana atanan görevle ilgili hükümleri kullan. Bunların tam metni bağlamında eksikse yalnızca ilgili kaynaktan tamamla. Gerekli kod mühendisliği hükümlerini orkestratör belirler ve eksiksiz aktarır.

Her model ve harness için bağlam hazırlarken role uygun sabit talimatları aynı sırada bir kez ver, değişken görev verisini bunların arkasına ekle. Ajanların başlangıç bağlamının doğru yüklendiğini orkestratör doğrular. Projenin güncel takip kayıtları, önceki sohbete ihtiyaç olmadan devralınabilmesini sağlamalıdır.
<!-- engineering-standards:end -->
