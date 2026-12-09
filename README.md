# Engineering Standards

AI ile geliştirdiğim kendi projelerimde ortak bir mühendislik anlayışı oluşturmak için hazırladığım ilkeler.

Amacım, aklımdaki bir düşünceyi AI ile konuşarak ona aktarabilmek ve AI'nın beni anlayıp bu düşünceyi gerçek bir varlığa dönüştürmesi. Oluşturduğumuz varlık, oluşturulmaya değsin istiyorum. Sadece çalışması benim için yeterli değil; bir sanat eseri gibi, her parçası düşünülmüş, kendi içinde tutarlı ve nitelikli olsun.

Ben ne istediğimi, neden istediğimi ve hangi sınırlar içinde kalınması gerektiğini anlatayım. Nasıl yapılacağını araştırmak, gerekli sistemleri kurmak, geliştirmek, doğrulamak, hataları gidermek ve işi sonuna kadar yönetmek ajanların sorumluluğu olsun. Her adımda AI'ya ne yapması gerektiğini söylemek veya teknik işleri kendim yapmak istemiyorum. Engineering Standards'ı bu anlayışı bütün projelerimde gerçekleştirebilmek için geliştiriyorum.

Kendi projelerimde kullanmak için geliştirdim ama isteyen kullanabilir, geliştirilmesine katkıda bulunabilir.

Her projede kabul koşullarını koruyarak kaliteyi artırmak, hem geliştirme hem işletim maliyetini ve zamanını azaltmak hedeflenir. Bu depo genel kullanım için otonom mühendislik altyapısını dağıtır; bu altyapının kendi Ar-Ge ve sürüm kabulüne özgü kurallar dağıtım kapsamı dışındadır.

## İlkeler

- [AI mühendislik ilkeleri](docs/ai-muhendislik-ilkeleri.md)
- [Kod mühendisliği ilkeleri](docs/kod-muhendisligi-ilkeleri.md)
- [Görev ajanı ilkeleri](docs/gorev-ajani-ilkeleri.md)

Ortak bağlam düzeni kurulumla birlikte normal oturumlara, alt görevlere, bağımsız denetime ve Goal Engine'e uygulanır. Her harness kendi rolüne gereken sabit kuralları aynı sırada kullanır. Güncel görev verisi ve kanıtı ardından gelir. Kullanıcının görev başına komut vermesi gerekmez. Sağlayıcı önbelleği desteklediğinde aynı başlangıçtan yararlanabilir. Gerçek önbellek kullanımı modele ve harness'e bağlıdır. [Bağlamın hazırlanması](docs/ai-muhendislik-ilkeleri.md#her-model-için-zorunlu-bağlam-düzeni)

## Kurulum

Claude Code, Antigravity ve Codex'te bütün projelerim için bu şekilde kuruyorum. Git ve Python 3.10+ gerekli.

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


Engineering katkısının deneysel ölçümü ve isteğe bağlı Harbor pilotu: [Engineering Benchmark](docs/benchmark.md).
