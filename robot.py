#!/usr/bin/env python3
"""Altın ve gümüş sinyal robotu. Emir vermez, yalnızca Telegram'a bildirim yollar.

AL : 15 dk Fisher kırmızıdan yeşile ilk döndü + 5 dk RSI, SMA'sını yukarı kesti
SAT: 15 dk Fisher yeşilden kırmızıya ilk döndü + 5 dk RSI, SMA'sını aşağı kesti
Bu "hazırlığı" mesajı yalnızca stokastik uyumsuzluğu varsa gönderilir.
Mesajda ayrıca: destek-direnç bölgesine yakın/uzak.

Ayrıca fiyat 1 saatlik, 4 saatlik ya da günlük bir destek/dirence gelince, RSI, SMA,
Fisher ve stokastik değerleriyle haber verir. Mesajın sonunda bir karar satırı olur:
BEKLE, AL/SAT şartı oluştu ya da seviye kırıldı. BEKLE dendiyse seviye 4 saat izlenir,
şart oluşursa ya da seviye kırılırsa ikinci mesaj gelir.

  python3 robot.py              sürekli çalışır
  python3 robot.py --tek        bir kez kontrol eder, son 30 dakikayı tarar (GitHub Actions için)
  python3 robot.py --deneme     Telegram'a deneme mesajı yollar
  python3 robot.py --gecmis     son ~5 günde hangi sinyaller çıkardı (mesaj yollamaz)
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

KLASOR = os.path.dirname(os.path.abspath(__file__))
SEMBOLLER = {"XAUUSDT": "ALTIN", "XAGUSDT": "GÜMÜŞ"}

FISHER_UZUNLUK = 9
RSI_UZUNLUK, RSI_SMA = 14, 20
STO_K, STO_YUMUSATMA = 14, 3
UYUM_YAKIN, UYUM_ONCE = 12, 30      # 5 dk mum: son dip/tepe ile önceki dip/tepe pencereleri
PIVOT, BOLGE_ATR, BOLGE_SAYISI = 10, 0.5, 6
YAKIN_ATR = 1.0                     # bölgeye bu kadar ATR (15 dk) içindeyse "yakın"
KONTROL_SANIYE = 30
# Büyük destek/direnç (Hızlı Dörtlü'deki çizgilerle aynı kural)
ZAMAN_DILIMLERI = {"1h": ("1 saatlik", 3600), "4h": ("4 saatlik", 14400), "1d": ("günlük", 86400)}
SEVIYE_PIVOT, SEVIYE_GENISLIK, SEVIYE_MIN = 5, 0.6, 2
TEMAS_ATR = 0.25                    # seviyeye bu kadar ATR (15 dk) yaklaşınca "geldi" say
SEVIYE_SUSMA = 4 * 3600             # aynı seviye için bu süre içinde ikinci mesaj yok
TR = timezone(timedelta(hours=3))


def ayarlar():
    yol = os.path.join(KLASOR, ".env")
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            for satir in f:
                if "=" in satir and not satir.lstrip().startswith("#"):
                    ad, deger = satir.split("=", 1)
                    os.environ.setdefault(ad.strip(), deger.strip())


def mumlar(sembol, aralik, adet=1500):
    """Her mum: (açılış_sn, yüksek, düşük, kapanış). Son mum henüz kapanmamış olabilir."""
    try:
        return binance(sembol, aralik, adet)
    except OSError as e:  # bazı ülkelerdeki sunuculardan Binance açılmaz
        print(f"Binance açılmadı ({e}), OKX deneniyor", flush=True)
        return okx(sembol, aralik)


def okx(sembol, aralik):
    okx_aralik = {"1h": "1H", "4h": "4H", "1d": "1Dutc"}.get(aralik, aralik)
    url = f"https://www.okx.com/api/v5/market/candles?instId={sembol[:3]}-USDT-SWAP&bar={okx_aralik}&limit=300"
    istek = urllib.request.Request(url, headers={"User-Agent": "sinyal-robotu"})
    with urllib.request.urlopen(istek, timeout=20) as r:
        veri = json.load(r)["data"]
    return [(int(k[0]) // 1000, float(k[2]), float(k[3]), float(k[4])) for k in reversed(veri)]


def binance(sembol, aralik, adet):
    url = f"https://fapi.binance.com/fapi/v1/klines?symbol={sembol}&interval={aralik}&limit={adet}"
    with urllib.request.urlopen(url, timeout=20) as r:
        return [(k[0] // 1000, float(k[2]), float(k[3]), float(k[4])) for k in json.load(r)]


def sma(x, n):
    return [None if i + 1 < n or None in x[i + 1 - n:i + 1] else sum(x[i + 1 - n:i + 1]) / n
            for i in range(len(x))]


def rma(x, n):
    """TradingView'deki ta.rma: ilk değer SMA, sonrası Wilder ortalaması."""
    out = [None] * len(x)
    for i in range(n - 1, len(x)):
        out[i] = sum(x[i + 1 - n:i + 1]) / n if i == n - 1 else (out[i - 1] * (n - 1) + x[i]) / n
    return out


