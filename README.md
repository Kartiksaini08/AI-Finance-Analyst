# AI Analyst

AI Analyst is a full-stack portfolio intelligence app for retail investors. It combines live market data, AI-assisted equity research, portfolio analytics, watchlists, alerts, transaction tracking, and daily briefings inside one workflow-focused product.

The project started as a monolithic Flask app and was progressively rebuilt into a modular, test-backed, Dockerized application with PostgreSQL, migrations, production hardening, and a richer user experience across the core analyst flows.

## What It Does

- Search stocks and generate AI-backed research summaries
- Track user-specific portfolios, transactions, cost basis, and profit/loss
- Build and rank watchlists with AI support
- Compare multiple stocks side by side
- Create price alerts and review notification history
- Generate AI portfolio reviews and rebalancing suggestions
- Export portfolio reports as PDF
- Run with PostgreSQL, Docker Compose, migrations, health checks, and automated tests

## Why This Project Stands Out

- End-to-end product thinking: not just isolated APIs, but a usable investor workflow
- AI features integrated into portfolio, watchlist, compare, and chat experiences
- Production-minded backend: PostgreSQL, Alembic migrations, Docker, Gunicorn, health endpoints
- Performance and resilience work: market quote caching, stale-data fallback, batched quote reads
- Real UX iteration: dashboard polish, mobile improvements, loading states, skeletons, autocomplete suggestions
- Automated tests for auth, portfolio flows, alerts, rebalancing, stock detail, production hardening, and market data behavior

## Core Features

### Market Research
- Stock search with suggestion dropdowns
- Quote lookup with cache metadata and stale fallback handling
- Stock detail pages with price history and recent AI notes

### AI Workflows
- AI stock analysis
- AI stock comparison verdicts
- AI daily briefing
- AI portfolio review
- AI rebalancing review
- Floating AI chatbot with contextual portfolio awareness

### Portfolio Management
- Per-user portfolio tracking
- Buy and sell transaction logging
- Cost basis and unrealized/realized P/L support
- Portfolio analytics and holdings charts
- Sector allocation and concentration visibility

### Monitoring
- Watchlist management
- AI watchlist ranking
- Price alerts
- Notification center and alert history
- Background alert checking
- Optional email notifications for triggered alerts

## Architecture

```text
Flask app
|-- routes
|   |-- main_routes.py
|   |-- ai_routes.py
|   `-- portfolio_routes.py
|-- services
|   |-- ai_module.py
|   |-- portfolio_analytics.py
|   |-- rebalancing.py
|   |-- alert_worker.py
|   `-- rate_limit.py
|-- utils
|   `-- utils.py
|-- models
|   `-- models.py
`-- extensions.py
```

## Tech Stack

- Backend: Flask, SQLAlchemy, Flask-JWT-Extended, Flask-Migrate, Flask-Caching
- Database: PostgreSQL
- AI Providers: Gemini, OpenAI-compatible integration path
- Market Data: Alpha Vantage with cache-backed fallback behavior
- Frontend: Jinja templates, Bootstrap, custom CSS, vanilla JavaScript, Chart.js
- Infra: Docker, Docker Compose, Gunicorn
- Testing: Pytest

## Engineering Highlights

- Migrated from a single-file Flask app to modular blueprints and service layers
- Replaced legacy SQLite persistence with PostgreSQL and Alembic migrations
- Added one-time SQLite to PostgreSQL data migration tooling
- Hardened runtime config for production with startup validation
- Added lightweight API rate limiting for auth and AI-heavy endpoints
- Added liveness/readiness endpoints for container orchestration and deployment checks
- Introduced last-known-good market quote cache with stale-data handling

## Local Setup

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd ai-analyst
```

### 2. Configure environment variables

Use `.env.example` as the template and create your own `.env`.

Required values include:
- `DATABASE_URL`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `SECRET_KEY`
- `JWT_SECRET_KEY`
- `GEMINI_API_KEY` or another active AI provider key
- `ALPHA_VANTAGE_API_KEY`

### 3. Run with Docker

```bash
docker compose up --build
```

Open:

```text
http://127.0.0.1:5000/
```

## Tests

Run the test suite with:

```bash
python -m pytest
```

## Production Readiness

This project includes:

- PostgreSQL-only persistent database support
- Alembic migrations
- Gunicorn config
- Dockerized deployment path
- Liveness and readiness endpoints
- Production config validation
- Secure production cookie settings
- Basic rate limiting on auth and AI endpoints

## Notes for Recruiters

This project reflects more than feature implementation. It shows iterative product engineering:

- taking a rough prototype and turning it into a structured application
- improving data reliability and failure handling
- balancing AI integration with fallback behavior when providers are unavailable
- shipping both backend correctness and frontend polish
- preparing the app for real deployment rather than stopping at a local demo

## Future Improvements

- Public cloud deployment
- Stronger market data provider strategy beyond free-tier limits
- Deeper observability and monitoring
- More advanced analytics and onboarding flows
- Richer AI agent workflows for portfolio decision support

## License

This project is intended as a portfolio project and learning showcase.
