import sqlite3
import logging
import json
import asyncio
from datetime import datetime
from uuid import uuid4
from typing import Optional, List
from enum import Enum
from fastapi import FastAPI, BackgroundTasks, HTTPException, Path, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from contextlib import closing

# ==========================================
# 1. SETUP & CONFIGURATION
# ==========================================

# Configure structured JSON logging
class JSONFormatter(logging.Formatter):
    def format(self, record):
        log_record = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "message": record.getMessage(),
            "module": record.module
        }
        if hasattr(record, "extra_data"):
            log_record.update(record.extra_data)
        return json.dumps(log_record)

logger = logging.getLogger("closira_backend")
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.setFormatter(JSONFormatter())
logger.addHandler(handler)

DB_PATH = "closira.db"

app = FastAPI(
    title="Closira Backend API",
    description="API for handling inbound customer enquiries.",
    version="1.0.0"
)

# ==========================================
# 2. DATABASE INITIALIZATION
# ==========================================

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def init_db():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        cursor = conn.cursor()
        # Enquiries Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS enquiries (
                id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                channel TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL,
                matched_sop TEXT,
                suggested_response TEXT,
                created_at TEXT NOT NULL
            )
        ''')
        # History/Events Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                enquiry_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                event_details TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY(enquiry_id) REFERENCES enquiries(id)
            )
        ''')
        conn.commit()

init_db()

# ==========================================
# 3. PYDANTIC MODELS
# ==========================================

class ChannelEnum(str, Enum):
    whatsapp = "whatsapp"
    email = "email"
    call = "call"

class EnquiryCreate(BaseModel):
    customer_name: str = Field(..., example="John Doe")
    channel: ChannelEnum = Field(..., example="whatsapp", description="whatsapp, email, or call")
    message: str = Field(..., example="I want to book an appointment.")

class FollowUpCreate(BaseModel):
    delay_minutes: int = Field(..., example=60)
    message_template: Optional[str] = Field(None, example="Hi, following up on your request.")

class EscalateCreate(BaseModel):
    reason: str = Field(..., example="Customer is angry about pricing.")

# ==========================================
# 4. BACKGROUND TASK (ASYNC WORKER)
# ==========================================

async def process_enquiry_task(enquiry_id: str, message: str):
    """
    Simulates async processing, keyword matching for SOPs, and database updates.
    """
    # Simulate network/processing delay
    await asyncio.sleep(2)
    
    msg_lower = message.lower()
    sop_matched = None
    suggested_response = None
    new_status = "qualified"

    # Basic Keyword Logic
    if "book" in msg_lower or "appointment" in msg_lower:
        sop_matched = "Booking SOP"
        suggested_response = "Here is our calendar link to book a slot."
    elif "price" in msg_lower or "cost" in msg_lower:
        sop_matched = "Pricing SOP"
        suggested_response = "Our standard pricing starts at $99. See attached PDF."
    elif "complain" in msg_lower or "angry" in msg_lower or "manager" in msg_lower:
        sop_matched = "Complaint SOP"
        suggested_response = "I apologize for the frustration. A manager will reach out shortly."
    elif "hours" in msg_lower or "time" in msg_lower:
        sop_matched = "After-Hours SOP"
        suggested_response = "Our business hours are 9 AM to 5 PM, Monday to Friday."
    else:
        sop_matched = None
        suggested_response = None
        new_status = "escalated"

    timestamp = datetime.utcnow().isoformat()

    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            # Update Enquiry
            cursor.execute('''
                UPDATE enquiries 
                SET status = ?, matched_sop = ?, suggested_response = ? 
                WHERE id = ?
            ''', (new_status, sop_matched, suggested_response, enquiry_id))
            
            # Log History Event
            event_details = json.dumps({"sop": sop_matched, "response": suggested_response})
            cursor.execute('''
                INSERT INTO history (enquiry_id, event_type, event_details, timestamp)
                VALUES (?, ?, ?, ?)
            ''', (enquiry_id, "SOP_MATCHED" if sop_matched else "ESCALATED_BY_SYSTEM", event_details, timestamp))
            
            conn.commit()

        # Log event
        logger.info("Processed enquiry asynchronously", extra={
            "extra_data": {
                "enquiry_id": enquiry_id,
                "sop_matched": sop_matched,
                "status": new_status
            }
        })
    except Exception as e:
        logger.error(f"Failed to process task: {e}")

# ==========================================
# 5. API ENDPOINTS
# ==========================================

@app.get("/", include_in_schema=False)
async def root():
    """Redirect root to the API documentation."""
    return RedirectResponse(url="/docs")

