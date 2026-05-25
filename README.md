# Closira Backend Assignment

This repository contains a lightweight backend service simulating Closira’s core customer enquiry-handling workflow. It exposes a REST API to ingest enquiries, process them asynchronously, schedule follow-ups, escalate to human agents, and retrieve full timelines.

## Setup and Run Instructions

### Requirements

- Python 3.9+

### Installation

1. Clone the repository and navigate to the backend directory.
2. Create and activate a virtual environment:

   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows use: venv\Scripts\activate
   ```

3. Install the required dependencies:

   ```bash
   pip install fastapi uvicorn pydantic
   ```

4. Start the development server:

   ```bash
   uvicorn main:app --reload
   ```

5. Access the auto-generated Swagger UI documentation at: `http://localhost:8000/docs`

## Engineering Decisions & Trade-offs

### 1. Database Choice: SQLite

For this prototype, **SQLite** was chosen. It allows the project to be entirely self-contained without requiring reviewers to spin up external Docker containers or install a database server. It correctly handles the schema and demonstrates standard SQL operations.
**Trade-off:** SQLite lacks the concurrency capabilities of PostgreSQL. In a real-world production environment handling heavy inbound customer messages simultaneously, a migration to **PostgreSQL** alongside an async ORM like SQLAlchemy/SQLModel would be implemented.

### 2. Async Processing: FastAPI BackgroundTasks vs Celery

I opted for **FastAPI BackgroundTasks** for this assignment. Because the background processing requirements here are minimal (matching keywords and updating a database row), `BackgroundTasks` achieves this without the operational overhead of setting up a message broker (like Redis or RabbitMQ) and separate worker processes.
**Trade-off:** `BackgroundTasks` run in the same event loop process and are ephemeral. If the server crashes, queued tasks are lost. For a production system where reliability, retries, and distributed load processing are critical, **Celery** would be the clear winner.

### 3. Application Structure

Currently, the application resides entirely in `main.py`. This was done to keep the prototype clean, readable, and centralized for the review process.
However, **in a real production system**, I would implement sensible module separation into folders to maintain scalability. An ideal structure would look like:

- `routers/` for API endpoint separation.
- `models.py` for Pydantic and database schemas.
- `database.py` for connection dependency injection and lifecycle handling.
- `tasks.py` for background job logic.

### 4. Structured Logging

JSON-formatted structured logging is implemented. This makes it significantly easier to integrate with observability tools like Datadog, ELK, or CloudWatch, allowing us to query exact properties (e.g., `status`, `sop_matched`, `enquiry_id`).
## Product & Domain Understanding: SOPs

To ensure this backend isn't just technically sound but also solves the core business problem for SMBs, I implemented a robust **Standard Operating Procedure (SOP)** matching system. 

In the context of Closira, an SOP acts as the automated "playbook" for routing and responding to common customer intents without needing a human receptionist. The async background task currently triages incoming messages into the following categories:

- **Booking SOP:** Identifies intents related to scheduling (keywords: *book, appointment*) and responds with a calendar link.
- **Pricing SOP:** Identifies intents related to cost (keywords: *price, cost*) and provides standard pricing tiers.
- **Complaint SOP (De-escalation):** Identifies frustrated customers (keywords: *angry, complain, manager*) and issues an immediate apology to de-escalate the situation.
- **After-Hours SOP:** Identifies availability questions (keywords: *hours, time*) and informs the customer of operating hours.
- **System Escalation (Edge Cases):** If a message intent is completely unknown or complex, the system safely defaults to an `escalated` status. This guarantees that unhandled edge cases are immediately flagged for human intervention rather than getting stuck in an automated loop

## API Testing

A `test_api.http` file is included in this repository. You can use the VS Code REST Client extension to execute the requests directly, or use it as a reference payload structure for Postman / cURL.
#
