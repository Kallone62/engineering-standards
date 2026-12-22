# Yaşam döngüsü — kontrollü iyileştirme

[Yaşam döngüsü dizini](../lifecycle.md)

<a id="section-7"></a>

## Kontrollü değerlendirme ve Engineering Improvement

Normal projelerde benchmark çalıştırmak zorunlu değildir. Mevcut orkestratör, yerel evaluation raporundaki tekrarlanan hata kategorilerini, doğrulama kanıtlarını ve mühendislik hafızasını inceler; gerçek kök nedeni doğrulayıp yalnız teknik iyileştirme adayları geliştirir. Bağlayıcı üç belge, kabul koşulları, bütçe ve yetkiler değiştirilemez. Kullanıcı kararları teknik iyileştirmeye dönüştürülürken aynen korunur. Yeni ayrı sürekli ajan, servis veya optimizasyon bağımlılığı yoktur.

**Kontrollü deney:** Caliper 0.26.0 (MIT, incelenen commit f0a88b48da28ecac67c56df49cc7cc7dda346cf0) isteğe bağlı CLI'dır. `caliper validate SPEC`, `caliper run SPEC --k 3 --model BACKEND:MODEL --judge-model BACKEND:MODEL --no-user-customizations --output SONUC.json`, `caliper compare A.json B.json` komutları mevcut upstream çalıştırma ve değerlendirme altyapısını kullanır. Bileşen etkisi için `--ablate SKILL` veya `--ablate mcp:SERVER` kullanılabilir. Bunlar örnek komutlardır; gerçek model, bütçe, tekrar sayısı ve süre sınırı deneyden önce belirlenir. Caliper'ın spec'e yüklediği yetenekler tam masaüstü mühendislik yaşam döngüsüyle eşdeğer değildir. Bütün sistemin gerçek yazılım görevlerinde karşılaştırılması için uygun izole ortamda Harbor kullanılabilir; Mevcut native Harbor adaptörünün kurulumu, kanıt sözleşmesi ve sınırlamaları için [Harbor deneylerine](harbor.md) bak.

Önce yetkili test ortamında ilgili CLI sürümünü ve giriş durumunu doğrula; otomatik telemetry'yi `caliper telemetry disable` ile kapat. Yalnız izinli sentetik/açık test verisi kullan; gerçek müşteri verisini, özel proje içeriğini veya kişisel hafızayı benchmark'a taşıma. `--no-user-customizations` kullanıcı yapılandırmasının yüklenmesini engeller, tek başına işletim sistemi sandbox'ı değildir. Sonuçların ham içeriği yerelde tutulur; repoya veya ortak hafızaya otomatik gönderilmez.

Değişiklikten önce aynı görev tanımlarını, bağımsız kabul oracle'ını, model/effort, harness/CLI sürümünü, ortamı, bütçeyi, tekrar sayısını, temel sürümü ve ayrı saklı görev kümesini sabitle. Mevcut sürüm ve aday sürüm karşılaştırmalarını kontrollü koşullarda gerçek Caliper ile çalıştır. Adayı geliştirirken saklı görevlerin içeriği ve sonuçları kullanılmaz. Değişikliklerin etkisi yalnız toplam başarı ortalamasına göre değil görev bazında da incelenir.

Kaynak repo kökünden:

```powershell
python engineering-standards/experiments.py compare BASELINE.json CANDIDATE.json
python engineering-standards/experiments.py assess DEV_BASE.json DEV_NEW.json HOLD_BASE.json HOLD_NEW.json
```

