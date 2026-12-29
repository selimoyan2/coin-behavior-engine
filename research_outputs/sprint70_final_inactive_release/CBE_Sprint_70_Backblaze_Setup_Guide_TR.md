# CBE Sprint 70 — Backblaze B2 Object Lock Kapsamlı Operatör Kurulum Rehberi (20 Bölüm)

1. **Operatör Hesap Açılışı:** Backblaze B2 hesabını yalnızca operatör kendi adına oluşturmalıdır (otomatik hesap açılışı yasaktır).
2. **Hesap Güvenliği ve MFA:** İki faktörlü doğrulama (TOTP Authenticator) ve kurtarma kodlarını etkinleştirin.
3. **Bölge Seçimi:** Sunucunuza yakın, Backblaze B2 Object Lock destekli bir AB/ABD bölgesi seçin.
4. **Özel (Private) Bucket Oluşturma:** `cbe-governance-backups-prod` (Private) ve silme testi için ayrı bir `cbe-governance-worm-test` (Private) bucket oluşturun.
5. **Object Lock Etkinleştirme:** Bucket oluşturulurken **Object Lock** seçeneğini açın (geri alınamaz; S3-uyumlu WORM zorunlu kılar).
6. **Saklama Modu Seçimi:** Üretim yönetişim yedekleri için **Compliance Mode** önerilir (operatör kararıyla Governance Mode da seçilebilir).
7. **Varsayılan Saklama Süresi:** En az **730 gün** varsayılan Object Lock saklama süresi tanımlayın.
8. **En Az Yetkili Yükleme Anahtarı (Upload-Only):** Yalnızca `cbe-governance-backups-prod` bucket'ı ve `backups/` + `checkpoints/` önekleri için `writeFiles` yetkisi verin (`deleteFiles` ve `bypassGovernance` yetkisi VERMEYİN).
9. **Bağımsız Doğrulama / Geri Yükleme Anahtarı (Restore-Only):** Ayrı bir uygulama anahtarına yalnızca `listBuckets`, `listFiles`, `readFiles`, `readFileRetentions` yetkisi verin ve sunucudan ayrı saklayın.
10. **Bucket ve Prefix Kısıtları:** Her iki anahtarı tek bucket ve belirlenen prefix ile sınırlandırın.
11. **Asimetrik Şifreleme Alıcı Anahtarı Üretimi:** Bağımsız operatör iş istasyonunda X25519 / `age` anahtar çifti üretin; sunucuya **yalnızca açık (public) alıcı anahtarını** yerleştirin.
12. **Özel Anahtarın Çevrimdışı Saklanması:** Özel şifre çözme anahtarını asla CBE sunucusuna, Coolify'a, Git'e veya sohbete koymayın; şifreli çevrimdışı ortamda saklayın.
13. **Coolify Gizli Değişkenleri:** `CBE_GOV_BACKUP_DEST=s3://<bucket>/cbe-governance`, `CBE_GOV_BACKUP_KEY_ID=<public-recipient-id>`, `CBE_GOV_BACKUP_ENDPOINT=https://s3.<region>.backblazeb2.com`, `CBE_GOV_BACKUP_REGION=<region>` ve upload-only kimlik bilgilerini Coolify Secrets panelinden girin.
14. **Sağlayıcı Endpoint Doğrulaması:** B2 S3-uyumlu endpoint URL'sinin bucket bölgesiyle birebir eşleştiğini kontrol edin.
15. **İlk Sınırlı Doğrulama Prosedürü:** Maksimum 10 MiB ve 6 nesne sınırıyla 1 sentetik şifreli paket + 1 checkpoint yükleyin; nesne sürüm kimliğini ve retention tarihini bağımsız doğrulayıcı ile kontrol edin.
16. **İzole Geri Yükleme Prosedürü:** Nesneyi bağımsız iş istasyonuna indirin, özel anahtarla şifresini çözün, `PRAGMA integrity_check` ve checkpoint hash zincirini doğrulayın, geçici düz metni güvenli silin.
17. **Maliyet ve Kontrol:** < 1 GB yönetişim verisi için düşük aylık depolama/istek maliyeti beklenir; Backblaze B2 hesap panelinden aylık harcama üst sınırı (Cap) tanımlayın.
18. **Anahtar ve Kimlik Döndürme:** Her 180 günde bir veya şüphe durumunda yeni yükleme anahtarı ve yeni X25519 alıcı anahtarı tanımlayın.
19. **Kurtarma Prosedürü:** Üretim veritabanı üzerine otomatik geri yükleme yapmayın; operatör onayı sonrası izole doğrulanmış anlık görüntüden kurtarma yapın.
20. **Sorun Giderme:** `403 AccessDenied` durumunda prefix/bucket kısıtını, `InvalidRequest` durumunda Object Lock başlıklarını ve sistem saati sapmasını kontrol edin.