def rsi(kapanis, n):
    fark = [b - a for a, b in zip(kapanis, kapanis[1:])]
    yukari = rma([max(d, 0) for d in fark], n)
    asagi = rma([max(-d, 0) for d in fark], n)
    return [None] + [None if u is None else 100.0 if a == 0 else 100 - 100 / (1 + u / a)
                     for u, a in zip(yukari, asagi)]


def fisher(m, n):
    orta = [(h + l) / 2 for _, h, l, _ in m]
    val, fis, out = 0.0, 0.0, []
    for i, x in enumerate(orta):
        if i + 1 < n:
            out.append(0.0)
            continue
        ust, alt = max(orta[i + 1 - n:i + 1]), min(orta[i + 1 - n:i + 1])
        ham = 0.0 if ust == alt else 0.66 * ((x - alt) / (ust - alt) - 0.5) + 0.67 * val
        val = max(min(ham, 0.999), -0.999)
        fis = 0.5 * math.log((1 + val) / (1 - val)) + 0.5 * fis
        out.append(fis)
    return out


def stokastik(m, n, yumusatma):
    ham = []
    for i in range(len(m)):
        if i + 1 < n:
            ham.append(None)
            continue
        ust = max(x[1] for x in m[i + 1 - n:i + 1])
        alt = min(x[2] for x in m[i + 1 - n:i + 1])
        ham.append(50.0 if ust == alt else 100 * (m[i][3] - alt) / (ust - alt))
    return sma(ham, yumusatma)


def uyumsuzluk(m, k, i, yon):
    """AL: fiyat daha düşük dip, stokastik daha yüksek dip. SAT: tersi."""
    bas = i + 1 - UYUM_YAKIN - UYUM_ONCE
    if bas < 0 or None in k[bas:i + 1]:
        return False
    once, son = slice(bas, i + 1 - UYUM_YAKIN), slice(i + 1 - UYUM_YAKIN, i + 1)
    if yon == "AL":
        return min(x[2] for x in m[son]) < min(x[2] for x in m[once]) and min(k[son]) > min(k[once])
    return max(x[1] for x in m[son]) > max(x[1] for x in m[once]) and max(k[son]) < max(k[once])


def atr(m, n):
    tr = [m[0][1] - m[0][2]] + [max(h - l, abs(h - m[i][3]), abs(l - m[i][3]))
                                for i, (_, h, l, _) in enumerate(m[1:])]
    return rma(tr, n)


def bolgeler(m):
    """Hızlı Dörtlü'deki destek/direnç kutularının aynısı: [alt, üst, dönüş_sayısı]."""
    a, kutular = atr(m, 14), []
    for i in range(2 * PIVOT, len(m)):
        p = i - PIVOT
        pencere = m[p - PIVOT:i + 1]
        noktalar = []
        if m[p][1] == max(x[1] for x in pencere):
            noktalar.append(m[p][1])
        if m[p][2] == min(x[2] for x in pencere):
            noktalar.append(m[p][2])
        for seviye in noktalar:
            yari = a[i] * BOLGE_ATR / 2
            for z in kutular:
                if z[0] - yari <= seviye <= z[1] + yari:
                    z[2] += 1
                    break
            else:
                kutular.append([seviye - yari, seviye + yari, 1])
                kutular = kutular[-BOLGE_SAYISI:]
    return kutular


