from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, status, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import StreamingResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Optional, Literal
from datetime import datetime, timezone, timedelta
from passlib.context import CryptContext
from jose import JWTError, jwt
import os
import logging
from pathlib import Path
import uuid
import io

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]
fs = AsyncIOMotorGridFSBucket(db)

# Security
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()
SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 43200  # 30 days

# WebSocket connections manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass

manager = ConnectionManager()

# Models
class UserBase(BaseModel):
    email: EmailStr
    name: str
    role: Literal["client", "operator", "admin"] = "client"

class UserCreate(UserBase):
    password: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class User(UserBase):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Token(BaseModel):
    access_token: str
    token_type: str
    user: User

class SpecialtyCreate(BaseModel):
    name: str
    description: Optional[str] = None

class Specialty(SpecialtyCreate):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ScheduleCreate(BaseModel):
    specialty_id: str
    date: str  # YYYY-MM-DD
    time: str  # HH:MM
    is_available: bool = True

class Schedule(ScheduleCreate):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class AppointmentCreate(BaseModel):
    specialty_id: str
    schedule_id: str
    notes: Optional[str] = None

class Appointment(AppointmentCreate):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_id: str
    client_name: str
    status: str = "scheduled"  # scheduled, confirmed, cancelled, completed
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    specialty_name: Optional[str] = None
    date: Optional[str] = None
    time: Optional[str] = None

class ExamCreate(BaseModel):
    client_id: str
    title: str
    description: Optional[str] = None

class Exam(ExamCreate):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    file_id: str
    filename: str
    uploaded_by: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    client_name: Optional[str] = None

# Helper functions
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    
    user_dict = await db.users.find_one({"id": user_id}, {"_id": 0})
    if user_dict is None:
        raise credentials_exception
    return User(**user_dict)

# Create the main app
app = FastAPI()
api_router = APIRouter(prefix="/api")

