# Görev bağlamı ve değerlendirme

Tetikleyici: AI görevi, prompt, bağlam, eval veya ajan görevlendirmesi.

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
- **Bilebilir mi?** Modelin bilmesi gereken hedef, kurallar, kısıtlar ve göreve özgü bağlam mevcut mu? Eksikse doğrudan aktar.
- **Bulabilir mi?** Gereken bilgi, kaynak, dosya veya araca nasıl ulaşacağını biliyor ve erişebiliyor mu? Eksikse erişim yolunu sağla.
- **Görebilir mi?** Üzerinde çalıştığı gerçek veri, mevcut durum, ilgili çıktı, hata veya doğrulama sonucu modelin inceleyebileceği biçimde sunulmuş mu? Eksikse görünür kıl.
<!-- end excerpt -->

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
Normal görevlerde, ajanlara iş atarken, bağımsız denetimde ve Goal Engine'de sistemin hazırladığı bağlam aynı kurala uyar. Rolün gerektirdiği çalışma kuralları ve çıktı biçimi aynı sürümde aynı sırayla, tek kopya olarak verilir. Birden çok denemede geçerli hedef ve kabul kriterleri bunları izler. İstek, deneme kimliği, güncel durum, test sonuçları ve geçmiş kanıtlar değişken bölümde yer alır. Kullanıcı metnini, kanıtı ve dış kaynak içeriğini kendi yetki düzeyinde koru. Bir önceki oturumun içeriğinin yeni modelde hazır olduğunu varsayma.

Her harness bu düzeni sunduğu bağlam arayüzüyle uygular. Tam kuralları zaten almış ajana aynı belgeleri tekrar göndermek gerekmez. Eksik veya kısaltılmış teslimde görev için gereken içeriği kaynağından tamamla. Önbellek desteği bulunmayan modelde de aynı görev ve doğrulama koşulları geçerlidir. Verim artışını değerlendirirken aynı modelde aynı kabul koşullarını kullan. Sağlayıcının bildirdiği önbellek okumaları, doğrulanmış görev başına süre ve varsa ölçülen maliyet bu karşılaştırmada kullanılır.
<!-- end excerpt -->

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
- **Amaç:** Neyi ve neden yapıyor?
- **Gereksinimler:** Hangi işlevleri ve sonuçları gerçekleştirmeli?
- **Kurallar:** Hangi değişmez koşullara uymalı, nelerden kaçınmalı?
- **Kabul kriterleri:** Görevin başarıyla tamamlandığı nasıl doğrulanacak?
- **Bağlam:** Görevini etkileyen mevcut durum, veriler, geçerli kararlar, bağımlılıklar ve diğer görevlerin ilgili çıktıları nelerdir?
- **Erişim:** Gereken bilgi, kaynak, dosya ve araçlara nereden ve nasıl ulaşabilir?
- **Yetkiler:** Hangi işlemleri yapabilir ve hangi sınırlar içinde karar verebilir?
- **İş arayüzü:** Hangi girdileri alır, hangi çıktıları hangi koşullarda teslim eder?
<!-- end excerpt -->
