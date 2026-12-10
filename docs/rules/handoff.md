# Bağımsız doğrulama ve devir

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
## 6. İlkelerin uygulamadaki karşılıkları

Aşağıdaki ihtiyaçlar, önceki ilkelerin somut karşılıklarıdır; yeni ajanlar veya zorunlu altyapılar gerektirmez.

- **Bağımsız doğrulama — kanıta dayalı denetim:** [Farklı bakış açıları](#uzmanlaşmanın-gerekçesi-farklı-bakış-açıları) ve [üç soru](#2-üç-soru) ilkeleri doğrulama için de geçerlidir. Denetleyene gerçek çıktı, kaynak, çalışma sonuçları ve uygulanabilir testlere erişim sağla. Üreticinin beyanını tek başına kabul kanıtı sayma; kabul kriterlerine göre doğrula. Kanıtların teslim edilen son çıktıya ve geçerli çalışma koşullarına ait olması gerekir. Eksik, atlanmış veya doğrulanamayan kontroller başarılı sayılmaz. Başarı elde etmek için bağlayıcı kabul koşulları veya denetimler gevşetilemez.
- **Oturumlar arası ilerleme — kalıcı bağlam:** [Göreve özgü bağlam ve izolasyon](#3-göreve-özgü-bağlam-ve-izolasyon) ilkesi oturumlar arasında da geçerlidir. Amaçları, geçerli kararları ve gerekçelerini, tamamlanan işleri, doğrulama sonuçlarını, açık sorunları ve devam noktasını kalıcı, erişilebilir kayıtlarda tut. Yeni oturumda gerekli kayıtları ve gerçek sistem durumunu kullan. Yazılım projelerinde [araştırma ve karar kayıtları](kod-muhendisligi-ilkeleri.md#3-araştırma-ve-karar-kayıtları) bu ihtiyacı da karşılar.

  **Oturum, ajan ve harness bağımsızlığı:** Projenin takip dosyasını ve ilişkili kayıtlarını çalışma boyunca güncel tut. Herhangi bir anda, önceki oturuma veya sohbet geçmişine erişimi olmayan başka bir model, ajan ya da harness, yalnızca proje dosyalarını ve bu dosyalarda belirtilen erişim yollarını kullanarak çalışmayı eksiksiz devralabilmelidir. Kullanıcının ayrıca bağlam aktarmasına, özet hazırlamasına veya bir devam promptu yazmasına ihtiyaç duyulmamalıdır. Bu koşulu takip kayıtlarının yeterliliğini değerlendirirken kabul kriteri olarak kullan.


<!-- end excerpt -->
