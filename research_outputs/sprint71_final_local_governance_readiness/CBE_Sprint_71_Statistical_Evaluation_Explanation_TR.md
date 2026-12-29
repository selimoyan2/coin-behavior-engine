# CBE Sprint 71 — Nihai İstatistiksel Değerlendirme Sözleşmesi (Türkçe Özet)

1. **Amaç:** 180 günlük (4320 saat) sabit takvimli ileriye dönük sanal portföy gözleminde 6 sabit portföy politikasının önceden belirlenmiş simülasyon kuralları altında karşılaştırılması (yatırım kârlılığı veya yön tahmini iddiası değildir).
2. **Birincil Karşılaştırma Ailesi (4 Hedefli Test — 15 rastgele ikili yerine):**
   - `C vs B`: Dengeli BTC (%50/%50) vs Tam BTC (%100)
   - `D vs B`: Yüksek BTC (%80/%20) vs Tam BTC (%100)
   - `E vs D`: Eşit Ağırlıklı Çoklu Varlık (%20×4 + %20 nakit) vs %80 BTC / %20 nakit
   - `F vs C`: Muhafazakâr Ters-Volatilite Çoklu Varlık (%50 nakit) vs Dengeli BTC (%50 nakit)
   - `Portföy A`: Nominal nakit referansıdır; sıfır volatilite nedeniyle Sharpe oranı `null` (`UNDEFINED_ZERO_VOLATILITY`) olarak raporlanır.
3. **İstatistiksel Yöntem (Öneri — Operatör Onayına Sunulur):** Eşleştirilmiş dairesel blok önyükleme (*paired circular block bootstrap*, `B=2000`, `L=7` takvim günü, sabit tohum `20261230`, iki yönlü `alpha=0.05`), 4 birincil karşılaştırmada **Holm-Bonferroni** çoklu test düzeltmesi, pratik anlamlılık eşiği `|ΔSharpe| >= 0.15`.
4. **Örneklem Yeterliliği:** En az `120` geçerli ortak günlük değerleme, en fazla `%15` eksik veri, en az `%80` kapsam ve `0` bütünlük ihlali. Yetersiz kanıt durumunda sonuç otomatik olarak `INCONCLUSIVE_INSUFFICIENT_OBSERVATION_EVIDENCE` olarak sınıflandırılır.
