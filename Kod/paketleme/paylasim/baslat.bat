@echo off
rem Tavren: ilk calistirmada kurar, sonra yonetim panelini sistem tepsisinde acar.
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist ".venv\kuruldu" goto calistir

echo Ilk kurulum yapiliyor...
set "TEMEL="
for %%P in ("py -3" "python") do if not defined TEMEL (
  %%~P -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "TEMEL=%%~P"
)
if not defined TEMEL (
  echo Python 3.11 ya da yenisi bulunamadi: https://www.python.org/downloads/
  goto hata
)
if not exist "%PY%" %TEMEL% -m venv .venv || goto hata
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt || goto hata
echo tamam> ".venv\kuruldu"

:calistir
where claude >nul 2>nul || echo UYARI: "claude" komutu bulunamadi. Sohbet icin Claude Code kurulu ve giris yapilmis olmali (README).
"%PY%" -m tavren kasa bilgi >nul 2>nul && goto ac
rem Eski kurulumun kasasi (AsistanKasa) duruyorsa o kullanilir; klasor tasinmaz, adi degismez.
if not defined ASISTAN_YENI_KASA if exist "%USERPROFILE%\AsistanKasa\kasa.toml" set "ASISTAN_YENI_KASA=%USERPROFILE%\AsistanKasa"
if not defined ASISTAN_YENI_KASA set "ASISTAN_YENI_KASA=%USERPROFILE%\TavrenKasa"
if exist "%ASISTAN_YENI_KASA%\kasa.toml" goto sec
"%PY%" -m tavren kasa olustur "%ASISTAN_YENI_KASA%" --ad Asistan --sec || goto hata
goto ekle
:sec
"%PY%" -m tavren kasa sec "%ASISTAN_YENI_KASA%" || goto hata
rem Kasa listede zaten olabilir: ekleme hatasi yok sayilir.
"%PY%" -m tavren yonetim kasa ekle "%ASISTAN_YENI_KASA%" --acilista >nul 2>nul
goto ac
:ekle
"%PY%" -m tavren yonetim kasa ekle "%ASISTAN_YENI_KASA%" --acilista || goto hata

:ac
start "" ".venv\Scripts\pythonw.exe" -m tavren.kapi.tepsi
exit /b 0

:hata
echo.
echo Kurulum tamamlanamadi.
pause
exit /b 1
