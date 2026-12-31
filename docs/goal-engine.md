# Ortak Goal Engine — harness bağımsız hedef yürütme

Bu özellik normal sohbetleri ve mevcut mühendislik iyileştirme kampanyalarını değiştirmez. Kullanıcı tarafından başlatılan ayrı, ön planda çalışan bir Python yürütücüsüdür. Codex, Claude Code veya Antigravity'nin native CLI'ını kullanır; UI'da açık bir sohbeti kendiliğinden devralmaz ve native Codex /goal komutunu taklit eden bir sohbet komutu eklemez.

## Kullanım

Özel bir Codex veya Claude Code profili kullanıyorsan, kurulum, doğrulama ve hedefi yürütme sırasında aynı `CODEX_HOME` veya `CLAUDE_CONFIG_DIR` değerini kullan. Mutlak dizin yolu, farklı proje dizinlerinde de aynı profili seçer. Ortak standartları güncelle, doğrula ve kullanacağın CLI'ın kimlik doğrulamasıyla hook güven onaylarını tamamla. [Codex hook konumları](https://learn.chatgpt.com/docs/hooks) · [Claude Code ayar dizini](https://code.claude.com/docs/en/settings)

Proje kökünde yaşam döngüsünü etkinleştir ve teknik kontrolleri onayla.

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

