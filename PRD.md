# Product Requirements Document (PRD): MedBridge — WhatsApp B2B Pharmacy Automation Platform

**Document ID:** PRD-HC-2026-001  
**Product Name:** MedBridge  
**Version:** 1.0  
**Status:** Approved for Engineering Planning  
**Target Release:** Q1–Q2 2026 (Phased Rollout)  
**Target Stack:** Python (FastAPI) · PostgreSQL · Redis · React/TypeScript · Meta WhatsApp Cloud API  

---

## 1. Executive Summary

Independent retail pharmacies and neighborhood chemists spend 2–4 hours daily calling multiple wholesale distributors, comparing handwritten rate lists on WhatsApp groups, chasing out-of-stock substitutes, and manually reconciling paper invoices for expiry returns. Meanwhile, regional pharmaceutical distributors lose orders due to missed phone calls, delayed quote responses, and manual order-entry errors into ERP systems.

**MedBridge** is a WhatsApp-first B2B pharmaceutical procurement and order-automation platform connecting licensed retail pharmacies with verified wholesale distributors. Retailers place orders, verify batch expiry dates, receive itemized quotes, track dispatches, and raise expiry/damaged-goods return claims directly inside WhatsApp—while distributors and operations teams manage catalogs, credit limits, compliance checks, and settlement ledgers through a web dashboard.

### Strategic Objectives & Success Metrics

| Objective | Key Result / Target Metric | Baseline |
|---|---|---|
| Eliminate manual phone/chat order entry | >= 80% of retail orders placed end-to-end via WhatsApp bot without human agent intervention | 0% (manual calls/chats) |
| Accelerate quote-to-order turnaround | Median quote response time < 5 seconds; order confirmation < 90 seconds | 25–45 minutes |
| Enforce regulatory & cold-chain safety | 100% of orders checked against active pharmacy drug licenses and minimum batch shelf-life rules | Manual spot checks |
| Reduce invoice & stock-out friction | < 1.5% order cancellation due to stale distributor stock; 100% digital PDF invoice delivery on dispatch | ~12% stock-out rate |

### Out of Scope (v1.0)
- Direct-to-consumer (B2C) patient prescriptions or consumer tele-pharmacy delivery.
- Narcotics / Schedule X controlled substances requiring physical triplicate government manifests.
- Native iOS/Android mobile apps for retailers (WhatsApp is the primary retailer interface in v1.0).

---

## 2. User Personas & Roles

1. **Retail Pharmacist / Store Owner (WhatsApp Primary User):** Orders daily replenishment stock between customer visits using text, SKU codes, or photo/list messages on WhatsApp; cares about net margin, scheme/bonus deals, batch expiry (> 6 months), and same-day delivery.
2. **Wholesale Distributor / Fulfillment Manager (Web Portal + WhatsApp Alerts):** Uploads daily stock/price sheets, confirms or adjusts allocations, generates tax invoices, dispatches delivery riders, and approves return credit notes.
3. **Operations / Compliance Admin (Internal Web Portal):** Verifies pharmacy drug licenses during onboarding, monitors failed WhatsApp webhook deliveries, resolves disputed orders, and configures platform fee rules.
4. **QA / Compliance Auditor:** Audits license verification logs, batch traceability records, and restricted-item blocks.

---

## 3. System Architecture Overview

```
┌───────────────────────────┐         HTTPS Webhook (HMAC-SHA256)        ┌──────────────────────────────┐
│  Retailer on WhatsApp     │ ◄────────────────────────────────────────► │  Meta WhatsApp Cloud API     │
└───────────────────────────┘                                            └──────────────┬───────────────┘
                                                                                        │
                                                                                        ▼
┌───────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                   MedBridge API & Orchestration Layer (FastAPI)                       │
│  ┌─────────────────────┐   ┌─────────────────────────┐   ┌───────────────────────┐   ┌──────────────┐ │
│  │ Webhook Gateway &   │   │ Conversational Order    │   │ Catalog, Batch &      │   │ Compliance & │ │
│  │ Idempotency Guard   │──►│ State Machine (Redis)   │──►│ Distributor Ranker    │──►│ License Gate │ │
│  └─────────────────────┘   └─────────────────────────┘   └───────────────────────┘   └──────────────┘ │
│  ┌─────────────────────┐   ┌─────────────────────────┐   ┌───────────────────────┐                    │
│  │ Invoice PDF &       │   │ Ledger & Credit-Limit   │   │ Async Worker Queue    │                    │
│  │ Return Claims Engine│   │ Reconciliation Service  │   │ (Stock Sync / Alerts) │                    │
│  └─────────────────────┘   └─────────────────────────┘   └───────────────────────┘                    │
└────────────────────┬───────────────────────────────────────┬──────────────────────────────────────────┘
                     │                                       │
                     ▼                                       ▼
      ┌────────────────────────────┐          ┌──────────────────────────────┐
      │ PostgreSQL (Primary Store) │          │ Distributor & Admin Web App  │
      │ • Pharmacies & Licenses    │          │ (React + TypeScript)         │
      │ • Catalog, Batches, Orders │          └──────────────────────────────┘
      │ • Invoices & Audit Logs    │
      └────────────────────────────┘
```

