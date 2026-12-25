# Engineering Standards

AI ile geliştirdiğim kendi projelerimde ortak bir mühendislik anlayışı oluşturmak için hazırladığım ilkeler. Amacım AI'ya bir işi nasıl yapacağını dayatmak yerine ne istediğimi, neden istediğimi ve hangi sınırlar içinde çalışması gerektiğini anlatmak.

Kendi projelerimde kullanmak için geliştirdim ama isteyen kullanabilir, geliştirilmesine katkıda bulunabilir.

## Neden geliştirdim?

Kod bilmiyorum. AI'ın yazdığı kodu okuyup yapmak istediğim ürünün teknik olarak ideal şekilde gerçekleştirilip gerçekleştirilmediğini değerlendiremiyorum. Bu yüzden yalnızca kod yazmayı değil, mühendisliği ve mühendisliğin denetimini de AI'a devredebilmek istiyorum.

Ancak kod bilseydim de bu kontrol işlerini AI ajanlarına devretmek isterdim. Hatta kendimi kod bilen biri olarak düşündüğümde yine aynı kararı vereceğimi gördüğüm için kod öğrenmiyorum.

Ben neyi, neden istediğimi ve hangi sınırlar içinde yapılmasını istediğimi belirliyorum. AI'ın görevi zihnimdeki ürünün teknik karşılığını anlamak, teknik bilgim olmadığı için tarif edemediğim ihtiyaçları da tespit etmek, teknik gereksinimleri ve doğrulanabilir kabul kriterlerini hazırlamak, ürünü gerçekleştirmek ve ortaya çıkan ürünün istediğim ürünle örtüştüğünü gerçek testler ve bağımsız denetimle doğrulamak. Bunun için benim koddaki hataları veya eksiklikleri fark etmemi ve nasıl giderileceğini söylememi beklememeli. Ürünle ilgili kararları yine ben veriyorum.

Sistemin aynı kodu daha yavaş yazması veya biraz daha az performanslı kod üretmesi, ürün için belirlediğim gereksinimler karşılandığı sürece benim için ikincil meseleler. Klasik benchmark'lar mühendislik sisteminin katkısını ölçmek için faydalı olabilir ama benim asıl benchmark'ım kendi projelerim. Sistemi kullandıkça zihnimdeki ürünleri ne ölçüde gerçekleştirebildiğine, bunu hangi kanıtlarla doğrulayabildiğine ve benim ne kadar müdahale etmem gerektiğine bakacağım.

Her projede kabul koşullarını koruyarak kaliteyi artırmak, hem geliştirme hem işletim maliyetini ve zamanını azaltmak hedeflenir. Bu depo genel kullanım için otonom mühendislik altyapısını dağıtır; bu altyapının kendi Ar-Ge ve sürüm kabulüne özgü kurallar dağıtım kapsamı dışındadır.

## Temel fikir

![LLM, bağlam ve araçlar: bağlam donmuş ağırlıklardan geçer, algoritma sonraki kelimeyi seçer ve seçilen bağlama geri eklenir; bilebilir mi, bulabilir mi, görebilir mi soruları araçların bağlama açtığı üç yoldur](docs/baglam-ve-uc-soru.svg)

Bir ajana iş verdiğimde olan şey şu:

1. **Ağırlıklar.** Donmuş bir nöron ağı. Modelin bildiği her şey burada durur ve iş sırasında değişmez. Bağlam bu ağdan geçer; hangi nöronların ateşleneceğini bağlam belirler.
2. **Algoritma.** Ağın ürettiği olasılıklardan sonraki kelimeyi seçer: temperature gibi parametreler. Kaynakların nasıl kullanılacağını belirleyen katmanlar da buradadır. Seçilen kelime bağlama geri eklenir ve döngü sürer.
3. **Bağlam.** Modelin aldığı tek şey; içindeki her şey metindir.

Ağırlıklar ile algoritma birlikte LLM'dir. Model yalnız metin (token) aldığı için bilmesi, bulması ve görmesi gereken her şey önce bağlama girmelidir. Bunu araçlar (tools) yapar; bir ajana iş verirken sorduğum üç soru buradan çıkıyor:

- **Bilebilir mi?** Kendi bildikleri o anda donmuş nöronlardan ibaret. Sunduğumla doğru nöronları uyandırarak beni anlamasını sağlarım ve donuk aklında bilemeyeceği şeyleri ona veririm. Sunduğumun doğru nöronu uyandıracağının garantisi yok.
- **Bulabilir mi?** Model dışarıya kendisi gidemez. Bir araç dosyayı ya da kaynağı getirir; getirdiği bağlama eklenir.
- **Görebilir mi?** Model kendiliğinden bakamaz. Bir araç ekranı, görseli ya da sonucu bağlama koyar; bağlamda her şey metindir.

