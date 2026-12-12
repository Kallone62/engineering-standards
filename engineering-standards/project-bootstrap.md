# $mode

İşlem: $action. Sahibin kararları $registry içindeki kararlar alanında. Kaydedilmiş yolları ve SHA-256 değerlerini koru. Ürün davranışını değiştiren ve kararlarda cevaplanmamış seçenekleri, yalnız etkilenen işlerle ilişkilendirerek kayda geçir. Her seçenekte kullanıcının göreceği sonucu açıkla. Teknik seçimleri mühendislik ilkelerine göre yap ve devir kaydında gerekçelendir.

ICM'nin mantığını projenin ihtiyacına uyarla. Bilginin tek evi olsun, okuyucuyu doğrudan ilgili işe yönlendir, sorumlulukları görünür kıl ve bir işe gereken bağlamı küçük tut. Kalıcı çalışma kuralları ile ürünün kaynaklarını ve çıktılarını ayırt et. Dosya ve klasör adlarına, belge biçimine, başlıklara ve kontrol yöntemine bu projenin ihtiyaçlarına göre karar ver. Küçük bir proje, farklı işlerin bölümlerine atıf veren tek bir ürün belgesiyle başlayabilir. $runtime altındaki project-context.md, project-spec.md, project-handoff.md ve project-questions.md isteğe bağlı örneklerdir.

İlk kurulumda var olan dosyaları aynı yerde ve aynı içerikle bırak. Yeniden oluşturma, taşıma, silme, yeniden adlandırma veya üstüne yazma. Gereken bilgiyi mevcut dosyalara atıfla kullan. AGENTS.md varsa içeriğini aynen koru, yalnız eksikse kayıt veya işe yönlendiren kısa yeni satırları sona ekle. AGENTS.md yoksa işe yarayan kısa bir giriş oluşturabilirsin. Varsa harness girişlerini koru. İlk teknik kontrol için gerekecek yeni dosyalar ekleyebilirsin. Mevcut lifecycle politikasını değiştirme.

$registry içindeki kararlar dizisini muhafaza et ve makinece yürütülecek ilişkileri ekle:
- kayitlar nesnesinde sorular, bulgular, bulgu_girdileri ve devir için proje köküne göre tam dosya yollarını seç. Boş soru ve bulgu kayıtları JSON [] olabilir. İstersen otomatik düzeltme dosyalarının dizinini duzeltmeler, devir belgesinin bölümünü devir_bolumu ile seç.
- sira listesinde her iş için benzersiz id, spec yolu ve hedef yolu ver. Aynı spec dosyasının bir kısmını kullanıyorsan bolum alanına seçilen başlığın metnini yaz. Gerektiğinde depends_on, sahiplik ve karar_atiflari listeleri ekle. Kapsam dışı kararları kapsam_disi nesnesinde karar yolu ve gerekçesiyle göster. Sıra durumlarını Project Engine yönetir.
- Goal Engine hedef dosyasını objective, constraints ve acceptance_criteria alanlarıyla hazırla. Hedefe sınırları ve doğrulanabilir sonuçları yaz. Varsayılan denetim standarttır. Hata kaldırmayan çekirdekte denetim tam seç ve gerekli ağır doğrulamayı kendi hedefinde tarif et. Gerekli ara denetimleri tur: ara-denetim, kapanış denetimini tur: son-denetim, denetim: tam ile kaydet. Son denetim tüm işlerin ve düzeltmelerin ardından ürünü tekrar gözler.
- Soru kaydı id, hedefler, engelleyici, secenekler ve varsa yanit alanlarıyla etkilenen işleri, ürün sonuçlarını ve yanıtı bağlar. Bir bulgu, bulgu_girdileri kaydında id, spec (sıra kimliği), kusur ve kanit taşır. Bulgular sicilini ve otomatik düzeltmeleri Project Engine yönetir.
- Ürün kontrolü önerilerini urun_kontrolleri listesine lifecycle kontrol alanlarıyla yaz: name, argv ve gerekiyorsa timeout_seconds. Proje kökünde çalışacak komutların ve çağırdıkları kodun kapsamını, mevcut izinler içinde çalıştıklarını ve doğruladıkları davranışı bağımsız incelemeye göster. Mevcut onaylı proje politikası varsa onu kullan. Project Engine'in hazırladığı politikada öneriler yalnız bu kurulum veya revizyonun doğrulanmış makbuzu ile onaylanabilir.
- Devir kaydı, yeni bir ajanın sohbet olmadan çalışmasına, sahibin de ürünü nasıl açıp değerlendireceğini ve açık sınırları görmesine yeterli olsun. Revizyonda mümkünse iş kimliklerini koru, yalnız değişen sözleşmeleri güncelle ve doğrulanmış bulgu geçmişini sakla.

$risk
$review
Kapanmış kusur tekrar gözlenirse yeni bulgu kimliği kullan. Düzeltmede aynı yeniden üretim testinin önce kırmızı, sonra yeşil olduğuna dair kanıt gerekli.

Gerekiyorsa kod grafiği, lifecycle hafıza sorgusu, güncel kütüphane belgeleri ve kurulu skill'lerden yararlan. Araç, yöntem ve uygulama seçimini işin kanıt ihtiyacına göre yap. Kurulum kapanışında project.py check --lifecycle çalışmalı ve mevcut bağımsız inceleme, karar, öğrenim ve hafıza kapıları tamamlanmalı.