---

## 4. Functional Requirements

### Module 1: WhatsApp Cloud API Gateway & Conversational Ordering

#### FR-1.1: Implement WhatsApp Webhook Verification & Idempotent Message Ingestion
* **Priority:** CRITICAL
* **Target Role:** BACKEND
* **Description:** Expose Meta WhatsApp Cloud API verification (`GET /webhooks/whatsapp`) and inbound event ingestion (`POST /webhooks/whatsapp`) with cryptographic signature validation and message deduplication so duplicate webhook retries never create duplicate orders.
* **Acceptance Criteria:**
  - Verify `hub.verify_token` on `GET /webhooks/whatsapp` and return `hub.challenge` with HTTP 200; reject invalid tokens with HTTP 403.
  - Validate the `X-Hub-Signature-256` HMAC header against the raw request payload using the configured app secret on every `POST` request before parsing or queuing.
  - Deduplicate inbound messages by Meta `message_id` in Redis with a 24-hour TTL so retried webhooks return HTTP 200 without re-executing order state transitions.
  - Acknowledge valid webhook payloads within 500ms by enqueuing message processing onto the background worker.

#### FR-1.2: Build Natural-Language & Multi-Line Medicine Order Parser
* **Priority:** HIGH
* **Target Role:** BACKEND
* **Description:** Parse free-form WhatsApp text messages containing multiple medicine names, dosages, pack sizes, and quantities (e.g., `"Augmentin 625 10 boxes, Panadol 500mg x20, Azomax 250 5 packs"`) into structured SKU candidates with fuzzy brand/generic matching.
* **Acceptance Criteria:**
  - Parse multi-line and comma-separated order lines into normalized `{query, strength, pack_form, quantity}` items.
  - Match each line against active distributor SKUs using exact molecule/brand search followed by trigram fuzzy matching, returning top 3 matches when confidence is below 0.85.
  - Prompt the retailer on WhatsApp with an interactive numbered/button clarification message whenever an item is ambiguous or out of stock, without dropping the rest of the valid cart items.
  - Support interactive WhatsApp commands (`CART`, `CLEAR`, `STATUS`, `HELP`) at any point in a conversation.

#### FR-1.3: Implement Interactive Quote Summary & Two-Tap Order Confirmation
* **Priority:** HIGH
* **Target Role:** BACKEND
* **Description:** Present an itemized WhatsApp quote showing unit net price, bonus/scheme quantity, GST/tax breakdown, estimated delivery window, and batch expiry month before converting a cart into a confirmed order.
* **Acceptance Criteria:**
  - Generate and send a formatted quote summary with interactive WhatsApp Reply Buttons (`Confirm Order`, `Edit Cart`, `Cancel`) linked to a persistent `quote_id` valid for 15 minutes.
  - Re-verify available stock and price lock upon `Confirm Order`; if inventory changed since quoting, notify the retailer with updated line items and require fresh confirmation.
  - Persist confirmed orders atomically with line-level `unit_price`, `tax_amount`, `batch_number`, and `expiry_date` snapshots, and reply with a human-readable Order ID (e.g., `ORD-2026-0419`).

---

### Module 2: Regulatory KYC, Catalog & Smart Distributor Matching

#### FR-2.1: Enforce Pharmacy Drug License Onboarding & Expiry Blocking
* **Priority:** CRITICAL
* **Target Role:** BACKEND
* **Description:** Retail pharmacies must submit a valid Drug Sale License number, license expiry date, and business tax ID before placing orders through WhatsApp. Expired or unverified licenses must block checkout automatically.
* **Acceptance Criteria:**
  - Store pharmacy KYC records including `license_number`, `license_type` (`RETAIL` | `WHOLESALE`), `license_expiry_date`, `verification_status` (`PENDING` | `APPROVED` | `REJECTED` | `EXPIRED`), and immutable verification audit timestamps.
  - Reject order confirmation from unapproved or license-expired WhatsApp phone numbers and send a standardized WhatsApp onboarding/renewal link.
  - Automatically transition accounts whose `license_expiry_date < CURRENT_DATE` to `EXPIRED` via a daily scheduled check and notify both the pharmacy and operations admins.

