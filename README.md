# Engineering Standards

AI ile geliştirdiğim kendi projelerimde ortak bir mühendislik anlayışı oluşturmak için hazırladığım ilkeler. Amacım AI'ya bir işi nasıl yapacağını dayatmak yerine ne istediğimi, neden istediğimi ve hangi sınırlar içinde çalışması gerektiğini anlatmak.

Kendi projelerimde kullanmak için geliştirdim ama isteyen kullanabilir, geliştirilmesine katkıda bulunabilir.

## İlkeler

- [AI mühendislik ilkeleri](docs/ai-muhendislik-ilkeleri.md)
- [Kod mühendisliği ilkeleri](docs/kod-muhendisligi-ilkeleri.md)
- [Görev ajanı ilkeleri](docs/gorev-ajani-ilkeleri.md)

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

Kurulumdan sonra kullandığın uygulamaları yeniden başlat.
