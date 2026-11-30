# Paper Aggregator

Düşük kaynaklı tek **FastAPI** servisi: async arXiv + OpenAlex + Crossref araması,
yerel geliştirmede SQLite, Docker Compose'ta PostgreSQL cache'i ve isteğe bağlı araştırma bildirimleri. Mevcut Flask hesap,
profil, konu takibi ve HTML arayüzü aynı servis içinde korunur. LLM, embedding,
GPU, Redis veya ayrı worker gerekmez. Değişiklik günlüğü: [WORK_LOG.md](WORK_LOG.md).

## Çalıştırma

Python 3.11+:

```sh
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
# .env içinde SECRET_KEY değerini uzun rastgele bir değerle değiştir.
python run.py
```

http://localhost:5000 · yeni API: `/docs` · hesap API'si: `/swagger-ui`.
Veritabanları başlangıçta oluşturulur. Alternatif: `paper-aggregator run --port 5000`
veya `uvicorn app.asgi:create_api --factory --workers 1 --port 5000 --no-access-log`.
Docker: `.env` hazırlandıktan sonra `docker compose up --build -d`; arayüz
http://localhost:5100. Compose PostgreSQL'i başlatır ve hesap, arama, bildirim
ve kota tablolarını aynı veritabanında tutar; `postgres_data_fresh` volume'ü kalıcıdır.
`.env` içindeki `POSTGRES_PASSWORD` değerini güçlü bir parola ile değiştirin.
Compose yeni, boş bir PostgreSQL veritabanı kullanır; mevcut SQLite dosyalarını
değiştirmez veya otomatik olarak içe aktarmaz. Yerel `python run.py` SQLite
varsayılanlarını kullanmaya devam eder.

## Kubernetes

`deploy/kubernetes/` Kustomize paketi uygulama `Deployment`/`Service`'ini,
PostgreSQL `StatefulSet`/headless `Service`'ini ve 5 Gi kalıcı volume talebini
içerir. `ConfigMap` genel ayarları taşır; `Secret` ise gitignore edilen yerel
`secrets.env` dosyasından Kustomize `secretGenerator` ile üretilir. SQLite
dosyaları Kubernetes'e bağlanmaz ve veriler PostgreSQL'e aktarılmaz.

Önce `secrets.env.example` dosyasını kopyalayıp iki gizli değeri ayrı, URL-safe
rastgele değerlerle değiştirin (`openssl rand -hex 32` uygundur):

```sh
cp deploy/kubernetes/secrets.env.example deploy/kubernetes/secrets.env
# secrets.env dosyasını düzenleyin; POSTGRES_PASSWORD ile SECRET_KEY'i değiştirin.
```

Kubernetes cluster'ınızın erişebildiği `paper_aggregator-web:latest` imajını
oluşturun/yayınlayın; yerel Docker imajları her cluster tarafından otomatik
görülmez. Gerekirse imaj adını [app.yaml](deploy/kubernetes/app.yaml) içinde
değiştirin. Ardından:

```sh
kubectl kustomize deploy/kubernetes
kubectl apply -k deploy/kubernetes
kubectl -n paper-aggregator rollout status statefulset/postgres
kubectl -n paper-aggregator rollout status deployment/paper-aggregator
kubectl -n paper-aggregator port-forward svc/paper-aggregator 5100:80
```

GKE üzerinde paket ayrıca harici HTTP Ingress oluşturur. Load balancer'ın
hazırlanması birkaç dakika sürebilir. `kubectl -n paper-aggregator get ingress`
çıktısındaki `ADDRESS` değerini `http://ADDRESS` olarak açın. Sağlık kontrolü
`BackendConfig` üzerinden `/api/health` yolunu kullanır. HTTPS için alan adı ve
sertifika ayrıca yapılandırılmalıdır; mevcut IP geçicidir.

