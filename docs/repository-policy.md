# Engineering Standards — depo geliştirme politikası

Bu belge yalnız bu kaynak deponun geliştirilmesine aittir. Global kuruluma dahil edilmez. Amaç ajanların iş başına okuma yükünü azaltırken mevcut kabiliyetleri, güvenlik ve doğrulama koşullarını korumaktır.

## 1. Dosya boyutu: zorunlu CI denetimi

Yeni ve mevcut hedef altındaki Python kaynak/test dosyaları en çok 500 fiziksel satır **ve** 40 KiB (40.960 bayt), Markdown dosyaları en çok 25 KiB (25.600 bayt) olabilir. Tüm izlenen .py ve .md dosyaları kapsamda; büyük/küçük harf farkı yok. Git blob baytları ve UTF-8 metnin splitlines sayısı kullanılır; çalışma kopyasının satır sonu dönüşümü ölçümü değiştirmez.

Her dosya ve her ölçü ayrı değerlendirilir. İzin verilen değer standart sınır ile güvenilir hedef sürümdeki aynı yolun mevcut değeri arasındaki maksimumdur. Böylece mevcut teknik borç artamaz; küçülen ve main'e kabul edilen dosyanın borç sınırı da düşer. Silinen yolun borcu yeni veya yeniden adlandırılan dosyaya taşınamaz. Bir dosyayı küçültmek başka dosyaya ek bütçe vermez. Limit içinde olmanın kendisi mimari başarı değildir.

[Boyut denetçisi](../.github/size_guard.py), pull request'in test merge commit'ini hedef commit ile; main push'u önceki main commit'i ile; diğer branch push'larını checkout sırasında alınan main ile karşılaştırır. Aday bu baseline'ın devamı olmalıdır. Eksik baseline, güvenilir betik veya normal dosya olmayan kapsamdaki girdiler başarısızlık oluşturur. Denetçi baseline'dan okunur; aday Python modülleri import edilmez. Yalnız ilk kurulumda sabit pre-policy main SHA'sına bağlı bootstrap vardır. Test workflow'unda size-policy işi geçmeden mevcut test işleri başlamaz.

Yayımlanan main ratchet'in referansıdır, her ara feature commit değil. İstisna yoktur. Gelecekte gerçekten gerekirse dosyaya özel sınır ve teknik gerekçe ayrı, açık sahip onaylı politika değişikliğiyle güvenilir baseline'da tanımlanır; kendi uygulama PR'ında sınırı yükseltmek geçerli değildir.

## 2. Mimari bütünlük: mevcut bağımsız denetçi

[Beş bağlayıcı mimari kriter](../.github/architecture-review.json) mevcut lifecycle assurance.acceptance_criteria sözleşmesi için hazırlanmıştır: sorumluluk, bağımlılık, bağlam ekonomisi, kabiliyetlerin korunması ve sadelik. Kriterler görevin etkilediği kapsamda uygulanır. Küçük ve yapısal olmayan değişiklikler bütün deponun yeniden araştırılmasını gerektirmez. Kaynak/test/belge okuma yükü yapısal değişiklikte önce/sonra somut yollar ve boyutlarla gösterilir; gerçek token/latency kazanımı ölçülmedikçe iddia edilmez. Her kriter için bağımsız denetçinin somut kanıtlı pass sonucu gerekir. Fail/insufficient veya eksik kriter sonucu kabul değildir. Sayısal boyut sınırı bu incelemenin yerine geçmez.

Bu kriterler kullanıcının onaylı yerel proje konfigürasyonuna eklenir; yeni reviewer veya servis yoktur. Mevcut hook, yalnız bu açık repo sözleşmesi bulunan projelerde eksik veya onayla çelişen kriterleri reddeder. Sözleşme olmayan projelerin davranışı değişmez. Yeni global runtime kurulup proje etkinleştirildikten sonra yalnız yönerge değil mevcut kabul mekanizması uygulanır. Mevcut checks, reviewer ve diğer acceptance kriterleri korunur. Politika belgesi ve kriter JSON'u mevcut karar kayıtları arasına eklenir. Bir defaya mahsus sahip işlemi: kaynak repo kökünde mevcut lifecycle ve bağımsız reviewer konfigüre edildikten sonra:

~~~powershell
python engineering-standards/install.py update --global
python .github/configure_architecture_review.py --apply
python "$HOME/.engineering-standards/engineering/lifecycle.py" enable --approve-checks
python .github/configure_architecture_review.py
python "$HOME/.engineering-standards/engineering/lifecycle.py" status
~~~

Son iki komut kriterlerin varlığını ve lifecycle durumunu kontrol eder; gerçek bağımsız incelemenin başarı kanıtı değildir. Eski konfigürasyonun reviewer'ı yoksa önce mevcut lifecycle kurulumunu tamamla. Betik yalnız konfigürasyon hazırlığı yapar; onay vermez. Aktif/onaylı mimari kriterler olmadan bu deponun geliştirmesini tamamlanmış sayma. Otonom kampanya adoption gate'i aynı onaylı kabul kriterlerini kullanır; yeni standing setup bu sözleşmeyi mevcut checks.json oluşturma adımında dahil eder. Önceden verilmiş standing authorization, değişen onay hash'i ve kurulu sürüm nedeniyle mevcut yeniden yetkilendirme koşullarına tabidir; eski yetkiyi otomatik genişletme. Yerel işletim sistemi yetkileri değişmez.

## 3. Kabul ve güven sınırı

PR'larda bağımsız inceleme kanıtı (tam değişiklik kapsamı ve sürümü, beş kriterin sonucu ve referansları) ile size-policy, mevcut Linux/Windows testleri ve uygun diğer mevcut kalite kontrolleri birlikte aranır. Modelin kendi beyanı, boyut veya test sayısı tek başına kabul kanıtı değildir.

GitHub [CODEOWNERS](../.github/CODEOWNERS) denetim dosyalarını, bu politikayı ve repo başlangıç kurallarını sahip incelemesine yönlendirir. Bunların, CI veya testlerin değişmesiyle kabul koşulları gevşetilemez. CODEOWNERS tek başına zorunlu onay mekanizması değildir.

Sahip, GitHub Settings > Rules > Rulesets (veya Branches) üzerinden main için en az size-policy, tests (ubuntu-latest), tests (windows-latest) ve mevcut SonarCloud kontrolünü zorunlu kılmalı; hedefle güncellik gereksinimini etkinleştirmeli, force push/silme ve yetkisiz bypass'ı engellemelidir. GitHub yönetim yetkisi gerekir. Mevcut standing-authorized release, CI'dan geçen kesin commit'i doğrudan fast-forward yayımlayabildiği için koşulsuz "Require a pull request" ayarı bu kabiliyeti bozabilir; PR zorunluluğu/Code Owner approval kuralına geçmeden önce bu yayımlama yolunun uyumu ayrıca tasarlanmalıdır. Bağımsız code owner onayı PR yazarının kendi onayı olamaz.

Pull request workflow'u aday tarafından değiştirilebilir; aynı yazma/yönetim kimliğini kullanan bir ajan karşısında bu repo içi denetim tek başına değiştirilemez güven sınırı değildir. Onaylı kaynakları, CI tanımlarını ve gerçek denetim kanıtını ayrıca korumak gerekir. Yönetim ayarları etkin ve bağımsız yetki ayrımı doğrulanmadıkça tam zorunlu merge kilidi kurulmuş sayılmaz. Üst, bağımsız mühendislik kontrol reposu bu ayrımın ilerideki yeridir. Bu değişiklik o üst sistemi kurmaz.