def bolge_notu(m15, fiyat, yon):
    kutular = bolgeler(m15)
    ad = "destek" if yon == "AL" else "direnç"
    # AL için fiyatın altındaki ya da içindeki, SAT için üstündeki ya da içindeki bölgeler
    uygun = [z for z in kutular if (z[0] <= fiyat if yon == "AL" else z[1] >= fiyat)]
    if not uygun:
        return f"Yakında {ad} bölgesi yok"
    z = min(uygun, key=lambda z: max(z[0] - fiyat, fiyat - z[1], 0))
    uzaklik = max(z[0] - fiyat, fiyat - z[1], 0)
    durum = "YAKIN" if uzaklik <= YAKIN_ATR * atr(m15, 14)[-1] else "uzak"
    return f"{ad.capitalize()} bölgesine {durum}: {z[0]:.2f} - {z[1]:.2f} ({z[2]} dönüş)"


def buyuk_seviyeler(m):
    """Kapanmış mumlarda en az SEVIYE_MIN kez dönülen seviyeler: [(fiyat, dönüş_sayısı)]."""
    a, liste = atr(m, 14), []
    for i in range(2 * SEVIYE_PIVOT, len(m)):
        p = i - SEVIYE_PIVOT
        pencere = m[p - SEVIYE_PIVOT:i + 1]
        noktalar = []
        if m[p][1] == max(x[1] for x in pencere):
            noktalar.append(m[p][1])
        if m[p][2] == min(x[2] for x in pencere):
            noktalar.append(m[p][2])
        for v in noktalar:
            genislik = (a[i] or m[i][1] - m[i][2]) * SEVIYE_GENISLIK
            for z in liste:
                if abs(z[0] - v) <= genislik:
                    z[0] = (z[0] * z[1] + v) / (z[1] + 1)
                    z[1] += 1
                    break
            else:
                liste.append([v, 1])
    return [(v, n) for v, n in liste if n >= SEVIYE_MIN]


def seviyeler(sembol):
    """[(zaman dilimi adı, fiyat, dönüş_sayısı)]"""
    out = []
    for aralik, (ad, saniye) in ZAMAN_DILIMLERI.items():
        m = [x for x in mumlar(sembol, aralik) if x[0] + saniye <= time.time()]
        out += [(ad, v, n) for v, n in buyuk_seviyeler(m)]
    return out


def temas(sev, m5, i5, tolerans):
    """i5 mumunun değdiği seviyeler. Fiyat üstten geldiyse destek, alttan geldiyse direnç."""
    once = m5[i5 - 6][3]                      # 30 dakika önceki kapanış
    _, yuksek, dusuk, _ = m5[i5]
    out = []
    for ad, v, n in sev:
        if dusuk - tolerans <= v <= yuksek + tolerans:
            if once > v + tolerans:
                out.append(("destek", ad, v, n))
            elif once < v - tolerans:
                out.append(("direnç", ad, v, n))
    return out


def degerler(m, r, rs, k, i):
    return f"RSI {r[i]:.1f} / SMA {rs[i]:.1f} (RSI {'üstte' if r[i] >= rs[i] else 'altta'}), Stokastik {k[i]:.1f}"


KARAR = {
    ("destek", "BEKLE"): "⏳ BEKLE: AL şartı henüz oluşmadı",
    ("destek", "SART"): "🟢 AL şartı oluştu",
    ("destek", "KIRILDI"): "⛔ AL'ma: destek kırıldı",
    ("direnç", "BEKLE"): "⏳ BEKLE: SAT şartı henüz oluşmadı",
    ("direnç", "SART"): "🔴 SAT şartı oluştu",
    ("direnç", "KIRILDI"): "⛔ SAT'ma: direnç kırıldı",
}


def karar(tur, seviye, m15, m5, f15, r, rs, i5, i15, an):
    """"KIRILDI" (15 dk mum seviyenin öbür tarafında kapandı), "SART" ya da "BEKLE"."""
    j = i15 if m15[i15][0] + 900 <= an else i15 - 1     # son kapanmış 15 dk mumu
    if (m15[j][3] < seviye) if tur == "destek" else (m15[j][3] > seviye):
        return "KIRILDI"
    s = sinyal(m15, m5, f15, r, rs, i5, i15)
    return "SART" if s and s[0] == ("AL" if tur == "destek" else "SAT") else "BEKLE"