#### FR-2.2: Build Multi-Distributor Inventory Sync & Smart Quote Ranker
* **Priority:** HIGH
* **Target Role:** BACKEND
* **Description:** Allow distributors to upload CSV/XLSX stock-and-rate sheets (or push via API) and rank eligible distributors for each requested medicine based on stock availability, minimum shelf-life, net landed price, and distributor fulfillment SLA.
* **Acceptance Criteria:**
  - Support CSV/XLSX catalog ingestion validating mandatory columns (`sku_code`, `product_name`, `generic_name`, `batch_no`, `expiry_date`, `ptr_price`, `available_qty`, `gst_percent`) and returning row-level validation errors on malformed rows.
  - Exclude batches whose remaining shelf life is less than the retailer's configured minimum threshold (default: 180 days from order date).
  - Rank matching distributor offers deterministically using configurable weights for net price, fulfillment SLA score, and single-distributor consolidation (minimizing split deliveries).

#### FR-2.3: Implement Cold-Chain & Restricted Schedule Guardrails
* **Priority:** HIGH
* **Target Role:** BACKEND
* **Description:** Flag temperature-sensitive biologics/insulins (2°C–8°C) and controlled prescription categories during quoting and dispatch so compliance rules are enforced consistently.
* **Acceptance Criteria:**
  - Tag catalog items with `storage_condition` (`AMBIENT` | `COLD_CHAIN_2_8C`) and `schedule_class` (`OTC` | `SCHEDULE_H` | `SCHEDULE_H1` | `RESTRICTED`).
  - Block `RESTRICTED` items from automated WhatsApp ordering with an explicit policy rejection message.
  - Route `COLD_CHAIN_2_8C` orders only to distributors marked `cold_chain_capable = true` and attach a mandatory insulated-packaging flag to the dispatch slip.

---

### Module 3: Fulfillment, Invoicing & Payment Reconciliation

#### FR-3.1: Automate Distributor Dispatch & Live WhatsApp Status Notifications
* **Priority:** HIGH
* **Target Role:** FULLSTACK
* **Description:** Enable distributors to accept, pack, and dispatch orders from the web portal, automatically pushing real-time WhatsApp status updates and OTP delivery confirmation codes to the retail pharmacist.
* **Acceptance Criteria:**
  - Enforce valid order state transitions: `PENDING_DISTRIBUTOR` -> `ACCEPTED` -> `PACKED` -> `DISPATCHED` -> `DELIVERED` (or `CANCELLED` prior to `DISPATCHED`).
  - Send templated WhatsApp notifications to the buyer on `ACCEPTED`, `DISPATCHED` (including rider contact and 4-digit delivery OTP), and `DELIVERED`.
  - Allow the distributor portal to record delivery confirmation via the 4-digit OTP and mark the order `DELIVERED`.

#### FR-3.2: Generate Tax-Compliant PDF Invoices & Expiry Return Credit Notes
* **Priority:** MEDIUM
* **Target Role:** BACKEND
* **Description:** Automatically generate itemized GST/VAT PDF invoices upon order dispatch (sent directly in WhatsApp as a document attachment) and let retailers initiate near-expiry or damaged-batch return requests via WhatsApp.
* **Acceptance Criteria:**
  - Render an itemized PDF invoice containing seller/buyer license numbers, batch numbers, expiry dates, HSN/tax breakdown, and total payable amount when an order enters `DISPATCHED`.
  - Deliver the generated PDF invoice to the retailer's WhatsApp thread and persist a downloadable invoice reference in the database.
  - Allow retailers to submit a return claim (`RETURN <ORD-ID>`) with item SKU, quantity, reason (`EXPIRED` | `DAMAGED` | `SHORT_SUPPLY`), and photo proof, creating a `PENDING` credit note for distributor approval.

