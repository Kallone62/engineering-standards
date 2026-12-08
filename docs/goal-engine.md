# Ortak Goal Engine — harness bağımsız hedef yürütme

Bu özellik normal sohbetleri ve mevcut mühendislik iyileştirme kampanyalarını değiştirmez. Kullanıcı tarafından başlatılan ayrı, ön planda çalışan bir Python yürütücüsüdür. Codex, Claude Code veya Antigravity'nin native CLI'ını kullanır; UI'da açık bir sohbeti kendiliğinden devralmaz ve native Codex /goal komutunu taklit eden bir sohbet komutu eklemez.

## Kullanım

Önce ortak standartları güncelle ve doğrula; ilgili harness'ın hook güven onaylarını ve CLI kimlik doğrulamasını tamamla. Proje kökünde lifecycle etkin ve onaylı olmalı:

~~~powershell
$engine = "$HOME/.engineering-standards/engineering"
python "$engine/lifecycle.py" enable --approve-checks
python "$engine/lifecycle.py" status
~~~

Projede onaylı teknik kontroller, karar kayıtları ve bağımsız reviewer bulunmalıdır. Goal Engine bunların yerine geçmez. Hedefi proje dışında, kullanıcının gözden geçirdiği bir UTF-8 JSON dosyasında oluştur. Gizli anahtarlar, müşteri bilgileri veya ham konuşmaları bu dosyaya koyma. Örnek (kendi gerçek gereksinimlerini kullan):

~~~json
{
  "objective": "PLAN.md dosyasındaki onaylanmış modülü eksiksiz uygula.",
  "constraints": ["Mevcut API sözleşmesini bozma", "Bağımsız doğrulamayı gevşetme", "Otomatik commit veya yayın yapma"],
  "acceptance_criteria": {
    "implementation": "PLAN.md kapsamındaki tüm işlevler uygulanmış ve uçtan uca doğrulanmış.",
    "regressions": "Onaylı mevcut testler ve yeni işlevlerin negatif/sınır durumları geçiyor.",
    "handoff": "Güncel karar ve devam kayıtları, sonraki oturumun bağımsız devralmasına yeterli."
  }
}
~~~

Proje kökünde (aşağıdaki 180 dakika sadece örnektir; kaynak bütçesini kullanıcı seçer):

~~~powershell
python "$engine/goal.py" start --harness codex --goal-file "$HOME/goal.json" --minutes 180
~~~

Diğer seçenekler: --harness claude veya --harness antigravity. CLI PATH'te değilse --executable ile native executable yolu verilir. Windows shell shim (.cmd/.bat) çalıştırılmaz. Önceden kurulu ve kimliği doğrulanmış CLI gerekir. Mevcut izin ayarları kullanılır; otomatik izin genişletme, sandbox atlama, tüm araçları onaylama veya hook kapatma yapılmaz. Kullanıcı aynı çalışma kopyasında eşzamanlı başka bir yazıcı çalıştırmamalıdır.

Başka terminalden, aynı proje kökünde:

~~~powershell
python "$engine/goal.py" status
python "$engine/goal.py" pause
~~~

Pause isteği, o anki tur tamamlandıktan sonra yeni tur başlatılmasını engeller. Daha sonra:

~~~powershell
python "$engine/goal.py" resume
python "$engine/goal.py" resume --harness claude
~~~

İlk komut mevcut bütçeyle sürdürür; ikincisi sonraki oturumu farklı harness ile açar. Gerektiğinde kullanıcı --minutes ile ek çalışma süresi yetkilendirir. Ctrl+C, CLI zaman aşımı veya parent sürecinin beklenmedik biçimde durması halinde, önce ilgili CLI ve hook süreçlerinin gerçekten durduğunu kontrol et; ardından resume --confirm-idle kullan. Kesinti sonrası önceki çalışma kopyası korunur, yeni doğrulama gerekir. Abandon tamamlanmamış hedefi kapatır, çalışma kopyasını geri almaz; kesinti halinde süreçleri kontrol ettikten sonra abandon --confirm-idle kullanılabilir.

## Yürütme sözleşmesi

