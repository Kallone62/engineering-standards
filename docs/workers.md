# İşçi hatları

`workers.py`, kendi başına anlaşılır tek bir kodlama görevini sıradaki açık ücretsiz modele yaptırır. Amaç, ortalama ve kolay işlerin ana ajanın kullanım sınırını tüketmemesidir. Kaynak: kullanıcının 21 Aralık 2026 kararları.

## İşin dağılımı

Dağılım projeye göre değil, görevin zorluğuna göredir. Bir görevi tek ajan yapar ve o ajanın tek işi o görevdir.

| İş | Yapan |
|---|---|
| Kullanıcıyı anlamak, anladığını yazıp ona onaylatmak | Claude Fable. Yalnız kullanıcıyla konuşur, görev bölmez |
| Projeyi görevlere bölmek, her görevin modelini seçmek | Ayrı orkestratör: normalde Opus ya da Astra, yalnız karmaşık projede Fable |
| Zor görev | Astra 6.3, Opus 5.5 |
| Ortalama ve ortalama altı görev | İşçi hatları; ayrıca Sol ve Sonnet |

- Model seçimi kullanıcıya sorulmaz.
- Görevin büyüklüğünü modelin kalitesine göre belirle. Listedeki modeller sağlamdır; aşırı küçük bölme.
- İşçiyle ulaşılmak istenen, önce çalışan üründür.
- Müşteri verisi veya gizli bilgi içeren projeyi kullanıcının açık izni olmadan işçi hattına verme. Ücretsiz sağlayıcılar içeriği kaydedebilir ve eğitimde kullanabilir.

## Hat sırası

Sıra `worker_lanes.json` dosyasındadır: önce NVIDIA ve OpenRouter, kapalıysa OpenCode Zen, sonra Antigravity. En az hakkı Zen verdiği için bol hatlar önce denenir.

- Hat 60 saniyede ilk adımı atmazsa, hata verirse veya çalışırken 5 dakika susarsa sıradakine geçilir.
- Kapalı çıkan hat 1 saat denenmez. Yeniden denendiğinde yine kapalıysa 2 saat denenmez. Süre dolunca hat gerçek bir görevle yeniden denenir; boş deneme isteği gönderilmez.
- İlerleyen hat, ne kadar sürerse sürsün kesilmez; işin toplam süre sınırı yoktur. İlerleme, çalışma kopyasında dosya değişmesidir, konuşma sayılmaz: 30 dakikadır (`idle_seconds`) hiçbir dosyayı değiştirmeyen hat olay üretse de kapatılır (`idle`), sıradakine geçilir ve o model aynı görevi yeniden almaz; hat başka görevlere açık kalır. Yalnız görevi veren bir bitiş zamanı koyduysa (Project Engine kalan sürenin yarısını verir) o an gelince kesilir ve başka hat denenmez. Bu durumda hat kapalı sayılmaz. Dinlenen başka hat varsa görev `waiting` olur ve `resume` onu, süresi dolan hat dahil, yeniden dener; yoksa `stuck` kalır ve `resume` onu açmaz. "Bitti" demiş ama henüz kapanmamış hattın işi bu sınırlarla atılmaz; o hat yalnız susma sınırıyla kesilir ve "bitti" demeyi yinelemesi bu süreyi uzatmaz, dosya değiştirmesi uzatır (görevi verenin süresi dolana kadar). Çalışma kopyası bir an okunamazsa hat kesilmez, kopyaya `idle_seconds` sonra yeniden bakılır. Denenecek model kalmazsa durum `stuck`, çıkış kodu 3 olur ve görev orkestratöre döner.
- Yarım kalan denemenin dosyaları atılır, sonraki hat temiz kopyayla başlar.
- Hiç hat açık değilse araç ilk hattın dinlenmesi bitene kadar kendisi bekler ve sürdürür; kimsenin devam demesi gerekmez. Beklemeden dönmesi `--no-wait` ile istenir: durum `waiting`, çıkış kodu 3 olur ve orkestratör görevi Sol veya Sonnet'e verebilir.
- NVIDIA ve OpenRouter hatları yereldeki FCC sunucusundan geçer. Sunucu kapalıysa araç onu penceresiz ve yalnız bu bilgisayardan erişilecek biçimde başlatır; açıksa ona dokunmaz. FCC başlatılamazsa sıradaki hatta geçilir.
- Listeye yalnız bilinen ücretsiz model kimlikleri eklenebilir. Ücretli kimlik reddedilir.

## Kullanım

Proje klasöründe, değişiklikler commit edilmişken:

```text
python <kurulum>/engineering/workers.py run --task-file gorev.md
python <kurulum>/engineering/workers.py status
python <kurulum>/engineering/workers.py resume
python <kurulum>/engineering/workers.py close <görev kimliği>
```

Görev dosyası proje klasöründe bir `.md` dosyası olmalıdır; başka dosya kabul edilmez, çünkü içeriği dış sağlayıcıya gider. Görev metninde amacı, ilgili dosyaları, değişmeyecekleri, kabul koşulunu ve bilinen bütün kullanım yollarını yaz. İşçi önceki sohbeti görmez ve komut çalıştıramaz. Uzun bağlamı proje dosyalarına koyup yolunu ver.

Komut uzun sürebilir. Orkestratör onu harness'ın arka plan görevi olarak başlatır, bitince sonucu alıp ilerler. Uzun süren bir iş veya kontrol için kullanıcıdan "devam et" yazması istenmez.

`resume`, bilgisayar kapandığı için yarım kalan ve hat bekleyen bütün görevleri sürdürür. Bilgisayar yeniden açıldığında orkestratör, kullanıcının "devam et" demesiyle bunu çağırır.

Project Engine kolay ve orta işleri bu hatlara kendisi yaptırır: [Project Engine](project-engine.md).

`worker_lanes.json` içindeki her hat isteğe bağlı bir `not` taşır. Araç bu kısa cümleyi yalnız o hatta giden görevin sonuna ekler.

## Denetim ve takılan görev

1. `review` durumu işin bittiğini değil, incelemeye hazır olduğunu gösterir. İşçinin raporu kanıt değildir.
2. Değişikliği işçinin dışında, işe farklı bir açıdan bakan ayrı bir oturum okur, testleri `worktree` klasöründe çalıştırır.
3. Kabul edilen değişikliği orkestratör projeye alır, sonra `close` ile geçici kopyayı kaldırır. `close` kopyadaki alınmamış değişikliği de siler.
4. Reddedilen görev önce orkestratöre döner. Görevi düzeltip `--skip <hat>` ile başka modele verir, zorsa Opus ya da Astra'ya yükseltir veya yeniden böler.
5. Kullanıcıya yalnız gerçekten onun karar vereceği ürün sorusu gider.

## Sınırlar

- İşçi ayrı bir Git çalışma kopyasında çalışır; yalnız commit edilmiş dosyaları görür.
- OpenCode hatlarında klasör dışı, komut ve gizli dosya engeli kullanıcının `~/.config/opencode/opencode.jsonc` dosyasından gelir. Araç bu dosyanın varlığını denetler.
- Antigravity'de gizli dosya ve komut yasağı her çalıştırmada verilir, klasör dışı erişim başsız kipte reddedilir. Antigravity sistemin geçici klasörünü çalışma alanı sayar; bu nedenle çalışma kopyaları orada tutulmaz.
- Denetleyici tek başına kapanır, model süreci açık kalırsa `resume` öncesinde o süreç kapatılmalıdır. Bilgisayar kapanmasında bu durum oluşmaz.