Bu yerel adaptör Caliper'ın gerçek RunMeta/TaskResult/AttemptRecord alanlarını okur. Aynı model/CLI, yapılandırma, görev kümesi ve tekrarları karşılaştırır; kesinti, eksik tekrar, altyapı/judge hatası, adayın hile tespiti ve deterministik assertion eksikliği olumlu sonuç oluşturmaz. Herhangi bir görevde başarı düşmesi toplamda saklanamaz. Geliştirme ve saklı görevler çakışamaz. Sadece temiz saklı kümede başarı artışı olan aday bağımsız incelemeye sunulabilir. Ham görev metinleri yerine sonuç dosyalarının ve görev kimliklerinin hash'leri ile sayısal kanıt çıktı verir. Bu istatistiksel anlamlılık veya sürümün gerçekten çalıştırıldığına ilişkin kriptografik ispat değildir; aynı task_id görev içeriğinin aynı olduğunu kanıtlamaz. Sürüm/benchmark/ortam ve kabul oracle'ının gerçekliği mevcut bağımsız doğrulamayla doğrulanmalıdır. Eşit başarı ile maliyet/performans iyileştirmeleri ayrı önceden belirlenmiş değerlendirme koşulları gerektirir; bu ilk kapı onları otomatik kabul etmez.

**Improvement:** Orkestratör mevcut Git süreçleriyle geri alınabilir aday değişiklik oluşturur. Geliştirme ve bağımsız saklı değerlendirme sonuçlarını karşılaştırır; mevcut işlevler, bağlayıcı kurallar, güvenlik ve regresyon kontrolleri korunmadan yeni sürüm başarılı sayılamaz. `candidate_for_independent_review` yalnız değerlendirme sinyalidir, otomatik merge izni değildir. Bağımsız inceleme ve gerçek kabul kanıtı sağlandıktan sonra mevcut yetki kapsamında sürümleme yapılır. Reddedilen adaylar ve gerekçeleri mevcut araştırma/karar kayıtlarında tutulur; tekrar kullanılabilir doğrulanmış öğrenim mevcut hafızaya aktarılır. Otomatik aday üretme veya release zamanlayıcısı bu sürümde yoktur; ana ajan mevcut ilkelerle bu döngüyü yönetir.