1. Hedef, sınırlar, kabul kriterleri ve onaylı proje policy hash'i yerel engineering-state içinde tutulur. OS kilidi aynı çalışma kopyası için ikinci controller'ın başlamasını engeller; farklı GUI süreçlerini kilitlemez.
2. Controller her denemeyi yeni, rastgele bir attempt kimliğiyle başlatır. Native başlatma hook'u prompt/ortam/aktif hedef eşleşmesini mevcut turn state'ine bağlar. Gerekli proje bilgisi ve önceki sınırlı sonuçlar yeni oturuma aktarılır; ham konuşmalar kopyalanmaz.
3. Ajan mevcut standartlar altında gerekli bir sonraki işi veya düzeltmeyi gerçekleştirir. Normal Stop hook'u aynı test, karar, öğrenim, sürüm ve hafıza senkronizasyonu kapılarını uygular. Goal modunda bağımsız inceleme ve öğrenim incelemesi, değişiklik olmayan turda da zorunludur.
4. Bağımsız inceleyici mevcut turu değerlendirirken ayrıca bütün hedefin her kriterini ayrı goal_results alanında değerlendirir. Kriterin henüz tamamlanmamış olması doğru bir ara teslimi tek başına reddettirmez. Kullanıcının bağlayıcı sınırları veya mevcut proje kabul kriterleri ihlal edilmişse normal kapanış reddedilir. Harici Python reviewer bu ek alanı da gerçekten inceleyip döndürmelidir; eski adaptörün eksik cevabı tamamlanmış sayılmaz.
5. Controller yalnız doğru attempt'a ait tekil, güncel fingerprint'e bağlanmış verified lifecycle receipt, bağımsız inceleme ve synced hafıza kanıtı ile ilerlemeyi doğrulanmış kabul eder. Tüm goal kriterleri pass olmadıkça completed oluşmaz. CLI exit 0, ajanın kendi değerlendirmesi veya önceki oturum kanıtı yeterli değildir.
6. Başarılı ama eksik ara teslimden ve doğrulanmamış kapanıştan sonra controller yeni tur açar. Reddedilen sonuçlardan sonraki kısa backoff hizmetin tekrar tekrar zorlanmasını önler. Aynı sürüm/sonuç/hata imzası son 12 denemenin içinde üç kez ortaya çıkarsa stalled olarak durur; bu bir kök neden kanıtı değil, ilerlememe sinyalidir. Farklı ilerlemeler için sabit toplam deneme sayısı yoktur.
7. Kullanıcı duraklatırsa, hedef doğrulanarak tamamlanırsa, kaynak bütçesi tükenirse, aynı kanıt tekrarlanırsa veya gerçek bir runtime/policy/hook engeli oluşursa durur. Onay değişirse yeniden yetkilendirme gerekir. Eksik ya da belirsiz hook receipt'i otomatik olarak başarılı sayılmaz ve ikinci yazıcı açılmaz.

## Bağımsız inceleme süre bütçesi

Native Codex için ilk inceleme bütçesi prompt/schema boyutuna göre 180 veya 360 saniyedir. Yalnız gerçek subprocess timeout'unda 600 saniyelik temiz yeniden deneme yapılır; önceki kısmi sonuç dosyası temizlenir. Semantik ret, erişim hatası veya nonzero exit bu mekanizmayla başarıya dönüştürülmez. İki ayrı inceleme (kör devir + ana bağımsız inceleme) gerektiğinde her biri kendi bütçesine tabidir. Global Stop hook timeout 2400 saniye olarak ayarlanmıştır. Harici Python adapter'ın 30 saniyelik sözleşmesi değişmedi. Kullanıcının toplam Goal bütçesi bütün native çalışma/inceleme süresini kapsar; bütçe tükenmişse tamamlanma iddia edilmez.

Bu ilk süre seçimi ölçülmüş optimal değer değildir. Gerçek CLI/hook uygulamasının bu timeout'u uyguladığını ve işin boyutuna uygun olduğunu canlı ortamda doğrula. Bağımsız incelemenin salt okunur ve never approval sınırları değişmez.

## Kaynaklar ve tasarım gerekçesi

- [OpenAI Codex Goals](https://learn.chatgpt.com/docs/use-cases/follow-goals): amaç, kapsam ve açık bitiş koşulu; pause/resume. Native Codex hedef durumuna bağımlılık kurulmadı.
- [OpenAI Symphony SPEC](https://github.com/openai/symphony/blob/main/SPEC.md): yürütücü ve ajan ayrımı, yeniden tetikleme, durdurma, görünür durum, restart recovery. Bir issue tracker, daemon veya yeni workspace yönetimi bu tek proje ihtiyacı için eklenmedi.
- [Ralph](https://github.com/snarktank/ralph/blob/main/ralph.sh): dışarıdan fresh session açan döngü ve kalıcı ilerleme. Ajanın kendi COMPLETE işareti yerine mevcut bağımsız kanıt kapısı kullanılır.
- [Anthropic, Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents): farklı context pencereleri arasında artımlı ilerleme ve devir kayıtları. Mevcut karar kayıtları ve lifecycle hafızası yeniden kullanılır.
- Native CLI sözleşmeleri: [Codex](https://learn.chatgpt.com/docs/cli/reference), [Claude Code](https://code.claude.com/docs/en/headless), [Antigravity](https://antigravity.google/docs/cli/headless/), [Antigravity hooks](https://antigravity.google/docs/hooks/).

Uygulama bu repo için yazıldı; dış projelerin tüm altyapısı veya kodu kopyalanmadı. Üç harness'ın aynı şekilde gerçek hook teslim ettiğini birim testleri kanıtlayamaz.

## Sınırlar

Python standard library dışında yeni bağımlılık yoktur. Goal runner bir arka plan servisi, tam distributed scheduler veya OS güvenlik sandbox'ı değildir. İşletim sistemi çökmesi/kapatılması halinde yerel durum kurtarılabilir; süreç kendiliğinden yeniden başlatılmaz. Aynı OS yetkilerine sahip süreçler yerel kayıtları değiştirebilir. Test ve bağımsız inceleme kanıtı semantik doğruluğun mutlak garantisi değildir. CLI kimlik doğrulaması, headless çalışma izinleri, ortam değişkeninin hook'a taşınması, hook trust, uzun timeout, kullanıcı durdurması, Windows ve her harness'ta canlı bir pilot mutlaka ayrıca doğrulanmalıdır. Stalled durumunda son kanıtlar incelenebilir; yalnız devam ettirmek için testler veya kabul koşulları değiştirilmez.
