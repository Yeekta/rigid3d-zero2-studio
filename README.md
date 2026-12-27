# Rigid3D Zero2 Studio v2.1 & Marlin 1.1.9.1

**Rigid3D Zero2** 3D yazıcısı (**Arduino Mega 2560 + RAMPS 1.4 + Marlin 1.1.9.1**) için özelleştirilmiş firmware yapılandırması, modüler masaüstü kontrol arayüzü (**Rigid3D Zero2 Studio v2.1**) ve sahada doğrulanmış arıza giderme dokümantasyonu.

---

## İçindekiler

- [Proje Özeti](#proje-özeti)
- [Donanım ve Firmware Yapılandırması](#donanım-ve-firmware-yapılandırması)
- [Masaüstü Arayüz Özellikleri (v2.1)](#masaüstü-arayüz-özellikleri-v21)
- [Depo Yapısı](#depo-yapısı)
- [Kurulum ve Çalıştırma](#kurulum-ve-çalıştırma)
- [Saha Arıza Kayıtları ve Teşhis Notları](#saha-arıza-kayıtları-ve-teşhis-notları)
- [Yapay Zekâ Destekli Geliştirme Yaklaşımı](#yapay-zekâ-destekli-geliştirme-yaklaşımı)
- [Güvenlik Uyarısı](#güvenlik-uyarısı)

---

## Proje Özeti

Bu depo, Rigid3D Zero2 yazıcısının **Marlin 1.1.9.1** tarafındaki eksen/donanım ayarlarını ve yazıcıyı Ubuntu üzerinden USB seri bağlantısıyla yöneten Python/CustomTkinter tabanlı **Rigid3D Zero2 Studio v2.1** uygulamasını bir araya getirir.

Amaç yalnızca bir kontrol ekranı sunmak değil; eksen yönleri, termistör geri beslemesi, ısıtma güvenliği ve 2004 LCD donanım sorunları gibi gerçek saha problemlerini kayıt altına alarak tekrarlanabilir bir kurulum rehberi oluşturmaktır.

---

## Donanım ve Firmware Yapılandırması

| Bileşen | Yapılandırma / Pin | Not | Durum |
| :--- | :--- | :--- | :--- |
| **Anakart** | `BOARD_RAMPS_14_EFB` | Arduino Mega 2560 + RAMPS 1.4 (MKS Gen 1.4 tabanı) | Doğrulandı |
| **Firmware** | Marlin `1.1.9.1` | Derlenip Arduino Mega'ya yüklendi | Aktif |
| **Seri Bağlantı** | `/dev/ttyACM0` @ `115200` baud | Ubuntu USB/seri katmanı | Aktif |
| **Step Sürücüler** | Mor DRV8825 | Eksen jog ve yön testleri yapıldı | Aktif |
| **Nozül Termistörü** | `T2` (Pin 15) | `Heater_ID: 0` sıcaklık okuma ve koruma | Kontrol ediliyor |
| **Tabla Termistörü** | `T1` (Pin 14) | Isıtmalı tabla geri beslemesi | Kontrol ediliyor |
| **Eksen Yönleri** | `INVERT_X_DIR = true` | X ters yön düzeltildi, Z yönü ayarlandı | Doğrulandı |
| **LCD Ekran** | `REPRAP_DISCOUNT_SMART_CONTROLLER` | 2004 LCD (`Configuration.h` ve `pins_RAMPS.h` doğrulandı) | Donanım izolasyonu |

### Doğrulanan Marlin Satırları

```cpp
// Configuration.h
#define MOTHERBOARD BOARD_RAMPS_14_EFB
#define LCD_LANGUAGE en
#define REPRAP_DISCOUNT_SMART_CONTROLLER
// #define REPRAP_DISCOUNT_FULL_GRAPHIC_SMART_CONTROLLER
```

---

## Masaüstü Arayüz Özellikleri (v2.1)

- **Thread-güvenli seri motor (`serial_engine.py`):** `busy` kilidi, `M110` XOR checksum ve otomatik `Resend` kurtarma mekanizması.
- **2D Tabla ve Dikey Z Rayı (`widgets.py`):** Anlık X-Y katman/konum önizlemesinin yanında hareketli tablaya uygun `0 (üst) → bed_z (alt)` Z göstergesi.
- **Anlık Fan Kontrolü:** Debounce destekli canlı `M106` / `M107` slider yönetimi.
- **Hızlı Konumlar:** Tek tıkla `Merkez`, `Park`, `Bakım` ve köşe konumlarına geçiş.
- **Kalibrasyon & Tanılama:** 4 köşe tabla ayarı, E-Step hesaplayıcı, `M503` parametre yönetimi ve sıcaklık verilerini CSV olarak dışa aktarma.
- **Durum Ayrıştırma (`printer_state.py`):** Marlin seri yanıtları için regex tabanlı ayrıştırıcı.

---

## Depo Yapısı

> **Not:** Sanal ortam (`.venv/`), günlük dosyaları (`logs/`), yerel ayarlar (`config/settings.json`), `__pycache__/` ve `*.bak*` yedek dosyaları repoya dahil edilmemiştir.

```text
rigid3d_zero2_project/
├── rigid3d_studio.py        # Uygulama başlatıcısı
├── run.sh                   # Ortam aktivasyonu ve çalıştırma betiği
├── setup_marlin.sh          # Marlin hazırlık betiği
├── README.md                # Bu dokümantasyon dosyası
└── r3d_studio/
    ├── __init__.py          # Paket tanımı
    ├── app.py               # CustomTkinter ana arayüzü
    ├── config.py            # Ayar şeması ve varsayılanlar
    ├── gcode.py             # G-code katman analizi ve süre tahmini
    ├── printer_state.py     # Marlin regex durum ayrıştırıcısı
    ├── serial_engine.py     # Thread-güvenli seri iletişim motoru
    └── widgets.py           # Sıcaklık grafiği, 2D tabla ve Z rayı bileşenleri
```

---

## Kurulum ve Çalıştırma

1. Depoyu bilgisayarına indir veya klonla.
2. Yazıcıyı USB ile bağla ve portun `/dev/ttyACM0` (veya `/dev/ttyUSB0`) olarak göründüğünü kontrol et:
   ```bash
   ls -l /dev/serial/by-id/* /dev/ttyACM* /dev/ttyUSB* 2>/dev/null
   ```
3. Uygulamayı başlat:
   ```bash
   chmod +x run.sh
   ./run.sh
   ```

---

## Saha Arıza Kayıtları ve Teşhis Notları

### 1. X Ekseni Ters Yön ve Eksen Hareketleri
- **Belirti:** X ekseninin istenen yönün tersine hareket etmesi.
- **Çözüm:** `Configuration.h` içinde `INVERT_X_DIR = true` yapılarak derleme yenilendi; Z yönü ve manuel jog hareketleri test edildi.

### 2. `G28` Homing ve `kill()` Durumu
- **Belirti:** Çakışan seri komutlar veya homing sırasında sistemin güvenlik kilidine (`kill()`) düşmesi.
- **Çözüm:** Arayüz v2.1'e `busy` kilidi eklendi. Homing öncesi `M119` ile endstop durumları ve düşük hızda manuel jog doğrulanmalıdır.

### 3. `Heating failed, system stopped! Heater_ID: 0`
- **Belirti:** Isıtma komutu sonrası sıcaklık artışının beklenen sürede algılanamaması.
- **Kontrol Adımları:** Isıtma testi öncesinde `M105` ile oda sıcaklığının kararlı okunduğu doğrulanmalı; termistör oturumu, ısıtıcı klemens bağlantısı/fişek direnci kontrol edilmeli ve ardından `M303 E0` PID kalibrasyonu yapılmalıdır.

### 4. 2004 LCD — Işık Var, Tek Dikdörtgen / Yazı Yok
- **Yazılım Doğrulaması:** `Configuration.h` içinde `BOARD_RAMPS_14_EFB` ve `REPRAP_DISCOUNT_SMART_CONTROLLER` aktif, `REPRAP_DISCOUNT_FULL_GRAPHIC_SMART_CONTROLLER` kapalıdır. `pins_RAMPS.h` içindeki pin bloğu normaldir.
- **Teşhis:** Sorun Marlin yazılımı değil donanım kaynaklıdır (RAMPS üzerindeki `smart adapter (c) rrd` hizası, `EXP1`/`EXP2` şerit kabloları, kontrast potansiyometresi veya klon panel/adaptör arızası). LCD hattı izole edildiği için yazıcı `Rigid3D Zero2 Studio` üzerinden USB ile yönetilmeye devam edilebilir.

---

## Yapay Zekâ Destekli Geliştirme Yaklaşımı

Bu projede yapay zekâ, otonom bir karar verici olarak değil **teknik destek elemanı ve teşhis ortağı** olarak kullanılmıştır:

- **Yapay zekânın katkısı:** Terminal çıktılarının (`grep`, `sed`) analizi, yazılım ve donanım ihtimallerinin ayrıştırılması, `r3d_studio` modüler arayüz yapısının ve dokümantasyonun şekillendirilmesi.
- **Kullanıcının sorumluluğu:** Tüm fiziksel müdahaleler, kablo/adaptör kontrolleri, elektrik güvenliği, Marlin derleme/yükleme işlemleri, gerçek donanım testleri ve depo yayın kararları.

---

## Güvenlik Uyarısı

Kablo, step sürücü, termistör veya `EXP1`/`EXP2` konnektörlerini söküp takmadan önce **220V ana gücü ve USB kablosunu kesin**. `Heating failed` veya `thermal runaway` hatası giderilmeden yazıcıyı gözetimsiz ısıtmaya bırakmayın.
