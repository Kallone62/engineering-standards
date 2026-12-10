# Yaşam döngüsü — kapsam ve doğrulama

[Yaşam döngüsü dizini](../lifecycle.md)

<a id="section-14"></a>

### Targeted evidence access, knowledge provenance and exceptional Stop handling

`cross-project-evidence SIGNAL_ID` reads at most 20 contributing sample records of a current cross-project signal, round-robin by project. It is available only from the standing-authorized source repo with `cross_project: true`. The default projection contains opaque project/sample identifiers, structural error classes and statuses rather than raw messages, filenames or review prose. An optional owner-pinned `cross_project_detail_projects` array of exact project IDs (setup: repeat `--cross-project-detail PROJECT_ID`, with `--cross-project`) authorizes the corresponding local diagnostic records, including reviewer reasons. This is a separate explicit permission, never inferred from aggregate access. No arbitrary file access, project edit or memory upload is granted. The current signal and contributing project policy are checked again. Missing or superseded evidence stays unavailable. The source-repo hook gives the agent the targeted command.

The local diagnostic record retains up to 16 independent process assessments, including bounded reasons, verdict, project version and request/response hashes when available; successful retries do not erase earlier rejected review reasons. Counts and categories remain separate in evaluation. New diagnostic records are hash-bound to their evaluation sample. Historical records cannot acquire missing reasons retroactively. Reviewer prose is untrusted project-specific evidence; it may contain sensitive identifiers and must not be copied into shared learning as-is.

A memory search result's declaration (`verified-claim`, `hypothesis`, etc.) is distinct from its `verification.status`. When a verified claim has passed the independent knowledge gate for the exact note bytes and project version, the lifecycle stores a local receipt keyed by vault/source/content hash, binding reviewer, request, response and knowledge proof hashes. Only a matching receipt is labeled `independently_reviewed`; missing/changed notes or missing proof are not certified. This is evidence of review, not a guarantee of truth. Search excerpts are checked against current note bytes. Use `lifecycle.py memory-recall QUERY` in an enabled project for provenance-aware targeted search. Old notes and other machines without corresponding local receipts remain claims with unconfirmed evidence. Receipts are local; they are not automatically synchronized or cryptographically signed. Existing private memory synchronization and rejected-note filtering are preserved.

Normal Stop dispatch exceptions, including runtime and malformed input failures, return the harness's block/continue decision with an unverified warning rather than quietly succeeding. A known enabled project with unresolved session/Git scope cannot fall back to a static pass. The wrapper attempts to invalidate the matching local turn without overwriting a different known host turn. Explicit cancellation/background and continuation-loop safeguards remain; if persistence or the host itself fails, the record may be unavailable. These controls do not guarantee behavior when the hook never runs or its host ignores the response.

<a id="section-17"></a>

### Açık kabul kriterlerinin ayrı doğrulanması

Q00 Ouroboros'un [executed evidence](https://github.com/Q00/ouroboros/blob/0a73acfb96435c7736d51ccd1001787252fc242d/src/ouroboros/evaluation/executed_evidence.py) ve [evaluation pipeline](https://github.com/Q00/ouroboros/blob/0a73acfb96435c7736d51ccd1001787252fc242d/src/ouroboros/evaluation/pipeline.py) ayrımı mevcut assurance akışına uyarlanır. İsteğe bağlı olarak mevcut hash-onaylı `engineering/checks.json` dosyasının `assurance` nesnesine `"acceptance_criteria":{"scope":"İlgisiz dosyaları değiştirme","boundary":"Boş girdi doğru işlenmeli"}` eklenebilir. Açık kriterler ihtiyaca göre tanımlanır; sabit adet tavanı yoktur. Bu kriterler değişiklik ve kampanya kabulündeki mevcut bağımsız inceleme talebine hash hesaplanmadan önce bağlanır. Aynı inceleme çağrısında her ID için pass/fail/insufficient ve somut kanıt istenir; eksik, fazladan, başarısız veya belirsiz kriter genel pass ile gizlenemez. Harici Python denetçi yapılandırılmış kriter kullanıldığında aynı acceptance_results sözleşmesini sağlamalıdır. Kriter tanımlanmayan projelerde eski davranış korunur. Yeni model çağrısı, onay sistemi, görev şablonu veya otomatik kriter üretimi yoktur. Bu mekanizma kanıt kapsamını yapısal olarak güvence altına alır; denetçinin kanıtının içerik doğruluğunu tek başına ispatlamaz. Değişiklik yapılmayan, bağımsız inceleme gerektirmeyen turlara yeni inceleme zorunluluğu eklemez.

<a id="section-22"></a>

### Mevcut turun mekanik kapanış kanıtı

