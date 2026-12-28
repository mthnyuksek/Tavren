// Kenar çubuğundaki "kasa değiştir" düğmesi: yönetim panelinde kayıtlı kasalar. Seçilen kasa gerekiyorsa başlatılır
// ve AYNI pencerede açılır (sunucu tek kullanımlık giriş biletli adresi verir). Sunucu izin vermiyorsa (telefon,
// uzaktan erişim, biletsiz oturum) düğme hiç görünmez.
import { al, gonder } from "./api.js";
import { el, bildir } from "./araclar.js";
import { ikon } from "./sekme_bilgisi.js";
import { cev } from "./dil.js";

const SIMGE = '<path d="M4 8h13l-3.5-3.5M20 16H7l3.5 3.5"/>';
const dugmeler = [...document.querySelectorAll(".gecis-dugmesi")];
let menu = null;
let mesgul = false;

function kapat() {
  menu?.remove();
  menu = null;
  for (const d of dugmeler) d.setAttribute("aria-expanded", "false");
}

const liste = () => al("/api/gecis").catch(() => ({ izin: false, kasalar: [] }));

async function yap(is) {
  if (mesgul) return;
  mesgul = true;
  for (const b of menu?.querySelectorAll("button") || []) b.disabled = true;
  try {
    await is();
  } catch (e) {
    bildir(e.message);
  } finally {
    mesgul = false;
    kapat();
  }
}

const sec = (k) => yap(async () => {
  bildir(cev`${k.ad} açılıyor…`);
  location.assign((await gonder("/api/gecis", { kimlik: k.kimlik })).adres);
});

const yonet = () => yap(async () => {
  bildir(cev("Yönetim paneli açılıyor…"));
  await gonder("/api/gecis/yonetim", {});
});

async function ac(dugme) {
  if (menu) return kapat();
  const v = await liste();
  if (!v.izin || menu) return;
  const ayni = (ad) => v.kasalar.filter((k) => k.ad === ad).length > 1;
  const ogeler = v.kasalar.map((k) => el("button", {
    type: "button", role: "menuitemradio", "aria-checked": String(k.etkin), sinif: k.etkin ? "etkin" : null,
    onclick: () => (k.etkin ? kapat() : sec(k)),
  }, el("span", { sinif: "gecis-ad" }, k.ad, ayni(k.ad) ? el("small", {}, k.klasor) : null), k.etkin ? "✓" : null));
  menu = el("div", { sinif: "diger-perde", onclick: (e) => { if (e.target === menu) kapat(); } },
    el("div", { sinif: "diger-menu gecis-menu", role: "menu" },
      el("div", { sinif: "diger-menu-ust" }, cev("Kasa değiştir")),
      el("div", { sinif: "gecis-liste" }, ogeler,
        el("button", { type: "button", role: "menuitem", sinif: "gecis-yonet", onclick: yonet },
          cev("Yönetim paneli / kasaları yönet")))));
  const r = dugme.getBoundingClientRect();
  menu.style.setProperty("--gecis-sol", Math.max(8, Math.min(r.left, window.innerWidth - 272)) + "px");
  menu.style.setProperty("--gecis-alt", Math.max(8, window.innerHeight - r.top + 6) + "px");
  document.body.append(menu);
  dugme.setAttribute("aria-expanded", "true");
  menu.querySelector("button")?.focus({ preventScroll: true });
}

for (const d of dugmeler) {
  d.innerHTML = ikon(SIMGE);
  d.addEventListener("click", () => ac(d));
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") kapat(); });
window.addEventListener("hashchange", kapat);

/** Sayfa açılınca ve girişten sonra: düğme yalnızca sunucu izin veriyorsa görünür. */
export async function gecisBaslat() {
  const { izin } = await liste();
  for (const d of dugmeler) d.hidden = !izin;
}
