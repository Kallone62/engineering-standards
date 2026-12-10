# Mimari ve entegrasyon

Tetikleyici: Yeni modül, arayüz, bağımlılık, refactoring veya entegrasyon.

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız, geliştirme kararlarının mevcut sistemin gerçek durumuna, bağlayıcı kararlara ve gereksinimlere dayanmasıdır. Hangi işlevin neyi, neden ve hangi koşullarda gerçekleştirmesi gerektiği açık olmalıdır. Mevcut sistemde karşılığı bulunan işlevlerin gereksiz yere yeniden geliştirilmesi istenmez.

AI kullanılan işlerde üç soruyu da temel al: Bilebilir mi? Söyle. Bulabilir mi? Yolunu göster. Görebilir mi? Göster. Gerekli kod, tool, hook, API/MCP, bağlam, hafıza, validator veya diğer bileşenleri gerçek ihtiyaçlardan çıkar; teknolojiyi baştan amaç hâline getirme.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
**Birleştirme (merge) ilkesi:** Projelerin bütün kodunu körlemesine birleştirme. İhtiyaçlarımızla uyumlu işlevleri, algoritmaları ve gerçekleştirmeleri tek tutarlı sistemde birleştir. Aynı sorumluluğu üstlenen bileşenler birbirini gereksiz yere tekrar etmesin; birbirini tamamlayan bileşenlerin veri ve iş arayüzleri açık olsun.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Amacımız, geliştirdiğimiz yazılım bileşenlerinin yalnızca mevcut projede değil, aynı işlevin gerektiği gelecekteki projelerde de kullanılabilmesidir. Bileşenlerin sorumlulukları ve arayüzleri açık, birbirlerine bağımlılıkları mümkün olduğunca düşük olmalıdır. Bileşenler mümkün olduğunca bağımsız geliştirilebilir, değiştirilebilir ve doğrulanabilir olmalıdır. Yeniden kullanılabilirlik uğruna gereksiz soyutlama ve mimari karmaşıklık oluşturulmamalıdır. Bu amaca ulaşmak için kullanılacak mimariyi AI belirler.

### Kod bütünlüğü ve sadeliği

Amacımız, sistemde bulunan her kod parçasının geçerli ve gerekçelendirilebilir bir işleve sahip olmasıdır. İşlevsiz, kullanılmayan, gereksiz, geçerliliğini kaybetmiş veya aynı sorumluluğu gereksiz yere tekrarlayan kodların ve bağımlılıkların sistemde kalması istenmez. Sistem bu açıdan değerlendirilmeli ve gerekli işlevlerin korunduğu doğrulanmalıdır. Bunun nasıl sağlanacağını AI belirler.
<!-- end excerpt -->

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
Orkestratör, amaç, tasarım, gerçekleştirilen sistem ve gerçek çalışma davranışı arasındaki uyumdan sorumludur. Ayrı görevlerin veya bileşenlerin başarılı olması bütün sistemin başarılı olduğunu göstermez; ortak sonucun kullanıcının amacını ve geçerli gereksinimleri karşıladığı doğrulanmalıdır. Eşzamanlı çalışmaların birbirinin geçerli değişikliklerini, verilerini ve doğrulama koşullarını bozmaması; kesintiye uğrayan çalışmaların kaybolmadan ve doğrulanmış işlerle karıştırılmadan devralınabilmesi sağlanmalıdır. Bu koşulların nasıl karşılanacağını orkestratör belirler.
<!-- end excerpt -->
