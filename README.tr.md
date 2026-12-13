<div align="center">

<img src="assets/app_icon.png" alt="Study Media Player simgesi: altın bir dalda tek gözlüklü bir baykuş" width="128">

# Study Media Player

### Kayıtlı derslerden öğrenmek için ücretsiz bir video ve ses oynatıcı

[English](README.md) · **Türkçe**

[![Lisans: GPL v3](https://img.shields.io/badge/License-GPLv3-red.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Windows · macOS · Linux](https://img.shields.io/badge/runs%20on-Windows%20·%20macOS%20·%20Linux-lightgrey.svg)](#-kurulum-ve-başlatma)
[![Motor: VLC](https://img.shields.io/badge/engine-VLC-orange.svg)](https://www.videolan.org/vlc/libvlc.html)

![Ders listesi ve not paneliyle oynatıcı](docs/screenshots/tr/player.png)

</div>

## Nedir?

Bilgisayarınızda videolarla dolu klasörler var: ders kayıtları, eğitim videoları,
belgeseller, filmler, podcast'ler, hatta yıllar önce çektiğiniz kendi videolarınız. Sıradan
bir video oynatıcı tek bir dosyayı oynatır ve unutur. **Study Media Player bir klasörü baştan
sona takip edebileceğiniz bir kursa dönüştürür:**

- **her derste nerede kaldığınızı** hatırlar ve kursun ne kadarını bitirdiğinizi gösterir;
- videonun **tam o anına bağlı notlar** yazarsınız (nota tıklayınca o ana dönersiniz);
- tek bir tuş (`Alt+S`) ekrandaki **slaytı notlarınıza yakalar**, üzerine çizebilirsiniz;
- her kurs için **defterler** tutarsınız ve her şeyi **dışa aktarırsınız**: kelime işlemciniz için
  bir belge, not uygulamanız için notlar, bilgi kartları, Markdown ya da bir web sayfası.

**Çevrim dışı** çalışır: hesap yok, reklam yok, istatistik yok, hiçbir şey bir yere gönderilmez.
Ücretsiz ve açık kaynaklı bir yazılımdır; **Windows, macOS ve Linux**'ta çalışır. Oynatıcı
**Türkçe ve İngilizce** kullanılabilir.

<p align="center">
  <img src="docs/screenshots/tr/note_demo.gif" alt="Bir not yazılıyor: Alt+S slaytı yakalar, not yazılır, Ctrl+Enter onu dersin o anına kaydeder" width="100%"><br>
  <em>Slaytı yakalayın, notu yazın, dersin bu anına kaydedin</em>
</p>

---

**İçindekiler:** [Özellikler](#-özellikler) ·
[Neden sıradan bir oynatıcı değil?](#-neden-sıradan-bir-video-oynatıcı-yetmez) ·
[Kurulum ve başlatma](#-kurulum-ve-başlatma) (
[Windows](#windows-10-ve-11) ·
[Mac](#macos) ·
[Linux](#linux) ) ·
[Başlarken](#-başlarken) ·
[Sorular](#-sorular-ve-yanıtlar) ·
[Verileriniz ve yedekler](#-verileriniz-nerede-tutulur-nasıl-yedeklenir) ·
[Klavye kısayolları](#-klavye-kısayolları) ·
[Güncelleme ya da kaldırma](#-güncelleme-ya-da-kaldırma) ·
[Sorun mu var?](#-bir-şey-çalışmazsa) ·
[Geliştiriciler için](#-geliştiriciler-için) ·
[Lisans](#-lisans)

---

## ✨ Özellikler

**İzleyin**
- **Klasörlerden kurslar.** Bir klasörü bir kez içe aktarın; yeni dosyalar *Eşitle* ile eklenir.
  Her ders ilerlemesini, küçük bir resmini ve kaç notu olduğunu gösterir.
- **Kaldığınız yerden devam edin.** Oynatıcı açıldığında son dersiniz, bıraktığınız yerde
  duraklatılmış olarak hazırdır (bitirdiyseniz bir sonraki ders). `Boşluk`'a basın.
- **0.25× ile 4× arası hız**, sesi "sincap sesi"ne dönüştürmeden: her çeyrek adım için tek
  tıklama, ince ayar çubuğu ve izlerken hızı değiştiren tuşlar. Hız, siz değiştirene kadar kalır.
- **Altyazılar sizin elinizde**: videonun içindekiler ya da yanındakiler veya eklediğiniz herhangi
  bir altyazı dosyası; `V` ile kapatın ya da dili değiştirin, sesle uyuşmadıklarında `Z` / `X` ile
  erkene ya da geçe alın, eski dosyaların karakterlerini seçin (Türkçe, Kiril, …). Her ders kendi
  dosyasını ve zamanlamasını tutar.
- **Her ekranda net görüntü**, ölçeklenmiş dizüstü ekranları da dahil. Medya tuşları ve Bluetooth
  kulaklık düğmeleri çalışır, oynatıcı arka plandayken de (Windows ve Linux).

**Not alın**
- **Zaman damgalı notlar**: o ana dönmek için notun zamanına tıklayın. `Alt+S` o anki kareyi slayt
  olarak yakalar; bir notta birden çok slayt olabilir.
- **Defterler**: her kurs için istediğiniz kadar, yapıştırılmış ya da sürüklenmiş görsellerle.
  `1`–`9` tuşları videonun üzerinde küçük bir çubuk açar ve dersi durdurmadan 1–9 numaralı deftere
  bir satır ekler.
- **Not Merkezi** (`W`): dersin ya da tüm kursun bütün notları, arama, slaytlar ve defterler yan
  yana.
- **Slaytların üzerine çizim**: çizgiler, seviyeler, oklar, bölgeler, kutular ve metin (grafik
  ağırlıklı dersler için yapıldı, her slayt için işe yarar).
- **Dışa aktarma**: kelime işlemciler için bir kurs belgesi (`.odt`, standart OpenDocument
  biçimi, gerçek başlıklar ve asıl görsellerle); notları dosya olarak tutan not uygulamaları için
  vurgu kutulu ve wiki bağlantılı Markdown; bir not uygulamasına yapıştırmak için kopyalanan
  notlar; bilgi kartı programları için bilgi kartları (`.tsv`); düz Markdown, yazdırılabilir HTML
  ve JSON.

**Güvende tutun**
- Oynatıcı her açıldığında **otomatik yedek**, her riskli işlemden önce bir güvenlik yedeği ve
  isteğe bağlı **USB bellekte ya da bir bulut klasöründe ikinci kopya**.
- **Çalışma verilerinizin nerede tutulacağını siz seçersiniz** (ya da önerilen standart yerde
  bırakırsınız) ve sonradan tek düğmeyle taşıyabilirsiniz. Ayrıntılar:
  [Verileriniz](#-verileriniz-nerede-tutulur-nasıl-yedeklenir).
- **Türkçe ve İngilizce**: oynatıcı bilgisayarınızın dilini izler; **⚙️ Ayarlar → 🌐 Dil**
  ile değiştirebilirsiniz.

<p align="center">
  <img src="docs/screenshots/tr/notes_hub.png" alt="Not Merkezi: kurs akışı ve defterler" width="85%"><br>
  <em>Not Merkezi: kurs akışı ve defterler</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/tr/course_grid.png" alt="İlerlemeyle birlikte kurs ızgarası" width="85%"><br>
  <em>İlerlemeyle birlikte kurs ızgarası</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/tr/slide_studio.png" alt="Yakalanan bir slaytın üzerine çizim: bir kutu, bir ok, bir seviye ve etiketler" width="85%"><br>
  <em>Yakalanan bir slaytın üzerine çizim: bir kutu, bir ok, bir seviye ve etiketler</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/tr/speed_panel.png" alt="Hız paneli" width="240"><br>
  <em>Hız paneli</em>
</p>
<br>
<p align="center"><sub>Ekran görüntüleri uydurma bir örnek kursu gösteriyor.</sub></p>

---

## 🤔 Neden sıradan bir video oynatıcı yetmez?

Sıradan bir oynatıcı bir dosyayı izlemek için yapılmıştır. Study Media Player dosyalarınızı aynı
iyilikte oynatır – VLC motorunu kullanır, bu yüzden MP4, MKV, MP3 ve diğerlerini açar – ve
bunların çoğunu baştan sona *çalışmak* için gerekenleri ekler:

- **Kurslar ve ilerleme.** Her ders kendi yerini ve ilerlemesini tutar, kurs ne kadarını
  bitirdiğinizi gösterir ve oynatıcı kaldığınız yerden açılır.
- **Tam o ana ait notlar**, ekrandaki slaytla birlikte; böylece her not dersin ilgili noktasına
  geri götürür.
- **Defterler ve dışa aktarma.** Notlarınız oynatıcıdan bir belge, bilgi kartları ya da not
  uygulamanız için notlar olarak çıkar.
- **Kaydolacak bir şey yok.** Çevrim dışı çalışır ve notlarınız bilgisayarınızda kalır.

Yine de iyi bir günlük oynatıcıdır: herhangi bir video ya da ses dosyasını onunla açın
(*Birlikte aç* ya da dosyayı pencereye sürükleyin); o klasördeki diğer dosyalar ardından
sıralanır. Her birinde nerede kaldığınızı hatırlar.

---

## 🚀 Kurulum ve başlatma

Oynatıcıyı indirin, açın ve başlatın – sisteminize göre adımlar aşağıda. İlk açılış oynatıcının
gerektirdiklerini kurar (yaklaşık 150 MB, bir kez, sorduktan sonra); sonraki açılışlar hızlıdır.

Oynatıcı ayrıca **[VLC](https://www.videolan.org/vlc/)** ve
**[Python](https://www.python.org/downloads/)** kullanır, ikisi de ücretsizdir. Bilgisayarınızda
henüz yoksa ilk açılış bunu söyler ve indirme sayfasını açar.

**Windows 10 / 11** (64 bit), **macOS 14 veya daha yenisi** ve **Linux**'ta çalışır. Bir şey
çalışmıyor mu? [Sorun mu var?](#-bir-şey-çalışmazsa) bölümüne bakın ya da bu sayfada bir *Issue*
açın.

Başlatma dosyalarının soruları İngilizcedir; her soru aşağıda Türkçe açıklamasıyla yer alıyor.
Oynatıcının kendisi bilgisayarınız Türkçeyse Türkçe açılır.

### Windows 10 ve 11

**1. İndirin.** Bu sayfanın üstündeki yeşil **`<> Code`** düğmesine, sonra **Download ZIP**'e
tıklayın. *İndirilenler* klasörünü açın, ZIP dosyasına sağ tıklayın, **Tümünü Ayıkla…**'yı seçin
ve **Ayıkla**'ya tıklayın. Klasörü istediğiniz yere taşıyabilirsiniz (örneğin *Belgeler*'e).

**2. Başlatın.** Klasörü açın ve **`start-windows.bat`** dosyasına çift tıklayın (*start-windows*
olarak görünebilir).
- Windows uyarırsa – mavi bir *"Windows bilgisayarınızı korudu"* penceresi (**Ek bilgi**'ye, sonra
  **Yine de çalıştır**'a tıklayın) ya da bir *"Güvenlik Uyarısı"* (**Çalıştır**'a tıklayın) – bu,
  büyük bir şirketten gelmeyen internet programları için normaldir.
- Siyah bir pencere açılır ve birkaç soru sorar. Tek tuşla yanıtlayın: evet için **Y**, hayır için
  **N**.
- Python ya da VLC henüz kurulu değilse bunu söyler ve indirme sayfasını açmayı önerir. Kurun
  (normal ayarlar uygundur), sonra `start-windows.bat` dosyasına yeniden çift tıklayın.
- *"Download and set them up now?"* (Şimdi indirilip kurulsun mu?) – **Y**'ye basın ve ilk seferde
  birkaç dakika bekleyin.
- *"Add Study Media Player to the Start menu, the desktop and Open with?"* (Başlat menüsüne,
  masaüstüne ve Birlikte aç listesine eklensin mi?) – **Y**'ye basın: o zaman oynatıcıyı diğer
  programlar gibi başlatırsınız. (Bu yalnızca kendi Windows hesabınızı değiştirir.)
- Oynatıcı çalışma kitaplığınızın nerede tutulacağını sorar. Önerilen seçim neredeyse herkes için
  doğrudur: **Başla**'ya tıklayın.

**Sonraki seferler:** masaüstündeki baykuşa çift tıklayın ya da Başlat menüsüne *Study Media
Player* yazın (görev çubuğunda tutmak için oradan sağ tıklayın → **Görev çubuğuna sabitle**).
Kısayollar yoksa `start-windows.bat` dosyasına yeniden çift tıklayın.

**Videoları onunla açın:** bir videoya sağ tıklayın → **Birlikte aç** → **Study Media Player**. O
türdeki her video için kullanmak isterseniz: **Birlikte aç** → **Başka bir uygulama seçin** →
**Study Media Player** → **Her zaman**, ya da oynatıcıda: **Ayarlar** → *Başlat Menüsü, Masaüstü
ve Birlikte Aç* → **Varsayılan Oynatıcı Yap…**. Bir ders klasörü: sağ tıklayın → **Study Media
Player'da aç** (Windows 11'de **Daha fazla seçenek göster** altında). Kısayollar ve *Birlikte aç*,
**Ayarlar**'ın o bölümünden istediğiniz zaman açılıp kapatılabilir.

**Taşıma ya da kaldırma:** oynatıcının klasörünü taşıdıktan sonra yeni yerinden bir kez
`start-windows.bat` ile başlatın; kısayollar onu izler. Oynatıcıyı kaldırmak için önce Windows
**Ayarlar** → **Uygulamalar** → **Yüklü uygulamalar** → **Study Media Player** → **Kaldır**'a gidin
(kısayolları ve *Birlikte aç*'ı kaldırır, çalışma kitaplığınızı asla), sonra klasörü silin.

### macOS

**1. İndirin.** Bu sayfanın üstündeki yeşil **`<> Code`** düğmesine, sonra **Download ZIP**'e
tıklayın. *İndirilenler*'de ZIP dosyasına çift tıklayarak açın. Klasörü istediğiniz yere taşıyın
(örneğin *Belgeler*'e).

**2. Başlatın.** Klasörü açın ve **`start-macos.command`** dosyasına çift tıklayın.
- macOS *"“start-macos.command” açılmadı – Apple doğrulayamadı…"* diyebilir (kayıtlı bir
  geliştiriciden gelmeyen her internet dosyası için bunu söyler). **Bitti**'ye tıklayın,
  **Sistem Ayarları → Gizlilik ve Güvenlik**'i açın, `start-macos.command` ile ilgili iletiye kadar
  aşağı kaydırın ve **Yine de Aç**'a tıklayıp onaylayın. (macOS 14'te: dosyaya sağ tıklayın →
  **Aç** → **Aç**.)
- Python ya da VLC henüz kurulu değilse Terminal penceresi bunu söyler ve indirme sayfasını açmayı
  önerir. Kurun (VLC: **Uygulamalar** klasörüne sürükleyin, oradan bir kez açıp onaylayın), sonra
  `start-macos.command` dosyasına yeniden çift tıklayın.
- *"Download and set them up now?"* (Şimdi indirilip kurulsun mu?) – evet için **Enter**'a basın.
  Oynatıcı açılana kadar bekleyin (ilk seferde birkaç dakika). Sonra Terminal penceresini
  kapatabilirsiniz.
- *"Add Study Media Player to your Applications folder?"* (Uygulamalar klasörünüze eklensin mi?) –
  evet için **Enter**'a basın. Bir Finder penceresi baykuşlu uygulamayı gösterir: Dock'ta kalması
  için onu Dock'a sürükleyin.
- Oynatıcı çalışma kitaplığınızın nerede tutulacağını sorar. Önerilen seçim neredeyse herkes için
  doğrudur: **Başla**'ya tıklayın.

macOS dosyayı reddetmeye devam ederse onu Terminal'den başlatın: **Terminal**'i açın
(`⌘ Space`'e basın, *Terminal* yazın, Enter'a basın), `bash ` yazın (ardından bir boşluk),
`start-macos.command` dosyasını klasörden Terminal penceresine sürükleyin ve Enter'a basın.

**Sonraki seferler:** Dock'taki baykuşa tıklayın ya da *Study Media Player*'ı Spotlight
(`⌘ Space`) ile veya Launchpad'de bulun. macOS, Study Media Player'ın bir klasöre (Belgeler,
İndirilenler) erişip erişemeyeceğini sorarsa **İzin Ver**'e tıklayın: videolarınızı ve kendi
klasörünü okuması gerekir.

**Videoları onunla açın:** Finder'da bir videoya sağ tıklayın → **Birlikte Aç** → **Study Media
Player**. Bütün bir kursu açmak için klasörünü Dock'taki baykuşun üzerine bırakın. Bir türdeki her
video için kullanmak isterseniz: bir video seçin → **Dosya** → **Bilgi Al** → *Birlikte aç* →
Study Media Player → **Tümünü Değiştir…**. Uygulama oynatıcıdan açılıp kapatılabilir:
**Ayarlar** → *Uygulamalar Klasörü, Dock ve Birlikte Aç*. Oynatıcının klasörünü taşırsanız yeni
yerindeki `start-macos.command` dosyasına bir kez çift tıklayın; uygulama onu izler. Oynatıcıyı
kaldırmak için o ayarın işaretini kaldırın, sonra klasörü silin (çalışma kitaplığınız olduğu yerde
kalır).

### Linux

**Ubuntu 24.04 veya daha yenisi, Debian 13, Linux Mint 22** ve `apt` kullanan diğer sistemler:

1. Oynatıcıyı indirin: bu sayfanın üstündeki yeşil **`<> Code`** düğmesine, sonra **Download
   ZIP**'e tıklayın. *İndirilenler*'de ZIP dosyasına sağ tıklayın → **Buraya Çıkar**.
2. Çıkarılan klasörü açın, içinde boş bir yere sağ tıklayın → **Terminalde Aç**, `./start-linux.sh`
   yazın ve Enter'a basın.
3. Eksik paketleri (VLC, Python için Qt araç takımı, ffmpeg, …) listeler ve *"Install them now?"*
   (Şimdi kurulsun mu?) diye sorar. Evet için `y` yazıp Enter'a basın, sonra parolanızı girin
   (yazarken hiçbir şey görünmez – bu normaldir). Kurulum bitince oynatıcı açılır.
4. Oynatıcı çalışma kitaplığınızın nerede tutulacağını sorar. Önerilen seçim neredeyse herkes için
   doğrudur: **Başla**'ya tıklayın.

Oynatıcıyı uygulama menüsüne, dock'a ve video dosyaları için *Birlikte Aç*'a eklemek için aynı
klasörde bir kez şunu çalıştırın: `tools/install_desktop_entry.sh`. Bundan sonra onu diğer
uygulamalar gibi başlatın (Super tuşuna basın ve *Study* yazın).

Her şeyi kendiniz yazmayı tercih ederseniz:

```bash
sudo apt install vlc python3-vlc python3-pyqt6 qt6-wayland ffmpeg libxcb-cursor0
git clone <yeşil Code düğmesinin altında gösterilen adres>
cd <oluşturduğu klasör>
./start-linux.sh                      # ya da: ./start-linux.sh ~/Videolar/Kursum
tools/install_desktop_entry.sh        # isteğe bağlı: uygulama menüsü, dock, "Birlikte Aç"
```

**Fedora, Arch, openSUSE ve diğerleri:** VLC'yi paket yöneticinizle kurun (Fedora:
`sudo dnf install vlc`, Arch: `sudo pacman -S vlc`, openSUSE: `sudo zypper install vlc`), sonra
`./start-linux.sh` çalıştırın: Python parçalarını oynatıcının klasöründeki özel bir `.venv`
klasörüne koyar (sorduktan sonra).

---

## 👣 Başlarken

1. **Bir kurs ekleyin.** **📁 Klasör İçe Aktar**'a (sağda) tıklayın ve dersleri içeren klasörü
   seçin. Klasör, adını taşıyan bir kurs olur; dersleri ad sırasıyla listelenir (*Ders 2*,
   *Ders 10*'dan önce). Klasörü oynatıcı penceresine de sürükleyebilirsiniz. Her yeni klasör ayrı
   bir kurs olur; kurslar arasında sol üstteki listeyle geçin.
2. **İzleyin.** Bir derse çift tıklayın. `Boşluk` duraklatır, `J`/`L` 10 saniye geri/ileri atlar,
   `F` tam ekrandır, `Esc` tam ekrandan çıkar. Denetimlerdeki hız düğmesi (`1×`) hızı değiştirir.
3. **Not yazın.** Not panelini açmak için `N`'ye basın (ya da **📝 Notlar (N)**'ye tıklayın).
   Kutuya yazın ve `Ctrl+Enter`'a basın: not, dersin yazmaya başladığınız anına kaydedilir
   (şu anki anı almak için kutunun üstündeki zamana tıklayın). Sonradan o ana dönmek için
   nottaki zamana tıklayın.
4. **Slayt yakalayın.** Ders saklamak istediğiniz slaytı gösterirken `Alt+S`'ye basın. Bir nota
   eklenir; **✏️ Çiz & İşaretle** üzerine işaret koymanızı sağlar.
5. **Defter tutun.** Not panelinde daha uzun kurs notları için **📌 Defter**'i açın. Ya da
   izlerken videodan çıkmadan 1…9 numaralı deftere kısa bir satır eklemek için `1`…`9`'a basın.
6. **Her şeye birden bakın.** **📝 Not Merkezi** (`W`) kursun tüm notlarını, slaytlarını ve
   defterlerini gösterir; **⊞ Izgara** (`G`) her dersi ilerlemesiyle gösterir.
7. **Dışa aktarın.** Not panelindeki **🔮 Dışa Aktar ▾**, kelime işlemciler için belge, not
   uygulamaları için notlar, bilgi kartları ve daha fazlasını oluşturur.

Tüm klavye kısayolları için oynatıcıda **`F1`**'e basın; bir ders bittiğinde ne olacağı, atlama
adımı, yedekleriniz ve dil gibi seçenekler için **⚙️ Ayarlar**'a bakın.

> [!TIP]
> **Notlarınızın ikinci bir kopyasını tutun.** **⚙️ Ayarlar → Veri Güvenliği**'nde *İkinci kopya*
> altındaki **📂 Klasör Seç...** düğmesine tıklayıp bir USB bellek ya da bulutla eşitlenen bir
> klasör seçin. Oynatıcı notlarınızı, ilerlemenizi ve slaytlarınızı oraya **her gün ya da her
> hafta** kendiliğinden kopyalar; bilgisayarınızın diski bozulsa bile güvende kalırlar.

---

## ❓ Sorular ve yanıtlar

**Onu günlük video ve ses oynatıcım olarak kullanabilir miyim?**
Evet. Bir dosyayı onunla açın (*Birlikte aç* ya da pencereye sürükleyin): hemen oynar, o
klasördeki diğer dosyalar ardından listelenir ve her birinde nerede kaldığınızı hatırlar.

**Hangi dosyaları oynatır?**
Video: MP4, MKV, AVI, WebM, MOV, FLV, WMV, M4V, TS / MTS / M2TS, MPG / MPEG, 3GP, OGV, VOB.
Ses: MP3, M4A, AAC, FLAC, WAV, OGG, Opus, WMA. Bunları VLC motoruyla oynatır. Bilgisayarınızdaki,
harici bir sürücüdeki ya da bir ağ klasöründeki dosyaları oynatır; web sitelerinden akış yapmaz.

**Bir videonun tam bir anında nasıl not yazarım?**
`N`'ye basın, notu yazın ve `Ctrl+Enter`'a basın: yazmaya başladığınız ana kaydedilir. Sonradan
geri dönmek için o zamana tıklayın. `Alt+S` ekrandaki slaytı ekler.

**Bir dersi ses tuhaflaşmadan hızlandırabilir miyim?**
Evet, 0.25×'ten 4×'e kadar; ses normal tonunu korur. `1×` düğmesine tıklayın ya da izlerken
`]` / `[` kullanın.

**Altyazılar çok erken ya da çok geç geliyor. Düzeltebilir miyim?**
Evet. Sesle uyuşana kadar daha geç göstermek için `X`'e, daha erken göstermek için `Z`'ye basın
(her basış 0,1 sn, `Shift` ile 1 sn); ders bu zamanlamayı korur. **CC** düğmesi (ya da
**▶ Oynatma → 💬 Altyazılar**) altyazı parçalarını listeler, her yerden bir altyazı dosyası ekler
(ve yeniden kaldırır), eski dosyalarda yanlış çıkan harfleri düzeltir (**Karakterler**).
Sonundaki **Tüm Altyazı Ayarlarını Sıfırla…** her şeyi başlangıçtaki hâline döndürür.

**Notlarımı bilgi kartlarına ya da not uygulamam için notlara dönüştürebilir miyim?**
Evet: not panelindeki **🔮 Dışa Aktar ▾**. Bilgi kartları, bilgi kartı programlarının içe
aktarabileceği sekmeyle ayrılmış bir dosya olarak gelir: her not, önünde ders, zaman ve slayt,
arkasında notunuz olan bir kart olur. Notları bir klasörde Markdown dosyaları olarak tutan not
uygulamaları için bir dersin notları tek bir Markdown dosyası olur; her not kendi zamanının
altında, wiki bağlantılarıyla. Aynı menü notları herhangi bir not uygulamasına yapıştırmak için
kopyalar; düz Markdown, kelime işlemciler için bir kurs belgesi (`.odt`) ve bir web sayfası da
oluşturur.

**İnternet ya da hesap gerekiyor mu?**
Hiçbir zaman hesap gerekmez. Yalnızca ilk açılış gereken parçaları indirir (sorduktan sonra);
ondan sonra internetsiz çalışır ve hiçbir şey bir yere gönderilmez.

**Gerçekten ücretsiz mi?**
Evet. GNU GPL v3 lisanslı açık kaynaklı bir yazılımdır: reklam yok, ücretli sürüm yok, hesap yok.

**Oynatıcının dilini nasıl değiştiririm?**
**⚙️ Ayarlar → 🌐 Dil**: Otomatik (bilgisayarınızın dili), English ya da Türkçe. Değişiklik
oynatıcı yeniden başladığında geçerli olur; oynatıcı yeniden başlatmayı önerir.

**Notlarım nerede ve onları başka bir bilgisayara götürebilir miyim?**
Kitaplık klasörünüzde ([Verileriniz](#-verileriniz-nerede-tutulur-nasıl-yedeklenir)). O klasörü
diğer bilgisayara kopyalayın ve ilk açılışta onu seçin (ya da **⚙️ Ayarlar → Kitaplık
Klasörü**'nde). Dersler orada başka bir yerdeyse **⚙️ Yönet → 📍 Klasörü Yeniden Bağla…** kursu
onlara yönlendirir.

---

## 🔒 Verileriniz: nerede tutulur, nasıl yedeklenir

Oynatıcının sizin için tuttuğu her şey – kurslar, ilerleme, notlar, defterler, slayt görselleri
ve otomatik yedekler – **tek bir klasördedir, *kitaplık klasörünüz***. **Video dosyalarınız bunun
içinde değildir**: oldukları yerde kalırlar, oynatıcı yalnızca nerede olduklarını hatırlar.

**Standart yer (önerilen).** Siz başkasını seçmedikçe kitaplık klasörü, sisteminizin bir
uygulamanın kendi verileri için ayırdığı yerdir. Kullanıcı hesabınıza aittir (Linux ve macOS'ta
bilgisayarın diğer kullanıcıları onu açamaz), belgelerinize karışmaz ve oynatıcı onu kendiliğinden
yeniden bulur:

| Sistem | Standart kitaplık klasörü |
| :--- | :--- |
| Windows | `C:\Users\<siz>\AppData\Roaming\StudyMediaPlayer` |
| macOS | `/Users/<siz>/Library/Application Support/StudyMediaPlayer` |
| Linux | `/home/<siz>/.local/share/StudyMediaPlayer` |

Bu klasörler sistem tarafından gizlenir. Sizinkini görmek için **⚙️ Ayarlar → Kitaplık Klasörü →
📂 Klasörü Aç**'ı kullanın (ya da **Yardım → Hakkında → Kitaplık klasörünü aç**).

**Başka bir klasör seçmek.** İlk açılışta oynatıcı kitaplığın nerede tutulacağını sorar: standart
yer ya da **sizin seçeceğiniz bir klasör** – örneğin *Belgeler*'de ya da daha çok yeri olan ikinci
bir diskte. Seçtiğiniz klasörde zaten bir kitaplık varsa (örneğin başka bir bilgisayardan
kopyaladığınız), oynatıcı onu açar. İstediğiniz zaman fikrinizi değiştirebilirsiniz:
**⚙️ Ayarlar → Kitaplık Klasörü → 🔀 Klasörü Değiştir…** şunları önerir:

- **kitaplığınızı yeni klasöre taşımak** – yeniden başlatmadan sonra her dosya kopyalanır ve bayt
  bayt denetlenir, sonra oynatıcı yeni klasörü kullanır. Eski klasör, siz silene kadar yedek kopya
  olarak kalır (*old library copy* ve tarih adıyla);
- seçtiğiniz klasörde zaten bulunan **bir kitaplığı açmak**; ya da
- orada **yeni, boş bir kitaplık başlatmak** (şu anki kitaplığınız olduğu yerde kalır ve aynı
  yoldan ona geri dönebilirsiniz).

Başka yerler hakkında bilmekte yarar var:
- **USB bellek ya da harici disk:** çalışır, ama oynatıcı açılırken sürücü takılı olmalıdır.
  Takılı değilse oynatıcı onu takmanızı ister (sessizce boş bir kitaplık başlatmaz).
- **Bir bulut depolama hizmetinin eşitlediği klasörler:** kitaplığın kendisi için tercih
  etmeyin. Kitaplık, oynatıcı çalışırken açık duran bir veritabanıdır; o sırada dosyalarını
  değiştiren bir eşitleme hizmeti – ya da aynı anda onu açan ikinci bir bilgisayar – ona zarar
  verebilir. Bulutta bir kopya için aşağıdaki *ikinci kopya*'yı bulut klasörünüzle kullanın.
- **Ağ sürücüleri:** aynı nedenle önerilmez (veritabanı ağ üzerinden dosyalarını güvenilir
  biçimde kilitleyemez).

Kitaplık klasörünün içinde: `data/` (veritabanı `study_player.db`, `snapshots/` içindeki slayt
görselleri, ders küçük resimleri), `backups/` ve kısa bir açılış kaydı, `app_launch.log`.
Kitaplık standart klasörde değilse standart klasör yalnızca oynatıcıya kitaplığın nerede olduğunu
söyleyen `library_location.json` dosyasını tutar.

### Yedekler

- **Otomatik:** her açılış veritabanının bir yedeğini alır. En yeni 30 tanesi, ayrıca 8 hafta
  boyunca haftada bir ve bir yıl boyunca ayda bir tanesi tutulur.
- **Riskli her şeyden önce** (bir yedeği geri yükleme, bir kursu birleştirme ya da silme, bir
  dersi kaldırma, bir defteri silme, ilerlemeyi sıfırlama, bir kurs klasörünü yeniden bağlama)
  bir güvenlik yedeği alınır. Bunlar en az altı ay, en yeni 10 tanesi ise her zaman tutulur.
- **Eski yedekler kendiliğinden silinir**, böylece yedek klasörü durmadan büyümez. Bir yedek
  yalnızca veritabanını (notlar, ilerleme, ayarlar) içerdiği için küçüktür; slayt görselleri
  kitaplık klasöründe kalır. **Şimdi Yedekle** ile alınan yedekler siz silene
  kadar tutulur.
- **⚙️ Ayarlar → Veri Güvenliği:** **Şimdi Yedekle**, **Dışa Aktar (.zip)** (veritabanı ve her
  slayt tek bir dosyada), **Yedeği Geri Yükle…** ve **Klasörü Aç**.
- **Bu bilgisayarın dışında ikinci bir kopya:** aynı yerde, *USB bellekte ya da bulutla eşitlenen
  bir klasörde ikinci kopya* altındaki **Klasör Seç…**. Oynatıcı kitaplığı oraya her gün ya da her
  hafta kopyalar. Onu bir USB bellekte ya da bir bulut klasöründe tutun: aynı diskteki bir yedek,
  disk bozulduğunda işe yaramaz.
- **Yeni bir bilgisayara geçmek:** kitaplık klasörünün tamamını kopyalayın (örneğin bir USB
  belleğe), oynatıcıyı yeni bilgisayara kurun ve ilk açılışta **Benim seçeceğim bir klasör**'ü
  seçip kopyalanan klasörü gösterin (ya da sonradan Ayarlar → Kitaplık Klasörü → Klasörü
  Değiştir…). Videolarınızı da kopyalayın; başka bir yere düşerlerse her kursu **⚙️ Yönet →
  📍 Klasörü Yeniden Bağla…** ile yeniden bağlayın (ilerleme ve notlar korunur).

---

## ⌨ Klavye kısayolları

Tam liste için oynatıcıda **`F1`**'e basın. Mac'te `Ctrl`, **⌘ Command** tuşu; `Alt`,
**⌥ Option** tuşudur.

| Tuş | İşlem |
| :--- | :--- |
| `Boşluk` / `K`, medya ve kulaklık düğmeleri | Oynat / duraklat |
| `J` / `L` | Atlama adımı kadar geri / ileri (10 sn; Ayarlar) |
| `←` / `→` | 5 sn geri / ileri |
| `↑` / `↓`, `M` | Ses düzeyi, sesi kapat |
| `]` / `[` | Hız +0.1× / −0.1× |
| `>` / `<` | Hız +0.25× / −0.25× |
| `=` | Normal hız |
| `Shift+N` / `Shift+P` | Sonraki / önceki ders |
| `V` | Sonraki altyazı parçası (ya da kapalı) |
| `Z` / `X` | Altyazılar 0,1 sn erken / geç (`Shift`: 1 sn) |
| `Alt+S` | O anki slaytı bir nota yakala |
| `1` … `9` | 1 … 9 numaralı deftere hızlı not |
| `Ctrl+Enter` | Yazdığınız notu kaydet |
| `W` / `G` / `P` / `N` | Not Merkezi / kurs ızgarası / ders listesi / not paneli |
| `F`, `F11`, çift tıklama | Tam ekran (`Esc` çıkar) |
| `Ctrl+0` | Pencereyi normal boyuta, tamamen ekrana getir |

---

## 🔄 Güncelleme ya da kaldırma

**Yeni bir sürüme güncelleme:** yeni ZIP'i bu sayfadan indirip açın, sonra önceki gibi `start-…`
dosyasıyla başlatın (ilk açılış parçalarını yeniden kurar). Kitaplığınız program klasöründe
olmadığı için hiçbir şeyiniz kaybolmaz; önceki gibi açılır. Sonra eski program klasörünü silin.

**Oynatıcıyı kaldırma:** program klasörünü silin. Kitaplığınız olduğu yerde kalır – çalışma
verilerinizi de kaldırmak istiyorsanız kitaplık klasörünü de silin (yeniden isteyebilirseniz önce
bir kopyasını alın). Linux'ta önce `tools/install_desktop_entry.sh --uninstall` çalıştırın. VLC ve
Python diğer programlar gibi kaldırılabilir.

---

## 🩺 Bir şey çalışmazsa

| Sorun | Ne yapmalı |
| :--- | :--- |
| *"Python 3.10 or newer is needed"* (Python 3.10 veya daha yenisi gerekli) | Python'u [python.org/downloads](https://www.python.org/downloads/) adresinden kurun (Windows: kurulumda *Add python.exe to PATH* kutusunu işaretleyin), sonra `start-…` dosyasını yeniden başlatın. |
| *"VLC Bulunamadı"* | VLC'yi [videolan.org](https://www.videolan.org/vlc/) adresinden kurun. Windows: normal 64 bit VLC. Mac: VLC *Uygulamalar* klasöründe olmalı; Apple çipli Mac'lerde Apple Silicon ya da Universal sürümü. |
| Windows / macOS `start-…` dosyasını açmıyor | Yukarıda sisteminizin 2. adımına bakın ("Yine de çalıştır" / "Yine de Aç" ya da Mac'te Terminal yolu). |
| Parçaların indirilmesi başarısız oluyor | İnternet bağlantısını denetleyin ve dosyayı yeniden başlatın. Windows'ta çok uzun bir klasör yolu da neden olabilir: oynatıcının klasörünü örneğin `C:\StudyMediaPlayer`'a taşıyın. |
| Windows: Başlat menüsündeki ya da masaüstündeki kısayol bir şey yapmıyor | Oynatıcının klasöründeki `start-windows.bat` dosyasına çift tıklayın: kurulumu onarır (örneğin Python güncellendikten sonra) ve kısayollar yeniden çalışır. |
| Mac: Dock'taki ya da Launchpad'deki uygulama bir şey yapmıyor | Oynatıcının klasöründeki `start-macos.command` dosyasına çift tıklayın: kurulumu onarır (örneğin Python güncellendikten ya da klasör taşındıktan sonra) ve uygulama yeniden çalışır. |
| Dersler küçük resim yerine düz renkli resimler gösteriyor | ffmpeg eksik (Linux: `sudo apt install ffmpeg`; Windows ve Mac kurulumu onu içerir). |
| *"Kitaplık klasörünüze erişilemiyor"* | Bulunduğu USB belleği ya da diski takın ve *Yeniden Dene*'ye tıklayın ya da kitaplığın şu an nerede olduğunu seçin. |
| *"Ders Dosyası Bulunamadı"* | Video taşınmış ya da yeniden adlandırılmış. **⚙️ Yönet → 📍 Klasörü Yeniden Bağla…** kursu klasörün yeni yerine bağlar. |
| Linux'ta ekran ölçeklemeyle bulanık | `sudo apt install qt6-wayland` |

**Neyin kurulu olduğunu denetleyin:** başlatma dosyasını `--check` ile çalıştırın (Windows:
klasörde bir terminal açın ve `start-windows.bat --check` yazın; Mac ve Linux:
`./start-macos.command --check` ya da `./start-linux.sh --check`). Python'u, pencere araç
takımını, VLC'yi, ffmpeg'i ve kitaplık klasörünün yerini listeler. Bir sorun bildirirken lütfen o
listeyi ve oynatıcı beklenmedik biçimde kapandıysa kitaplık klasörünüzdeki `app_launch.log`
dosyasının sonunu ekleyin (Mac'te ayrıca oynatıcının klasöründeki `.venv/last-start.log`).

---

## 🧪 Geliştiriciler için

Geliştirici notları İngilizcedir: [README.md](README.md#-for-developers),
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ve [CONTRIBUTING.md](CONTRIBUTING.md). Oynatıcının
Türkçe metinleri `translations/tr.json` dosyasındadır; `python3 tools/translations.py` eksik ya
da hatalı çevirileri listeler.

---

## 🤖 Nasıl yapıldı

Bu proje yazarı tarafından tasarlandı, yönetildi ve günlük kullanımda denendi; kodunun çoğu yapay
zekâ kodlama yardımıyla yazıldı. Her değişiklik, LibVLC üzerinden gerçek video da oynatan
otomatik test takımıyla denetlenir ve oynatıcı her açılışta kitaplığınızın doğrulanmış
yedeklerini alır. Yazılımda yine de hatalar olabilir: otomatik yedekleri (ve ikinci bir kopyayı)
tutun ve sorunları lütfen *Issues* sekmesinde bildirin.

---

## 📜 Lisans

Copyright © 2026 the Study Media Player authors.

Study Media Player özgür bir yazılımdır: **GNU General Public License v3.0 veya sonrası**
koşulları altında kullanabilir, inceleyebilir, paylaşabilir ve değiştirebilirsiniz
([LICENSE](LICENSE)). Yararlı olacağı umuduyla dağıtılır, ancak **hiçbir garanti olmadan**;
satılabilirlik ya da belirli bir amaca uygunluk için örtük garanti bile verilmez (lisansın 15. ve
16. bölümleri). Bağlayıcı olan, İngilizce lisans metnidir.

Qt 6 (LGPL v3) üzerinde PyQt6 (GPL v3), LibVLC ve python-vlc (LGPL v2.1 veya sonrası, VideoLAN
projesinden), FFmpeg (küçük resimler için ayrı bir program olarak çalıştırılır; Windows ve
macOS'ta imageio-ffmpeg paketiyle gelen kopya) ve SQLite ile yapılmıştır. VLC,
VideoLAN'ın ticari markasıdır; bu proje VideoLAN ile bağlantılı değildir ve VideoLAN tarafından
onaylanmamıştır.