# Auth endpoints
@api_router.post("/auth/register", response_model=Token)
async def register(user_data: UserCreate):
    # Check if user exists
    existing_user = await db.users.find_one({"email": user_data.email}, {"_id": 0})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email já cadastrado")
    
    # Create user
    user_dict = user_data.model_dump(exclude={"password"})
    user = User(**user_dict)
    
    # Hash password
    hashed_password = get_password_hash(user_data.password)
    
    # Save to DB
    doc = user.model_dump()
    doc['password'] = hashed_password
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.users.insert_one(doc)
    
    # Create token
    access_token = create_access_token(
        data={"sub": user.id},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    
    return Token(access_token=access_token, token_type="bearer", user=user)

@api_router.post("/auth/login", response_model=Token)
async def login(credentials: UserLogin):
    user_dict = await db.users.find_one({"email": credentials.email}, {"_id": 0})
    if not user_dict:
        raise HTTPException(status_code=401, detail="Email ou senha incorretos")
    
    if not verify_password(credentials.password, user_dict['password']):
        raise HTTPException(status_code=401, detail="Email ou senha incorretos")
    
    user = User(**user_dict)
    
    access_token = create_access_token(
        data={"sub": user.id},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    
    return Token(access_token=access_token, token_type="bearer", user=user)

@api_router.get("/auth/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user

# Users endpoints
@api_router.get("/users", response_model=List[User])
async def get_users(current_user: User = Depends(get_current_user)):
    if current_user.role not in ["admin", "operator"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    users = await db.users.find({}, {"_id": 0, "password": 0}).to_list(1000)
    for user in users:
        if isinstance(user.get('created_at'), str):
            user['created_at'] = datetime.fromisoformat(user['created_at'])
    return users

@api_router.get("/users/clients", response_model=List[User])
async def get_clients(current_user: User = Depends(get_current_user)):
    if current_user.role not in ["admin", "operator"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    clients = await db.users.find({"role": "client"}, {"_id": 0, "password": 0}).to_list(1000)
    for client in clients:
        if isinstance(client.get('created_at'), str):
            client['created_at'] = datetime.fromisoformat(client['created_at'])
    return clients

# Specialties endpoints
@api_router.post("/specialties", response_model=Specialty)
async def create_specialty(specialty_data: SpecialtyCreate, current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    specialty = Specialty(**specialty_data.model_dump())
    doc = specialty.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.specialties.insert_one(doc)
    return specialty

@api_router.get("/specialties", response_model=List[Specialty])
async def get_specialties():
    specialties = await db.specialties.find({}, {"_id": 0}).to_list(1000)
    for spec in specialties:
        if isinstance(spec.get('created_at'), str):
            spec['created_at'] = datetime.fromisoformat(spec['created_at'])
    return specialties

@api_router.delete("/specialties/{specialty_id}")
async def delete_specialty(specialty_id: str, current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    result = await db.specialties.delete_one({"id": specialty_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Especialidade não encontrada")
    return {"message": "Especialidade deletada"}

# Schedules endpoints
@api_router.post("/schedules", response_model=Schedule)
async def create_schedule(schedule_data: ScheduleCreate, current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    schedule = Schedule(**schedule_data.model_dump())
    doc = schedule.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.schedules.insert_one(doc)
    return schedule

@api_router.get("/schedules/available")
async def get_available_schedules(specialty_id: Optional[str] = None, date: Optional[str] = None):
    query = {"is_available": True}
    if specialty_id:
        query["specialty_id"] = specialty_id
    if date:
        query["date"] = date
    
    schedules = await db.schedules.find(query, {"_id": 0}).sort("date", 1).sort("time", 1).to_list(1000)
    for schedule in schedules:
        if isinstance(schedule.get('created_at'), str):
            schedule['created_at'] = datetime.fromisoformat(schedule['created_at'])
    return schedules

@api_router.get("/schedules", response_model=List[Schedule])
async def get_all_schedules(current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    schedules = await db.schedules.find({}, {"_id": 0}).sort("date", 1).to_list(1000)
    for schedule in schedules:
        if isinstance(schedule.get('created_at'), str):
            schedule['created_at'] = datetime.fromisoformat(schedule['created_at'])
    return schedules

@api_router.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str, current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    result = await db.schedules.delete_one({"id": schedule_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Horário não encontrado")
    return {"message": "Horário deletado"}

# Appointments endpoints
@api_router.post("/appointments", response_model=Appointment)
async def create_appointment(appointment_data: AppointmentCreate, current_user: User = Depends(get_current_user)):
    # Check if schedule is available
    schedule = await db.schedules.find_one({"id": appointment_data.schedule_id, "is_available": True}, {"_id": 0})
    if not schedule:
        raise HTTPException(status_code=400, detail="Horário não disponível")
    
    # Get specialty info
    specialty = await db.specialties.find_one({"id": appointment_data.specialty_id}, {"_id": 0})
    if not specialty:
        raise HTTPException(status_code=404, detail="Especialidade não encontrada")
    
    # Create appointment
    appointment = Appointment(
        **appointment_data.model_dump(),
        client_id=current_user.id,
        client_name=current_user.name,
        specialty_name=specialty['name'],
        date=schedule['date'],
        time=schedule['time']
    )
    
    doc = appointment.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.appointments.insert_one(doc)
    
    # Mark schedule as unavailable
    await db.schedules.update_one(
        {"id": appointment_data.schedule_id},
        {"$set": {"is_available": False}}
    )
    
    # Broadcast update via WebSocket
    await manager.broadcast({"type": "appointment_created", "appointment": doc})
    
    return appointment

@api_router.get("/appointments", response_model=List[Appointment])
async def get_appointments(current_user: User = Depends(get_current_user)):
    if current_user.role == "client":
        query = {"client_id": current_user.id}
    else:
        query = {}
    
    appointments = await db.appointments.find(query, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for appt in appointments:
        if isinstance(appt.get('created_at'), str):
            appt['created_at'] = datetime.fromisoformat(appt['created_at'])
    return appointments

@api_router.patch("/appointments/{appointment_id}/status")
async def update_appointment_status(appointment_id: str, status: str, current_user: User = Depends(get_current_user)):
    if current_user.role not in ["admin", "operator"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    result = await db.appointments.update_one(
        {"id": appointment_id},
        {"$set": {"status": status}}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado")
    
    # Broadcast update
    await manager.broadcast({"type": "appointment_updated", "appointment_id": appointment_id, "status": status})
    
    return {"message": "Status atualizado"}

@api_router.delete("/appointments/{appointment_id}")
async def cancel_appointment(appointment_id: str, current_user: User = Depends(get_current_user)):
    appointment = await db.appointments.find_one({"id": appointment_id}, {"_id": 0})
    if not appointment:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado")
    
    # Check permission
    if current_user.role == "client" and appointment['client_id'] != current_user.id:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    # Delete appointment
    await db.appointments.delete_one({"id": appointment_id})
    
    # Make schedule available again
    await db.schedules.update_one(
        {"id": appointment['schedule_id']},
        {"$set": {"is_available": True}}
    )
    
    # Broadcast update
    await manager.broadcast({"type": "appointment_cancelled", "appointment_id": appointment_id})
    
    return {"message": "Agendamento cancelado"}

# Exams endpoints
@api_router.post("/exams/upload")
async def upload_exam(
    client_id: str = File(...),
    title: str = File(...),
    description: str = File(""),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user)
):
    if current_user.role not in ["admin", "operator"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    # Validate file type
    if not file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Apenas arquivos PDF são permitidos")
    
    # Validate file size (100MB)
    content = await file.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Arquivo muito grande. Máximo 100MB")
    
    # Get client info
    client = await db.users.find_one({"id": client_id}, {"_id": 0})
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado")
    
    # Upload to GridFS
    file_id = await fs.upload_from_stream(
        file.filename,
        io.BytesIO(content),
        metadata={"contentType": "application/pdf"}
    )
    
    # Create exam record
    exam = Exam(
        client_id=client_id,
        title=title,
        description=description,
        file_id=str(file_id),
        filename=file.filename,
        uploaded_by=current_user.id,
        client_name=client['name']
    )
    
    doc = exam.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.exams.insert_one(doc)
    
    return exam

@api_router.get("/exams", response_model=List[Exam])
async def get_exams(current_user: User = Depends(get_current_user)):
    if current_user.role == "client":
        query = {"client_id": current_user.id}
    else:
        query = {}
    
    exams = await db.exams.find(query, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for exam in exams:
        if isinstance(exam.get('created_at'), str):
            exam['created_at'] = datetime.fromisoformat(exam['created_at'])
    return exams

@api_router.get("/exams/{exam_id}/download")
async def download_exam(exam_id: str, current_user: User = Depends(get_current_user)):
    exam = await db.exams.find_one({"id": exam_id}, {"_id": 0})
    if not exam:
        raise HTTPException(status_code=404, detail="Exame não encontrado")
    
    # Check permission
    if current_user.role == "client" and exam['client_id'] != current_user.id:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    # Download from GridFS
    try:
        from bson import ObjectId
        grid_out = await fs.open_download_stream(ObjectId(exam['file_id']))
        content = await grid_out.read()
        
        return StreamingResponse(
            io.BytesIO(content),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={exam['filename']}"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="Erro ao baixar arquivo")

@api_router.delete("/exams/{exam_id}")
async def delete_exam(exam_id: str, current_user: User = Depends(get_current_user)):
    if current_user.role not in ["admin", "operator"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    exam = await db.exams.find_one({"id": exam_id}, {"_id": 0})
    if not exam:
        raise HTTPException(status_code=404, detail="Exame não encontrado")
    
    # Delete from GridFS
    try:
        from bson import ObjectId
        await fs.delete(ObjectId(exam['file_id']))
    except:
        pass
    
    # Delete exam record
    await db.exams.delete_one({"id": exam_id})
    
    return {"message": "Exame deletado"}

# WebSocket endpoint
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# Include router
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()