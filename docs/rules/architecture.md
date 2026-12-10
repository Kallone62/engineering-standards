# Modülerlik, sadelik, işletim

<!-- excerpt: kod-muhendisligi-ilkeleri.md -->
### Modülerlik ve yeniden kullanılabilirlik

Amacımız, geliştirdiğimiz yazılım bileşenlerinin yalnızca mevcut projede değil, aynı işlevin gerektiği gelecekteki projelerde de kullanılabilmesidir. Bileşenlerin sorumlulukları ve arayüzleri açık, birbirlerine bağımlılıkları mümkün olduğunca düşük olmalıdır. Bileşenler mümkün olduğunca bağımsız geliştirilebilir, değiştirilebilir ve doğrulanabilir olmalıdır. Yeniden kullanılabilirlik uğruna gereksiz soyutlama ve mimari karmaşıklık oluşturulmamalıdır. Bu amaca ulaşmak için kullanılacak mimariyi AI belirler.

### İşletim maliyeti ve çalışma zamanı verimliliği

Yazılımın geliştirme maliyeti ve süresinin yanı sıra gerçek kullanımındaki hesaplama, bellek, ağ, depolama, model/API ve bakım maliyetlerini; yanıt ve işlem sürelerini ihtiyaca göre optimize et. Aynı işlev, kalite, güvenlik ve doğrulama koşullarında ilgili ölçümleri karşılaştır. Gereksiz tekrar, kaynak tüketimi ve gecikmeyi azalt; ölçülmemiş tasarrufu iddia etme. Küçük görevlerde orantısız ölçüm altyapısı kurma; anlamlı değişikliklerde uygun profil, benchmark veya gerçek çalışma verisini kullan. Maliyet, zaman ve kalite arasında bağlayıcı gereksinimleri etkileyen tercihleri kullanıcıya bırak.

### Kod bütünlüğü ve sadeliği

Amacımız, sistemde bulunan her kod parçasının geçerli ve gerekçelendirilebilir bir işleve sahip olmasıdır. İşlevsiz, kullanılmayan, gereksiz, geçerliliğini kaybetmiş veya aynı sorumluluğu gereksiz yere tekrarlayan kodların ve bağımlılıkların sistemde kalması istenmez. Sistem bu açıdan değerlendirilmeli ve gerekli işlevlerin korunduğu doğrulanmalıdır. Bunun nasıl sağlanacağını AI belirler.


<!-- end excerpt -->
