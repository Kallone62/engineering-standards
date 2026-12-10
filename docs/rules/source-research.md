# Kaynak kodu araştırması

Tetikleyici: Yeni kabiliyet, açık kaynak alternatifleri ve teknik karşılaştırma.

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Ortak hafızadan veya proje kayıtlarından bulunan bir modülün desteklediği kullanım biçimlerini, sınırlarını ve ilgili sürümün test sonuçlarını yeni projenin kabul koşullarıyla karşılaştır. Karşıladığı gereksinimler için modülü ve geçerli önceki araştırmayı yeniden kullan. Yeterliliği belirsiz kalan bir işlevi mevcut kod, doküman veya hedefli bir testle değerlendir.

Dış araştırmayı açık kalan gereksinimlere ve önceki kararı etkileyen koşul değişikliklerine odakla. Bu kapsamda alternatif veya tamamlayıcı projeleri araştır. README, özellik listesi, popülerlik, benchmark iddiası veya hazır ürün tanıtımı araştırmanın sonu değildir.

Amacımız, açık kaynak çözümlerin yalnızca sunduğu özellikleri değil, bu özellikleri nasıl ve neden gerçekleştirdiklerini anlamaktır. İlgili gerçekleştirmelerin üstünlükleri, eksiklikleri, birbirleriyle ilişkileri ve ihtiyaçlarımızı karşılama kapasiteleri kaynak koduna ve yeterli kanıta dayanarak belirlenmelidir. Araştırmanın kapsamı ve yöntemi ihtiyaca göre şekillenir. Her ilgili gerçekleştirme hakkında öğrenmek istediğimiz bilgiler:

- Ne yapıyor?
- Nasıl yapıyor?
- Neden bu yöntem kullanılmış? Tasarım gerekçesi belgelenmemişse çıkarımı açıkça belirt.
- Bizim hangi ihtiyacımızı karşılıyor? Hangi koşullarda yetersiz kalıyor?
- Başka projedeki hangi parça aynı işlevi daha iyi yapıyor veya bunu tamamlıyor?

Projeler arasındaki ilgili ilişkilerin (örneğin upstream/fork, ortak bağımlılık, yeniden paketleme, alternatif veya tamamlayıcı gerçekleştirme) kanıta dayalı olarak anlaşılması önemlidir. Aynı çözümün farklı sunumları bağımsız üstünlükler gibi değerlendirilmemelidir.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Mevcut sistemin ve aday çözümlerin birbirlerine göre üstünlükleri, eksiklikleri ve tamamlayıcı özellikleri karşılaştırılabilir kanıtlarla ortaya konmalıdır. Her önemli üstünlüğün, dezavantajın ve tamamlayıcı özelliğin somut gerekçesi olmalıdır. Kaynak kodu ve uygulanabilir testler gibi kanıtlarla desteklenmeyen üstünlük iddiaları kesin sonuç olarak sunulmamalı; karşılaştırmanın kanıt ve ölçüm sınırları belirtilmelidir.
<!-- end excerpt -->

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
Her iş için ayrı bir rapor altyapısı kurma; mevcut araştırma ve geliştirme kayıtlarını kullan. Kaynak, sürüm ve karar izlenebilir olsun. Kullanılan dış kodun lisansını ve gerekli telif bildirimlerini koru. Kaynak kodunun kamuya açık olması tek başına yeniden kullanım izni değildir; lisansı olmayan veya uyumsuz kodu izinsiz taşıma. Gizli anahtarları ve müşteri verilerini depoya koyma.
<!-- end excerpt -->