def izlenenleri_kontrol(sembol, ad, gonderilen, m15, m5, f15, r, rs, k, i5, i15, canli, an):
    """BEKLE denen seviyelerde şart oluştu mu ya da seviye kırıldı mı, ona bakar."""
    for anahtar in [a for a in gonderilen if a.startswith(f"{sembol}:IZLE:")]:
        _, _, seviye, tur, t0 = anahtar.split(":")
        if an <= int(t0):
            continue
        if an - int(t0) > SEVIYE_SUSMA:
            gonderilen.discard(anahtar)
            continue
        durum = karar(tur, float(seviye), m15, m5, f15, r, rs, i5, i15, an)
        if durum == "BEKLE":
            isaret = f"{sembol}:TERSLIK:{seviye}:{tur}:{t0}"
            if isaret not in gonderilen and uyumsuzluk(m5, k, i5, "AL" if tur == "destek" else "SAT"):
                telegram("\n".join([
                    terslik_satiri(tur),
                    f"📍 {ad} {tur}: {float(seviye):.2f}",
                    f"Fiyat: {m5[i5][3]:.2f}",
                    datetime.fromtimestamp(an, TR).strftime("%d.%m %H:%M"),
                ]))
                gonderilen.add(isaret)
            continue
        telegram("\n".join([
            f"📍 {ad} {tur}: {float(seviye):.2f}",
            KARAR[tur, durum],
            f"Fiyat: {m5[i5][3]:.2f}",
            uyum_satiri(m5, k, i5, tur),
            "Not: mum henüz kapanmadı." if canli and durum == "SART" else "",
            datetime.fromtimestamp(an, TR).strftime("%d.%m %H:%M"),
        ]).replace("\n\n", "\n"))
        gonderilen.discard(anahtar)


def uyum_satiri(m5, k, i5, tur):
    """Destekte AL, dirençte SAT yönündeki stokastik uyumsuzluğu."""
    var = uyumsuzluk(m5, k, i5, "AL" if tur == "destek" else "SAT")
    yon = "fiyat yeni dip, stokastik daha yukarıda" if tur == "destek" else "fiyat yeni tepe, stokastik daha aşağıda"
    return f"Stokastik uyumsuzluğu: VAR ({yon})" if var else "Stokastik uyumsuzluğu: yok"


def terslik_satiri(tur):
    if tur == "direnç":
        return "⚠️ TERSLİK: dirence geldi, fiyat yeni tepe yaptı ama stokastik aşağıda kaldı"
    return "⚠️ TERSLİK: desteğe geldi, fiyat yeni dip yaptı ama stokastik yukarıda kaldı"


def seviye_mesaji(ad, tur, grup, fiyat, bes, onbes, f15, i15, canli, an, durum, uyum):
    hedef = "DESTEĞE" if tur == "destek" else "DİRENCE"
    return "\n".join([
        terslik_satiri(tur) if "VAR" in uyum else "",
        f"📍 {ad} {hedef} geldi",
        f"Fiyat: {fiyat:.2f}",
        *[f"{zd.capitalize()} {tur}: {v:.2f} ({n} dönüş)" for _, zd, v, n in grup],
        f"5 dk: {bes}",
        f"15 dk: {onbes}",
        f"15 dk Fisher: {'yeşil' if f15[i15] > f15[i15 - 1] else 'kırmızı'} ({f15[i15]:.2f})",
        uyum,
        "Not: mum henüz kapanmadı." if canli else "",
        KARAR[tur, durum],
        datetime.fromtimestamp(an, TR).strftime("%d.%m %H:%M"),
    ]).replace("\n\n", "\n").strip()


def yeni_temaslar(sembol, grup, gonderilen, an, yakinlik):
    """Son SEVIYE_SUSMA içinde bildirilen seviyeleri ayıklar."""
    eski = []
    for anahtar in gonderilen:
        parca = anahtar.split(":")
        if parca[0] == sembol and parca[1] == "SEVIYE" and an - int(parca[-1]) < SEVIYE_SUSMA:
            eski.append(float(parca[2]))
    return [g for g in grup if all(abs(g[2] - x) > yakinlik for x in eski)]


