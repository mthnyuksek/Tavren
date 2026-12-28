// Sesli arama (v0.14): mikrofon sürekli açık. Tarayıcıda basit ses etkinliği algılama (gürültü tabanına göre
// eşik) söz başını/sonunu bulur; söz 16 kHz WAV olarak /api/arama/konus'a gider. Cevap cümle cümle `arama_ses`
// olayıyla gelir, Web Audio ile boşluksuz sırayla çalınır. Yarı çift yönlü: asistan düşünürken/konuşurken
// dinleme durur (kendi sesini duymasın); "Sözünü kes" çalmayı durdurup dinlemeye döner.
// v0.15: arama sunucuda ayrı bir oturum: başta /api/arama/basla, kapatınca /api/arama/bitir
// (sohbete iz düşer). Sayfa kapanırsa da bitir gönderilir; gönderilemezse sunucu zaman aşımıyla kapatır.

import { gonder, olaylar } from "./api.js";
import { mikrofonAc } from "./mikrofon.js";
import { cev, sunucudan } from "./dil.js";

const HEDEF_HIZ = 16000;
const ON_TAMPON_SN = 0.4;    // söz başı kesilmesin: eşik aşılmadan önceki kısa ses de eklenir
const EN_KISA_SOZ_SN = 0.3;  // bundan kısa "konuşma" (öksürük, tık) gönderilmez
const AZAMI_SOZ_SN = 30;
const CEVAP_BEKLEME_SN = 120;
const EN_DUSUK_ESIK = 0.008; // RMS

export const aramaDestekleniyor = () => !!(window.AudioContext || window.webkitAudioContext);

export class Arama {
  // durum: "basliyor" | "dinliyor" | "duyuyor" | "isleniyor" | "dusunuyor" | "konusuyor" | "kapali"
  constructor({ sessizlikMs = 700, hassasiyet = 3, durumDegisti = () => {}, seviye = () => {}, hata = () => {} } = {}) {
    Object.assign(this, { sessizlikMs, hassasiyet, durumDegisti, seviye, hata });
    this.durum = "kapali";
    this.kimlik = (crypto.randomUUID?.() || String(Math.random()).slice(2));
    this.tur = 0;
    this.sessiz = false;
    this._sesGeldi = this._sesGeldi.bind(this);
    this._sayfaKapandi = () => this._bitirGonder();
  }

  async baslat() {
    this._durum("basliyor");
    this.akis = await mikrofonAc({ echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 });
    await gonder("/api/arama/basla", { oturum: this.kimlik });
    this.oturumAcik = true;
    window.addEventListener("pagehide", this._sayfaKapandi);
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (this.ctx.state === "suspended") await this.ctx.resume();
    const kaynak = this.ctx.createMediaStreamSource(this.akis);
    // ScriptProcessor eski ama her yerde var ve ayrı dosya istemiyor; çıkışı sıfır kalır (yankı yok).
    this.isleyici = this.ctx.createScriptProcessor(2048, 1, 1);
    this.isleyici.onaudioprocess = (e) => this._isle(e.inputBuffer.getChannelData(0));
    kaynak.connect(this.isleyici);
    this.isleyici.connect(this.ctx.destination);
    this.kaynak = kaynak;
    this.kaynaklar = new Set();
    this.calmaSonu = 0;
    this.zincir = Promise.resolve();
    olaylar.addEventListener("akis:arama_ses", this._sesGeldi);
    this._dinle();
  }

  kapat() {
    olaylar.removeEventListener("akis:arama_ses", this._sesGeldi);
    window.removeEventListener("pagehide", this._sayfaKapandi);
    this._bitirGonder();
    this.tur++;
    clearTimeout(this.beklemeSayaci);
    this._calmayiDurdur();
    try { this.isleyici?.disconnect(); this.kaynak?.disconnect(); } catch { /* zaten kapalı */ }
    this.akis?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
    this._durum("kapali");
  }

