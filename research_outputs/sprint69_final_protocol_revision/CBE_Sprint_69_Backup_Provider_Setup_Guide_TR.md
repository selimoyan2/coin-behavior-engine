# CBE Sprint 69 — Önerilen Dış Yedekleme Sağlayıcısı (Backblaze B2 Object Lock) Kurulum Rehberi

1. **Bucket Oluşturma:** Backblaze B2 üzerinde yeni bir özel (Private) bucket oluşturun ve oluşturma sırasında **Object Lock (WORM)** özelliğini etkinleştirin (geri alınamaz).
2. **En Az Yetkili İki Ayrı Anahtar:**
   - **Yükleme Anahtarı (Upload-Only):** Yalnızca `writeFiles` / `s3:PutObject` ve `s3:PutObjectRetention` yetkisi verin (`deleteFiles` yetkisi VERMEYİN).
   - **Geri Yükleme Anahtarı (Restore-Only):** Yalnızca `readFiles` / `s3:GetObject` yetkisi verin ve sunucudan ayrı saklayın.
3. **İstemci Taraflı Şifreleme Anahtarı:** Sunucu dışında güvenli bir 256-bit `age` veya GPG/AES-256 anahtarı oluşturun. Özel anahtarı kesinlikle Git'e veya sohbete yazmayın.
4. **Coolify Gizli Değişkenleri:** `CBE_GOV_BACKUP_DEST` (ör. `s3://<bucket-adi>/cbe-governance`) ve `CBE_GOV_BACKUP_KEY_ID` değişkenlerini Coolify Secrets panelinden tanımlayın.
5. **Gelecek İlk Doğrulama (Ayrı Yetki Gerektirir):** İlk şifreli yedek yüklendikten sonra izole geçici klasöre geri yükleme ve WORM silme-reddi testi yapılacaktır.