Kaynaklar: [Caliper sonuç şeması](https://github.com/edonadei/caliper/blob/f0a88b48da28ecac67c56df49cc7cc7dda346cf0/caliper/schema/results.py), [karşılaştırma](https://github.com/edonadei/caliper/blob/f0a88b48da28ecac67c56df49cc7cc7dda346cf0/caliper/compare.py), [SkillOpt doğrulama kapısı](https://github.com/microsoft/SkillOpt/blob/1729976294d07511131d391063da5fce22353d60/skillopt/evaluation/gate.py), [GEPA kabul stratejileri](https://github.com/gepa-ai/gepa/blob/ce5b0d6e3d6af6c6dbec6de2c54536bbb961d309/src/gepa/strategies/acceptance.py). Mevcut ihtiyaç için Caliper yeniden kullanılır; karşılaştırma kapısı bağımsız yazıldı. SkillOpt ve GEPA'nın tüm optimizasyon altyapısı eklenmedi; force-accept veya yalnız skora dayanan koşullar bağlayıcı güvencelerimizi karşılamaz.

<a id="section-8"></a>

## Sınırlandırılmış otonom Engineering Improvement

Bağlayıcı üç mühendislik belgesi aynen geçerlidir. Etkin projede aynı kurulu manifest, kontrol politikası ve harness altında son 60 gözlemden en az iki ayrı kapanış örneğinde aynı hata kategorisi görülürse başlangıç bağlamında ayıklanmış iyileştirme sinyali sunulur. `lifecycle.py improvement-signals` aynı sinyalleri JSON olarak gösterir. İlk kapanışta görülüp giderilen sorun da bir gözlemdir; aynı turdaki tekrarlar ayrı örnek değildir. Bu sayım kök neden teşhisi değildir. İlgili kayıtlar ve mevcut hafıza ile neden doğrulanır. Proje içi sorun global çalışma veya harcama yetkisi doğurmaz; otomatik hook hiçbir model çağrısı, kurulum, Git değişikliği veya yeni deney başlatmaz.

Reaktif tetikleme gerçek deneyimlerden, proaktif tetikleme doğrulanabilir yeni araştırma veya teknik fırsatlardan gelir. Mevcut orkestratör yetki sınırları içinde gereksinimi ve beklenen ölçülebilir etkiyi adaydan önce kaydeder. `engineering-standards/improvement.py` kaynak repo kökünden çalışan tek adaylı, açıkça yetkilendirilmiş kampanya yürütücüsüdür. Aday, geçerli kaynak kodunun ayrı detached Git worktree'sinde hazırlanır; bağımsız değerlendirme için ayrı baseline worktree açılır. Aday commit oluşturulduktan sonra değerlendiriciye temiz bir aday checkout'u verilir; proposer'ın Git dışında kalan geçici dosyaları değerlendirmeye taşınmaz. Mevcut çalışma ağacı, bağlayıcı belgeler, test ve kabul kapısı dosyaları adayın izinli kapsamı olamaz. Bu dosya koruması adayın teslim ettiği Git değişikliklerini kontrol eder; aynı OS yetkisine sahip bir süreç karşısında güvenlik sandbox'ı değildir.

Planı UTF-8 JSON olarak proje dışında sakla. Örnek şema (yer tutucular gerçek, önceden gözden geçirilmiş değerlerle değiştirilir):

```json
{
  "schema": 1,
  "origin": "reactive",
  "objective": "Doğrulanan teknik problemin giderilmesi",
  "hypothesis": "Bağımsız görevlerde ölçülen başarı artacak; mevcut görevlerde gerileme olmayacak",
  "evidence": ["Ayıklanmış hata kanıtı veya kaynak URL/commit"],
  "allowed_paths": ["engineering-standards/observations.py"],
  "baseline": "<tam Git commit SHA>",
  "proposer": {"kind":"codex","path":"<mutlak native executable>","sha256":"<SHA256>"},
  "evaluator": {"kind":"python","path":"<mutlak bağımsız Python adaptörü>","sha256":"<SHA256>"},
  "development_suite": {"path":"<mutlak dış suite manifest dosyası>","sha256":"<SHA256>"},
  "holdout_suite": {"path":"<mutlak dış saklı suite manifest dosyası>","sha256":"<SHA256>"},
  "max_seconds": 1800,
  "minimum_repeats": 3,
  "minimum_gain": 0.01,
  "alpha": 0.05
}
```

`python engineering-standards/improvement.py PLAN.json` planı açıkça yetkilendirilmiş yerel kaynaklarla yürütür. Native Codex taze workspace-write oturumunda aday geliştirir; alternatif olarak `kind: python` dış adaptörü kullanılabilir. Proposer'a stdin ile amaç, hipotez, ayıklanmış kanıt, izinli yollar ve baseline verilir; saklı suite veya değerlendirici konumu aktarılmaz. Proposer commit/push yapmaz. Onaylı dış Python değerlendiricisi ayrı geçici dizinde `python -I` ile çalışır. stdin ham JSON talebinde exact baseline/candidate commit'leri, iki worktree, ayrı suite manifest yolları/hash'leri, tekrarlar, eşikler ve kalan süre vardır. Değerlendirici gerçek izinli Caliper/Harbor deneylerini bağımsız olarak yürütüp stdout'a `{"request_sha256":"<stdin SHA256>","results":{"dev_before":<Caliper JSON>,"dev_after":<Caliper JSON>,"hold_before":<Caliper JSON>,"hold_after":<Caliper JSON>}}` verir. Bu çıktı Caliper yoluna aittir. `evaluation_kind: harbor` için mevcut `harbor_eval.py` native sonuç sözleşmesi kullanılır; [Harbor deneyleri](harbor.md) bölümüne bak. Her suite manifesti gerçek görev/oracle içeriğinin hash'lerini ve çalışma koşullarını bağlamalı; bunu bağımsız değerlendirici doğrulamalıdır. Proposer, evaluator ve iki suite dosyasının hash'leri önceden sabitlenir ve tekrar kontrol edilir. Aynı suite manifestinin hash'i ikinci kampanyada yeniden kullanılamaz. Manifest hash'i tek başına görevlerin bağımsızlığını, saklı tutulmasını veya gerçek çalıştırmayı kanıtlamaz.

Kampanya tek aday ve açık duvar saati bütçesiyle sınırlıdır. Alt süreçlerin kendi API/token/ücret limitleri ve güvenlik izolasyonu önceden sağlanmalıdır; Python subprocess timeout'u tüm alt süreçlerin sonlanmasını veya fatura sınırını garanti etmez. Dış adaptör güvenilir, incelenmiş kod olmalıdır. Bu sürüm hazır bağımsız görev manifesti veya harici değerlendiriciyi kendiliğinden oluşturmaz; canlı çalışma için bunların yetkili ortamda hazırlanması gerekir.

`experiments.py assess` ayrıca görev düzeyinde tek yönlü exact sign kontrolü uygular. Önceden belirlenmiş minimum pratik kazanım (varsayılan 0.01) ve alpha (varsayılan 0.05, yükseltilemez) sağlanmadan aday incelemeye hazır sayılmaz. Sıfır gerileme koşulunda, kazanım gösteren n bağımsız görev için koşullu p = 2^-n; tek görevde üç denemeden üç başarı elde edilmesi yeterli değildir. Bağımsız görev ve simetrik sıfır hipotezi varsayımları sağlanmıyorsa istatistiksel kanıt sayılmaz. Görev kümeleri, tekrarlar, gerçek oracle, model ve ortam kontrolü aynen korunur.

Yerel kampanya kaydı `engineering-state/improvement` içinde plan kimliği, hipotez, ayıklanmış gerekçe, bütçe, aday commit kimliği, değerlendirme hash'leri ve sonucu ile korunur. Aday patch'i yalnız yerelde saklanır. Tekrar eden aynı plan ve tüketilmiş holdout engellenir. `ready_for_independent_review` otomatik merge/kurulum izni değildir: mevcut bağımsız inceleme, gerçek CI, bağlayıcı koşullar, yetki ve geri alınabilir sürümleme şartları ayrıca karşılanmalıdır. Ana dal veya kurulu runtime kendiliğinden değiştirilmez. Değerlendirmeye ulaşan başarısız adayların patch ve sonuçları saklanır. Kaynak reponun başlangıç revizyonu ve temizliği kapanışta ayrıca kontrol edilir; yalnız kendi geçici worktree'leri temizlenir. Cleanup başarısızsa kampanya engellenmiş kalır. Aynı OS yetkili süreç ve kaynakların eksikliği halinde otonomi sınırı açıkça bildirilir.

Araştırma ve seçim: [Ouroboros post_task_evolution](https://github.com/razzant/ouroboros/blob/c6a01aca3ebe1a1c8610069fdcaf578fbfc17b97/ouroboros/post_task_evolution.py) (tetikleme); [HarnessFix consolidation](https://github.com/HarnessFix/HarnessFix/blob/64796fed146871e3b6f0e4d7b456fdf079409f4f/failure_analysis/consolidation.py) (kanıt kümeleri, teşhis); [AHE evolve.py](https://github.com/china-qijizhifeng/agentic-harness-engineering/blob/182ea06e578df7b1d503eca537503c1e4c5a8a58/evolve.py) (baseline ve deney geçmişi); [SkillOpt-Sleep cycle](https://github.com/microsoft/SkillOpt/blob/1729976294d07511131d391063da5fce22353d60/skillopt_sleep/cycle.py), [staging](https://github.com/microsoft/SkillOpt/blob/1729976294d07511131d391063da5fce22353d60/skillopt_sleep/staging.py) ve [budget](https://github.com/microsoft/SkillOpt/blob/1729976294d07511131d391063da5fce22353d60/skillopt_sleep/budget.py); [A-Evolve versioning](https://github.com/A-EVO-Lab/a-evolve/blob/48c4814e9236753160388a7cf14a70fe646793d0/agent_evolve/engine/versioning.py) (Git worktree); [Self-Harness loop](https://github.com/qzzqzzb/Self-Harness/blob/2720dbb3f52283684f4b85a1065d642df1779dd8/workflow/scripts/run_self_harness_loop.py) (aday döngüsü); [RSI stats](https://github.com/GaryTang32/RSI/blob/73564ae9b7f9ac3641fe276d5ceb9c549e8c17e8/rsi/core/stats.py) ve [gates](https://github.com/GaryTang32/RSI/blob/73564ae9b7f9ac3641fe276d5ceb9c549e8c17e8/rsi/core/gates.py) (ölçüm gürültüsü ve minimum kazanım). [Karpathy autoresearch](https://github.com/karpathy/autoresearch) sade sabit değerlendirme yaklaşımı. Bu projelerin kodu kopyalanmadı; ilgili tasarım fikirleri mevcut Python/Git yaşam döngüsüne bağımsız olarak uyarlandı. Caliper isteğe bağlı mevcut araç olarak kalır.

<a id="section-9"></a>

### Bütünleşik kurulum ve kampanya yaşam döngüsü

Kurucu `experiments.py` ve `improvement.py` dosyalarını diğer runtime bileşenleriyle aynı yönetilen `engineering/` dizinine kopyalar ve hash'lerini manifestte doğrular. Eski kurulumlar normal `install.py update --global` ile yükseltilir. Hook'lar uzun deney süreçlerini doğrudan çalıştırmaz; mevcut ajan oturumuna yalnız geçerli onaylı kampanya kimliğini teslim eder. Böylece kullanıcı işi ve host hook zaman sınırı korunur.

Lifecycle etkin, temiz ve planın tam baseline sürümündeki proje kökünden, **önce yetkili sahibi** yukarıdaki dış planı gözden geçirip onaylar. Reaktif planda mevcut `improvement-signals` çıktısındaki tam signal_id hem `--signal` parametresinde hem planın evidence alanında bulunmalıdır. Proaktif araştırma planında `origin: research` kullanılır; signal parametresi verilmez. Plan, proje, kurulu manifest, mevcut onaylı kontrol politikası ve karar kayıtlarının hash'leri birlikte bağlanır; değiştiklerinde yeni onay gerekir. Ayrı karar kayıtları, kurulum, hook ve kabul koşulu dosyaları aday kapsamına alınmaz.

```powershell
$life = "$HOME/.engineering-standards/engineering/lifecycle.py"
python $life improvement-signals
python $life improvement-approve PLAN.json --signal SIGNAL_ID
python $life improvement-run CAMPAIGN_ID
python $life improvement-adopt CAMPAIGN_ID
```

`improvement-run` yalnız kayıtlı, tam onaylı planı yürütür; ajan bu kimliği hook'tan alabilir ve yetki sınırları içinde tekrar izin istemeden çalıştırabilir. Onay tek kampanyaya aittir; sonuç veya başarısızlık mevcut yerel kayıtta kalır. Sandbox dışına yazma izni yoksa kampanya kendiliğinden yetki kazanmaz. Bu durumda yetkili çalıştırma ortamı gerekir. Normal proje işleri için yeni bir kampanya zorunlu değildir.

Kampanya sonucunun ayıklanmış kimliği, durumu ve kanıt hash'i aynı projedeki sonraki başlangıç bağlamına ve kapanışın bağımsız öğrenme değerlendirmesine bağlanır. Kampanya o turda çalıştırıldıysa kapanış da sonucu bulur. Ajan, experience alanında ilgili kampanya kimliğini ve gerçek öğrenimi ya da gerekçeli no-learning sonucunu mevcut submission arayüzüyle bildirir. Bağımsız öğrenme incelemesi ve hafıza senkronizasyonu başarılı olmadan sonuç işlenmiş sayılmaz. Yerel kabul gerçekleşirse yeni durum da ayrı öğrenme kanıtı olarak değerlendirilir. Adayın başarısını gerçek kullanım başarısı diye kaydetmek yasaktır.

`improvement-adopt` ayrı, açıkça yetkilendirilmiş yerel kabul işlemidir. Aday commit, temel sürüm, diff hash'i, onaylı kapsam, karar kayıtları ve mevcut politika yeniden doğrulanır; onaylı proje kontrolleri temiz aday worktree'sinde normal kapanışla aynı `observations.run_check` mekanizmasıyla çalışır. Yalnız açıkça onaylı `timeout_seconds` uygulanır; başarısız kontrolde ham log değil ayıklanmış teşhis döndürülür. Mevcut bağımsız reviewer tam aday sürümü, değerlendirme kanıtı ve bütünlüğü doğrulanmış üç ortak mühendislik belgesi için ayrıca çalıştırılır; deney evaluator'ı ile aynı Python adaptörü kabul edilmez. Sonrasında temel dal hâlâ değişmemiş ve temiz ise yerel kabul niyeti kaydedilir ve yalnız fast-forward yapılır. Git değişikliği ile son durum kaydı arasında kesinti olursa release_pending kaydı ve Git HEAD birlikte incelenir; otomatik geri alma yapılmaz. Üretim dağıtımı, uzak push ve global kurulum güncellemesi kendiliğinden yapılmaz. Mevcut Git CI ve yayınlama koşulları ayrıca geçerlidir. Global standardın kurulumu normal `install.py update --global` üzerinden sürdürülür.

### Bağımsız doğrulama altında teknik yöntemlerin geliştirilmesi

Teknik yöntemler, karar ve yayın çekirdeğinin dışında `methods.py` dosyasında bulunur. `verification_strategy` normal Codex incelemesine kanıtları inceleme sırası önerir. `improvement_strategy` native aday üretimine yaklaşım önerir. `development_directions` gelişim geri bildiriminde ölçülen yönleri sınıflandırır. Sabit çağıranlar her bağlayıcı koşulu ve kontrol kaydını incelemeye taşır. Eksik, uydurulmuş veya tersine çevrilmiş ölçüm yönleri reddedilir. Yöntemler sınırlı veriyle ayrı bir Python sürecinde çalışır. Kampanya adayının yöntem çağrısına, kullanıcının onayladığı `max_seconds` bütçesinden kalan süre uygulanır. Çağıranın taşıdığı onaylı bir son tarih yoksa yöntem çağrısı için süre sınırı uygulanmaz. Süreç ayrımı bir işletim sistemi sandbox'ı sağlamaz. Kurulu `methods.py` dosyası `methods_sha256` ile manifeste bağlıdır.

Kullanıcının onayladığı plan yalnız `engineering-standards/methods.py` yolunu içermeli, `evaluation_kind` olarak `harbor` kullanmalı ve `method_target` olarak `verification` veya `improvement` ailelerinden birini seçmelidir. Aday yalnız seçilen ailenin fonksiyon gövdelerini değiştirebilir. İmzalar, diğer aile, yetki, kabul kuralları, oracle ve testler korumalıdır. Aday commit'i hazırlanırken ve yerel kabulde kapsam yeniden doğrulanır.

Yöntem kampanyası için aday kaynak deposunun dışındaki hash ile sabitlenmiş, birbiriyle çakışmayan development ve holdout Harbor görev kümeleri gerekir. Manifestler ile görev içerikleri kampanya ve kabul sırasında yeniden doğrulanır. Aday üreticisine holdout veya değerlendirici yolları verilmez. Yayın incelemesi `verification_strategy` çağırmaz. Mevcut bağımsız inceleme `method_independence` için sabit görev doğrulayıcılarını, kaynak bağlarını ve değerlendirme kanıtını inceler. İnceleyici yöntemin gerçekten çalıştırıldığını, kanıtın bağımsız üretildiğini ve kabul koşullarının korunduğunu gösterir. Ek salt okunur kapsam yalnız belirlenen manifest ve görev kümesi yollarına verilir. Kanıt eksikse veya veri kümeleri inceleme sırasında değişirse kabul verilmez. Mevcut CI ve hash'e bağlı yayın akışı geçerlidir. Canlı Harbor deneyiyle yöntem iyileşmesi henüz doğrulanmadı.

Bu bağlantılar yeni bir sürekli model veya zamanlayıcı kurmaz. Yerel örnekler ve bağımsız adapter sözleşmesi üzerinden sınanır. Gerçek kullanıcı ortamındaki üç harness'in hook izinleri, gerçek sağlayıcı/evaluator ve bağımsız benchmark kümeleri hâlâ ortamda doğrulanmalıdır.
