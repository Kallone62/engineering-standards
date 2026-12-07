# Hook kaynakları

Avenox Beyin, MIT, [incelenen sürüm c5f22e1](https://github.com/avenoxai/avenoxbeyin/tree/c5f22e1c295c20a3b526c692c8fe8fc0acfd8a68).

- render_antigravity_hooks.py ve render_codex_hooks.py: mevcut JSON ayarlarını koruyarak yönetilen hook kayıtları, platforma göre komut oluşturma.
- beyin_v3_hook.py: harness'a göre bağlam çıktısı, Antigravity oturum sinyalleri, Stop devam kararları ve tek devam sınırı.
- docs/v3/LIVE-CLIENTS.md: kurulum doğrulaması ve gerçek istemci kabulü ayrı; Codex Desktop otomatik enjeksiyon paritesi doğrulanmamış.

Bu ilk sürümde Avenox'un tasarım desenleri bağımsız olarak yeniden gerçekleştirildi; hafıza motoru, transkript okuma, SQLite, arka plan işlemi veya dış kaynak kod dosyası taşınmadı. Kaynaklar: [Antigravity](https://antigravity.google/docs/hooks/), [Codex](https://learn.chatgpt.com/docs/hooks), [Claude Code](https://code.claude.com/docs/en/hooks).

Kapsam: standart belge bütünlüğü, SessionStart, SubagentStart (Codex ve Claude), Stop ile açıkça tanımlanmış komutların sonuç kontrolü. Claude/Codex SessionStart compact olayında tekrar bağlam sağlayabilir; Antigravity compaction sonrası tekrar enjeksiyon, bağlam kalıtımının tamamen engellenmesi, takip dosyasının anlamsal yeterliliği ve güvenlik sandbox'ı bu sürümde uygulanmadı. Stop kontrolü bir kez devam ister; ikinci denemede zorla döngü oluşturmaz. Kullanıcı iptali veya hata nedeniyle duruşta devam istenmez. Hook dosyalarını kullanıcı güvenilir olarak etkinleştirmelidir. Komutlar yerel süreç yetkileriyle çalışır. Varsayılan olarak proje komutları çalıştırılmaz; kullanıcı `--approve-checks` ile içeriği onaylar, hash hook komutuna sabitlenir. Bu onay bir sandbox değildir; kullanıcı hook ayarlarını ve çalıştırılacak kodu güvenilir tutmalıdır. Bu mekanizma AI'nın muhakemesini veya genel kaliteyi garanti etmez.
