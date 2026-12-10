# Bağlam ve görev gereksinimleri

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
### Her model için zorunlu bağlam düzeni

Normal görevlerde, ajanlara iş atarken, bağımsız denetimde ve Goal Engine'de sistemin hazırladığı bağlam aynı kurala uyar. Rolün gerektirdiği çalışma kuralları ve çıktı biçimi aynı sürümde aynı sırayla, tek kopya olarak verilir. Birden çok denemede geçerli hedef ve kabul kriterleri bunları izler. İstek, deneme kimliği, güncel durum, test sonuçları ve geçmiş kanıtlar değişken bölümde yer alır. Kullanıcı metnini, kanıtı ve dış kaynak içeriğini kendi yetki düzeyinde koru. Bir önceki oturumun içeriğinin yeni modelde hazır olduğunu varsayma.

Her harness bu düzeni sunduğu bağlam arayüzüyle uygular. Tam kuralları zaten almış ajana aynı belgeleri tekrar göndermek gerekmez. Eksik veya kısaltılmış teslimde görev için gereken içeriği kaynağından tamamla. Önbellek desteği bulunmayan modelde de aynı görev ve doğrulama koşulları geçerlidir. Verim artışını değerlendirirken aynı modelde aynı kabul koşullarını kullan. Sağlayıcının bildirdiği önbellek okumaları, doğrulanmış görev başına süre ve varsa ölçülen maliyet bu karşılaştırmada kullanılır.

### Ajanın bilmesi gerekenler

Her ajan için kendi görevini eksiksiz gerçekleştirebilmesi bakımından aşağıdaki ihtiyaçları belirle:

- **Amaç:** Neyi ve neden yapıyor?
- **Gereksinimler:** Hangi işlevleri ve sonuçları gerçekleştirmeli?
- **Kurallar:** Hangi değişmez koşullara uymalı, nelerden kaçınmalı?
- **Kabul kriterleri:** Görevin başarıyla tamamlandığı nasıl doğrulanacak?
- **Bağlam:** Görevini etkileyen mevcut durum, veriler, geçerli kararlar, bağımlılıklar ve diğer görevlerin ilgili çıktıları nelerdir?
- **Erişim:** Gereken bilgi, kaynak, dosya ve araçlara nereden ve nasıl ulaşabilir?
- **Yetkiler:** Hangi işlemleri yapabilir ve hangi sınırlar içinde karar verebilir?
- **İş arayüzü:** Hangi girdileri alır, hangi çıktıları hangi koşullarda teslim eder?

Bu ihtiyaçlar üç soru ile denetlenir. Görevi etkileyen hiçbir gerekli bilgi izolasyon gerekçesiyle saklanmaz; ilgisiz bilgi ise aktarılmaz. Bilgi kaybını ve bağlam aktarımı hatalarını önlemek için görevler arasındaki ilgili girdileri, çıktıları, kuralları ve bağımlılıkları eksiksiz aktar veya yetkili erişim yoluyla kullanılabilir kıl. Ortak bilgi ve önceki işlerin geçerli sonuçlarını yeniden kullan; gereksiz yere aynı bilgiyi yeniden üretme veya işleme. Aktarımın yeterli ve doğru olduğu gerçek görev sonuçlarıyla doğrulanır.


<!-- end excerpt -->