Uygulama http://localhost:5100 üzerinde erişilir. `SESSION_COOKIE_SECURE` ayarını
TLS ingress/proxy arkasında `true` yapın. PostgreSQL tek replica'dır; PVC için
cluster'da varsayılan bir `StorageClass` gerekir ve bu kurulum HA/yedekleme
sağlamaz. Kubernetes Secret değerleri manifestte tutulmaz; cluster'da Secret
şifrelemesi ve erişim RBAC'ı ayrıca yapılandırılmalıdır. Secret'taki parola
değişikliği mevcut PostgreSQL rolünün parolasını otomatik döndürmez.

## Arama

Oturum açtıktan sonra kelime/alan, tarih aralığı, kategori, açık erişim ve minimum
atıf filtreleriyle arayın. API de aynı oturum çerezini kullanır:

```text
GET  /api/search?q=federated%20learning&sort=relevance
GET  /api/search/{session_id}?page=2&page_size=20
POST /api/search/{session_id}/expand
GET  /api/saved-searches
POST /api/saved-searches
DELETE /api/saved-searches/{id}
```

- İlk relevance havuzu **200 arXiv + 100 OpenAlex + 100 Crossref**; gösterim varsayılan **20**. S2, anahtarı varsa opsiyonel eklenir.
  İlk sonuçtan sonra en fazla 0,5 saniyelik birleştirme penceresiyle yanıt döner, `loading=true` iken arayüz polling
  yapar. Bu önizlemenin sırası ilk tarama bitene kadar güncellenir; sayfalama
  daha sonra açılır. Diğer sağlayıcı başarısız olsa da eldeki sonuçlar gösterilir.
- `expand` kaynak cursor'larını devam ettirir; 500–1.000+ adaya kademeli büyür.
  Varsayılan toplam üst sınır 3.000; `MAX_CANDIDATES` ile en fazla 10.000.
- DOI, sürümsüz arXiv ID ve uzun tam başlık + ilk yazar + aynı yıl üzerinden
  tekilleştirme yapılır. Çelişen tanımlayıcılar başlık yoluyla birleştirilmez.
  Metadata birleştirilir; bilinmeyen tarih/atıf/açık erişim `null` kalır.
- RRF `sum(1/(60+rank))` kullanır. Kaynak skorları karşılaştırılmaz. Tek kaynakta
  bulunmak kalite eksikliği sayılmaz; RRF'nin çok kaynakta görünenlere doğal
  avantajı vardır. Kaynak/rank ve RRF skoru API'de görülebilir.
- Görüntülenmiş sayfa öneki sabitlenir; geri kalan adaylar RRF ile yeniden
  sıralanır. Yeni yüksek sıralı adaylar gösterilmiş önekin arkasına gelebilir.
  Süresi dolan/yeni oturum küresel sıralamayı yeniden hesaplar.
- `newest`: arXiv `submittedDate`, OpenAlex `publication_date:desc`, Crossref
  `published`; `citations`: OpenAlex `cited_by_count:desc`, Crossref
  `is-referenced-by-count`. S2 etkinse uygun bulk sort kullanılır. **S2 bulk API
  sabit 1.000'e kadar kayıt döndürür**, bu iki modda başlangıç S2 havuzu 100'ü
  aşabilir. Sadece küçük relevance havuzu yeniden sıralanmaz.