#### FR-3.3: Track Pharmacy Credit Limits & Settlement Ledger
* **Priority:** MEDIUM
* **Target Role:** BACKEND
* **Description:** Maintain a per-pharmacy, per-distributor credit-limit and payment ledger supporting Cash-on-Delivery (COD), Net-15 credit terms, and manual/webhook payment settlement recording.
* **Acceptance Criteria:**
  - Track `credit_limit`, `current_outstanding`, and immutable `ledger_entries` (`DEBIT_INVOICE`, `CREDIT_PAYMENT`, `CREDIT_NOTE_RETURN`) per `(pharmacy_id, distributor_id)` pair.
  - Prevent confirming Net-15 credit orders when `current_outstanding + order_total > credit_limit`, offering COD fallback in the WhatsApp quote prompt.
  - Expose payment settlement endpoints allowing distributors to record cash/bank/UPI payments and immediately free up available pharmacy credit.

---

### Module 4: Distributor & Operations Web Portal

#### FR-4.1: Build Distributor Order Queue, Catalog Upload & Credit Management UI
* **Priority:** HIGH
* **Target Role:** FRONTEND
* **Description:** Build a responsive web portal for wholesale distributors to manage incoming WhatsApp orders, upload inventory CSVs, view validation errors, and manage pharmacy credit limits.
* **Acceptance Criteria:**
  - Display real-time incoming orders grouped by status (`Pending`, `Packed`, `Dispatched`, `Delivered`) with one-click Accept/Pack/Dispatch actions and batch/expiry details.
  - Provide a drag-and-drop CSV/XLSX catalog upload flow displaying parsed row counts, skipped/invalid rows, and downloadable error CSVs.
  - Include a pharmacy accounts view showing verified drug license details, outstanding balances, and inline credit-limit adjustment controls.

#### FR-4.2: Build Operations Admin KYC Queue & Automated Reorder Rules UI
* **Priority:** MEDIUM
* **Target Role:** FRONTEND
* **Description:** Provide internal operations admins with a KYC verification queue for pharmacy licenses and give pharmacies/admins a configuration view for low-stock reorder reminders.
* **Acceptance Criteria:**
  - Provide an Admin KYC Review Queue displaying uploaded pharmacy license metadata with Approve / Reject (reason required) actions.
  - Support configuring scheduled WhatsApp reorder nudges based on past order cadence (e.g., remind every 7 or 14 days for recurring chronic-care SKUs).
  - Display webhook health metrics (last received event, failed deliveries, retry queue depth) in the Admin Operations screen.

#### FR-4.3: Design Pharmacy Portal Design System & WhatsApp Message Preview Flows
* **Priority:** MEDIUM
* **Target Role:** DESIGN
* **Description:** Define clean, accessible UI specifications and interactive prototypes for the distributor fulfillment dashboard, KYC verification drawer, and structured WhatsApp message templates (quote cards, invoice attachments, return prompts).
* **Acceptance Criteria:**
  - Deliver component specs covering status badges, high-density order tables, KYC document review modal, and responsive mobile-friendly layouts meeting WCAG AA contrast.
  - Document exact copy and character-limit layouts for Meta-approved WhatsApp utility templates (quote, dispatch OTP, license expiry warning, return status).

---

### Module 5: Infrastructure, Security & QA Automation

#### FR-5.1: Containerize Services, Configure CI/CD & Harden Secret Management
* **Priority:** HIGH
* **Target Role:** DEVOPS
* **Description:** Package the API, background worker, and web frontend for reproducible deployments with automated test gates, database migrations, and zero committed secrets.
* **Acceptance Criteria:**
  - Provide production Dockerfiles for the FastAPI API + worker and static frontend build, plus a `docker-compose.yml` running API, worker, PostgreSQL, and Redis locally.
  - Configure GitHub Actions CI running backend pytest, frontend `tsc --noEmit` + Vite build, and secret scanning on every pull request.
  - Load all WhatsApp, database, and storage credentials strictly from environment variables with startup validation failing fast when required production secrets are absent.

#### FR-5.2: Build End-to-End Regression Suite & WhatsApp Webhook Simulator
* **Priority:** HIGH
* **Target Role:** QA
* **Description:** Implement automated integration tests covering webhook signature verification, conversational cart-to-order flows, license blocking, stock concurrency, and credit-limit enforcement without calling live Meta servers.
* **Acceptance Criteria:**
  - Provide a deterministic mock WhatsApp Cloud API client and signed webhook test helper in `tests/`.
  - Verify full happy-path and failure-path flows: valid order -> quote -> confirm -> dispatch -> PDF invoice -> return credit note, plus concurrent stock depletion and expired-license rejection.
  - Achieve >= 85% line coverage across core order, compliance, and ledger services in CI.

