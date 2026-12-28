@echo off
rem Tavren: Python 3.11 ya da yenisi yoksa resmi kaynaktan (winget) kurar.
setlocal
title Tavren - Python

set "BULUNDU="
call py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "BULUNDU=py -3"
if not defined BULUNDU call python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "BULUNDU=python"
if defined BULUNDU (
  echo Python zaten kurulu, bir sey yapmaya gerek yok.
  call %BULUNDU% --version
  echo.
  echo Sirada: Tavren.exe ya da baslat.bat
  goto son
)

where winget >nul 2>nul || goto elle
echo Python 3.11 ya da yenisi bulunamadi. Python 3.13 kurulacak.
echo Kaynak: Windows paket yoneticisi (winget), dosya python.org adresinden iner.
echo Internet gerekir, birkac dakika surebilir. Onay penceresi cikarsa "Evet" de.
echo.
call winget install --id Python.Python.3.13 -e --source winget --accept-source-agreements --accept-package-agreements --override "/passive PrependPath=1 Include_launcher=1"
if errorlevel 1 goto hata
echo.
echo Python kuruldu.
echo ONEMLI: "python" komutu ancak YENI acilan pencerede calisir (PATH yeni pencerede gecerli olur).
echo Bu pencereyi kapat. Tavren.exe kendisi devam eder; elle kuruyorsan baslat.bat dosyasina cift tikla.
goto son

:elle
echo Python 3.11 ya da yenisi bulunamadi ve bu bilgisayarda winget yok.
echo Elle kurman gerekiyor:
echo   1. Tarayicida su adresi ac:  https://www.python.org/downloads/windows/
echo   2. En yeni "Windows installer (64-bit)" dosyasini indirip calistir.
echo   3. Ilk ekranda "Add python.exe to PATH" kutusunu ISARETLE, sonra "Install Now".
echo   4. Bitince bu dosyayi bir kez daha calistirip kontrol et.
goto son

:hata
echo.
echo KURULUM TAMAMLANAMADI. Yukaridaki hata mesajina bak.
echo Internet baglantini kontrol edip tekrar dene, ya da elle kur:
echo   https://www.python.org/downloads/windows/   ("Add python.exe to PATH" isaretli olsun)

:son
echo.
pause
