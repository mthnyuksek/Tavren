@echo off
rem Tavren: opencode yoksa npm ile kurar (istege bagli: yalnizca bu baglantiyi kullanacaksan).
rem Kaynak: https://opencode.ai/docs/
setlocal
title Tavren - opencode

where opencode >nul 2>nul && goto zaten
where npm >nul 2>nul || goto node
echo opencode kurulacak (npm paketi: opencode-ai). Internet gerekir.
echo.
call npm install -g opencode-ai
if errorlevel 1 goto hata
where opencode >nul 2>nul || goto yolyok
echo.
echo opencode hazir.
goto giris

:zaten
echo opencode zaten kurulu, kurulum atlandi.
call opencode --version

:giris
echo.
echo GIRIS: ucretsiz modeller icin gerekmez.
echo Baska bir saglayici kullanacaksan Komut Istemi'ne  opencode auth login  yaz.
echo.
echo NOT: Tavren opencode 1.x (npm paketi opencode-ai) ile calisir; 2.x paketini tanimaz.
echo.
echo Sonra: Tavren'de Ayarlar - Modeller'den bu baglantiyi ve bir model sec.
echo Tavren zaten acikti ise saatin yanindaki simgeden Cikis de ve yeniden ac.
goto son

:node
echo Node.js (npm komutu) gerekiyor ve bu bilgisayarda bulunamadi.
echo Elle kur:  https://nodejs.org/en/download   (Windows Installer, .msi)
echo Kurunca bu dosyayi yeniden calistir.
goto son

:yolyok
echo.
echo Kurulum bitti ama "opencode" komutu bu pencerede bulunamadi.
echo Bu pencereyi kapatip dosyayi yeniden calistir; yine olmazsa bilgisayari yeniden baslat.
goto son

:hata
echo.
echo KURULUM TAMAMLANAMADI. Yukaridaki hata mesajina bak.
echo Internet baglantini kontrol edip bu dosyayi tekrar calistir.
echo Resmi sayfa: https://opencode.ai/docs/

:son
echo.
pause