Stop hook'u bağımsız inceleme talebine `mechanical_evidence` ekler: etkin proje politikası, kayıtlı/onaylı ve gerçek checks.json hash'leri, doğrulanmış assurance yapılandırması, Git HEAD ve ayrı çalışma ağacı fingerprint'i, reflection sürümü, karar özeti hash'i ve yalnız o kapanışta gerçekten çalıştırılan onaylı kontrollerin kimlik/sürüm/çıkış kanıtı. Ham komutlar, çıktı veya global state dosyaları verilmez. Kanıt mevcut talep hash'ine bağlıdır; ayrı bağımsız semantik incelemenin yerine geçmez ve aynı işletim sistemi yetkilerine karşı güvenlik sınırı değildir. Kontrol yoksa boş liste başarı iddiası değildir. Önceki turların kayıtları güncel kapanış kanıtından ayrı tutulur; eski belgesiz denemeler bilinmiyor kalır, güncel sonucun dayandığı iddialar için kanıt yine gerekir. Onay inceleme veya hafıza senkronizasyonu sırasında değişirse kapanış doğrulanmaz.

<a id="section-23"></a>

### Görev kapsamı ve kapanış

Bağımsız inceleme verilen görevi ve geçerli bağlayıcı koşulları doğrular; varsayılan olarak tüm projeyi sertifikalandırmaz. Yerel kontrol veya raporlama görevi yeni kod düzeltme, Git staging/commit ya da yayınlama yetkisi vermez. Kapsam dışı kusurlar bulgu olarak saklanır; mevcut sonuca veya bağlayıcı bir koşula etkisi yoksa görevi bloke etmez. Kapsam içindeki eksik/başarısız kanıt yine kapanışı reddeder. Özellikle kullanıcının mesajı onaylı bir kontrolün sade argv biçimiyle birebir eşleşirse başlangıç hook'u yalnız kontrol çalıştırma/sonuç bildirme kapsamını işaretler (ham prompt saklanmaz). Bu durumda kaynak, test, karar kaydı, index veya HEAD değişikliği kapanışta reddedilir; otomatik geri alma yapılmaz. Geçerli kontrol kimliği ve kapsam bağımsız isteğe bağlanır. Diğer doğal dil görevleri otomatik olarak salt okunur sınıflandırılmaz; genel kapsam talimatı geçerlidir. Olumlu bağımsız incelemenin ek bulguları da yerel status/diagnostics kaydında görülebilir. Bu sınır kapanışta kontrol edilir, işletim sistemi yazma engeli değildir.

<a id="section-24"></a>

### Bağımsız incelemenin bağlamı ve ret gerekçesi

Stop hook'u, zaten manifest ile doğruladığı üç ortak mühendislik belgesinin tam içeriğini ve özetini mevcut bağımsız inceleme talebine ekler. İnceleyiciye ilgisiz ev dizini/üst dizin dosyalarına erişim yetkisi verilmez; bilinmeyen ek kullanıcı kurallarına tam uyum iddia edilmez. Kapsam içindeki bağlayıcı koşullar ve zorunlu öğrenme/kanıt denetimleri korunur. Native Codex süreç incelemesi, olumsuz kararın somut bağlayıcı koşul veya zorunlu kanıt açığını ayrı `blocking_reason` alanında açıklamak zorundadır. Olumlu genel bulgular ve süreç gözlem sınırları ret gerekçesinin yerine geçmez. Çelişkili veya gerekçesiz olumsuz karar yine doğrulanmamış kalır; olumsuz karar başarıya çevrilmez. `status` ve `diagnostics` yerel `rejected_review` alanında sınırlı bulguları, gerekçeyi, kanıtları ve talep/yanıt hash'lerini gösterir. Yeni ajan, model çağrısı veya ek yetki yoktur. Harici Python reviewer arayüzü mevcut biçimiyle desteklenir.

### Teknik güvence: mekanik denetimlerin kapsamı

Bu başvuru bölümü genel çalışma talimatlarına ek bir zorunlu okuma değildir. Amaç, mekanik denetimleri mevcut yürütme zincirinde tutmak ve yalnızca aynı işin talimat tekrarını kaldırmaktır.