Örnekteki geliştirme görevi proje dosyalarına ve teslim kaydına yazma izni gerektirir. `codex exec` varsayılan olarak salt okunur çalışır. Bu değişikliklere izin verdiğin güvenilir projede Codex yapılandırmasını `sandbox_mode = "workspace-write"` olarak ayarla. Goal Engine mevcut izin politikasını kullanır. Klasöre güven verilmemişse `start` ve `resume` oturum açmadan durur ve ne yapacağını söyler; güveni yalnız kullanıcı verir. [Codex otomasyon izinleri](https://learn.chatgpt.com/docs/non-interactive-mode) · [Yapılandırma referansı](https://learn.chatgpt.com/docs/config-file/config-reference)

Proje kökünde hedefi seçtiğin süre bütçesiyle başlat. Örnekte bütçe 180 dakikadır.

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

İlk komut mevcut bütçeyle sürdürür. İkincisi sonraki oturumu Claude Code ile açar. `resume --minutes` ile ek süre verilebilir. CLI iptali (çıkış kodu 130 dahil), kesinti veya kapanış kaydının eksik ya da belirsiz olması durumunda `resume` ve `abandon` önceki CLI ve hook süreçlerinin durup durmadığına kendisi bakar. Yaşayan süreç bulursa ya da anlayamazsa durur; o zaman süreçlerin durduğunu kontrol edip komuta `--confirm-idle` ekle. Her iki işlem de çalışma dosyalarını korur.

Güncelleme öncesinde kapanış kaydı belirsiz kalmış bir hedefi sürdürürken aynı süreç kontrolü gerekir. Yeni tur, mevcut dosya içerikleri ve Git'in izlediği çalıştırma izinleri için güncel doğrulama üretir. Süre bütçesi başlangıç kontrollerini ve son doğrulamayı kapsar. Doğrulama süre içinde bitmediyse hedef açık kalır.

## Yürütme sözleşmesi

1. Hedef, sınırlar, kabul kriterleri ve onaylı proje policy hash'i yerel engineering-state içinde tutulur. OS kilidi aynı çalışma kopyası için ikinci controller'ın başlamasını engeller; farklı GUI süreçlerini kilitlemez.
2. Controller her denemeyi yeni, rastgele bir attempt kimliğiyle başlatır. Native başlatma hook'u prompt, ortam ve aktif hedef eşleşmesini mevcut turn state'ine bağlar. CRLF ve son satır sonu gibi aktarım farkları normalleştirilir. Format 4 yalnız son denemenin karşılanmamış kriter kanıtlarını ve hatalarını, ayrıca yaşı ne olursa olsun açık bağımsız bulguları kaynak makbuzlarıyla birlikte taşır. Önceki formatlar etkin denemelerin eşleşmesi için desteklenir.
3. Ajan mevcut standartlar altında gerekli bir sonraki işi veya düzeltmeyi gerçekleştirir. Normal Stop hook'u aynı test, karar, öğrenim, sürüm ve hafıza senkronizasyonu kapılarını uygular. Goal modunda bağımsız inceleme ve öğrenim incelemesi, değişiklik olmayan turda da zorunludur. Tek istisna, kullanıcının [denetim modu](project-engine.md#bağımsız-denetimin-üç-modu) dışında bıraktığı Project Engine işidir; ölçütleri `denetlenmedi` olarak kaydedilir.
4. Bağımsız inceleyici mevcut turu değerlendirirken ayrıca bütün hedefin her kriterini ayrı goal_results alanında değerlendirir. Kriterin henüz tamamlanmamış olması doğru bir ara teslimi tek başına reddettirmez. Kullanıcının bağlayıcı sınırları veya mevcut proje kabul kriterleri ihlal edilmişse normal kapanış reddedilir. Harici Python reviewer bu ek alanı da gerçekten inceleyip döndürmelidir; eski adaptörün eksik cevabı tamamlanmış sayılmaz.
5. Controller yalnız doğru attempt'a ait tekil, güncel fingerprint'e bağlanmış verified lifecycle receipt, bağımsız inceleme ve synced hafıza kanıtı ile ilerlemeyi doğrulanmış kabul eder. Goal'a bağlı makbuz geçerli bağımsız öğrenim kanıtı da içermelidir. Tüm goal kriterleri pass olmadıkça completed oluşmaz. CLI exit 0, ajanın kendi değerlendirmesi veya önceki oturum kanıtı yeterli değildir.
6. Başarılı ama eksik ara teslimden ve doğrulanmamış kapanıştan sonra controller yeni tur açar. Reddedilen sonuçlardan sonraki kısa backoff hizmetin tekrar tekrar zorlanmasını önler. Aynı sürüm/sonuç/hata imzası son 12 denemenin içinde üç kez ortaya çıkarsa stalled olarak durur; bu bir kök neden kanıtı değil, ilerlememe sinyalidir. Farklı ilerlemeler için sabit toplam deneme sayısı yoktur. Denetçinin aracı (Codex veya Claude oturumu) üst üste üç denemede aynı hatayı verirse dosyalar arada değişmiş olsa da hedef `blocked` olarak durur ve gerekçe aracın kendi hata metnini söyler. Yol, saat ve kimlik farkı hatayı farklı göstermez; araya giren denetçi cevabı veya aracın başka bir hatası sayımı sıfırlar, denetçiye hiç sorulmayan tur (ör. kontrol kırmızı) atlanır. Süre aşımı da bu sayıma girer. Kullanıcı işi yeniden başlatınca bir kez denenir; aynı hata sürerse yine durur. Aracın çıktısı mesaja sığmazsa tamamı `engineering-state/tool-error-*.txt` dosyasındadır ve mesaj yolunu verir; en yeni 20 dosya kalır.
7. Kullanıcı duraklatırsa, hedef doğrulanarak tamamlanırsa, kaynak bütçesi tükenirse, aynı kanıt tekrarlanırsa veya gerçek bir runtime/policy/hook engeli oluşursa durur. Onay değişirse yeniden yetkilendirme gerekir. Eksik ya da belirsiz hook receipt'i otomatik olarak başarılı sayılmaz ve ikinci yazıcı açılmaz.

Hafıza araması, doğrulanmış hedef kaydından ayrı bir sorgu üretir. Uzun hedeflerde dahi son denemenin başarısız kontrollerine, bağımsız inceleme gerekçesine ve karşılanmayan koşullara yer ayrılır. Model, hedef tanımının tamamını ve yeni formatta son denemenin karşılanmamış kriterlerine ilişkin kanıtları eksiksiz alır. Deneme geçmişi yerel durumda korunur; arama özeti tüm hedefin veya kanıtın yerine geçmez. Bağımsız Codex inceleyicisi ortak kuralların ardından onaylı kapsamı, sonra deneme kimliğini ve güncel kanıtları alır. Harici inceleyiciler mevcut istek biçimini ve SHA-256 doğrulamasını kullanır.

Yeni hedefin Git tabanı oluşturulurken tam commit kimliğiyle sabitlenir ve sonraki denemelerde değişmez. İlk commit'i henüz olmayan dalda hedef ve lifecycle turu başlatılabilir. Taban `unborn` olarak kaydedilir. Hedef oluşturulurken dosyaların o anki hâli de hiçbir dalda olmayan bir commit olarak `refs/project-engine/goal/<proje klasörü>/<hedef>/start` altında saklanır (`review_snapshot`); dal, index ve geçmiş değişmez, gizli adlı ve Git'in yok saydığı dosyalar içine girmez. Denetçiye giden [inceleme paketi](lifecycle/assurance.md) bu görüntü ile dosyaların şimdiki hâli arasındaki farktır; hedef sürerken atılan commit'ler de farkın içindedir. `abandon` edilen hedefin yaptıklarını kimse onaylamadığı için sonraki hedef onun başlangıç görüntüsünü devralır. Tamamlanan ya da devralınan hedefin görüntüsü sonraki hedef açılınca silinir; Project Engine artık gerekmeyenleri her çalıştırmanın sonunda siler. Görüntü alınırken kullanıcının Git hook'ları çalışmaz. Eski sürümle başlamış, görüntüsü olmayan hedef eski commit tabanıyla sürer. Taban alanını taşımayan eski hedeflerde başlatma hook'unun kaydettiği deneme tabanı kullanılır. Açık bulgular deneme geçmişinden ve aynı turun önceki Stop incelemelerinden çıkarılır. Aynı ölçüt, inceleme açısı ve bulgu metni tekrarlandığında ilk kaynak korunur. Yeni makbuzlarda kaynak, çalışma sürümü ve istek/yanıt hash'leriyle birlikte hedef, deneme ve nonce üzerinden izlenebilir. Bir inceleme eski bulgunun giderildiğini doğrulayıp aynı anda yeni gerileme bildirebilir. `insufficient`, eski serbest metin yanıtı ve üreticinin beyanı açık bulguyu kapatmaz. Hedefin tamamlanması ve ilerleme durması mevcut kanıt ve ölçüt sözleşmesine bağlıdır.

## Bağımsız inceleme süre bütçesi

Native Codex ve harici Python reviewer için artık sabit iç süre tavanı, prompt boyutundan çıkarılan 180/360 saniyelik bütçe veya otomatik 600 saniye timeout tekrarı yoktur. İhtiyaç halinde onaylı reviewer kaydındaki pozitif `timeout_seconds` her çağrıya uygulanır; süresi dolan veya eksik kalan inceleme doğrulanmış sayılmaz. Native Stop hook'un taşıma zaman aşımı varsayılanı 2400 saniyedir; kurulum veya güncellemede `--hook-timeout` ile kullanıcı seçer ve seçim manifestte korunur. Kullanıcının toplam Goal bütçesi bütün native çalışma/inceleme süresini kapsar. Salt okunur reviewer ve never approval korunur. Native host'un gerçek zaman aşımı ve bağlam davranışları canlı ortamda doğrulanmalıdır; iç tavanların kaldırılması dış platformun limitsiz çalıştığı iddiası değildir.

## Kaynaklar ve tasarım gerekçesi

- [OpenAI Codex Goals](https://learn.chatgpt.com/docs/use-cases/follow-goals): amaç, kapsam ve açık bitiş koşulu; pause/resume. Native Codex hedef durumuna bağımlılık kurulmadı.
- [OpenAI Symphony SPEC](https://github.com/openai/symphony/blob/main/SPEC.md): yürütücü ve ajan ayrımı, yeniden tetikleme, durdurma, görünür durum, restart recovery. Bir issue tracker, daemon veya yeni workspace yönetimi bu tek proje ihtiyacı için eklenmedi.
- [Ralph](https://github.com/snarktank/ralph/blob/main/ralph.sh): dışarıdan fresh session açan döngü ve kalıcı ilerleme. Ajanın kendi COMPLETE işareti yerine mevcut bağımsız kanıt kapısı kullanılır.
- [Anthropic, Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents): farklı context pencereleri arasında artımlı ilerleme ve devir kayıtları. Mevcut karar kayıtları ve lifecycle hafızası yeniden kullanılır.
- Native CLI sözleşmeleri: [Codex](https://learn.chatgpt.com/docs/cli/reference), [Claude Code](https://code.claude.com/docs/en/headless), [Antigravity](https://antigravity.google/docs/cli/headless/), [Antigravity hooks](https://antigravity.google/docs/hooks/).

Uygulama bu repo için yazıldı; dış projelerin tüm altyapısı veya kodu kopyalanmadı. Üç harness'ın aynı şekilde gerçek hook teslim ettiğini birim testleri kanıtlayamaz.

## Sınırlar

Python standard library dışında yeni bağımlılık yoktur. Goal runner bir arka plan servisi, tam distributed scheduler veya OS güvenlik sandbox'ı değildir. İşletim sistemi çökmesi/kapatılması halinde yerel durum kurtarılabilir; süreç kendiliğinden yeniden başlatılmaz. Aynı OS yetkilerine sahip süreçler yerel kayıtları değiştirebilir. Test ve bağımsız inceleme kanıtı semantik doğruluğun mutlak garantisi değildir. CLI kimlik doğrulaması, headless çalışma izinleri, ortam değişkeninin hook'a taşınması, hook trust, uzun timeout, kullanıcı durdurması, Windows ve her harness'ta canlı bir pilot mutlaka ayrıca doğrulanmalıdır. Stalled durumunda son kanıtlar incelenebilir; yalnız devam ettirmek için testler veya kabul koşulları değiştirilmez.
