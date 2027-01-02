<!-- ICM adaptation: assets/templates/stage-CONTEXT.md, see project-icm-license.txt. -->
# Düzeltme $finding

## Tek İş

Bulgu sicilindeki $finding kusurunu gider.

## Girdiler

- Atıf: `$spec`
- Atıf: `$findings`

## Yükleme

Do NOT load: ilgisiz spec'lerin kaynakları.

## Süreç

1. İlk olarak kusuru yeniden üreten testi çalıştır ve başarısızlığın kusurdan geldiğini kaydet.
2. İlgili spec'in yetki alanında düzelt, aynı testi tekrar çalıştır ve sonucu kaydet.

## Sahip Olunan Dosyalar

- `$evidence`$mended

## Bağlı Kararlar

- Yok.

## Kabul Ölçütleri

Yeniden üretim testi eski davranışta kırmızı ve düzeltmeden sonra yeşil. İlgili spec'in ürün davranışı korunur.

## Kontrol

İki çalıştırmanın kanıtını bağımsız inceleyiciye göster ve onaylı teknik kontrolleri çalıştır.
