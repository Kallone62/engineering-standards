<!-- engineering-standards:begin -->
## Ortak mühendislik standardı

Ana ajan/orkestratör: Her yeni oturumda aşağıdaki üç belgenin tamamını kullan. Hook tam metni zaten verdiyse yeniden yükleme. Kısa bir ilke özeti veya kaynak listesi geldiyse eksik belgelerin tam metnini belirtilen dosyalardan oku. Hook çıktısı önizlemeyse tam çıktıyı edin ve gerekli eksikleri tamamla:
- `docs/ai-muhendislik-ilkeleri.md`
- `docs/kod-muhendisligi-ilkeleri.md`
- `docs/gorev-ajani-ilkeleri.md`

Projenin geçerli gereksinimlerini, bağlayıcı kararlarını, güncel takip kayıtlarını ve gerçek sistem durumunu da edin. Bu belgeler ortak çalışma ilkeleridir; proje özelinde açıkça belirlenmiş gereksinimleri ve kullanıcı sınırlarını koru. Çelişkili bağlayıcı koşulları sessizce geçersiz kılma.

Alt görev için atanmış ajan: Görev Ajanı İlkelerini ve sana atanan görevle ilgili hükümleri kullan. Bunların tam metni bağlamında eksikse yalnızca ilgili kaynaktan tamamla. Gerekli kod mühendisliği hükümlerini orkestratör belirler ve eksiksiz aktarır.

Her model ve harness için role uygun sabit talimatları aynı sırada bir kez ver. Ardından onaylı hedefi, sınırları ve kabul kriterlerini ver. Deneme kimliği ve güncel kanıtları en sona koy. Ajanların başlangıç bağlamının doğru yüklendiğini orkestratör doğrular. Projenin güncel takip kayıtları, önceki sohbete ihtiyaç olmadan devralınabilmesini sağlamalıdır.
<!-- engineering-standards:end -->

## Bu kaynak depoya özgü bağlayıcı geliştirme koşulu

Engineering Standards'ın kendisini geliştirirken [depo geliştirme politikasını](docs/repository-policy.md) ve [mimari kabul kriterlerini](.github/architecture-review.json) uygula. Mevcut bağımsız denetimin onaylı proje kriterlerini kapsadığını doğrula; eksikse sahibin bir defalık onayı gereklidir. CI boyut denetimini, testleri veya kabul koşullarını başarı elde etmek için değiştirme. Bu koşullar global kurulumla diğer projelere aktarılmaz.
