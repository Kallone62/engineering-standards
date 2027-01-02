# Lifecycle — ajan geliştirme haritası

Yalnız Engineering Standards kaynak reposunda lifecycle ile ilgili görevlerde oku. Önce aşağıdaki akıştan ilgili kodu, testi ve referansı seç. Diğer kaynakları yalnız bağımlılık, sözleşme veya regresyon riski gerektiriyorsa aç. Bu harita, [tam kullanım ve referans dizininin](../lifecycle.md) veya bağlayıcı mühendislik ilkelerinin yerine geçmez.

## Olay ve durum akışı

```text
hook_runtime.dispatch → runner.dispatch (etkin proje / oturum)
  UserPromptSubmit / PreInvocation → state_machine.start_turn
    pending: fingerprint, hafıza, kararlar, tur token'ı
    ajan çalışır; araç olayları → observations.observe
    öğrenim: submit / reflect; compaction: resume_context
  Stop → gates.close_turn
    kesinti/iptal → doğrulama yok; evaluation_interrupt
    normal Stop → güncel öğrenim, karar ve onaylı kontroller
      → gerekli bağımsız inceleme → hafıza senkronizasyonu
      → verified veya unverified
        ilk başarısız Stop → kapsam içi devam isteği
        devamda başarısızlık → unverified kalır
    → evaluation_finish; başarılıysa kampanya kaydı onayı
```

Goal Engine'in kesintisi ayrıca `interrupted` olarak kaydedilir. Bu şema tüm harness istisnalarını içermez.

## Kullanıcının sözleri

Kullanıcının yazdığı her mesaj, projenin kayıtlı olup olmadığına bakılmadan `owner_words.py` ile kurulum klasöründeki `owner-words/<proje>-<özet>.md` dosyasına kendi yazımıyla eklenir. Ajan cevapları ve notları bu dosyaya girmez; oldukları yerde kalırlar. Çelişkide kullanıcının sözü önce gelir. Ana ajan dosyanın yerini oturum başında ve sohbet özetlendiğinde öğrenir. İş ajanları, denetçiler ve otomatik bildirimler kaydedilmez.

**Geçerli kararlar ve arşiv.** `decisions.py ekle` yeni kararı önce `<proje>-kararlar.md` listesine yazar, sonra tek işi bu olan ayrı bir model oturumuna (arşivci) hangi eski kararların yerine geçtiğini sorar; taşımayı kod yapar. Karar, kendisine ait alt satırlarla birlikte tek kayıttır ve satırının sonundaki kalıcı işaretle (`<!-- k1a2b3 -->`) izlenir; yeri veya başlığı değişse de aynı karardır. Eski karar tarihi, başlığı ve yerine geçen kararla `<proje>-karar-arsivi.md` dosyasına gider. Birlikte geçerli olup olmadığı belli olmayan veya yalnız bir kısmı değişen karar listede kalır; ajana kullanıcıya sorması ya da kalanını yeniden yazması söylenir. Elle değiştirilen veya silinen karar bir sonraki komutta arşive alınır. Arşivci çalışmazsa karar yine listededir. Karar metni komuta değil dosyaya yazılır, çünkü kabuk `$` ve tırnağı bozar. Ajanlar yalnız listeyi okur; arşivin yolu, bugünkü iş için açılmaması kaydıyla verilir. İş ajanı bu komutla yazamaz. İlk komuttan önce elle silinen satır ve düz metin paragrafları izlenmez.

**Karar hatırlatma, gölge mod (varsayılan kapalı).** Açıkken `reminders.py`, kullanıcının mesajıyla ilgili en çok beş kararı listeden seçer ve yalnız kayda yazar; ajana hiçbir şey gösterilmez. Seçim hook'tan ayrılmış bir süreçte, araçsız ve hook'suz kısa bir model çağrısıyla yapılır; kullanıcının turu onu beklemez. En çok üç kelimelik mesajda (ölçüm dört kelimeden başladı), otomatik bildirimde, `<system-reminder>` veya "Another Claude session sent a message:" ile başlayan ya da kapanmamış `<pasted_content>` içeren metinde ve karar listesi yokken çağrı yapılmaz. Çağrı 60 saniyede bütün alt süreçleriyle kapanır ve diske oturum dökümü bırakmaz. Bilgisayarda aynı anda en çok iki seçim çalışır; o sırada gelen mesaj seçilmeden geçer. `reminders.py` eksik veya bozuksa söz yine kaydedilir ve tur sürer. Aynı oturumda daha önce seçilmiş karar `kararlar` alanına yeniden girmez, `tekrar` alanında görünür. Sonu `<!-- k1a2b3 -->` işaretiyle bitmeyen, elle eklenmiş karar bir sonraki `decisions.py` komutu onu işaretleyene kadar seçilmez.