def sinyal(m15, m5, f15, r, rs, i5, i15):
    """i5 anındaki durum. Varsa ("AL"|"SAT", 15 dk dönüş mumunun zamanı) döner."""
    if i15 < 2 or i5 < 1 or rs[i5 - 1] is None:
        return None
    yesil, onceki = f15[i15] > f15[i15 - 1], f15[i15 - 1] > f15[i15 - 2]
    if yesil == onceki:
        return None
    yon = "AL" if yesil else "SAT"
    ustte = lambda j: r[j] >= rs[j] if yon == "AL" else r[j] <= rs[j]
    if not ustte(i5):
        return None
    # RSI kesişmesi, Fisher'ın döndüğü 15 dk mumunun içinde ya da sonrasında olmalı
    j = i5
    while j > 0 and rs[j - 1] is not None and m5[j][0] >= m15[i15][0]:
        if not ustte(j - 1):
            return yon, m15[i15][0]
        j -= 1
    return None


def piyasa_kapali(an):
    """Spot altın/gümüş hafta sonu kapalı (yaklaşık Cuma 22:00 - Pazar 22:00 UTC)."""
    t = datetime.fromtimestamp(an, timezone.utc)
    return t.weekday() == 5 or (t.weekday() == 4 and t.hour >= 22) or (t.weekday() == 6 and t.hour < 22)


def mesaj(ad, yon, fiyat, uyum, not_, canli, an=None):
    return "\n".join([
        f"{'🟢' if yon == 'AL' else '🔴'} {ad} {yon} hazırlığı",
        f"Fiyat: {fiyat:.2f}",
        f"15 dk Fisher {'yeşile' if yon == 'AL' else 'kırmızıya'} döndü, 5 dk RSI SMA'yı "
        f"{'yukarı' if yon == 'AL' else 'aşağı'} kesti",
        f"Stokastik uyumsuzluğu: {'VAR (güçlü sinyal)' if uyum else 'yok'}",
        not_,
        "Not: mum henüz kapanmadı, sinyal geri dönebilir." if canli else "",
        datetime.fromtimestamp(an or time.time(), TR).strftime("%d.%m %H:%M"),
    ]).replace("\n\n", "\n")


