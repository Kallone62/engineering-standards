<!-- engineering-standards:begin -->
## Ortak mühendislik standardı

Ana ajan/orkestratör: Her yeni oturumda aşağıdaki üç belgenin tamamını kullan. Hook tam metni zaten verdiyse yeniden yükleme. Kısa bir ilke özeti veya kaynak listesi geldiyse eksik belgelerin tam metnini belirtilen dosyalardan oku. Hook çıktısı önizlemeyse tam çıktıyı edin ve gerekli eksikleri tamamla:
- `docs/ai-muhendislik-ilkeleri.md`
- `docs/kod-muhendisligi-ilkeleri.md`
- `docs/gorev-ajani-ilkeleri.md`

Projenin geçerli gereksinimlerini, bağlayıcı kararlarını, güncel takip kayıtlarını ve gerçek sistem durumunu da edin. Bu belgeler ortak çalışma ilkeleridir; proje özelinde açıkça belirlenmiş gereksinimleri ve kullanıcı sınırlarını koru. Çelişkili bağlayıcı koşulları sessizce geçersiz kılma.

Alt görev için atanmış ajan: Görev Ajanı İlkelerini ve sana atanan görevle ilgili hükümleri kullan. Bunların tam metni bağlamında eksikse yalnızca ilgili kaynaktan tamamla. Gerekli kod mühendisliği hükümlerini orkestratör belirler ve eksiksiz aktarır. Alt görev atarken `docs/rules/index.md` içinden gerekli profillerin tümünü seç, doğrulanmış tam içeriklerini aktar ve eksik ilgili hükümleri tamamla. Tek kartı tam profil sayma; kapsam belirsizse ilgili ana hükümleri veya `@full` yolunu kullan.

Her model ve harness için role uygun sabit talimatları aynı sırada bir kez ver. Ardından onaylı hedefi, sınırları ve kabul kriterlerini ver. Deneme kimliği ve güncel kanıtları en sona koy. Ajanların başlangıç bağlamının doğru yüklendiğini orkestratör doğrular. Projenin güncel takip kayıtları, önceki sohbete ihtiyaç olmadan devralınabilmesini sağlamalıdır.
<!-- engineering-standards:end -->

## Kaynak repo: lifecycle geliştirme

Lifecycle kodu, ilgili testler veya belgeler üzerinde çalışıyorsan önce [ajan geliştirme haritasını](docs/lifecycle/agent-summary.md) oku; göreve uygun kaynakları oradan seç. Bu yönlendirme yalnız bu repo içindir.
