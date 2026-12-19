# Plaza

A Spanish-language marketplace for Tijuana, based on the local Mano a Mano codebase served on port 8000. Plaza has its own source tree, image, cookie, uploads, database and Docker network. Its sample shops and generated photographs are fictional. Prices are in Mexican pesos.

## Run locally

This checkout already has a private .env with random database and session secrets. For another machine, copy .env.example to .env and generate separate values for DB_PASSWORD and SECRET_KEY with `openssl rand -hex 32` twice. Keep these values stable across restarts.

```sh
docker compose up -d --build --wait
docker compose ps
```

Open [Plaza](http://localhost:8181) and [create the first account](http://localhost:8181/register) locally before opening a tunnel. The first registration becomes platform administrator. Subsequent registrations are customers. Use **Admin → Registrar negocio + primer administrador** to create a seller. For a sample store, register a second account, then assign that account its business ID and the role `admin` under **Admin → Usuarios**. No preset credentials.

The app runs Python 3.13 and FastAPI and serves its templates, scripts, fonts, images and QR codes over HTTP. The Docker host binds only 127.0.0.1:8181. PostgreSQL 16.16 runs on the internal network. The named volumes plaza_pgdata and plaza_uploads persist across rebuilds. Back up both the database and uploads. Set SEED_DEMO=false before initializing a new database for an empty directory. Changing it later preserves existing records.

## Feature inventory

The active application is a multi-seller marketplace. The older Pastry Pastry Flask API and bakery test client are separate prototypes. Plaza follows the active application's sign-in requirement for placing orders.

| Area | Functionality |
| --- | --- |
| Discovery | Search by shop name, category and free shipping. Shop profiles, hours, pickup notes, social links, photos, QR sharing, WhatsApp product links and SEO metadata. |
| Catalog | Public, private and allowlisted wholesale catalogs. Physical products, quantity tiers, minimums, variants, stock, digital offers, appointments and custom quotes. |
| Buyers | Shop-specific carts, pickup or flat-rate shipping, notes, contacts, pending order edits, cancellation, history, approval and ready-for-pickup status. |
| Businesses | Staff roles, incoming and outgoing orders, weekly B2B orders, skip controls, catalog and photo management, restricted buyers and commission requests. |
| Platform | Seller onboarding, account management, marketplace copy, audit events, notification history, account preferences, installable web app, optional VAPID push, JSON API and mobile bootstrap. |
| Payments | Seller-confirmed direct collection and optional hosted Stripe Checkout after approval. |

The sample bakery has a public display case, a wholesale catalog and a private draft. Prices, contacts and artwork are examples. Scheduling records the requested appointment time. Sellers confirm availability through approval.

## External PostgreSQL

Set DATABASE_URL in .env to a dedicated empty database, for example `postgresql+psycopg://plaza:URL_ENCODED_PASSWORD@db.example.com:5432/plaza?sslmode=require`. Set SEED_DEMO=false for a clean start. The database role needs permission to create tables. Use the base file explicitly to omit the local database service.

```sh
docker compose -f compose.yaml up -d --build --wait
```

If switching from the default stack, stop the old local database with `docker compose stop db` after verifying the switch. Switching URLs does not transfer rows. The schema guard rejects existing databases without Plaza's checkout table. Use a dedicated database for each deployment.

## Cloudflare Tunnel

The current public site is https://store.pastrypastry.com. For cloudflared on this Mac use origin `http://127.0.0.1:8181`. Set PUBLIC_BASE_URL to the public HTTPS address without a trailing slash and COOKIE_SECURE=true, then run `docker compose up -d app`. Cloudflare terminates TLS. The origin has no certificate, HTTPS listener or redirect. For a containerized tunnel on the same Docker network the origin is `http://app:8000`. Public URLs are used for Stripe returns, QR links and sharing. Keep COOKIE_SECURE=false for plain local HTTP.

## Stripe setup

Direct payments work with both Stripe variables empty. Sellers confirm receipt under **Pedidos → Pedidos recibidos**. A buyer can pay online from **Pedidos hechos** after approval or when ready for pickup.

1. Create a Stripe account and start with a sandbox secret key in STRIPE_SECRET_KEY. This integration collects MXN into one Stripe account. Seller payouts, refunds and Stripe Connect onboarding are outside this flow.
2. For local tests run `stripe listen --events checkout.session.completed,checkout.session.expired --forward-to http://127.0.0.1:8181/api/payments/webhook`. Put that listener's signing secret in STRIPE_WEBHOOK_SECRET. For the tunnel, register the same events at the public domain plus `/api/payments/webhook` and use that endpoint's signing secret.
3. Recreate the app with `docker compose up -d app`. As a buyer submit a sample order, approve it from the selling account, and choose **Pagar con Stripe**. Use Stripe test credentials for sandbox payments.
4. Verify the order shows **Pagado**. Checkout uses a server-computed total and an idempotency key. Only a signed matching webhook marks the online payment paid. While checkout is open, edits and direct collection are blocked. Buyers can resume checkout. Expiration restores direct collection and allows a fresh session. If delivery fails, replay the event from Stripe.

[Stripe Checkout fulfillment](https://docs.stripe.com/checkout/fulfillment) · [Webhook signatures](https://docs.stripe.com/webhooks/signature)

## Tests

```sh
docker compose -f compose.test.yaml run --rm --build tests
```

The disposable image runs pytest with isolated SQLite data and no host mounts. Payment tests mock the Stripe network call and use the real signature verifier. They cover expiry, mismatched amounts, invalid signatures, duplicate events, and direct collection. The running app uses PostgreSQL.

### Local test cleanup

An earlier bind-mounted test run on this Mac stalled in OrbStack while copying test files. Its disposable container is `plaza-app-run-aea4b6eb1436`. It publishes no port. Docker could not kill the blocked copy. At the next convenient OrbStack restart, check `docker compose ps -a`. If the stopped test container remains, remove it with `docker rm plaza-app-run-aea4b6eb1436`. The test command above copies fixtures into its image at build time.

## Phone alerts and history

Use your public HTTPS origin. On iOS 16.4 or later, add Plaza to the Home Screen and open it from there. Under **Cuenta → Avisos**, tap **Activar avisos** on each browser. Desktop and Android users can also opt in without installing. The bell opens **Notificaciones**. Muting a category affects push on all linked devices and preserves the inbox. Logout unlinks just that browser. Other browsers can be disconnected from the profile.

Keep a stable P-256 VAPID pair in the private deployment environment. VAPID_PRIVATE_KEY is the base64url private scalar (32 bytes), VAPID_PUBLIC_KEY the base64url uncompressed point (65 bytes), both without padding. VAPID_SUBJECT should be an HTTPS contact URL or mailto address. Never commit private keys. Changing the pair requires browsers to resubscribe. Without both keys, in-app history still works.

New orders, edits, cancellations, status changes, accepted direct payments, verified Stripe payments, commissions, recurring orders and stock crossing from above five to five or fewer generate role-specific entries. Sellers receive one reminder after five minutes if the order is pending. Approved appointments booked more than an hour ahead get a reminder an hour before the scheduled time. No separate shipping or pickup time is assumed.

The app scheduler drains PostgreSQL delivery and reminder tables every four seconds. Each device has one job per alert. Transient failures retry up to four times with backoff. Expired endpoints are removed. A stable notification tag helps collapse repeat deliveries if a worker restarts after sending. Provider acceptance does not guarantee display. For operational checks, inspect counts and oldest due time in push_deliveries and order_reminders. Avoid logging subscription endpoints or keys.

## Optional storefront analytics

Set UMAMI_WEBSITE_ID in the deployment .env to enable pageviews and heatmaps
on the directory, category, shop, catalog and product pages. Leave it empty
to disable collection. Recreate the app after changing it. Keep credentials
out of the storefront. The website ID is public.

The browser loads both scripts from /analytics on Plaza. The app forwards
only the tracker, recorder, site recorder settings, events and heatmap batches
to http://host.docker.internal:3003 on the Docker Desktop/OrbStack host.
Browser localhost would point at the shopper's device. No dashboard or MCP
route is proxied. The recorder settings suppress session replay even when
enabled upstream. The upstream heatmap sampling rate still applies.

Verify /analytics/script.js, /analytics/recorder.js and POST /analytics/api/send
in browser network tools. A sampled click or scroll should also produce
POST /analytics/api/record after batching. Confirm the login and shop cart
omit both tags. Run the isolated suite with
`docker compose -f compose.test.yaml run --rm --build tests`.
