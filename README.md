# Nota Usaha (MSB)

Aplikasi desktop Windows untuk pembuatan, penyimpanan, cetak langsung (termasuk dot-matrix seperti Epson LX-310), dan ekspor PDF proforma invoice / nota usaha.

## Fitur Utama

- Mendukung beberapa profil usaha dengan logo, alamat, rekening, dan pengaturan PPN masing-masing.
- Tersedia dalam dua tampilan:
  - **Versi Modern (WebView2):** `desktop.py` + `web/`
  - **Versi Klasik (Tkinter):** `app.py`
- Ekspor PDF ukuran A4, Continuous Form setengah halaman (`half`), dan halaman penuh (`full`).
- Cetak langsung sesuai ukuran fisik kertas lewat `direct_print.py`.
- Riwayat invoice, daftar pelanggan otomatis, serta cadangan/pulihkan database SQLite (`%LOCALAPPDATA%\NotaUsaha`).

## Cara Menjalankan

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Versi Modern (WebView2)
python desktop.py

# Versi Klasik (Tkinter)
python app.py
```

## Build Executable & Installer (Windows)

```powershell
pip install pyinstaller

# Build versi Modern
pyinstaller NotaUsahaWeb.spec

# Build versi Klasik
pyinstaller NotaUsaha.spec
```

Script Inno Setup tersedia pada `installer-web-customer.iss` (membutuhkan `MicrosoftEdgeWebView2StandaloneX64.exe` di root folder saat kompilasi installer) dan `installer-classic.iss`.

Lihat [Panduan-Nota-Usaha.txt](Panduan-Nota-Usaha.txt) untuk panduan singkat pengguna.