| Koşul | Teknik güvence ve sınır |
|---|---|
| Onaylı kontrolün çalıştırılması, hata ve zaman aşımı | Mevcut Stop hook'u, onaylı argv, gerçek süreç sonucu ve kapanış kapısı; yalnız etkin/onaylı kapsamda. |
| Güncel çalışma ağacı ve kontrol kimliği | Kapanış fingerprint'i, yapılandırma özeti ve incelemeye bağlı mekanik kanıt; semantik doğruluk değildir. |
| Standartların ve kapsamlı kural kartlarının bütünlüğü | Kurulum manifesti ve belge/alıntı doğrulaması. Doğrulanmış içerik, modelin anladığını tek başına ispatlamaz. |
| Boş veya tümü atlanmış unittest koşusunun başarılı görünmesi | `hook_runtime.py --verify-unittest`: unittest sonuç nesnesi, en az bir başarılı test veya alt test, hata ve başarısızlıkların korunması. Harici projelerde test keşfi çalışma dizinini kullanır; kurulu runtime dizini örtük import yolu olarak aktarılmaz. CI'da normal ve bellek entegrasyonu koşularında kullanılır. |
| Diğer test araçlarının kapsama/yürütme kanıtı | İlgili projede açıkça seçilen mevcut araç ve onaylı kontrol; unittest kapısı bunların yerine geçmez. |
| İhtiyaca uygun çözüm, testlerin ayırt ediciliği, lisans, mimari, öğrenmenin ve incelemenin içeriği | Orkestratör ve gerekli bağımsız inceleme; mevcut kanıt ve araçlarla desteklenir, salt çıkış koduyla sertifikalandırılmaz. |

Python unittest kullanan projeler bu kapıyı mevcut onaylı kontrol mekanizmasında seçebilir:

```sh
python -B /path/to/installed/hook_runtime.py --verify-unittest -s tests
```

İsteğe bağlı `-p` keşif desenini değiştirir. Varsayılan `test*.py` desenidir. Karma koşularda gerekçeli atlamalar veya beklenen başarısızlıklar mümkündür; en az bir gerçek başarı ve normal unittest başarı koşulu aranır. Kapı testlerin kapsamının yeterli olduğunu, testlerin değiştirilemeyeceğini veya düşmanca kodun izole edildiğini iddia etmez. CI'daki Python 3.11 ve platform koşulları korunur. Yeni bağımlılık, yeni ajan, tüm projelere zorunlu lint kuralı ya da mevcut onayların kendiliğinden genişletilmesi yoktur.

### Alt ajan bağlam kapsamı

Kanonik üç belge ana ajan ve bağımsız inceleyici için tam kalır. İki ana kaynak, ihtiyaca göre boyutlandırılan sıralı kartların içeriğinden (satır sonu normalleştirmesi dışında) birebir yeniden kurulabilmelidir. Kaynak karması, kartların tümünün kapsamı, profil eşlemesi ve indeks birlikte doğrulanır. Bu sayede geçerli bir kaynak alıntısının seçilmesi tek başına yeterlilik sayılmaz. Görev profilleri birlikte seçilebilir, tekrarlanan kartlar bir kez verilir. Orkestratör göreve uygulanabilir diğer hükümleri de eksiksiz aktarır; kapsam belirsizse doğrulanmış ana kaynakları `--scoped-rules '@full'` ile alabilir. İşçi başlangıç işareti yalnız temel rol bağlamının teslimini gösterir. Gerçek görevin bütün hükümlerinin seçilip okunduğunu veya modelin bunları uyguladığını tek başına kanıtlamaz; gerçek harness/ajan doğrulaması ayrıca gerekir.

### Kullanıcı kararı: gerçek sınırlar ile keyfî tavanların ayrılması

- Kontrol listesi, kabul kriteri, karar kaydı, öğrenim işlemi, hedef tanımı ve kaynak kartları için eski sabit adet/alan boyutu tavanları kaldırılır. Onaylı kontrol ve reviewer için süre varsayılanı iç zaman aşımı olmamasıdır; açık `timeout_seconds` varsa uygulanır. Çalışma ağacı fingerprint'i dosya içeriklerini parçalı okuyarak aynı v2 hash biçimini korur.
- Codex için `additionalContextLimit=0` tam bağlam aktarımıdır; gerçek model kapasitesi korunur. Claude Code [hook sözleşmesindeki 10.000 karakter sınırı](https://code.claude.com/docs/en/hooks) nedeniyle tam kaynağa yönlendirme ve tur kapsamı geri çağırma yolu korunur. [Codex hook sözleşmesi](https://learn.chatgpt.com/docs/hooks) ve [Antigravity hook sözleşmesi](https://antigravity.google/docs/hooks/) native zaman aşımı uygular. `install.py update --global --hook-timeout SECONDS` veya proje kurulumundaki aynı seçenek native taşıma bütçesini belirler; iç kontrol süresiyle karıştırılmaz.
- Kullanıcının açık Goal/kampanya bütçeleri, yetki/izin sınırları, bağımsız kanıt, güvenli başarısızlık ve üst repo geliştirme politikası korunur. Güvenilmeyen JSON giriş/yanıtlarının toplam boyut korumaları, gizlilik için sınırlı tanı projeksiyonu ve isteğe bağlı checkpoint depolama korumaları farklı amaç taşır; bunlar gerekli görev kanıtının yerine geçmez. Bu gerçek uygulama sınırları nedeniyle bir iş doğrulanamıyorsa açıkça bildir; alternatif güvenli yol geliştir. İlerlememe sinyali ve kullanıcı durdurması korunur.
