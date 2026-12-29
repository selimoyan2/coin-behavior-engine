# CBE Sprint 68 — Operatör Karar Paketi (Kararlar A – F)

> **Önemli:** Bu kararlar tek başına sanal portföy gözlemini **başlatmaz**. Protokol kilidi ve gözlem aktivasyonu ayrı resmi onay gerektirir.

- **KARAR A — Kanonik `DRAFT_V2` Kimliği:** Linux/Git LF temsili (`cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e`) ile Windows CRLF temsili arasındaki farkın yalnızca satır sonu olduğu kanıtlandı (`LINE_ENDING_ONLY_DIFFERENCE_VERIFIED`). Öneri: `cf1530845c32bb45e2e54ec4573d523b7a79c09443c15959521781aa49a5249e` kanonik kimliğini kabul edin.
- **KARAR B — Yürütme Sözleşmesi V2 ve Yeni Modül Bağlaması:** `bookTicker` yanıtında borsa olay zaman damgası (`null`) bulunmaması, 5 bps ek kaymanın spread üzerine eklenip eklenmeyeceği, likidite yetersizliğinde iptal politikası ve `public_spot_quote_adapter.py` hash bağlaması için küçük bir `DRAFT_V3` / ek protokol revizyonu önerilir (`PAPER_PROTOCOL_REVISION_REQUIRED`).
- **KARAR C — Kalıcı Saklama ve G10:** Yerel SQLite WAL + hash-chain doğrulandı ancak depolama düzeyinde WORM henüz yok (`G10_DURABLE_STORAGE_REQUIREMENTS_PENDING`). Öneri: S3 Object Lock + dış terminal checkpoint planını onaylayın.
- **KARAR D — Seçenek B (Kontrollü Örtüşme) vs Seçenek C (Erteleme):** Kilitli bilimsel pencerelerle (Mart–Temmuz 2027) kontrollü örtüşme veya erteleme arasında karar verin.
- **KARAR E — Dış Yedekleme Sağlayıcısı (`G12`):** `CBE_GOV_BACKUP_DEST` ve `CBE_GOV_BACKUP_KEY_ID` yapılandırmasını sağlayın.
- **KARAR F — Sprint 68 Kodlarının Gelecek Üretim Dağıtımı:** Sprint 68 yalnızca izole dalda hazırlanmıştır; onaylandığında sonraki sprintte dağıtılabilir.
