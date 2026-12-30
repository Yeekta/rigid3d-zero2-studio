# Rigid3D Zero2 Studio v2.3

**Rigid3D Zero2** 3D yazıcısını (Arduino Mega 2560 + RAMPS 1.4 + Marlin 1.1.9.1) USB üzerinden yöneten Python / CustomTkinter masaüstü uygulaması.

> 🤖 **Yapay zekâ destekli proje:** Kodun ve belgelerin bir bölümü yapay zekâ araçlarıyla (Anthropic Claude dahil) geliştirildi. Yazıcı üzerindeki ölçümler proje sahibi tarafından yapıldı.

## Özellikler

- **Hareket:** yuvarlak X-Y paneli, Z tuşları, hızlı konumlar ve ekstruder kontrolü
- **Canlı takip:** nozul konumu, Z göstergesi, nozul ve tabla sıcaklıkları
- **Baskı:** G-code açma, katman önizleme, ilerleme, duraklatma ve iptal, başlamadan önce onay penceresi
- **Kalibrasyon ve teşhis:** tabla köşeleri, E-step, M503 parametreleri, seri konsol
- **Z koruması:** 186 mm'yi aşan komut ve dosyalar reddedilir; `G92 Z` ve sıfırdan farklı `M206 Z` engellenir

| Kısayol | İşlev |
|---|---|
| Ctrl + Ok tuşları | X / Y hareketi |
| Ctrl + W / S | Z yukarı / aşağı |
| Ctrl + H | Tüm eksenleri home yap |
| Ctrl + O | G-code dosyası aç |

## Kurulum

GitHub'da **Code → Download ZIP** ile indirip klasöre çıkarın.

### Ubuntu

```bash
sudo apt install python3-venv python3-tk
bash run.sh
```

Seri port izni için `sudo usermod -aG dialout $USER` komutunu çalıştırıp oturumu yeniden açın. Masaüstü kısayolu için ilk çalıştırmadan sonra `bash kisayol_kur.sh` yazın.

### Windows

Python 3'ü kurun ve `run.bat` dosyasına çift tıklayın. `.exe` oluşturmak için `build_exe.bat` kullanılır.

## Dilimleyici ayarları

- G-code türü: **Marlin**
- Baskı alanı: **200 × 200 × 186 mm**
- Başlangıç G-code'unda hareketlerden önce `G28` bulunmalı
- Klipper komutları (`BED_MESH_CALIBRATE` vb.) kullanılmamalı

## Depo yapısı

```
r3d_studio/        uygulama kodu (arayüz, seri haberleşme, G-code, ayarlar)
rigid3d_studio.py  başlatıcı
run.sh / run.bat   Ubuntu / Windows çalıştırma
setup_marlin.sh    Marlin 1.1.9.1 yapılandırma betiği
kisayol_kur.sh     Ubuntu masaüstü kısayolu
```

## Saha notları

| Sorun | Kontrol edilecekler |
|---|---|
| `Heating failed (Heater_ID: 0)` | Termistör oturması, D10 klemensi, fişek direnci, `M303 E0` |
| 2004 LCD'de tek sıra dikdörtgen | EXP1/EXP2 bağlantısı, kontrast, adaptör pinleri |
| Eksen ters veya sensör yanlış | `M119` çıktısı ve endstop / yön ayarları |

## Sınamalar ve sınırlar

- Windows sürümü henüz gerçek bir Windows bilgisayarda denenmedi.
- 186 mm sınırı tek bir yazıcıda ölçüldü (`serial_engine.py` içindeki `Z_LIMIT`). Kendi yazıcınızda ölçmeden kullanmayın.
- Koruma yalnızca bu uygulamadan gönderilen komutlarda geçerlidir. SD kart baskısını korumaz; X ve Y sınırlanmaz.

## Güvenlik uyarısı

3D yazıcılar yüksek sıcaklıkla ve hareketli parçalarla çalışır. Yazıcıyı gözetimsiz bırakmayın, ilk denemelerde eliniz güç düğmesinde olsun. `setup_marlin.sh` donanıma özel pin ayarları yapar; yüklemeden önce kontrol edin. Sorumluluk kullanıcıya aittir.
