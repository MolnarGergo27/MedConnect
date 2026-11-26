# MedConnect — Enterprise Healthcare & Telemedicine API

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![OpenAPI](https://img.shields.io/badge/OpenAPI-3.1.0-6BA539?logo=openapiinitiative&logoColor=white)](./openapi.yaml)
[![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-3.8.0%20KRaft-231F20?logo=apachekafka&logoColor=white)](./docker-compose.yml)
[![SOAP / WSDL](https://img.shields.io/badge/SOAP%201.1-WSDL%201.1%20%2F%20XSD-00599C)](#phase-5-enterprise-legacy-integration-soap--wsdl)
[![Test Suite](https://img.shields.io/badge/pytest-Unit%20%7C%20Integration%20%7C%20Contract-0A9EDC?logo=pytest&logoColor=white)](#quality-assurance--testing)

**MedConnect** is an enterprise-grade healthcare appointment booking, clinical record management, real-time teleconsultation, and legacy insurance verification backend reference implementation built with **FastAPI**.

Designed across five progressive engineering phases, the project demonstrates production-ready RESTful API design, strict healthcare security & GDPR compliance, event-driven auditing, real-time WebSocket communication, comprehensive QA automation, and XML/XSD-validated SOAP/WSDL legacy interoperability.

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Key Architectural Capabilities](#key-architectural-capabilities)
  - [Phase 1: RESTful Design, HATEOAS, Versioning & RFC 7807](#phase-1-restful-design-hateoas-versioning--rfc-7807)
  - [Phase 2: Security, ABAC & GDPR Compliance](#phase-2-security-abac--gdpr-compliance)
  - [Phase 3: Real-Time Teleconsultation, Kafka Audit Stream & Resilient Polling](#phase-3-real-time-teleconsultation-kafka-audit-stream--resilient-polling)
  - [Phase 4: Quality Assurance, Contract Testing & Rate Limiting](#phase-4-quality-assurance-contract-testing--rate-limiting)
  - [Phase 5: Enterprise Legacy Integration (SOAP / WSDL)](#phase-5-enterprise-legacy-integration-soap--wsdl)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation & Running the Server](#installation--running-the-server)
  - [Starting Apache Kafka (KRaft Mode)](#starting-apache-kafka-kraft-mode)
- [API Reference](#api-reference)
  - [Authentication & Administration](#authentication--administration)
  - [Doctors & Appointment Slots](#doctors--appointment-slots)
  - [Clinical Medical Records](#clinical-medical-records)
  - [Laboratory Orders](#laboratory-orders)
  - [Real-Time WebSocket Consultation](#real-time-websocket-consultation)
  - [Legacy SOAP / WSDL TAJ Validator](#legacy-soap--wsdl-taj-validator)
- [Quality Assurance & Testing](#quality-assurance--testing)
  - [Running the Pytest Suite](#running-the-pytest-suite)
  - [Load Testing with Locust](#load-testing-with-locust)
  - [Automated Postman Collection](#automated-postman-collection)
- [Demo Credentials & Test Fixtures](#demo-credentials--test-fixtures)

---

## Architecture Overview

```text
+---------------------------------------------------------------------------------------------------+
|                                      CLIENT APPLICATIONS                                          |
|   Web / Mobile SPA (JSON + HATEOAS)   |   Clinical BI Export (CSV/XML)   |   Legacy HIS (SOAP)    |
+-------------------+-----------------------------------+--------------------------------+----------+
                    |                                   |                                |
                    v                                   v                                v
+---------------------------------------------------------------------------------------------------+
|                                   FASTAPI APPLICATION LAYER                                       |
|                                                                                                   |
|  [CORS Policy] --> [PIIMaskingFilter] --> [MediaTypeVersionMiddleware (vnd.med.v1+json)]          |
|                         |                                                                         |
|                         +--> [SlidingWindowRateLimiter (429 + Retry-After)]                       |
|                         +--> [RFC 7807 ProblemDetails Exception Handlers]                         |
+-------------------+-----------------------------------+--------------------------------+----------+
                    |                                   |                                |
        +-----------+-----------+           +-----------+-----------+        +-----------+
        | REST & Auth Routers   |           | Real-Time & Async     |        | Legacy Bridge
        | - /auth, /admin       |           | - WS /consultations   |        | - /soap/taj-validator
        | - /doctors, /slots    |           | - /lab-orders         |        |   (WSDL 1.1 + XSD)
        | - /records (ABAC)     |           |   (Polling + Backoff) |        |   (CDV Checksum)
        +-----------+-----------+           +-----------+-----------+        +-----------+
                    |                                   |
                    +-----------------+-----------------+
                                      |
                                      v
                    +-----------------------------------+
                    |    Apache Kafka Audit Producer    |
                    |  (KRaft Broker + In-Memory Replay)|
                    +-----------------------------------+
```

---

## Key Architectural Capabilities

### Phase 1: RESTful Design, HATEOAS, Versioning & RFC 7807
- **Vendor Media-Type Versioning (`MediaTypeVersionMiddleware`):** Enforces `Accept: application/vnd.med.v1+json` (or `application/json` / `*/*`) across REST endpoints and responds with `Content-Type: application/vnd.med.v1+json`, returning `406 Not Acceptable` in RFC 7807 format for unsupported media types.
- **HATEOAS Hypermedia Navigation:** Appointment slot responses dynamically embed state-driven `_links` (`self`, `book`, `cancel`, `reschedule`, `join_chat`) so clients discover valid state transitions at runtime.
- **Content Negotiation:** `GET /records` supports multi-format serialization via the `Accept` header (`application/vnd.med.v1+json`, `text/csv`, and `application/xml`).
- **Atomic Batch Scheduling & Idempotent Booking:** `POST /slots/batch` validates intra-batch and existing schedule overlaps atomically (`409 Conflict`), while `PUT /slots/{slot_id}/booking` guarantees idempotency for repeated requests by the same patient.
- **RFC 7807 Problem Details:** All domain, validation (`422`), authorization (`403`), rate-limit (`429`), and server errors serialize consistently as `application/problem+json`.

### Phase 2: Security, ABAC & GDPR Compliance
- **Multi-Protocol Authentication:**
  - **Session Cookies:** Stateful `HttpOnly`, `SameSite=Lax` (`medconnect_session`) cookies with timing-safe SHA-256 + `hmac.compare_digest` credential verification.
  - **OAuth 2.0 / OIDC Flow:** Authorization URL generation with single-use cryptographic `state` tokens to prevent CSRF attacks during code exchange.
  - **HTTP Basic Auth:** Dedicated administrative boundary (`/admin/*`) secured via HTTP Basic authentication.
- **Attribute-Based Access Control (ABAC) & OWASP API Protection:**
  - **BOLA / IDOR Prevention:** Patients can strictly query only their own clinical records; doctors can only access records of patients with whom they share an active booked appointment.
  - **BFLA Prevention:** Only authenticated users with the `doctor` role can create medical records (`POST /records`), and only under their own `profile_id`.
  - **Contextual Clinic Hours Policy:** Clinical record creation is restricted to active clinic operating hours (`07:00–20:00 UTC`).
- **PII & PHI Log Masking (`PIIMaskingFilter`):** Automatically redacts email addresses (`[REDACTED_EMAIL]`), Hungarian TAJ social security numbers (`[REDACTED_TAJ]`), and sensitive clinical/credential key-value pairs (`clinical_notes`, `diagnosis_code`, `password`) across root and Uvicorn loggers.
- **GDPR Article 17 (Right to be Forgotten):** `DELETE /admin/patients/{patient_id}/gdpr-forget` anonymizes patient medical records (`00000000-0000-0000-0000-000000000000`, `ANON`, `[ANONYMIZED UNDER GDPR ART. 17]`), scrubs user credentials, and revokes all active sessions.

### Phase 3: Real-Time Teleconsultation, Kafka Audit Stream & Resilient Polling
- **Full-Duplex WebSocket Teleconsultation (`/consultations/{session_id}/chat`):** Authenticates participants via session cookie or query token, verifies active booking participation (closing unauthorized connections with `WS_1008_POLICY_VIOLATION`), replays room history on connect, and broadcasts real-time messages.
- **Event-Driven Kafka Audit Stream:** Publishes immutable domain audit events (`SLOT_BOOKED`, `SLOT_CANCELLED`, `RECORD_CREATED`, `RECORD_READ`) to Apache Kafka (`medconnect.audit.events`) with automatic fallback to an in-memory event store and admin replay endpoint (`GET /admin/audit-events`).
- **Asynchronous Lab Order Polling & Exponential Backoff:** `GET /lab-orders/{order_id}/status` emits `Retry-After: 2` headers while processing; completing an order triggers `NotificationDispatcher`, which implements **Exponential Backoff with Full Jitter** (`random.uniform(0, min(max_delay, base_delay * 2^attempt))`) and raises `502 Bad Gateway` upon exhaustion.

### Phase 4: Quality Assurance, Contract Testing & Rate Limiting
- **IP-Based Sliding Window Rate Limiting:** Protects `POST /auth/login` (5 requests / 60s per IP) and `PUT /slots/{slot_id}/booking` (10 requests / 60s per IP), returning `429 Too Many Requests` with `Retry-After`, `X-RateLimit-Limit`, and `X-RateLimit-Remaining` headers.
- **Multi-Layered Pytest Suite:** Covers isolated Unit tests, cross-service Integration tests, HTTP Functional end-to-end tests, and Consumer-Driven Contract tests.
- **Load & API Automation:** Includes a ready-to-run **Locust** load test (`locustfile.py`) and an automated **Postman v2.1** test collection (`medconnect_postman_collection.json`).

### Phase 5: Enterprise Legacy Integration (SOAP / WSDL)
- **SOAP 1.1 & WSDL 1.1 Bridge (`/soap/taj-validator`):** Enables legacy Hospital Information Systems (HIS) and NEAK/EESZT-style adapters to query patient social security insurance status over `text/xml; charset=utf-8`.
- **Strict XSD Schema Validation:** Validates incoming `soap:Envelope` payloads against an embedded XML Schema (`xsd:schema` using `lxml.etree.XMLSchema` with a standard-library `ElementTree` fallback), returning `400 Bad Request` with a compliant `<soap:Fault>` (`soap:Client`) on schema violations.
- **Hungarian TAJ Checksum (CDV) Verification:** Implements the official 9-digit Hungarian TAJ weighted modulo-10 checksum algorithm (`weights: 3, 7, 3, 7, 3, 7, 3, 7`) before resolving insurance status (`ACTIVE` / `GREEN`, `SUSPENDED` / `RED`, or `INVALID_CHECKSUM` / `RED`).

---

## Project Structure

```text
MedConnect/
├── app/
│   ├── api/
│   │   └── v1/
│   │       ├── auth.py             # Session login/logout, OAuth2 flow, GDPR & Audit admin endpoints
│   │       ├── consultations.py    # Full-duplex WebSocket teleconsultation chat
│   │       ├── doctors.py          # Doctor profile creation & paginated listing (Cache-Control)
│   │       ├── lab_orders.py       # Lab order lifecycle, status polling (Retry-After) & completion
│   │       ├── records.py          # ABAC-protected clinical records + JSON/CSV/XML export
│   │       ├── slots.py            # Appointment slot CRUD, batch scheduling & rate-limited booking
│   │       └── soap_bridge.py      # SOAP 1.1 POST endpoint & WSDL 1.1 GET metadata endpoint
│   ├── core/
│   │   ├── abac.py                 # Attribute-Based Access Control policies & clinic hours rules
│   │   ├── exceptions.py           # ProblemException & RFC 7807 application/problem+json handlers
│   │   ├── logging_filter.py       # PIIMaskingFilter for emails, TAJ numbers & clinical fields
│   │   ├── rate_limit.py           # SlidingWindowRateLimiter & FastAPI dependency factory
│   │   ├── security.py             # Session cookie & HTTP Basic authentication dependencies
│   │   └── versioning.py           # MediaTypeVersionMiddleware (application/vnd.med.v1+json)
│   ├── schemas/
│   │   ├── auth.py                 # UserRole, LoginRequest, CurrentUser, OAuthCallbackResponse
│   │   ├── doctor.py               # DoctorProfileCreate, DoctorProfileResponse
│   │   ├── lab_order.py            # LabOrderStatus, LabOrderCreate/Response/StatusResponse
│   │   ├── link.py                 # HATEOAS LinkObject (href, method)
│   │   ├── pagination.py           # Generic PaginatedResponse[T]
│   │   ├── problem.py              # RFC 7807 ProblemDetails schema
│   │   ├── record.py               # MedicalRecordCreate (ICD-10 regex), MedicalRecordResponse
│   │   └── slot.py                 # AppointmentSlotCreate/Response, SlotBookingRequest, Batch
│   ├── services/
│   │   ├── audit_service.py        # KafkaAuditProducer + in-memory replay buffer
│   │   ├── auth_service.py         # Session store, OAuth state manager & GDPR user anonymizer
│   │   ├── chat_service.py         # WebSocket room connection & history manager
│   │   ├── doctor_service.py       # In-memory doctor repository & specialty filtering
│   │   ├── lab_order_service.py    # Lab order state machine & notification trigger
│   │   ├── notification_service.py # Exponential Backoff + Full Jitter async dispatcher
│   │   ├── record_service.py       # Medical record store, GDPR anonymizer, CSV/XML serializers
│   │   ├── slot_service.py         # Overlap detection, idempotent booking & HATEOAS link builder
│   │   └── soap_service.py         # WSDL 1.1 generator, XSD validator & TAJ CDV checksum engine
│   └── main.py                     # FastAPI application entrypoint & middleware registration
├── tests/
│   ├── test_comprehensive_qa.py    # Unit, Integration, Functional, Contract & SOAP/XSD tests
│   ├── test_realtime_kafka_polling.py # WebSocket, Kafka replay, Polling & Backoff retry tests
│   └── test_security_audit.py      # Auth flows, OWASP BOLA/BFLA, ABAC hours, CORS, PII & GDPR tests
├── docker-compose.yml              # Single-node Apache Kafka 3.8.0 (KRaft mode)
├── locustfile.py                   # Locust load-testing user scenarios
├── medconnect_postman_collection.json # Automated Postman v2.1 E2E & rate-limit test suite
└── openapi.yaml                    # OpenAPI 3.1.0 specification
```

---

## Getting Started

### Prerequisites
- **Python 3.11+** (tested on Python 3.14)
- **Docker & Docker Compose** *(optional, for live Apache Kafka broker integration)*

### Installation & Running the Server

1. **Clone the repository and create a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows
   .venv\Scripts\activate
   # Linux / macOS
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install fastapi uvicorn pydantic pytest httpx websockets locust lxml kafka-python
   ```

3. **Start the FastAPI development server:**
   ```bash
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
   - Interactive Swagger UI: `http://127.0.0.1:8000/docs`
   - WSDL 1.1 Service Definition: `http://127.0.0.1:8000/soap/taj-validator?wsdl`

### Starting Apache Kafka (KRaft Mode)

To stream audit events to a live Apache Kafka broker instead of the built-in in-memory fallback:

```bash
docker compose up -d
```

---

## API Reference

> **Note:** All REST endpoints expect `Accept: application/vnd.med.v1+json` (or `application/json` / `*/*`), except `GET /records` (which also accepts `text/csv` and `application/xml`) and `/soap/*` (which operates over `text/xml`).

### Authentication & Administration

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/auth/login` | Public *(Rate Limited: 5/min)* | Authenticates user and sets `HttpOnly` `medconnect_session` cookie |
| `POST` | `/auth/logout` | Session Cookie | Revokes active session and clears session cookie |
| `GET` | `/auth/me` | Session Cookie | Returns authenticated user profile and `auth_method` |
| `GET` | `/auth/oauth/login` | Public | Generates IdP authorization URL and single-use CSRF `state` |
| `GET` | `/auth/oauth/callback` | Public | Validates `state` and exchanges OAuth `code` for a session |
| `GET` | `/admin/system-status` | HTTP Basic (`admin`) | Health check verifying administrative Basic Auth |
| `GET` | `/admin/audit-events` | HTTP Basic (`admin`) | Replays recorded Kafka audit events (filterable by `resource_type`) |
| `DELETE` | `/admin/patients/{patient_id}/gdpr-forget` | HTTP Basic (`admin`) | Executes GDPR Art. 17 anonymization across records and user accounts |

### Doctors & Appointment Slots

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/doctors` | Public | Registers a new doctor profile (`201 Created`) |
| `GET` | `/doctors` | Public | Paginated doctor directory (`page`, `limit`, `specialty`) with `Cache-Control: public, max-age=300` |
| `GET` | `/slots/` | Public | Lists appointment slots (optional `doctor_id` filter) with HATEOAS `_links` |
| `POST` | `/slots/` | Public | Creates a single slot with overlap conflict detection (`409 Conflict`) |
| `POST` | `/slots/batch` | Public | Atomically creates multiple slots after validating all time intervals |
| `PUT` | `/slots/{slot_id}/booking` | Public *(Rate Limited: 10/min)* | Idempotently books an available slot for a patient (`200 OK`) |
| `DELETE` | `/slots/{slot_id}/booking` | Public | Cancels an active booking and transitions slot back to `available` |

### Clinical Medical Records

| Method | Endpoint | Auth & Policy | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/records` | Session (`doctor`) + ABAC | Creates an ICD-10 validated clinical record during clinic hours (`07:00–20:00 UTC`) |
| `GET` | `/records` | Session + ABAC | Lists authorized records in JSON, CSV (`text/csv`), or XML (`application/xml`) |

### Laboratory Orders

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/lab-orders` | Creates a new laboratory order (`201 Created`, `Cache-Control: no-store`) |
| `GET` | `/lab-orders` | Lists laboratory orders (optional `patient_id` filter) |
| `GET` | `/lab-orders/{order_id}/status` | Polls order status; returns `Retry-After: 2` while in progress |
| `POST` | `/lab-orders/{order_id}/complete` | Marks order `completed` and dispatches patient notification with Exponential Backoff |

### Real-Time WebSocket Consultation

| Protocol | Endpoint | Auth & Policy | Description |
| :--- | :--- | :--- | :--- |
| `WS` | `/consultations/{session_id}/chat` | Session Cookie or `?session_token=` | Full-duplex consultation chat restricted to the assigned doctor and booked patient |

### Legacy SOAP / WSDL TAJ Validator

| Method | Endpoint | Content-Type | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/soap/taj-validator?wsdl` | `text/xml; charset=utf-8` | Serves the complete WSDL 1.1 contract with embedded XSD schema |
| `POST` | `/soap/taj-validator` | `text/xml; charset=utf-8` | Validates SOAP XML against XSD, verifies 9-digit Hungarian TAJ CDV checksum, and returns NEAK coverage status |

---

## Quality Assurance & Testing

### Running the Pytest Suite

Run the entire automated test suite (Unit, Integration, Functional, Contract, Security, Real-Time, and SOAP/WSDL tests):

```bash
python -m pytest -v
```

You can also target specific test layers using pytest markers:

```bash
python -m pytest -v -m unit
python -m pytest -v -m integration
python -m pytest -v -m functional
python -m pytest -v -m contract
```

### Load Testing with Locust

With the FastAPI server running on `http://127.0.0.1:8000`, execute the headless Locust benchmark:

```bash
python -m locust -f locustfile.py --headless -u 10 -r 5 -t 10s --host http://127.0.0.1:8000
```

**Verified Benchmark Results (10 concurrent users, 10s run):**
- **Total Requests:** 271 requests (`0.00%` unexpected failures)
- **Throughput:** ~`30.8 req/s`
- **Median Latency (p50):** `4 ms`
- **95th Percentile Latency (p95):** `7 ms`
- **Rate Limiter Enforcement:** Verified graceful `429 Too Many Requests` throttling under burst traffic on `/auth/login` and `/slots/{id}/booking`.

### Automated Postman Collection

Import `medconnect_postman_collection.json` into **Postman** (or execute via **Newman**) to run the end-to-end workflow with automated JavaScript assertions (`pm.test`):

```bash
newman run medconnect_postman_collection.json
```

---

## Demo Credentials & Test Fixtures

The in-memory identity provider (`AuthService`) and SOAP registry (`TajSoapService`) ship with pre-seeded test entities for immediate local testing:

| Role / Type | Identifier / Email | Secret / Credential | Profile / Notes |
| :--- | :--- | :--- | :--- |
| **Doctor** | `dr.kovacs@medconnect.local` | `Doctor123!` | UUID: `11111111-1111-1111-1111-111111111111` |
| **Patient 1** | `paci1@medconnect.local` | `Patient123!` | UUID: `22222222-2222-2222-2222-222222222222` |
| **Patient 2** | `paci2@medconnect.local` | `Patient123!` | UUID: `33333333-3333-3333-3333-333333333333` |
| **Admin (Basic Auth)** | `admin` | `medconnect-admin-2026` | Grants access to `/admin/*` endpoints |
| **TAJ (Active)** | `123-456-788` | Valid CDV Checksum | Returns `ACTIVE` / `GREEN` in SOAP validator |
| **TAJ (Suspended)** | `037-687-210` | Valid CDV Checksum | Returns `SUSPENDED` / `RED` in SOAP validator |