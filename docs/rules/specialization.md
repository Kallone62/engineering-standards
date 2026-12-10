# Uzmanlaşma ve bağımsız bakış

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
### Maksimum uzmanlaşma

Her ajan yalnızca kendi görevinden sorumlu bir uzman olarak çalışmalıdır. Görevin dışında kalan işleri düşünmesi, planlaması veya yönetmesi beklenmez.

- Görev tanımı, beklenen çıktı, karar yetkisi ve başarı koşulları yalnızca ajanın kendi sorumluluğuna göre belirlenir.
- Ajana bütün sistemin bağlamı değil, kendi işini eksiksiz yapabilmesi için gereken bilgiler, kurallar, kaynaklar ve araçlar verilir. Ortak kuralların da yalnızca ilgili kısmı aktarılır.
- Ajanlar arasında bütün çalışma geçmişi taşınmaz; diğer işlerden yalnızca görev için gerekli girdiler, çıktılar ve bağlam paylaşılır.
- Ajan kendi uzmanlık alanı içinde yöntem seçmekte özgürdür; başka bir çalışanın sorumluluğunu üstlenmez. Bir bağımlılık eksikse bunu bildirir veya yetkili erişim yolundan edinir.
- Maksimum uzmanlaşma, maksimum ajan sayısı demek değildir. Ayrı sorumluluklar ve bağlamlar, gereksiz orkestrasyon ve maliyet yaratmadan tasarlanır.

### Uzmanlaşmanın gerekçesi: farklı bakış açıları

Bir modelin muhakemesi, kendisine verilen görevin amacına ve hangi açıdan inceleme yapmasının istendiğine göre yönlenir. Aynı model, farklı görev tanımları ve çalışma bağlamları altında aynı çıktıyı farklı açılardan değerlendirebilir. Maksimum uzmanlaşmanın önemli bir gerekçesi, model sayısını veya çeşitliliğini değil, sisteme kazandırılan amaç odaklı bakış açılarını artırmaktır.

Örneğin kod yazan ajanın birincil amacı, istenen işlevi gerçekleştirmektir. Hatasız kod yazması gerektiğini söylemek bir kalite beklentisidir; bağımsız hata arama ve doğrulama görevinin yerini tutmaz. Hata tespitiyle görevlendirilen ajan ise aynı kodu hataları, eksikleri ve sınır durumlarını bulmak amacıyla inceler. Aynı model kullanılsa bile üretim ile denetimin amaçları ve muhakeme odakları farklıdır.

Üretim sırasında kullanılan muhakeme açısı, ortaya çıkan sonucun bütün eksikliklerini tespit etmek için yeterli olmayabilir. Amacımız, çıktının ilgili tüm açılardan bağımsız ve kanıta dayalı olarak değerlendirilmesini sağlamak, böylece tek bir muhakeme odağından kaynaklanabilecek kör noktaları azaltmaktır. Her değerlendirme açısı kendi amacı doğrultusunda korunmalıdır. Bu ihtiyacın nasıl karşılanacağını orkestratör belirler. Denetim ajanının görevi mutlaka hata bulmak değil, hata olup olmadığını kanıta dayanarak belirlemektir. Ayrı bakış açıları hatasızlığı garanti etmez; bulunan sorunlar ve kabul kararları gerçek kanıtlar ve uygulanabilir testlerle doğrulanır. Bu ilke yalnızca kod mühendisliğine değil, AI ile gerçekleştirilen diğer işlere de uygulanır.


<!-- end excerpt -->
