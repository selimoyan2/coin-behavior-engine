# CBE Sprint 68 — Seçenek B Bilimsel İzolasyon Yönetişim İnceleme Paketi (Türkçe)

## 1. Neden Örtüşen Gözlem Otomatik Olarak Bilimsel Bağımsız Değildir?
Kilitli bilimsel doğrulama kapıları (Kapı A: `2027-03-14`, Kapı B: `2027-06-12`, Kapı C: `2027-07-01`) ile 180 günlük sanal portföy gözlemi aynı `BTCUSDT` piyasa akışını paylaşır. Dosyaların ayrı klasörlerde tutulması teknik izolasyon sağlar ancak operatörün veya geliştiricinin canlı piyasa hareketlerinden dolaylı bilgi edinip kilitli bilimsel protokolleri etkileme riskini (davranışsal sızıntı) tek başına sıfırlamaz.

## 2. Seçeneklerin Karşılaştırması
- **SEÇENEK B (Kontrollü Örtüşme):** Teknik izolasyon kontrolleri + operatörün resmi yazılı onayı + örtüşme boyunca kilitli bilimsel protokollere sıfır müdahale taahhüdü ile sanal portföy gözleminin başlatılması.
- **SEÇENEK C (Erteleme):** Kilitli bilimsel değerlendirme pencereleri kapanana kadar gerçek sanal portföy gözleminin ertelenmesi (sıfır örtüşme riski).

## 3. Yasak Faaliyetler ve İhlal Koşulları
Korunan bilimsel sonuçlara erişim (`PROTECTED_DATA_READ_COUNT > 0`), kilitli protokol değişikliği veya bilimsel model aktivasyonu derhal `CBE_GOVERNANCE_VIOLATION` olarak ilan edilir ve gözlem durdurulur. Nihai seçim yalnızca operatöre aittir.