  sessizeAl(sessiz) {
    this.sessiz = sessiz;
    this.akis?.getAudioTracks().forEach((t) => { t.enabled = !sessiz; });
    if (sessiz && this.durum === "duyuyor") this._dinle();
  }

  // Asistanın sözünü kes: kalan cümleler yok sayılır, hemen dinlemeye dönülür.
  kes() {
    this.tur++;
    clearTimeout(this.beklemeSayaci);
    this._calmayiDurdur();
    this._dinle();
  }

  // --- iç işler
  _bitirGonder() {
    if (!this.oturumAcik) return;
    this.oturumAcik = false;
    // keepalive: sayfa kapanırken de gitsin
    fetch("/api/arama/bitir", { method: "POST", credentials: "same-origin", keepalive: true,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ oturum: this.kimlik }) }).catch(() => {});
  }

  _durum(d, ek) {
    this.durum = d;
    this.durumDegisti(d, ek);
  }

  _dinle() {
    Object.assign(this, { konusuyor: false, onTampon: [], onSure: 0, soz: [], sozSure: 0, konusmaSure: 0,
                          sessizlik: 0, ustUste: 0, sonGeldi: false });
    this._durum("dinliyor");
  }

  _isle(veri) {
    let t = 0;
    for (let i = 0; i < veri.length; i++) t += veri[i] * veri[i];
    const rms = Math.sqrt(t / veri.length);
    const sure = veri.length / this.ctx.sampleRate;
    this.seviye(this.sessiz ? 0 : rms);
    if (this.sessiz || (this.durum !== "dinliyor" && this.durum !== "duyuyor")) return;
    if (!this.konusuyor) { // gürültü tabanını yalnızca konuşma yokken, yavaşça izle
      this.taban = this.taban === undefined ? Math.min(0.05, rms) : Math.min(0.05, this.taban * 0.97 + rms * 0.03);
    }
    const esik = Math.max(EN_DUSUK_ESIK, (this.taban || 0) * this.hassasiyet);
    const kopya = new Float32Array(veri); // tarayıcı tamponu yeniden kullanır
    if (!this.konusuyor) {
      this.onTampon.push(kopya);
      this.onSure += sure;
      while (this.onSure > ON_TAMPON_SN && this.onTampon.length > 1) this.onSure -= this.onTampon.shift().length / this.ctx.sampleRate;
      if (rms > esik) {
        if (++this.ustUste >= 2) { // tek tık değil, gerçekten ses
          Object.assign(this, { konusuyor: true, soz: this.onTampon, sozSure: this.onSure,
                                konusmaSure: sure * 2, sessizlik: 0, onTampon: [], onSure: 0 });
          this._durum("duyuyor");
        }
      } else this.ustUste = 0;
      return;
    }
    this.soz.push(kopya);
    this.sozSure += sure;
    const sinir = esik * 0.7;
    if (rms > sinir) { this.sessizlik = 0; this.konusmaSure += sure; } else this.sessizlik += sure * 1000;
    if (this.sessizlik >= this.sessizlikMs || this.sozSure >= AZAMI_SOZ_SN) this._sozBitti();
  }

  async _sozBitti() {
    const parcalar = this.soz;
    const kisa = this.konusmaSure < EN_KISA_SOZ_SN;
    if (kisa) { this._dinle(); return; }
    this._durum("isleniyor");
    const tur = ++this.tur;
    const kimlik = `${this.kimlik}:${tur}`;
    this.beklenen = kimlik;
    this.sesHatasiGosterildi = false;
    try {
      const v = await gonder("/api/arama/konus", { arama: kimlik, oturum: this.kimlik, ses: await base64(wav(parcalar, this.ctx.sampleRate)) });
      if (tur !== this.tur) return;
      this._durum("dusunuyor", v.metin);
      this.beklemeSayaci = setTimeout(() => { if (tur === this.tur) this.kes(); }, CEVAP_BEKLEME_SN * 1000);
    } catch (e) {
      if (tur !== this.tur || this.durum === "kapali") return;
      if (e.kod !== "anlasilmadi") this.hata(e.message);
      this._dinle();
    }
  }

  _sesGeldi(e) {
    const d = e.detail;
    if (d.arama !== this.beklenen || this.durum === "kapali") return;
    const tur = this.tur;
    if (d.hata && !this.sesHatasiGosterildi) { this.sesHatasiGosterildi = true; this.hata(sunucudan(d.hata)); }
    this.zincir = this.zincir.then(async () => {
      if (tur !== this.tur) return;
      if (d.ses) {
        try {
          const tampon = await this.ctx.decodeAudioData(baytlar(d.ses));
          if (tur !== this.tur) return;
          const k = this.ctx.createBufferSource();
          k.buffer = tampon;
          k.connect(this.ctx.destination);
          const bas = Math.max(this.ctx.currentTime + 0.03, this.calmaSonu);
          k.start(bas);
          this.calmaSonu = bas + tampon.duration;
          this.kaynaklar.add(k);
          k.onended = () => { this.kaynaklar.delete(k); this._bittiMi(tur); };
          clearTimeout(this.beklemeSayaci);
          this._durum("konusuyor", d.metin);
        } catch (h) {
          if (!this.sesHatasiGosterildi) { this.sesHatasiGosterildi = true; this.hata(cev("Ses çalınamadı: ") + (h.message || h)); }
        }
      }
      if (d.son) { this.sonGeldi = true; this._bittiMi(tur); }
    });
  }

  _bittiMi(tur) {
    if (tur !== this.tur || !this.sonGeldi || this.kaynaklar.size) return;
    clearTimeout(this.beklemeSayaci);
    // Son hecenin yankısı mikrofona girmesin diye kısa bir ara, sonra yine dinle.
    setTimeout(() => { if (tur === this.tur && this.durum !== "kapali") this._dinle(); }, 250);
  }

  _calmayiDurdur() {
    for (const k of this.kaynaklar || []) { try { k.onended = null; k.stop(); } catch { /* bitmiş */ } }
    this.kaynaklar?.clear();
    this.calmaSonu = 0;
  }
}

