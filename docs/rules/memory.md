# Ortak hafıza ve arama

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### Ortak mühendislik hafızası

Birikimli mühendislik için ayrı bir mühendislik hafızası kullanılır. Bu hafıza yalnız kod mühendisliği çalışmalarına aittir; kişisel hafıza sistemleriyle birleştirilmez, kişisel bilgiler veya genel sohbetler buraya aktarılmaz. Projeye özgü çalışma durumu ve bağlayıcı kararlar kendi projesinde kalır. Her proje kendi karar zincirini, kararların gerekçelerini, bağımlılıklarını ve geçerli sınırlarını önceki sohbetten bağımsız izlenebilir biçimde korur. Kullanıcının açık kararları ile AI'nın teknik tercihleri ve henüz onaylanmamış önerileri ayrılır. Kararların kaydedilme biçimini orkestratör belirler; ayrı bir karar ağacı yazılımı zorunlu değildir. Başka projelerde de kullanılabilecek doğrulanmış hata sınıfları, teknik çözümler, karşılaştırmalar, deney sonuçları ve bunların geçerlilik sınırları ortak hafızada kaynaklarıyla saklanır. Öğrenilen bilgi kendiliğinden bağlayıcı mühendislik ilkesine dönüşmez.

**Hatırlama:** Orkestratör, anlamlı bir kod mühendisliği çalışmasına başlarken görevin amacı, teknik alanı ve mevcut sorununa göre ortak hafızada ilgili birikimi kendiliğinden arar. Çalışma sırasında yeni bir teknik ihtiyaç veya hata ortaya çıktığında da ilgili önceki deneyimlerden yararlanır. Kullanıcının hatırlatması veya hafıza araması istemesi gerekmez. Bulunan bilgiyi güncel kaynaklar, mevcut sistem ve görev koşullarıyla karşılaştır; önceki bir çözümü körlemesine uygulama.


<!-- end excerpt -->
