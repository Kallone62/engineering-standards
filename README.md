# Engineering Standards

AI ile geliştirdiğim kendi projelerimde ortak bir mühendislik anlayışı oluşturmak için hazırladığım ilkeler. Amacım AI'ya bir işi nasıl yapacağını dayatmak yerine ne istediğimi, neden istediğimi ve hangi sınırlar içinde çalışması gerektiğini anlatmak.

Kendi projelerimde kullanmak için geliştirdim ama isteyen kullanabilir, geliştirilmesine katkıda bulunabilir.

## İlkeler

- [AI mühendislik ilkeleri](docs/ai-muhendislik-ilkeleri.md)
- [Kod mühendisliği ilkeleri](docs/kod-muhendisligi-ilkeleri.md)
- [Görev ajanı ilkeleri](docs/gorev-ajani-ilkeleri.md)

## Kurulum

Git ve Python 3.10+ yeterli.

```sh
git clone https://github.com/Kallone62/engineering-standards.git
cd engineering-standards
python engineering-standards/install.py install "C:/Projeler/ornek-proje"
```

Komut, ilkeleri proje klasörüne kopyalar ve Antigravity, Codex, Claude Code için başlangıç dosyalarını ve hook ayarlarını kurar. Mevcut proje talimatlarını ve diğer hook'ları korur.

## Güncelleme ve kontrol

```sh
git pull --ff-only
python engineering-standards/install.py update "C:/Projeler/ornek-proje"
python engineering-standards/install.py verify "C:/Projeler/ornek-proje"
```

Kurulum yerel olarak değiştirilmiş standart dosyalarının üzerine yazmaz. Kontrol komutu dosya bütünlüğünü doğrular; ajanın ilkeleri gerçekten uyguladığını garanti etmez. Harness uyumluluğu ve bağlam izolasyonu henüz canlı ortamda test edilmedi.

## Hook'lar

Ana oturumda ilkeler, Codex ve Claude Code alt oturumlarında görev ajanı ilkeleri otomatik bağlama eklenir. Antigravity rol ayrımı oturum bilgisine dayanır; kesin izolasyon garantisi değildir. Stop hook'u belge bütünlüğünü ve varsa proje kabul kontrollerini denetler. Başarısızlıkta bir kez devam ister; iptal ve kaynak sınırlarına müdahale etmez.

Hook'ları harness içinde güvenilir proje olarak inceleyip etkinleştir. Ayarlar yerel Python ve proje yollarını kullanır; başka makineye taşındığında update çalıştır. Projeye özgü kabul kontrolleri otomatik çalıştırılacaksa yalnız güvenilir, kullanıcı tarafından onaylanmış komutları engineering/checks.json dosyasında tanımla. Hook komutları harness dışında yerel süreç olarak çalışır; gizli veri veya yetki genişletme içermemelidir. Örnek:

```json
{"checks":[{"name":"unit tests","argv":["python","-m","unittest","-q"]}]}
```

Dosyayı inceledikten sonra kullanıcı olarak `python engineering-standards/install.py update "C:/Projeler/ornek-proje" --approve-checks` çalıştır. Onaylanan içerik hash'i Stop hook komutuna sabitlenir; dosya değişirse yeniden onay gerekir. Ajan kendi başına onay vermemelidir. Bu, sandbox veya kötü niyetli dosya değişikliklerine karşı tam güvenlik sınırı değildir. Her kontrolün 10 saniye sınırı vardır. Başarılı süreç çıkışı dışında anlamsal kalite garantisi yoktur. Canlı harness davranışı henüz doğrulanmadı.

[Avenox kaynakları ve teknik kararlar](docs/hook-kaynaklari.md)

## Test

```sh
cd engineering-standards
python -m unittest -v
```
