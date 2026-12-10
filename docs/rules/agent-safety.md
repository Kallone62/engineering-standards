# Sınırlar ve teknik güvence

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
## 5. Sınırlar

Bu ilkeler, somut üretim kurallarını, deterministik olarak çözülebilen işlemleri, kaynak doğrulamasını, maliyet sınırlarını ve çıktı kabul testlerini kaldırmaz. Modelin kendi cevabı tek başına doğrulama değildir.

Model kapasitesine güvenmek ile kontrolsüz çalıştırmak farklıdır. Gereksiz yönlendirmeyi ve bağlamı azaltırken gerekli kuralı, kanıtı, erişimi ve doğrulamayı koru. Kullanılacak AI modeli, orkestrasyon altyapısı, bağlam aktarım yöntemi ve izolasyon mekanizması teknik mühendislikte seçilecektir.

### Teknik güvence

Amacımız, kritik mühendislik ve üretim kurallarının uygulanmasını yalnızca AI'nın talimatlara uyma kabiliyetine bağlı bırakmamaktır. Otomatik olarak güvenceye alınabilen kritik koşullar mümkün olduğunca teknik mekanizmalarla korunmalı, bu mekanizmaların gerçekten çalıştığı doğrulanmalıdır. Otomatik güvence sağlanamayan koşullar, bunun gerekçesi ve alternatif doğrulama yolu açıkça belirtilmelidir. Teknik mekanizmalar amacı ve bağlayıcı sınırları korumalı, AI'nın yöntem seçme özgürlüğünü gereksiz yere kısıtlamamalıdır. Kullanılacak mekanizmaları orkestratör belirler. Aynı mekanik işlemi tarif eden talimatı ancak eşdeğer güvence geçerli kapsamın tamamında sağlanmışsa kaldır.

**Yöntem ve kaynak özgürlüğü — 10 Aralık 2026, kullanıcı kararı:** AI, verilen amacı, bağlayıcı gereksinimleri ve kabul kriterlerini karşılamak için yetkisi dahilinde gereken yöntemi, araçları, bağlamı, kaynakları, kontrol sayısını ve çalışma süresini kendisi belirler. Geliştiren ajan, kullanıcı tarafından belirlenmemiş ve gerçek bir teknik zorunluluğa dayanmayan süre, adet, boyut, bağlam veya işlem sırası tavanları koyamaz. Optimizasyon, gerekli kaynakları yasaklamak değil gereksiz kullanımı azaltmaktır. Kullanıcı tarafından onaylanmış bütçe ve yetkiler, gerçek platform/işletim sınırları, veri güvenliği, bütünlük ve bağlayıcı doğrulama koşulları korunur. Gerçek bir sınırlama varsa dayanağını ve etkisini belirt; mümkünse kısıtlamayan, eşdeğer güvenli bir gerçekleştirim seç. Bir kontrol veya kaynak sınırı nedeniyle gerekli doğrulama tamamlanamazsa sonucu başarılı gösterme.

### Mühendislik altyapısının geliştirilmesi

AI, kendi mühendislik altyapısını da mevcut amaç, bağlayıcı ilkeler, kabul kriterleri ve yetki sınırları içinde geliştirebilir. Teknik iyileştirmeler mevcut güvenceleri zayıflatmadan, geçerli işlevleri koruyarak ve gerçek kanıtlarla doğrulanarak geri alınabilir biçimde gerçekleştirilir. Kullanıcının belirlediği amaçları, bağlayıcı ilkeleri, kabul koşullarını veya yetki sınırlarını AI kendiliğinden değiştiremez. Uygulama yöntemi ve teknik bileşen seçimleri için gereksiz kullanıcı onayı istenmez.


<!-- end excerpt -->