---

## 5. Non-Functional Requirements

* **Performance:** Webhook ingestion endpoints must verify HMAC signatures and enqueue jobs in < 300ms at p95; catalog SKU search and quote generation must complete in < 1.5 seconds for catalogs up to 100,000 SKUs.
* **Reliability:** Inbound WhatsApp webhooks and order confirmations must guarantee at-least-once processing with idempotent state transitions; failed outbound WhatsApp API sends must retry with exponential backoff up to 5 attempts.
* **Security:** All API routes for distributors and admins must enforce JWT authentication and tenant-scoped authorization; webhook endpoints must reject unsigned or invalid `X-Hub-Signature-256` payloads with HTTP 401/403; sensitive tokens must never appear in application logs.
* **Privacy:** Pharmacy business data, pricing schemes, and invoice PDFs must be strictly isolated per tenant; personal phone numbers and license images must be encrypted at rest and excluded from non-admin exports.
* **Compliance:** Maintain immutable audit logs (`actor_id`, `action`, `entity_id`, `timestamp`, `metadata`) for every drug-license approval/rejection, restricted-item block, and ledger adjustment for at least 5 years.
* **Observability:** Emit structured JSON logs with `correlation_id` (linking inbound `message_id` to `order_id`) and expose `/health` readiness checks verifying PostgreSQL, Redis, and worker liveness.

---

## 6. Phased Release Roadmap

1. **Phase 1 — Core WhatsApp Ordering & Compliance MVP (Weeks 1–4):**
   - Webhook gateway & idempotency (`FR-1.1`), NL order parser (`FR-1.2`), interactive quoting (`FR-1.3`), pharmacy license gating (`FR-2.1`), single-distributor CSV catalog (`FR-2.2` base), containerized local/CI setup (`FR-5.1`).
2. **Phase 2 — Multi-Distributor Ranking, Dispatch & Invoicing (Weeks 5–8):**
   - Multi-distributor ranker (`FR-2.2`), cold-chain/schedule guardrails (`FR-2.3`), distributor web portal (`FR-4.1`), dispatch OTP notifications (`FR-3.1`), PDF invoicing & return claims (`FR-3.2`).
3. **Phase 3 — Credit Ledgers, Reorder Automation & Full QA Hardening (Weeks 9–12):**
   - Credit-limit ledger (`FR-3.3`), Admin KYC & automated reorder nudges (`FR-4.2`), design polish (`FR-4.3`), comprehensive E2E regression harness (`FR-5.2`).

---

## 7. Risks, Assumptions & Open Questions

### Key Risks
- **Meta Template Approval Delays:** WhatsApp utility templates (dispatch alerts, license reminders) require Meta review; fallback session messages must cover the 24-hour customer-care window.
- **Unstructured Distributor Catalogs:** Distributors often use inconsistent medicine naming (`"Augmentin 625 Tab 10s"` vs `"AMOXICILLIN+CLAV 625MG"`). Fuzzy + molecule-alias normalization will require curated seed synonym tables.
- **Stale Stock Between CSV Uploads:** Until distributors integrate live ERP webhooks, near-real-time stock decrements on MedBridge quotes may diverge from walk-in wholesale sales; mitigated by distributor acceptance confirmation prior to dispatch.

### Open Questions
1. Should Phase 1 support split-cart checkout across multiple distributors in one WhatsApp message, or consolidate to the highest-coverage single distributor with an optional second quote for missing items?
2. Which PDF storage backend (S3-compatible object storage vs. Cloudflare R2) will store generated tax invoices and pharmacy license scans in production?
3. What is the maximum allowed return window for near-expiry credit notes (e.g., 30 days vs. 60 days prior to batch expiry)?

---

## 8. Glossary

* **PTR (Price to Retailer):** Wholesale unit price charged by a distributor to a retail pharmacy before applicable taxes and trade schemes.
* **Scheme / Bonus Quantity:** Promotional free stock granted by a distributor (e.g., `10 + 1` means 1 free unit for every 10 purchased).
* **Cold-Chain (`2°C–8°C`):** Refrigerated storage and insulated transport required for insulins, vaccines, and biologics.
* **Drug Sale License:** Government-issued retail or wholesale pharmacy license required to legally purchase and dispense prescription pharmaceuticals.
* **Credit Note:** Accounting adjustment issued by a distributor reducing a pharmacy's outstanding ledger balance after an approved expiry or damaged-stock return.
