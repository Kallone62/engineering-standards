# Alt ajan kural kartları

Bu indeks yalnız alt görevler içindir. Ana ajan üç ortak belgenin tamamını kullanmaya devam eder. Orkestratör işe göre ilgili kartları seçer; bir görev birden fazla kart gerektirebilir. Alt ajan, zaten eksiksiz verilmiş hükümleri yeniden yüklemez. Görev Ajanı İlkeleri her durumda geçerlidir.

| Tetikleyici | Kart |
|---|---|
| Yeni modül, arayüz, bağımlılık, refactoring veya entegrasyon. | [architecture.md](architecture.md) |
| Test yazma, kabul, regresyon ve bağımsız doğrulama. | [testing.md](testing.md) |
| Hata, kök neden veya yanlış başarı. | [error-handling.md](error-handling.md) |
| Yeni kabiliyet, açık kaynak alternatifleri ve teknik karşılaştırma. | [source-research.md](source-research.md) |
| AI görevi, prompt, bağlam, eval veya ajan görevlendirmesi. | [prompt-and-eval.md](prompt-and-eval.md) |
| Yetki, araç erişimi, güvenlik denetimi, AI altyapısı. | [agent-safety.md](agent-safety.md) |
| Hafıza araması, proje kararları ve kaynakların kullanımı. | [memory.md](memory.md) |
| Öğrenim, düzeltme veya hata bilgisini kaydetme. | [memory-learning.md](memory-learning.md) |
| Kabiliyet kaydı, yeni proje veya var olan modülün yeniden kullanımı. | [memory-capabilities.md](memory-capabilities.md) |

Kartlar bağlayıcı kaynakların seçili, birebir alıntılarıdır; yeni veya özetlenmiş kurallar değildir. Göreve uygulanabilir eksik hükümleri orkestratör ilgili ana belgeden tam olarak aktarır. Tüm kartları otomatik yükleme. Kapsam değişirse yeniden seç. Kart içindeki başlık/bağlantı referansları alıntının asıl belgesine aittir.

Kurulu pakette doğrulanmış içerik için `python -B <kurulu-engineering>/hook_runtime.py --scoped-rules index.md`; ardından aynı komutta gereken kart adlarını kullan. Doğrulama başarısızsa eski kartlara güvenme; yetkili ana kaynakların ilgili hükümlerini doğrula ve sorunu bildir.