Amacım, kafamdaki ürünün şekliyle modelin o anda ateşlenen nöronlarının aynı şeyi göstermesi.

## İlkeler

- [AI mühendislik ilkeleri](docs/ai-muhendislik-ilkeleri.md)
- [Kod mühendisliği ilkeleri](docs/kod-muhendisligi-ilkeleri.md)
- [Görev ajanı ilkeleri](docs/gorev-ajani-ilkeleri.md)

Ortak bağlam düzeni kurulumla birlikte normal oturumlara, alt görevlere, bağımsız denetime ve Goal Engine'e uygulanır. Her harness kendi rolüne gereken sabit kuralları aynı sırada kullanır. Güncel görev verisi ve kanıtı ardından gelir. Kullanıcının görev başına komut vermesi gerekmez. Sağlayıcı önbelleği desteklediğinde aynı başlangıçtan yararlanabilir. Gerçek önbellek kullanımı modele ve harness'e bağlıdır. [Bağlamın hazırlanması](docs/ai-muhendislik-ilkeleri.md#her-model-için-zorunlu-bağlam-düzeni)

## Kurulum

Claude Code, Antigravity ve Codex'te bütün projelerim için bu şekilde kuruyorum. Git ve Python 3.11+ gerekli.

PowerShell:

```powershell
cd $HOME

if (!(Test-Path "engineering-standards")) {
    git clone https://github.com/Kallone62/engineering-standards.git
}

cd engineering-standards
git pull --ff-only
python engineering-standards/install.py install --global
python engineering-standards/install.py verify --global
python -m unittest discover -s engineering-standards -v
```

Güncellemek için:

```powershell
cd "$HOME/engineering-standards"
git pull --ff-only
python engineering-standards/install.py update --global
```

Kurulumdan veya güncellemeden sonra kullandığın uygulamaları yeniden başlat.

## Kurulumdan sonra

Codex'te Settings > Hooks bölümünden kurduğum hook'ların komutlarını kontrol edip güven onayı veriyorum ve etkin olduklarından emin oluyorum. Güncellemeden sonra tekrar onay gerekebiliyor. Onay verilmeden hook'lar çalışmıyor. Hook'lar sandbox dışında çalıştığı için yalnızca güvendiğin komutları onayla.

Her uygulamada çalışacağım projenin klasörünü doğrudan açıyorum. Sadece prompt içerisinde klasör yolunu belirtmek yeterli olmayabilir.

Mühendislik yaşam döngüsünü kullanmak istediğim projelerde [gerekli yapılandırmayı](docs/lifecycle.md) hazırlayıp proje kökünde şu komutları çalıştırıyorum:

```powershell
python "$HOME/.engineering-standards/engineering/lifecycle.py" enable --approve-checks
python "$HOME/.engineering-standards/engineering/lifecycle.py" status
```

Hafıza ve kapanış için uygulamalara bütün bilgisayara yazma izni vermiyorum. AI öğrenim değerlendirmesini kendi proje klasöründe hazırlıyor; onayladığım kapanış hook'u mevcut hafıza motoruyla işliyor. Bu nedenle Codex'te her öğrenim kaydı için çalışma alanı dışına yazma izni vermek gerekmiyor. Güncellemeden sonra mevcut projelerde yukarıdaki enable komutunu bir kez tekrar çalıştırıyorum.

`enabled: true` tek başına hook'ların çalıştığı anlamına gelmiyor. Bir görevden sonra `recent` boşsa doğru proje klasörünün açıldığını ve hook'ların etkin olduğunu kontrol ediyorum.

Testlerin oluşturduğu geçici dosyaları da proje kaynaklarından ayırıyorum. Örneğin Python projelerinde `__pycache__/` ve `*.pyc` dosyalarının Git tarafından yok sayılması gerekiyor. Aksi halde test sırasında bu dosyaların değişmesi kapanış doğrulamasını geçersiz kılabilir.

Ayrıntılar: [Mühendislik yaşam döngüsü](docs/lifecycle.md).

Codex, Claude Code ve Antigravity'de kullanıcı tarafından tanımlanmış bir hedefi farklı oturumlar boyunca otomatik sürdürmek için: [Ortak Goal Engine](docs/goal-engine.md).

Sohbette verilen Markdown kararlarından projeyi yürütmek, ürünü bu kararlarla karşılaştırmak ve geri bildirimi yeni hedeflere dönüştürmek için [Project Engine](docs/project-engine.md).

Ortalama ve kolay kodlama görevlerini sırayla denenen ücretsiz model hatlarına yaptırmak için [işçi hatları](docs/workers.md).


Engineering katkısının deneysel ölçümü ve isteğe bağlı Harbor pilotu: [Engineering Benchmark](docs/benchmark.md).
