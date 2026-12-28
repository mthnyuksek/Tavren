"""Kapının giriş, erişim ve "panel kapalı" sayfalarının dili.

Bu sayfalarda betik yoktur; dil tarayıcının Accept-Language başlığından seçilir: ilk dil beşinden biriyse o, değilse
İngilizce, başlık hiç yoksa Türkçe. Yönetim panelinin katalogları aynı klasördeki .js dosyalarıdır.
"""

SIRA = ("en", "de", "pt", "zh")
ETIKET = {"tr": "tr", "en": "en", "de": "de", "pt": "pt-BR", "zh": "zh-CN"}

# Türkçe metin → İngilizce, Almanca, Portekizce (Brezilya), Çince (basitleştirilmiş)
METINLER: dict[str, tuple[str, str, str, str]] = {
    "Giriş": ("Sign in", "Anmelden", "Entrar", "登录"),
    "Kullanıcı adı": ("Username", "Benutzername", "Nome de usuário", "用户名"),
    "Parola": ("Password", "Passwort", "Senha", "密码"),
    "Çok fazla yanlış deneme. {0} sn sonra tekrar dene.": (
        "Too many wrong attempts. Try again in {0} s.", "Zu viele Fehlversuche. Versuchen Sie es in {0} s erneut.",
        "Muitas tentativas erradas. Tente de novo em {0} s.", "错误尝试次数过多。请在 {0} 秒后重试。"),
    "Kullanıcı adı ya da parola yanlış (ya da bu hesap buradan giremez).": (
        "Wrong username or password (or this account cannot sign in from here).",
        "Benutzername oder Passwort falsch (oder dieses Konto darf sich von hier nicht anmelden).",
        "Nome de usuário ou senha incorretos (ou esta conta não pode entrar por aqui).",
        "用户名或密码错误（或者此账户不能从这里登录）。"),
    "Giriş yapıldı": ("Signed in", "Angemeldet", "Acesso concluído", "已登录"),
    "Giriş yapıldı, panel açılıyor…": (
        "Signed in, opening the panel…", "Angemeldet, das Panel wird geöffnet…", "Acesso concluído, abrindo o painel…",
        "已登录，正在打开面板…"),
    "Açılmazsa buraya dokun": ("Tap here if it does not open", "Hier tippen, falls es sich nicht öffnet",
                               "Toque aqui se não abrir", "如果没有打开，请点按这里"),
    "Erişim yok": ("No access", "Kein Zugriff", "Sem acesso", "无法访问"),
    "Bu hesap internetten (Tailscale Funnel) kullanılamaz; yalnızca bu bilgisayardan ya da Tailscale uygulaması açık "
    "bir cihazdan girilebilir.": (
        "This account cannot be used from the internet (Tailscale Funnel); sign in from this computer or from a device "
        "with the Tailscale app on.",
        "Dieses Konto ist aus dem Internet (Tailscale Funnel) nicht nutzbar; die Anmeldung geht nur an diesem Computer "
        "oder auf einem Gerät mit aktiver Tailscale-App.",
        "Esta conta não pode ser usada pela internet (Tailscale Funnel); entre por este computador ou por um "
        "dispositivo com o aplicativo Tailscale ligado.",
        "此账户不能通过互联网 (Tailscale Funnel) 使用；只能从此电脑或已开启 Tailscale 应用的设备登录。"),
    "Çıkış": ("Sign out", "Abmelden", "Sair", "退出"),
    "Panel kapalı": ("Panel is off", "Panel ist aus", "Painel desligado", "面板已关闭"),
    "Bu hesabın kasa paneli şu an çalışmıyor. Biraz sonra yeniden dene.": (
        "The vault panel of this account is not running right now. Try again in a little while.",
        "Das Tresor-Panel dieses Kontos läuft gerade nicht. Versuchen Sie es etwas später erneut.",
        "O painel do cofre desta conta não está em execução agora. Tente de novo daqui a pouco.",
        "此账户的保险库面板当前未运行。请稍后再试。"),
}


def sec(accept_language: str) -> str:
    """Accept-Language başlığındaki ilk dile göre: tr, en, de, pt ya da zh."""
    ilk = accept_language.split(",")[0].split(";")[0].strip().lower().replace("_", "-").split("-")[0]
    return "tr" if not ilk else ilk if ilk in ETIKET else "en"


def cev(dil: str, metin: str, *degerler: object) -> str:
    cikti = metin if dil == "tr" else METINLER[metin][SIRA.index(dil)]
    for i, d in enumerate(degerler):
        cikti = cikti.replace(f"{{{i}}}", str(d))
    return cikti
