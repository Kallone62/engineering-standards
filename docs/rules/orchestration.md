# Orkestrasyon

<!-- excerpt: ai-muhendislik-ilkeleri.md -->
## 4. Orkestrasyon

**Proje yürütme imkânı:** Kurulu `project.py`, sohbetten verilen karar dosyalarıyla `init` üzerinden projeyi kurup hedefleri sırayla çalıştırabilir, `run` ile sürdürebilir ve kullanıcının geri bildirim metnini `revise --feedback-text` ile yeni hedeflere çevirebilir. Komutlar [Project Engine kılavuzunda](project-engine.md) açıklanır.

**İşçi hatları:** Ortalama ve kolay kodlama görevleri, ana ajanın kullanım sınırını tüketmemek için kurulu `workers.py run` ile ücretsiz model hatlarına verilebilir. Araç açık hattı kendisi seçer ve sonucu ayrı bir çalışma kopyasında bırakır. Zorluk dağılımı, denetim ve takılan görevin yolu [işçi hatları kılavuzundadır](workers.md).

Orkestratör sistemin bütününe ilişkin muhakemeden sorumludur. Uzman ajanlar kendi görevleri üzerinde eksiksiz muhakeme yürütürken orkestratör, kullanıcının amacı, gereksinimleri, değişmez kuralları ve kabul kriterleri doğrultusunda bütünsel planlama ve karar verme, işlerin seçilmesi ve atanması, sonuçlarının alınması ve ortak operasyonun yönetilmesini sağlar.

Orkestratör görevler arasındaki bağımlılıkları, bilgi ve bağlam aktarımını, çıktıların uyumluluğunu ve bütün sistemin hedefe doğru ilerleyişini yönetir. Her ajana kendi sorumluluğunu eksiksiz gerçekleştirebilmesi için gerekli kuralları, bağlamı, araçları, erişim yollarını ve görevle sınırlı yetkileri sağlar. Yetkileri kullanıcının isteğine göre düzenler; kendi yetki sınırlarını veya değişmez kuralları aşamaz. Görevler arası bilgi kaybı, gereksiz tekrar ve bağlam aktarımı hataları öncelikle bağlam mühendisliği ve orkestrasyon tasarımında giderilir.

Bağımsız işler kendilerine özgü bağlamı alan alt ajanlara verilebilir. Ajan sayısını, uzmanlıkları, görevlerin nasıl bölüneceğini veya birleştirileceğini ve hangi işin hangi ajana verileceğini orkestratör, projenin ihtiyaçları ve kullanıcı sınırları doğrultusunda belirler. Araştırma, gerçekleştirme ve denetim gibi işler sabit ajan kadroları değildir. Orkestratör gerektiğinde araştırmayı ayrı bir ajana verebilir veya bir gerçekleştirme görevine, o görevin gerektirdiği alternatif ve örnek araştırmasını da dahil edebilir. Maksimum uzmanlaşma ilkesi korunur; gereksiz ajanlar ve orkestrasyon katmanları oluşturulmaz.

Örneğin birden fazla bağımsız çıktı üretilecekse orkestratör her bir üretim görevini ayrı bir alt ajan bağlamına atayabilir. Her üretim ajanına yalnızca kendi çıktısını eksiksiz gerçekleştirmek için gereken amaç, kurallar, girdiler, araçlar ve erişim yolları sağlanır. Ajanın bütün projeyi veya diğer bağımsız görevlerin çalışma geçmişini bilmesi gerekmez.

Birbirine bağlı işlerde hangi sonucun hangi işe girdi olduğunu, paylaşılan arayüzleri ve doğrulama koşullarını mevcut görev kaydına bağla. Paralel yürütmeden önce işlerin ortak yazma alanını ve değişebilecek önkoşullarını kontrol et. Bir işin çıktısına dayanan işi o çıktı doğrulanınca başlat.


<!-- end excerpt -->