// Float32 parçalar (tarayıcı hızı) -> 16 kHz mono 16 bit WAV
function wav(parcalar, hiz) {
  const toplam = parcalar.reduce((a, p) => a + p.length, 0);
  const tum = new Float32Array(toplam);
  let o = 0;
  for (const p of parcalar) { tum.set(p, o); o += p.length; }
  const oran = hiz / HEDEF_HIZ;
  const n = Math.floor(toplam / oran);
  const tampon = new ArrayBuffer(44 + n * 2);
  const v = new DataView(tampon);
  const yazi = (i, s) => { for (let j = 0; j < s.length; j++) v.setUint8(i + j, s.charCodeAt(j)); };
  yazi(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); yazi(8, "WAVE"); yazi(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, HEDEF_HIZ, true); v.setUint32(28, HEDEF_HIZ * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  yazi(36, "data"); v.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) { // basit ortalama ile örnek azaltma (kenar yumuşar, Whisper için yeterli)
    const a = Math.floor(i * oran), b = Math.min(toplam, Math.floor((i + 1) * oran));
    let t = 0;
    for (let j = a; j < b; j++) t += tum[j];
    const s = Math.max(-1, Math.min(1, b > a ? t / (b - a) : tum[a] || 0));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([tampon], { type: "audio/wav" });
}

function base64(blob) {
  return new Promise((coz, reddet) => {
    const r = new FileReader();
    r.onload = () => coz(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => reddet(new Error(cev("Ses okunamadı.")));
    r.readAsDataURL(blob);
  });
}

function baytlar(b64) {
  const s = atob(b64);
  const a = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
  return a.buffer;
}
