# Alt ajan kural kapsamı

Ana ajan üç ortak belgenin tamamını kullanır. Görev Ajanı İlkeleri her alt görevde geçerlidir. Orkestratör gerekli profillerin tümünü seçip tam içeriklerini görevden önce aktarır; alt ajan eksik olanı tamamlar. Tek kart tam profil yerine geçmez. Karma görevlerde profilleri birleştir. Kapsam değişince yeniden seç. Profil yeterliliği belirsizse ilgili ana hükümleri ekle veya `@full` ile iki ana belgenin tamamını al. Aktarılmış hükümleri gereksiz yere tekrarlama.

Kurulu pakette `python -B <engineering>/hook_runtime.py --scoped-rules '@research'` gibi doğrulanmış profilleri kullan. `index.md` listeyi, `@full` kayıpsız ana kaynakları verir. Doğrulama hatasında eski kartları kullanma. Kaynak repoda profil eşlemesi `sources.json` içindedir.

| Tetikleyici | Profil |
|---|---|
| Kaynak araştırması, teknik karşılaştırma ve bileşen seçimi | `@research` |
| Modül, mimari, arayüz ve bağımlılık tasarımı | `@architecture` |
| Kod geliştirme, entegrasyon ve refactoring | `@implementation` |
| Test, regresyon, kabul ve bağımsız inceleme | `@testing` |
| Hata, kök neden ve toparlanma | `@error` |
| AI görevi, prompt, bağlam, eval ve orkestrasyon | `@context` |
| Yetki, gizlilik, güvenlik ve teknik güvence | `@security` |
| Hafıza, öğrenim ve yeniden kullanılabilir kabiliyet | `@memory` |
| Kaliteyi koruyan zaman ve maliyet optimizasyonu | `@efficiency` |
| Karar kaydı, görev devri ve oturumlar arası devam | `@handoff` |

Kartlar: [Amaç ve geliştirme verimi](goals.md), [Görev ve yöntem özgürlüğü](task-design.md), [Üç soru ve izolasyon](context.md), [Bağlam ve görev gereksinimleri](prompt-and-eval.md), [Uzmanlaşma ve bağımsız bakış](specialization.md), [Orkestrasyon](orchestration.md), [Sistem bütünlüğü ve güvenlik](system-safety.md), [Sınırlar ve teknik güvence](agent-safety.md), [Bağımsız doğrulama ve devir](handoff.md), [Toparlanma ve otonomi](recovery.md), [Rol bazlı bağlam](role-context.md), [Mühendislik amacı ve yöntem](engineering-method.md), [Kaynak kodu araştırması](source-research.md), [Teknik karşılaştırma](source-comparison.md), [Seçme ve birleştirme](integration.md), [Gerçekleştirme ve güvenli hata](implementation.md), [Doğrulamanın doğrulanması](testing.md), [Birikimli mühendislik](error-handling.md), [Ortak hafıza ve arama](memory.md), [Öğrenim](memory-learning.md), [Yeniden kullanılabilir kabiliyetler](memory-capabilities.md), [Hafıza sorumluluğu ve erişim](memory-governance.md), [Modülerlik, sadelik, işletim](architecture.md), [Araştırma kayıtları ve lisans](research-records.md), [Sistem düzeyi kabul](system-quality.md)
