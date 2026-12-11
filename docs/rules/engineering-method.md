# Mühendislik amacı ve yöntem

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
# Kod Mühendisliği İlkeleri — Açık Kaynak İnceleme, Karşılaştırma ve Birleştirme

11 Aralık 2026 · v0.12 — Farklı yazılım projelerinde ve modüllerinde kullanılabilecek kalıcı geliştirme metodolojisi. [AI mühendislik ilkelerini](ai-muhendislik-ilkeleri.md) tamamlar; orkestratör ve yazılım mühendisliği görevlerini üstlenen ajanlar için ortak ilkeleri tanımlar.

## 1. Temel amaç

Kendi amaçlarımız doğrultusunda tam işlevli, nitelikli, güvenilir ve yeniden kurulabilir yazılım sistemleri oluşturmak. Her şeyi sıfırdan geliştirmek veya mevcut projeleri olduğu gibi üst üste kurmak yerine, açık kaynak kodun incelenebilir, değiştirilebilir ve lisansı kapsamında yeniden kullanılabilir olmasından yararlan.

Açık kaynak projeleri yalnızca seçilecek hazır araçlar değil, **incelenebilecek ve birbirini tamamlayabilecek yazılım çözümleri** olarak ele al. Bir proje bütün ihtiyaçlarımızı karşılamıyorsa, diğer projelerdeki üstün veya tamamlayıcı gerçekleştirmeleri değerlendirmeden onu olduğu gibi kabul etme ya da eksik kısmı sıfırdan yazmaya başlama.

Başarı ölçütü kullanılan proje, araç veya kod miktarı değil; kendi gereksinimlerimizin en iyi, eksiksiz ve tutarlı biçimde gerçekleştirilmesidir.

## 2. Metodoloji

Bu metodoloji bütün geliştirme sürecine aittir. A–E başlıkları karşılanması gereken mühendislik ihtiyaçlarını tanımlar; zorunlu işlem sırası veya sabit görev dağılımı değildir. Bu ihtiyaçların ne zaman, nasıl ve kim tarafından karşılanacağını orkestratör belirler. Her görev ajanı ilgili ilkeleri yalnızca kendisine atanan sorumluluk kapsamında uygular. Geçerli önceki sonuçlar yeniden kullanılabilir olmalı; eksik veya çelişkili bağımlılıklar görev sorumlusuna bildirilmelidir. Görev kapsamı dışında gereksiz iş tekrarı istenmez.

### A — Kendi ihtiyacımızı belirle

Amacımız, geliştirme kararlarının mevcut sistemin gerçek durumuna, bağlayıcı kararlara ve gereksinimlere dayanmasıdır. Hangi işlevin neyi, neden ve hangi koşullarda gerçekleştirmesi gerektiği açık olmalıdır. Mevcut sistemde karşılığı bulunan işlevlerin gereksiz yere yeniden geliştirilmesi istenmez.

AI kullanılan işlerde üç soruyu da temel al: Bilebilir mi? Söyle. Bulabilir mi? Yolunu göster. Görebilir mi? Göster. Gerekli kod, tool, hook, API/MCP, bağlam, hafıza, validator veya diğer bileşenleri gerçek ihtiyaçlardan çıkar; teknolojiyi baştan amaç hâline getirme.


<!-- end excerpt -->