- S2 relevance sayfası en fazla 100, toplam 1.000; arXiv sayfası en fazla 2.000,
  erişim üst sınırı 30.000. Bulk token sayfalaması ayrı tutulur. Limitler
  [resmî S2 şeması](https://api.semanticscholar.org/graph/v1/swagger.json) ve
  [arXiv kılavuzuna](https://info.arxiv.org/help/api/user-manual.html) göre kontrol edildi.
- Tam arXiv kategori filtresi birleşmiş metadata'da uygulanır; metadata'sı eksik
  sonuçlar dışlanır. Sadece kategori seçilirse OpenAlex/Crossref atlanır. Kelime
  + kategori aramasında diğer kaynaklar eşleşen arXiv kayıtlarını zenginleştirebilir.
  `fields_of_study`, OpenAlex'in bilinen alanları ve S2 metadata'sı üzerinden
  kesin eşleştirilir; bilinmeyen alanlar eşleşmiş sayılmaz. Title: arXiv/OpenAlex/
  Crossref, author: arXiv/Crossref, abstract: arXiv. Desteklenmeyen kaynak UI'da belirtilir.
- Tarih/OA/minimum atıf OpenAlex'e, tarih Crossref'e ve tarih/kategori arXiv'e gönderilir; desteklenmeyen
  filtreler birleşme sonrası uygulanır. Eksik metadata, kesin filtreyi sağlıyor
  sayılmaz. arXiv atıf sayısı sağlamaz; tüm arXiv korpusu üzerinde global atıf
  sıralaması garanti edilmez. S2 relevance embedding similarity değildir.
- Cache kullanıcı + normalize sorgu/filtre kombinasyonuna bağlıdır, 20 dakika
  sonra yenilenir. Yerel çalıştırma SQLite WAL, Compose PostgreSQL kullanır;
  cache TTL ve aday sayıları ayarlanabilir.
  Oturum kimliği başka kullanıcının verisine erişim vermez. Kaynak listesi değiştiğinde
  yeni cache anahtarı kullanılır. Bir kaynak bozulursa kalan kaynaklar devam eder;
  hata veren kaynağa en az 60 sn, 401/403'te 300 sn ara verilir. Tüm kaynaklar
  hatalıysa aynı kullanıcı/sorgunun en fazla 24 saatlik kaydı açıkça eski veri
  olarak gösterilir, genişletilmez ve e-posta bildirimi üretmez. Eski sonuç cache'i
  en fazla 60 sn tutulur; veri yaşı UI/API'de görünür. Eski cache yoksa boş yanıt
  ve kaynak hata durumları gösterilir.
- Kartlar tüm kaynak bağlantılarını, açık erişim durumunu/bağlantısını ve atıf
  kaynağını gösterir. Atıflar **toplanmaz**: OpenAlex, varsa S2, sonra Crossref
  tercih edilir; her kaynağın sayısı `citation_counts` alanında ayrı saklanır.
  Bu sayılar farklı korpuslara dayanır; küresel tek bir kesin atıf sayısı değildir.
  Crossref'in eksik özeti ve bilinmeyen OA durumu tahminle doldurulmaz.

## Yapılandırma

Tüm değişkenler ve varsayılanları [.env.example](.env.example) içindedir.

| Değişken | İşlev |
|---|---|
| `SECRET_KEY`, `SESSION_COOKIE_SECURE` | Mevcut hesap çerezleri; HTTPS'de secure=true |
| `DATABASE_URL`, `SEARCH_DATABASE_URL` | Hesap ve arama/bildirim veritabanı URL'leri; Compose ikisini PostgreSQL'e yönlendirir |
| `SEARCH_DB_PATH` | `SEARCH_DATABASE_URL` ayarlı değilse yerel SQLite arama deposunun dosya yolu |
| `POSTGRES_PASSWORD` | Compose PostgreSQL kullanıcısının parolası |
| `SEARCH_CACHE_TTL` | Sorgu/metadata TTL, saniye (1200) |
| `MAX_CACHE_SESSIONS` | Diskte tutulan sorgu snapshot sayısı üst sınırı (200) |
| `SEARCH_PROVIDERS` | Varsayılan `arxiv,openalex,crossref`; S2 key varsa otomatik eklenir |
| `ARXIV_CANDIDATES`, `OPENALEX_CANDIDATES`, `CROSSREF_CANDIDATES`, `S2_CANDIDATES`, `MAX_CANDIDATES` | İlk relevance ve azami havuz |
| `OPENALEX_API_KEY` / `OPEN_ALEX_API_KEY` | OpenAlex key; Bearer header ile gönderilir, URL'ye eklenmez |
| `OPENALEX_INTERVAL`, `CROSSREF_INTERVAL` | Muhafazakâr pacing: 1 sn / 0,5 sn, tek bağlantı |
| `OPENALEX_DAILY_REQUEST_LIMIT` | Veritabanında kalıcı günlük en fazla 500 HTTP denemesi; retry dahil |
| `CROSSREF_MAILTO` | İsteğe bağlı gerçek iletişim e-postası; polite pool |
| `SEARCH_CONCURRENCY` | Aynı anda arama sayısı (2), bekleyen işler en fazla 8 |
| `ARXIV_INTERVAL` | En az 3 saniye; tek süreçte tüm aramalar için ortak kilit |
| `SEMANTIC_SCHOLAR_API_KEY`, `S2_RPS` | Anahtarın size verilen gerçek kotası; varsayılan 1 RPS |
| `PROVIDER_USER_AGENT` | Sağlayıcıların ulaşabileceği uygulama/iletişim bilgisi |
| `COMMERCIAL_MODE`, `S2_COMMERCIAL_LICENSE_CONFIRMED` | Ticari modda lisans onayı olmadan S2 kapanır |
| `NOTIFICATIONS_ENABLED`, `RESEND_API_KEY`, `RESEND_FROM` | Bildirim gönderimi; varsayılan kapalı |
| `PUBLIC_BASE_URL`, `SCHEDULER_SECRET` | HTTPS bildirim bağlantıları ve dahili endpoint anahtarı |
| `NOTIFICATION_INTERVAL` | Kontrol aralığı, varsayılan 86400 saniye |
| `RESEND_DAILY_BUDGET`, `RESEND_MONTHLY_BUDGET` | En fazla 90/gün, 2700/ay yerel bütçe |
| `PORT`, `APP_PORT` | Geliştirme ve Docker portları |

HTTP timeout 12 saniye; sağlayıcı işlemi en fazla 35 saniye, en fazla 3 HTTP
denemesi; 429/5xx ve bağlantı hatalarında exponential backoff/jitter,
`Retry-After` cooldown uygulanır. Bir kaynak diğerini engellemez. S2 başlangıç
anahtar kotası genellikle 1 RPS; paylaşılan anahtarsız kota garanti değildir.
Gerçek tahsis edilen kotayı [S2 hesabından](https://www.semanticscholar.org/product/api)
kontrol edin. [API lisansı](https://api.semanticscholar.org/license/) ticari kullanım
için genişletilmiş izin gerektirir; bir API key tek başına ticari lisans değildir.

OpenAlex `/works` sayfası en fazla 100 kayıt; doğrulanmış key ile cursor
kullanılır. Key yoksa yalnız ilk sayfa kullanılır. Güncel normal arama maliyeti
1000 çağrı başına $1; ücretsiz hesabın $1/gün bütçesine karşı yerel varsayılan
500 deneme/gün (yaklaşık $0,50) tutulur. Rerank, semantik arama, içerik indirme,
ücretli plan veya otomatik bakiye yükleme eklenmez. Diğer uygulamalar aynı
hesabı kullanıyorsa kullanım panelini ayrıca izleyin. [Auth](https://help.openalex.org/api/authentication/),
[fiyatlar](https://help.openalex.org/access/example-costs/).
Crossref kayıt gerektirmez; kamu erişiminde limit 5 RPS/1 eşzamanlı istek,
polite erişimde 10 RPS/3; uygulama daha yavaş 2 RPS/1 kullanır.
[Koşullar](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication).
Crossref cursor relevance/atıfta, tarih sıralamasında API kısıtı nedeniyle
10.000 kayda kadar offset kullanır. Tam metin/özet kullanımında yayıncı lisansları
geçerlidir; metadata erişimi bütün makaleyi yeniden yayımlama izni değildir.

## İsteğe bağlı e-posta

Arama adı/filtreleri arayüzden kaydedilir. Alttaki **Follow this topic**
düğmesi e-posta adresini ve mevcut arama filtrelerini kaydeder; abonelik hemen
aktifleşir, ilk eşleşen araştırma özeti doğrudan gönderilir. E-postadan onay
istenmez. Arama boşsa konu adı arama terimi olarak kullanılabilir. Adres doğrulanır,
profil e-postası değiştirilmez. Aynı kullanıcı/adres/sorgu tekrar takip edildiğinde
aynı abonelik kullanılır;60 sn içinde tekrar digest gönderilmez. Önce gönderilmiş
makaleler tekrar edilmez; sonuç yoksa veya gönderim başarısızsa arayüz gerçek
durumu gösterir. E-posta limiti ve abonelikten çıkma korunur.
Profil adresini takip eden abonelikler adres değişiminde kapanır; farklı bir
abonelik adresi profil adresinden bağımsızdır. Raftan e-posta duraklatılıp
**Resume email** ile yeniden açılabilir. Kullanıcı başına en fazla20 kayıt;
periyodik çağrı en fazla20 aboneliği ele alır.

Önce Resend'de sahip olduğunuz domain/subdomain'i doğrulayın; panelin verdiği
SPF/DKIM DNS kayıtlarını ekleyin. [Domain belgeleri](https://resend.com/docs/dashboard/domains/introduction).
`NOTIFICATIONS_ENABLED=true`, key/from/base URL/secret yapılandırılmalıdır.
Google Cloud Scheduler mevcut HTTPS servisini şu şekilde çağırabilir:

```text
POST https://YOUR_HOST/internal/notifications
Authorization: Bearer YOUR_SCHEDULER_SECRET
```

Bu işlem altyapı oluşturmaz. İsterseniz mevcut VM cron'u da aynı endpoint'i
çağırabilir. TLS zorunludur. Yerel doğrulama:

```sh
curl -X POST http://localhost:5000/internal/notifications \
  -H "Authorization: Bearer $SCHEDULER_SECRET"
```

Aynı kullanıcı/makale tanımlayıcıları veritabanında kaydedilir; tekrar bildirim
engellenir. Ayrılmış e-postalar da bütçeye sayılır. Resend idempotency key ile
aynı gönderim yeniden denenebilir; 23 saati aşmış belirsiz gönderimler otomatik
tekrar edilmez, inceleme gerekir ([24 saatlik sağlayıcı penceresi](https://resend.com/docs/dashboard/emails/idempotency-keys)).
Ücretsiz kota 100/gün ve 3.000/ay; alınan e-postalar ve diğer uygulamalar da
kotayı kullanır. Yerel 90/2700 bütçesi hesabın tamamını göremez; Resend kullanımını
izleyin ([güncel sınırlar](https://resend.com/docs/knowledge-base/account-quotas-and-limits)).

## Tek VM dağıtımı ve maliyet

Kalıcı diski olan küçük Compute Engine VM + tek Uvicorn worker bu MVP'nin
tercihidir. `deploy/paper-aggregator.service` örneği `/var/lib/paper-aggregator`
içinde iki DB tutar. Kurulum: `/opt/paper-aggregator` altında venv/paket kurun,
`paperapp` servis kullanıcısını oluşturun, `.env` değerlerini izinleri sınırlı
`/etc/paper-aggregator.env` dosyasına yazın; unit'i systemd'ye yükleyin ve
`systemctl enable --now paper-aggregator` çalıştırın. HTTPS reverse proxy ekleyin.
Aynı API key'i kullanan **tek süreç/tek replica** çalıştırın; süreçler arası kota
koordinasyonu bu sürümde yoktur. SQLite online backup ile düzenli yedek alın.

Compute ücretsiz katmanı uygun ABD bölgelerinde (`us-west1`, `us-central1`,
`us-east1`) aylık e2-micro kullanımını, 30 GB standart kalıcı diski ve sınırlı
çıkış trafiğini kapsar; [uygunluk/kota](https://docs.cloud.google.com/free/docs/free-cloud-features).
Türkiye/Avrupa bölgeleri, IPv4, disk türü, trafik, NAT ve yedekler ek maliyet
oluşturabilir; [ağ fiyatları](https://cloud.google.com/vpc/network-pricing).
Scheduler billing hesabı başına ilk 3 iş ücretsiz, sonrası iş başına yaklaşık
$0.10/ay ([fiyatlar](https://cloud.google.com/scheduler/pricing)). Sabit sıfır
maliyet sözü verilmez; hiçbir kaynak bu çalışma sırasında oluşturulmadı.

Cloud Run dosya sistemi geçici ve RAM tüketir; bu SQLite dosyalarını kalıcı
veri olarak orada tutmayın ([runtime sözleşmesi](https://docs.cloud.google.com/run/docs/container-contract)).
Kalıcı paylaşımlı veritabanı ve süreçler arası rate limiting gerektiğinde ayrıca
mimari değişiklik gerekir. Eski `terraform/` ve üç VM `Taskfile.yml` eğitim
örnekleri korunur; önerilen düşük kaynak kurulumu değildir. Terraform apply
çalıştırılmadı; eski Terraform backend'i Flask çalıştırır, yeni arama için bu
ASGI unit/Compose kullanılmalıdır.

## Test ve ölçüm

```sh
python -m pytest -q
node --check app/static/app.js
python -m tools.evaluate collect evaluation/runs/my-run
# judgments.csv içindeki 0/1/2 ilgililik puanlarını bağımsız olarak doldurun.
python -m tools.evaluate score evaluation/runs/my-run
```

[20 sorgulu değerlendirme yöntemi](evaluation/README.md): S2 tek başına vs RRF,
Precision@10/nDCG@10; p50/p95 ilk/tam/warm latency, cache hit, HTTP başarı oranı,
CPU ve peak RSS. `GET /internal/metrics` scheduler Bearer secret gerektirir;
son 1.000 arama/sayfa yanıtının p50/p95'i ve süreç sayaçlarıdır, yeniden başlatmada
sıfırlanır. Önerilen komutlar erişim loglarını kapatır; reverse proxy loglarında
da sorgu ve onay/iptal token'larını kaydetmeyin. API anahtarı loglanmaz. VM yük testi yerine geçmez.
Canlı sonuçlar ve kalan sınırlılıklar [günlükte](WORK_LOG.md) açıkça belirtilir.

## Modüller

`app/asgi.py` FastAPI + eski hesap köprüsü; `app/search/providers.py` transport/arXiv/S2, `catalogs.py` OpenAlex/Crossref
adapter; `types.py` model; `ranking.py` normalizasyon/tekilleştirme/RRF;
`service.py` orkestrasyon; `store.py` SQLite/PostgreSQL deposu; `app/notifications.py` bildirimler.
`app/routes`, modeller ve şablonlar mevcut hesap/profil akışını korur.

HTML e-postalar `app/email_content.py` ve `app/templates/email_*.html` üzerinden
oluşur; makale kartlarının metadata'sı ve gerçek abstract özetini içerir. Düz metin
alternatifi de gönderilir. Yerel örnek: `artifacts/email-preview.html`. Önizleme
örnekleri mail göndermez. Abonelik adresi ve kullanıcı sahipliği API'de doğrulanır.

## Ekip ile aynı SQLite başlangıcı

Private repository'de `instance/accounts.sqlite` ve `instance/search.sqlite`
tutarlı başlangıç kopyaları paylaşılır. Bunlar mevcut kullanıcı hesaplarını,
kayıtlı aramaları, abonelikleri, mail geçmişini ve sorgu cache'ini içerir.
Gerçek `.env` dosyası ve API anahtarları Git'te bulunmaz; ekip bunları ayrı bir
özel kanaldan alıp kendi yerel `.env` dosyasına ekler.

Dalı ilk kez klonlayan/checkout yapan geliştirici yerel Python kurulumu ile aynı
başlangıç verisini kullanır. Docker Compose PostgreSQL'de ayrı ve başlangıçta boş bir veri kümesi kullanır;
yerel SQLite kayıtları otomatik içe aktarılmaz. SQLite WAL/SHM
ve journal dosyaları paylaşılmaz; snapshot SQLite backup API ile oluşturulur.

**Git canlı veritabanı eşitlemesi yapmaz.** Her geliştiricinin sonradan yaptığı
kayıtlar kendi dosyasında kalır. DB binary merge çatışmalarında dosyaları
birleştirmeyin; yedek alıp hangi snapshot'ın kullanılacağını seçin. Canlı ortak
veri gerektiğinde tek paylaşılan backend/veritabanı kullanılmalıdır. Bu snapshot
kişisel hesap/abonelik bilgisi içerdiği için repository'yi public yapmadan önce
DB'leri ve Git geçmişini ayrıca temizleyin. Bildirim ayarı örnekte varsayılan
kapalıdır; ortak alıcılara test sırasında istemeden mail göndermeyin.