def telegram(metin):
    token, sohbet = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not sohbet:
        print("(Telegram ayarlı değil, mesaj yalnızca ekrana yazıldı)\n" + metin, flush=True)
        return
    veri = urllib.parse.urlencode({"chat_id": sohbet, "text": metin}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", veri, timeout=20).close()
    print(metin, flush=True)


def hesapla(sembol):
    m15, m5 = mumlar(sembol, "15m"), mumlar(sembol, "5m")
    r = rsi([x[3] for x in m5], RSI_UZUNLUK)
    return m15, m5, fisher(m15, FISHER_UZUNLUK), r, sma(r, RSI_SMA), stokastik(m5, STO_K, STO_YUMUSATMA)


def gecmis():
    """Yalnızca kapanmış mumlarla geçmişi tarar. Canlı modda daha fazla (yalancı) sinyal olabilir."""
    for sembol, ad in SEMBOLLER.items():
        m15, m5, f15, r, rs, k = hesapla(sembol)
        gonderilen, i15, sayi = set(), 0, 0
        for i5 in range(100, len(m5) - 1):
            an = m5[i5][0] + 300
            if piyasa_kapali(an):
                continue
            while i15 + 1 < len(m15) and m15[i15 + 1][0] + 900 <= an:
                i15 += 1
            s = sinyal(m15, m5, f15, r, rs, i5, i15)
            if s and s not in gonderilen:
                gonderilen.add(s)
                sayi += 1
                uyum = uyumsuzluk(m5, k, i5, s[0])
                zaman = datetime.fromtimestamp(an, TR).strftime("%d.%m %H:%M")
                print(f"{ad:6} {zaman}  {s[0]:3}  {m5[i5][3]:9.2f}  uyumsuzluk: {'VAR' if uyum else 'yok'}")
        gun = (m5[-1][0] - m5[100][0]) / 86400
        print(f"--> {ad}: {gun:.1f} günde {sayi} sinyal\n")


def kontrol(sembol, ad, gonderilen, geriye):
    """Son `geriye` kapanmış mumu ve (KAPANIS_BEKLE değilse) açık mumu kontrol eder."""
    kapanis_bekle = os.environ.get("KAPANIS_BEKLE") == "1"
    m15, m5, f15, r, rs, k = hesapla(sembol)
    son = len(m5) - 1
    sev, atr15 = seviyeler(sembol), atr(m15, 14)
    r15 = rsi([x[3] for x in m15], RSI_UZUNLUK)
    rs15, k15 = sma(r15, RSI_SMA), stokastik(m15, STO_K, STO_YUMUSATMA)
    for i5 in range(son - geriye, son + (0 if kapanis_bekle else 1)):
        canli = i5 == son
        an = int(time.time()) if canli else m5[i5][0] + 300
        if piyasa_kapali(an):
            continue
        i15 = len(m15) - 1
        if not canli:  # geçmiş mum: yalnızca o an kapanmış 15 dk mumları
            while m15[i15][0] + 900 > an:
                i15 -= 1
        yakinlik = atr15[i15]
        izlenenleri_kontrol(sembol, ad, gonderilen, m15, m5, f15, r, rs, k, i5, i15, canli, an)
        dokunan = yeni_temaslar(sembol, temas(sev, m5, i5, TEMAS_ATR * yakinlik), gonderilen, an, yakinlik)
        for tur in ("destek", "direnç"):
            grup = [g for g in dokunan if g[0] == tur]
            if grup:
                # birden çok seviye varsa en uçtaki kırılmadan "kırıldı" denmez
                uc = (min if tur == "destek" else max)(g[2] for g in grup)
                durum = karar(tur, uc, m15, m5, f15, r, rs, i5, i15, an)
                telegram(seviye_mesaji(ad, tur, grup, m5[i5][3], degerler(m5, r, rs, k, i5),
                                       degerler(m15, r15, rs15, k15, i15), f15, i15, canli, an, durum,
                                       uyum_satiri(m5, k, i5, tur)))
                if durum == "BEKLE":
                    gonderilen.add(f"{sembol}:IZLE:{uc:.2f}:{tur}:{an}")
                    if uyumsuzluk(m5, k, i5, "AL" if tur == "destek" else "SAT"):
                        gonderilen.add(f"{sembol}:TERSLIK:{uc:.2f}:{tur}:{an}")
                gonderilen.update(f"{sembol}:SEVIYE:{g[2]:.2f}:{an}" for g in grup)
        s = sinyal(m15, m5, f15, r, rs, i5, i15)
        anahtar = f"{sembol}:{s[0]}:{s[1]}" if s else None
        # "hazırlığı" mesajı yalnızca stokastik uyumsuzluğu varken gider; uyumsuzluk
        # aynı dönüşte sonradan oluşabileceği için gönderilmeyen sinyal kaydedilmez
        if s and anahtar not in gonderilen and uyumsuzluk(m5, k, i5, s[0]):
            fiyat = m5[i5][3]
            telegram(mesaj(ad, s[0], fiyat, True,
                           bolge_notu(m15[:i15 + 1], fiyat, s[0]), canli, an))
            gonderilen.add(anahtar)


def calis(tek=False):
    kayit = os.path.join(KLASOR, "gonderilen.json")
    gonderilen = set()
    if os.path.exists(kayit):
        with open(kayit) as f:
            gonderilen = set(json.load(f))
    print("Robot çalışıyor:", ", ".join(SEMBOLLER.values()), flush=True)
    while True:
        hata = False
        for sembol, ad in SEMBOLLER.items():
            try:
                kontrol(sembol, ad, gonderilen, 6 if tek else 1)
            except Exception as e:  # ağ hatası robotu durdurmasın
                hata = True
                print(datetime.now(TR).strftime("%H:%M"), ad, "hata:", type(e).__name__, e, flush=True)
        with open(kayit, "w") as f:
            json.dump(sorted(gonderilen, key=lambda x: int(x.rsplit(":", 1)[1]))[-500:], f)
        if tek:
            sys.exit(1 if hata else 0)
        time.sleep(KONTROL_SANIYE)


if __name__ == "__main__":
    ayarlar()
    if "--deneme" in sys.argv:
        telegram("✅ Deneme: altın/gümüş robotu mesaj yollayabiliyor.")
    elif "--gecmis" in sys.argv:
        gecmis()
    elif "--tek" in sys.argv:
        calis(tek=True)
    else:
        calis()
