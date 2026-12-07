# Hook teknik notları

Ortak hook motoru bağımsız olarak geliştirilmiştir. Harici runtime, hafıza motoru, transkript okuyucu, SQLite veya arka plan servisi kullanılmaz.

Resmi protokoller: [Antigravity](https://antigravity.google/docs/hooks/), [Codex](https://learn.chatgpt.com/docs/hooks), [Claude Code](https://code.claude.com/docs/en/hooks).

Kapsam: standart belge bütünlüğü, SessionStart, SubagentStart (Codex ve Claude), Stop ile açıkça tanımlanmış komutların sonuç kontrolü. Claude/Codex SessionStart compact olayında tekrar bağlam sağlayabilir; Antigravity compaction sonrası tekrar enjeksiyon, bağlam kalıtımının tamamen engellenmesi, takip dosyasının anlamsal yeterliliği ve güvenlik sandbox'ı bu sürümde uygulanmadı. Stop kontrolü bir kez devam ister; ikinci denemede zorla döngü oluşturmaz. Kullanıcı iptali veya hata nedeniyle duruşta devam istenmez. Hook dosyalarını kullanıcı güvenilir olarak etkinleştirmelidir. Komutlar yerel süreç yetkileriyle çalışır. Varsayılan olarak proje komutları çalıştırılmaz; kullanıcı --approve-checks ile içeriği onaylar, hash hook komutuna sabitlenir. Bu onay bir sandbox değildir. Bu mekanizma AI'nın muhakemesini veya genel kaliteyi garanti etmez.

Global kurulum varsayılan kullanıcı dizinlerine başlangıç bloklarını ve hook ayarlarını ekler. Ortak belgeler ve runtime ~/.engineering-standards/engineering altında saklanır. Kullanıcı veya proje düzeyinde aynı hook'ların çift kaydından kaçınılmalıdır. Özel yapılandırma dizinleri ve canlı harness uyumu ayrıca değerlendirilmelidir.
