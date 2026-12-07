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

Komut, ilkeleri proje klasörüne kopyalar ve ajan başlangıç dosyalarını düzenler. Mevcut proje talimatlarını silmez.

## Güncelleme ve kontrol

```sh
git pull --ff-only
python engineering-standards/install.py update "C:/Projeler/ornek-proje"
python engineering-standards/install.py verify "C:/Projeler/ornek-proje"
```

Kurulum yerel olarak değiştirilmiş standart dosyalarının üzerine yazmaz. Kontrol komutu dosya bütünlüğünü doğrular; ajanın ilkeleri gerçekten uyguladığını garanti etmez. Harness uyumluluğu ve bağlam izolasyonu henüz canlı ortamda test edilmedi.

## Test

```sh
cd engineering-standards
python -m unittest -v
```