@app.post("/enquiry", status_code=202)
async def create_enquiry(enquiry: EnquiryCreate, background_tasks: BackgroundTasks, db: sqlite3.Connection = Depends(get_db)):
    """Create a new inbound customer enquiry and trigger background processing."""
    enquiry_id = f"enq_{uuid4().hex[:8]}"
    timestamp = datetime.utcnow().isoformat()
    
    try:
        with db as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO enquiries (id, customer_name, channel, message, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (enquiry_id, enquiry.customer_name, enquiry.channel.value, enquiry.message, "new", timestamp))
            
            cursor.execute('''
                INSERT INTO history (enquiry_id, event_type, event_details, timestamp)
                VALUES (?, ?, ?, ?)
            ''', (enquiry_id, "ENQUIRY_CREATED", json.dumps({"channel": enquiry.channel.value}), timestamp))
            conn.commit()
            
        # Trigger Async Job
        background_tasks.add_task(process_enquiry_task, enquiry_id, enquiry.message)
        
        logger.info("Enquiry created", extra={"extra_data": {"enquiry_id": enquiry_id}})
        return {"job_id": enquiry_id, "status": "processing_started"}
        
    except Exception as e:
        logger.error(f"Database error: {e}")
        raise HTTPException(status_code=500, detail="Internal server error while saving enquiry.")

@app.post("/enquiry/{id}/follow-up")
async def schedule_follow_up(id: str, payload: FollowUpCreate, db: sqlite3.Connection = Depends(get_db)):
    """Schedule a follow-up for an open enquiry."""
    timestamp = datetime.utcnow().isoformat()
    try:
        with db as conn:
            cursor = conn.cursor()
            # Verify exists
            cursor.execute("SELECT id FROM enquiries WHERE id = ?", (id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Enquiry not found.")
                
            details = json.dumps({"delay_minutes": payload.delay_minutes, "message": payload.message_template})
            cursor.execute('''
                INSERT INTO history (enquiry_id, event_type, event_details, timestamp)
                VALUES (?, ?, ?, ?)
            ''', (id, "FOLLOW_UP_SCHEDULED", details, timestamp))
            conn.commit()
            
        logger.info("Follow-up scheduled", extra={"extra_data": {"enquiry_id": id, "delay": payload.delay_minutes}})
        return {"status": "success", "message": f"Follow-up scheduled in {payload.delay_minutes} mins."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to schedule follow-up.")

@app.post("/enquiry/{id}/escalate")
async def escalate_enquiry(id: str, payload: EscalateCreate, db: sqlite3.Connection = Depends(get_db)):
    """Mark an enquiry as escalated to a human agent."""
    timestamp = datetime.utcnow().isoformat()
    try:
        with db as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM enquiries WHERE id = ?", (id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Enquiry not found.")
                
            cursor.execute("UPDATE enquiries SET status = 'escalated' WHERE id = ?", (id,))
            cursor.execute('''
                INSERT INTO history (enquiry_id, event_type, event_details, timestamp)
                VALUES (?, ?, ?, ?)
            ''', (id, "ESCALATED_BY_HUMAN", json.dumps({"reason": payload.reason}), timestamp))
            conn.commit()
            
        logger.info("Escalation triggered", extra={"extra_data": {"enquiry_id": id, "reason": payload.reason}})
        return {"status": "success", "message": "Enquiry escalated successfully."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to escalate.")

@app.get("/enquiry/{id}/history")
async def get_history(id: str, db: sqlite3.Connection = Depends(get_db)):
    """Return the full conversation history and status timeline."""
    cursor = db.cursor()
    
    # Get parent details
    cursor.execute("SELECT * FROM enquiries WHERE id = ?", (id,))
    enquiry = cursor.fetchone()
    if not enquiry:
        raise HTTPException(status_code=404, detail="Enquiry not found.")
        
    # Get timeline
    cursor.execute("SELECT event_type, event_details, timestamp FROM history WHERE enquiry_id = ? ORDER BY timestamp ASC", (id,))
    history = [dict(row) for row in cursor.fetchall()]
    
    # Parse JSON details safely
    for event in history:
        if event['event_details']:
            event['event_details'] = json.loads(event['event_details'])
            
    return {
        "enquiry": dict(enquiry),
        "timeline": history
    }

@app.get("/health")
async def health_check(db: sqlite3.Connection = Depends(get_db)):
    """Health check for the API and DB connection."""
    db_status = "healthy"
    try:
        db.execute("SELECT 1")
    except Exception:
        db_status = "unhealthy"
        
    return {
        "status": "online" if db_status == "healthy" else "degraded",
        "database": db_status,
        "timestamp": datetime.utcnow().isoformat()
    }