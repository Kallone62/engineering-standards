# Ürün sorusu örneği

Sorunun içeriğini ve dosyanın yerini projeye göre seç. Project Engine'in okuduğu
kayıtta, her seçeneğin kullanıcıya yansıyan sonucunu yaz. Bir işin beklemesi
gerekiyorsa yalnız ilgili kimlikleri belirt. Cevaplanan kararı gerekiyorsa bir
karar veya geri bildirim belgesine işleyip revizyon oluştur.

```json
[
  {
    "id": "Özetin yeri",
    "hedefler": ["Ürün özeti"],
    "engelleyici": true,
    "secenekler": {
      "Başlangıç": "Özet, ürün açıldığında kendiliğinden görünür.",
      "Menü": "Özet, kullanıcı menüden açtığında görünür."
    },
    "yanit": null
  }
]
```

Örnek yanıtta `null` yerine seçilen anahtarı yaz. Boş soru listesi `[]` olabilir.
