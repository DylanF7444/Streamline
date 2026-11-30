# Encrypted companion cloud relay

November 30, 2026: companion 0.7.0 additionally supports separately approved daily phone app
screen-time totals, using the phone sensor source mailbox and the same authenticated PC
receipt protocol. Phone and PC must each approve that category. No server deployment/schema
change is required because the relay stores ciphertext. See `PERSONAL_HUB_DEVICE_SYNC.md`.

Implemented November 28, 2026 in companion 0.5.0 (versionCode 8). This opt-in transport
delivers Android steps and separately approved travel to Windows across different internet
networks, including cellular when separately allowed. It does not sync
Places, tasks, credentials, or provider data. Existing LAN and encrypted-file modes remain
available. This explicitly extends the earlier LAN-only companion boundary and is separate
from Settings → Sync across devices and the provider collector relay.

## Delivery and privacy

The phone encrypts batches using a random per-source AES-256-GCM key established by copying
a private pairing string from the PC. The key never goes to the server. Separate credentials
grant phone upload/receipt access and PC download/receipt-write/mailbox-deletion access;
the admin credential only provisions mailboxes and is never saved by Hub or sent to Android.
Server-side bearer credentials are stored as SHA-256 digests. All production connections
require normal certificate-verified HTTPS, an explicit public DNS origin on port 443,
public-address validation at connection time, no redirects, no proxies, and bounded requests.
Never forward the PC LAN receiver port to the internet.

The relay sees random mailbox/message identities, encrypted bytes, sizes, timing and IP
addresses. It can delay, drop or replay traffic, but cannot read content or forge authenticated
PC import receipts without the content key. Pairing is a private out-of-band shared-secret
operation: anyone with the string can decrypt that source's traffic and impersonate it.
The string contains long-lived keys even though the app accepts it only within five minutes.
Do not email, log, publish, or paste it into support chats. Disconnect and pair again to rotate
both content keys and credentials if it is exposed. Android verifies matching source identity
before saving. Health Connect and the phone sensor retain separate keys and mailboxes.

The phone persists one immutable encrypted in-flight batch per source/category before any
upload. Repeated attempts reuse its identity. Same-day step changes remain pending as newer
revisions. A cloud upload is **not** a delivery acknowledgement: only an authenticated receipt
written after the PC's database transaction commits can clear the corresponding phone queue
revisions. A crash after import or a lost receipt causes harmless replay through existing
revision, duplicate and deletion-suppression checks. Travel still requires phone upload opt-in
and separate PC source approval. Disabling either blocks new transfer/import; queued encrypted
copies can remain on the relay until disconnected or expired. Unsupported categories fail closed.

The server retains batches and receipts for 30 days after storage/confirmation. Expired batches
are retried from the phone's pending queue; PC deduplication handles expired receipts. Phone
travel still has its independent 90-day local retention. Finite storage, local deletion or
retention can remove data before confirmed delivery; this transport is not a backup. The PC
keeps its existing local history and deletion controls. Cloud ciphertext is excluded from
Hub's ordinary database backup; connection secrets live only in the separate DPAPI vault and
Android Keystore-encrypted preferences and are excluded from Hub JSON export/shared sync.
Restoring an old PC database can restore historical permissions; revoke unwanted sources again.

## Deploy your private relay

A public server and DNS hostname are required. Personal Hub does not supply a hosted account,
provision infrastructure automatically, or use the APK distribution Drive folder for health
data. No live deployment or recurring hosting charge is created by this implementation.

1. Point a public DNS name, such as `relay.example.com`, to your Linux server. Allow inbound
   ports 80 and 443 for HTTPS certificate issuance and connections. Install Docker and Compose.
2. Copy this repository's source to the server without personal databases, vaults or phone
   exports. From `packaging/cloud-relay`, create a private `.env` file containing `RELAY_HOST`
   and `PERSONAL_HUB_RELAY_ADMIN_TOKEN`. Generate the token with
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Use the hostname alone for
   `RELAY_HOST`. Set file permissions to owner-only. `.env` is ignored by Git and Docker.
   Alternatively, run `python scripts/build_cloud_relay.py` locally and extract
   `dist/cloud-relay/PersonalHubRelay-source.zip` on the server. This source/assets-only bundle
   includes the Docker deployment and this guide; its adjacent manifest records file hashes.
