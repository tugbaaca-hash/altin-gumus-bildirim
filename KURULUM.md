# Altın ve gümüş sinyal robotu - kurulum

Emir vermez, yalnızca Telegram'a bildirim yollar.

## 1. Telegram botu (sen yapacaksın)
1. Telegram'da @BotFather'a `/newbot` yaz, verdiği anahtarı (token) sakla. Kimseyle paylaşma.
2. Yeni botuna bir "merhaba" yaz.
3. @userinfobot'a yaz, sana sohbet numaranı (chat id) söyler.

## 2. GitHub (ücretsiz)
1. github.com'da hesabınla **Public** bir depo aç.
2. Bu klasördeki dosyaları yükle (`.github` klasörü dahil; `.env` yükleme).
3. Settings > Secrets and variables > Actions: `TELEGRAM_TOKEN` ve `TELEGRAM_CHAT_ID` ekle.
4. Actions > sinyal-robotu > Run workflow, "deneme" kutusunu işaretle. Mesaj gelmeli.

## Bilmen gerekenler
- GitHub 5 dakikada birden sık çalıştırmaz ve yoğunlukta gecikebilir; mesaj geç gelebilir.
- Depo herkese açık olur, yani kuralların görülebilir. Token görünmez.
  Gizli depoda ücretsiz dakika (ayda 2000) bu sıklığa yetmez.
- Herkese açık depoda 60 gün hiç değişiklik olmazsa zamanlama durdurulur.
- GitHub Actions asıl olarak yazılım işleri için; bu tür kullanımı kısıtlayabilir.
- Fiyatlar Binance'ten (açılmazsa OKX'ten), grafiğindeki TVC fiyatından biraz farklı olabilir.

## Kendi bilgisayarında denemek
`python3 robot.py` (Telegram bilgilerini `.env` dosyasına `AD=değer` olarak yaz.)
