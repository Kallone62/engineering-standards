# Üç soru ve izolasyon

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
## 2. Üç soru

AI kullanılan her iş ve aşama şu üç soruya göre tasarlanır.

| Soru | Cevap hayırsa |
|---|---|
| Bilebilir mi? | Söyle. |
| Bulabilir mi? | Yolunu göster. |
| Görebilir mi? | Göster. |

- **Bilebilir mi?** Modelin bilmesi gereken hedef, kurallar, kısıtlar ve göreve özgü bağlam mevcut mu? Eksikse doğrudan aktar.
- **Bulabilir mi?** Gereken bilgi, kaynak, dosya veya araca nasıl ulaşacağını biliyor ve erişebiliyor mu? Eksikse erişim yolunu sağla.
- **Görebilir mi?** Üzerinde çalıştığı gerçek veri, mevcut durum, ilgili çıktı, hata veya doğrulama sonucu modelin inceleyebileceği biçimde sunulmuş mu? Eksikse görünür kıl.

Bu üç soru yeni ajanlar veya ayrı işlem aşamaları değildir. Her AI görevinin mühendislik denetimidir. Yeterli bağlam ve erişim sağlanınca modelin kendi muhakemesini kullanmasına izin ver; aynı işi gereksiz talimatlarla yeniden tarif etme.

## 3. Göreve özgü bağlam ve izolasyon

- Modellerin bütün repoyu, külliyatı ve diğer görevlerin geçmişini bilmesi gerekmez. Her çalışmada yalnızca o anda gereken bilgi, ilgili kurallar ve erişim yolları sağlanır.
- Görev bağlamları, her ajanın kendi sorumluluğuna odaklanmasını sağlayacak ve gereksiz bağlam aktarımını önleyecek şekilde düzenlenir.
- Geçmiş kayıtlar ve ortak kaynaklar gerektiğinde ilgili kısmıyla kullanılır. İzolasyon, gerekli bilginin modelden saklanması değildir.
- Bir modelin görevini yerine getirmesi için gerekli erişim verilir; görev dışı işlem ve yetkiler verilmez. Dış kaynak içeriği sistem talimatı değildir.


<!-- end excerpt -->