3. Run `docker compose up -d --build` from `packaging/cloud-relay`. Caddy terminates public
   HTTPS; only Caddy publishes host ports. The Python process runs as a non-root user on the
   internal container network, using `/data/mailboxes.db` on the private `relay-data` volume.
   The application image has a read-only root, dropped capabilities and resource limits.
4. Keep the server, Docker base images, Python dependencies and HTTPS proxy updated. Do not
   enable access/body/header logging. Protect the server admin token and deployment access.
   Default server access logging is disabled. The sample proxy does not enable access logs.

For an existing HTTPS reverse proxy, the backend can instead run in an isolated environment:

```powershell
python -m pip install .
# Set PERSONAL_HUB_RELAY_ADMIN_TOKEN privately in the service environment.
python -m personal_hub.cloud_relay.server --database relay-data/mailboxes.db
```

The backend defaults to `127.0.0.1:8788`. Its plain HTTP listener is only for a trusted local
proxy/container network. Never expose it directly on a public interface without HTTPS.
Run one backend process per SQLite database. The server has no cloud SDK or provider account.

The implementation uses aiohttp's bounded requests and custom resolver connector
([aiohttp client reference](https://docs.aiohttp.org/en/stable/client_reference.html)), and
the example deployment follows Caddy's automatic HTTPS reverse-proxy setup
([Caddy quick-start](https://caddyserver.com/docs/quick-starts/reverse-proxy)).

## Connect the apps

1. On Android, choose the step source and copy its Source ID. On Windows, register that ID
   in **Logging → Metrics → Devices and transfer**, with Steps permitted.
2. On Windows select its row, choose **Connect selected source to cloud relay…**, read the
   cloud-delivery description, enter the public HTTPS URL and the relay admin token. Setup
   runs in a worker thread. The admin token is used for that operation only.
3. On Android choose **Encrypted cloud relay** under connection settings. Paste the PC's
   cloud pairing string and press **Pair with Personal Hub** within five minutes. Pairing
   saves the connection and selects cloud mode. Disconnect/reconnect on the PC for a fresh
   string if it expires. Do this separately for each step source you use.
4. Use **Sync with Personal Hub** to upload. The PC checks automatically every minute while
   Hub is running, unless its cloud-auto checkbox is off. **Check relay now** also works.
   The next phone sync sees the PC receipt and clears confirmed queue revisions.
5. Phone automatic sync retains the 15/30/60-minute setting and its independent on/off switch.
   Android can delay jobs for battery reasons; force-stop requires reopening. The default cloud
   connection uses internet Wi-Fi/Ethernet. Enable **Allow cloud sync over cellular and VPN**
   separately to allow those transports, including VPNs with an unknown underlying network.
6. For travel, use the phone sensor Source ID, enable its separate PC travel permission, and
   explicitly enable **Send travel to my paired PC using the selected transfer mode** on Android.
   These choices do not enable location recording, which retains its own foreground control.

Phone collection continues while Hub or the relay is offline. The PC must run eventually to
import and confirm delivery; it need not be online when the phone uploads. The LAN receiver
does not need to run in cloud mode. Cellular permission applies to manual and automatic cloud
requests. Snapshot mode/disabled auto-sync prevent automatic transfer before credential access.
Phone screen time uses separate category batches only with its own phone and PC approval.

## Pause, revoke and recover

- Windows network pause and session lock prevent credential/DNS/network access and cancel
  active cloud work. Presentation masking clears pairing/status and leaves background collection
  and previously enabled delivery independent. Unmasking does not restore a cleared pairing code.
- Disable the PC automatic checkbox to stop periodic polling; explicit Check now still works.
  Disable phone auto-sync to stop its periodic uploads; explicit Sync remains available.
- **Disconnect selected source from cloud relay…** deletes its remote ciphertext mailbox and
  then removes local connection keys. It needs the relay to be reachable. A failed disconnect
  keeps cleanup credentials for retry. The server accepts repeated deletion safely after a
  lost response; it retains only hashed deletion authority for up to 30 days.
- Revoking or deleting a source blocks PC ingestion immediately. The next permitted poll deletes
  its remote mailbox and clears its keys. Offline/network-paused cleanup remains pending until
  a permitted poll. If automatic polling is off, use Check now to finish cleanup. Already
  imported history follows the existing revoke-versus-delete distinction.
- Forgetting a phone connection removes only that source's phone keys/in-flight state; existing
  unconfirmed queue rows stay pending. Disconnect/revoke on the PC to invalidate cloud upload
  authority and remove remote ciphertext. Already downloaded copies and backups remain.
- If server storage is lost, disconnect the old configuration and pair again. If the PC vault
  is lost, encryption keys cannot be recovered from ciphertext. Phone unconfirmed queues can
  upload after new pairing; confirmed phone history can use existing encrypted snapshots.

## Protocol and operational limits

The wire contract and synthetic interoperability fixture are in
`cloud-relay-v1.schema.json` and `contracts/cloud-relay-v1.fixture.json`.
`/v1/mailboxes` requires the admin bearer for provisioning. Returned upload/read bearers are
independent 256-bit random credentials. Message IDs are HMAC-SHA-256 of `batch\n` plus exact
UTF-8 plaintext, keyed by the source's content key; IDs do not expose unkeyed health-data hashes.
AES-GCM uses 12-byte random nonces and binds protocol, mailbox, message identity and purpose
(`batch` or `receipt`) as associated data. Receipts encrypt the exact UTF-8 text `imported`.

Phone upload credentials can PUT `/v1/mailboxes/{box}/batches/{id}` and GET their receipt.
Only PC read credentials can list batches, PUT receipts or DELETE the mailbox. Listing is
ordered by message ID in pages of ten; `/batches/after/{id}` advances without letting malformed
batches starve later valid ones. The PC processes at most 100 batches/source/check and preserves
its cursor across checks in memory. The server accepts idempotent retries without replacing
receipts. It never decrypts or validates health content; the PC applies strict existing schemas
and current permissions before acknowledging.

Bounds: 600,000 plaintext bytes, 810,000 request bytes, ten batches/list response, 500 records
per phone cloud batch, ten transfer iterations/run, 64 active mailboxes, 4,096 messages/mailbox,
32 MB/mailbox and 256 MB total ciphertext. Expiring deletion tombstones cap at 4,096. Requests
have 20-second client timeouts and 25-second server deadlines; the backend limits each direct
peer to 600 requests/minute with a bounded peer table. Behind the sample proxy that peer limit
is shared across clients. Storage is bounded, and expiry runs hourly and during operations.
HTTP request decompression is disabled; compressed requests are rejected before body parsing.
Monitor volume free space and service health; server unavailability never clears phone queues.

## Acceptance

Offline tests exercise real loopback HTTP server routes with synthetic data, public-DNS
rejection, role separation, ciphertext-only storage, tampering, source impersonation, separate
travel permission, import-before-receipt, interrupted acknowledgements, deduplication/revisions,
deletion suppression, persistence, expiry, quotas, poison-page progress, privacy/lock, shutdown,
and excluded secrets. Python and Android JVM tests share an AES-GCM/HMAC fixture; the JVM
delivery-state tests retain old in-flight revisions through failed uploads and reject forged
receipts. UI tests cover setup consent/cancel, background submission, clearing secrets and lock.

Before relying on a particular live deployment, install the updated APK, provision a synthetic
test source through its public hostname, then exercise real Wi-Fi-to-cellular delivery, an
offline PC, battery restrictions, permission revocation and disconnect. Offline tests and APK
compilation do not establish live hosting, physical-phone network/battery acceptance or signed
public-release acceptance. Keep deployment credentials outside this repository.
