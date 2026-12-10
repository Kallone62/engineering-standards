# Sistem düzeyi kabul

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
## 4. Agentic engineering için uygulama ilkesi

Yazılım mühendisliği sürecinden beklentimiz yalnızca en iyi açık kaynak aracının bulunması veya bir reponun entegre edilmesi değildir. Amaç, mevcut gereksinimler ve sınırlar doğrultusunda alternatiflerin gerçek kaynak kodu düzeyinde anlaşılması, işlev bazında değerlendirilmesi ve uygun üstün veya tamamlayıcı gerçekleştirmelerin tutarlı, doğrulanabilir bir sistemde bir araya gelmesidir. Bu beklenti bütün geliştirme sistemine aittir; görev dağılımını, ajan sayısını ve uygulama yöntemini [AI Mühendislik İlkeleri](ai-muhendislik-ilkeleri.md#4-orkestrasyon) doğrultusunda orkestratör belirler.

Araştırma, seçim ve gerçekleştirme birbirinden kopuk veya zorunlu sırayla yürütülen aşamalar değildir; birinden elde edilen sonuç diğerlerine ilişkin kararları etkileyebilir. Aynı problem için zaten güvenilir bir çözüm varsa yeni teknoloji eklemek zorunlu değildir. Kanıtlanmış eksikliklerin giderilmesinde mevcut yazılım birikiminden yararlanılması önceliklidir. Başarı ölçütü izlenen işlem dizisi değil, eksikliğin en nitelikli şekilde giderilmesi ve sonucun doğrulanmasıdır.

**Nihai koşul:** Kendi amaçlarımız doğrultusunda gereken bütün işlevler çalışmalı; karşılaştırmada belirlenen gerekli üstün özellikler birleşimde korunmalı; gereksiz veya çakışan mekanizmalar eklenmemeli; sonuç gerçek testlerle doğrulanmalı ve Git üzerinden yeniden kurulabilir olmalıdır. Karşılanamayan gereksinim veya doğrulanmamış özellik açıkça belirtilir. Bir araç listesi, araştırma raporu veya kurulmuş bağımlılık listesi tek başına tamamlanmış sistem değildir.

<!-- end excerpt -->