- Açma: karar listesinin yanında `<proje>-hatirlatma-golge.acik` adlı boş bir dosya oluştur. Kapatma: dosyayı kaldır. Ayar proje başınadır; sonraki mesajda geçerli olur.
- Kayıt: aynı klasörde `<proje>-hatirlatma-golge.jsonl`. Her satırda zaman, oturum, mesajın ilk 200 harfi, seçilen kimlikler, gösterilseydi görünecek metin (`metin`), model, süre ve varsa hata durur. Boş seçim de yazılır; susma oranı bundan ölçülür. `hata` alanı dolu satır susma sayılmaz: `atlandı: yoğun`, iki seçim sürerken gelen mesajdır. Metin, kararın listedeki satırıdır; kullanıcının nedeni orada yazılıysa görünür, yoksa eklenmez.
- Gizli bilgi: kayıt ve model çağrısı, ham söz kaydıyla aynı maskelemeyi kullanır. Şu biçimler maskelenmez: iki nokta veya eşittir olmadan yazılan şifre (`şifrem Abc12345`), adres içindeki şifre (`postgres://ad:sifre@sunucu`), adı `SECRET_ACCESS_KEY` gibi süren değişkenler, altı harften kısa değerler ve tanınmayan anahtar türleri (ör. Telegram bot anahtarı).

Dosya bu bilgisayarda kalır, commit edilmez. Yaygın anahtar biçimleri maskelenir; bu, her gizli bilginin yakalandığı anlamına gelmez. Bilinen sınırlar: Antigravity'de kayıt tutulur ama oturum başında yeri söylenmez; başka bir ajanın gerçek proje klasöründe elle başlattığı oturumun mesajı kullanıcınınki sanılabilir.

## Göreve göre ilk okunacak dosyalar

Repo köküne göre kod `engineering-standards/lifecycle/`, test `tests/lifecycle/`, referans `docs/lifecycle/` altındadır. `E/` = `engineering-standards/`.

| Konu | Kod | Test | Referans |
|---|---|---|---|
| Veri sözleşmesi | models.py | test_state_machine.py, test_memory.py | assurance.md |
| Git, state, hafıza | storage.py | test_storage.py, test_memory.py | assurance.md |
| Sandbox içinden hafıza araması | E/recall_relay.py | E/test_recall_relay.py | assurance.md |
| Tur, teslim, devam | state_machine.py | test_state_machine.py, test_memory.py | assurance.md, verification.md |
| Kapanış | gates.py | test_gates.py | verification.md |
| Bağımsız inceleme kanıtı ve bulgular | review_evidence.py, E/review_findings.py | test_review_evidence.py, E/test_review_findings.py | assurance.md, ../goal-engine.md |
| Hook olayları | runner.py, E/hook_runtime.py | test_state_machine.py, test_gates.py, E/test_hooks.py | docs/hook-kaynaklari.md |
| Kullanıcının sözleri, kararlar, hatırlatma | E/owner_words.py, E/decisions.py, E/reminders.py | test_owner_words.py, test_decisions.py, E/test_reminders.py | bu dosya |
| CLI/API, kurulum | cli.py, __init__.py, E/install.py | E/test_lifecycle_facade.py, E/test_install.py | docs/lifecycle.md |
| Ölçüm/teşhis | evaluation.py, diagnostics.py | test_evaluation.py, test_diagnostics.py | evaluation.md |
| Kampanya/yayın | campaigns.py, release.py, E/method_admission.py | test_campaigns.py, E/test_improvement.py, E/test_method_review.py | improvement.md, autonomy.md |
| Goal Engine | E/goal.py | E/test_goal.py | docs/goal-engine.md |

Odaklı test: `python -m unittest tests.lifecycle.test_gates -v` (örnek).

## Değişmezler

- Tur, proje ve token eşleşmeli; eski Codex olayları yeni turu değiştirmemeli.
- Öğrenim, karar ve kontrol kanıtı güncel fingerprint ve onaya bağlıdır; değişirse tekrar doğrula.
- Başlangıç hatası, eksik zorunlu kontrol/bağımsız inceleme veya bekleyen senkronizasyon başarılı kapanış değildir.
- Check-only görev projeyi değiştiremez; kapanış yetki genişletmez.
- Eski CLI/API, paket bütünlüğü ve kurulum geçişi korunur.
- `verified` mutlak doğruluk garantisi değildir; yerel ve dağıtılmış kanıtı ayır.
