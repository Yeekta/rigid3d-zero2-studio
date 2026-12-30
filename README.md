# Rigid3D Zero2 Studio v2.3

Rigid3D Zero2 (Marlin 1.1.9.1) için Python / CustomTkinter masaüstü kontrol uygulaması.

## Çalıştırma

GitHub'da **Code > Download ZIP** ile indirip klasöre çıkarın.

**Ubuntu**

    sudo apt install python3-venv python3-tk
    bash run.sh

Seri porta erişim için: `sudo usermod -aG dialout $USER` (sonra oturumu kapatıp açın).
Masaüstü kısayolu (ilk çalıştırmadan sonra): `bash kisayol_kur.sh`

**Windows**

Python 3'ü kurun, `run.bat` dosyasına çift tıklayın.

## Uyarılar

- Z sınırı 186 mm, tek bir yazıcıda ölçülmüştür (`r3d_studio/serial_engine.py` içindeki `Z_LIMIT`). Kendi yazıcınızı ölçmeden kullanmayın.
- Sınır yalnızca bu uygulamadan gönderilen komutlarda geçerlidir; SD kart baskısını korumaz. X ve Y sınırlanmaz.
- `setup_marlin.sh` donanıma özel pin ayarları yapar; yüklemeden önce kontrol edin.
