from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from app.db.database import Base


class AiProvider(Base):
    __tablename__ = "ai_providers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    provider_type = Column(String(50), nullable=False, index=True)  # ollama, agy, openai, anthropic, deepseek, gemini, groq, openrouter, xai, mistral, custom
    base_url = Column(String(300), default="")
    api_key = Column(Text, default="")
    default_model = Column(String(150), default="")
    models_json = Column(Text, default="[]")
    headers_json = Column(Text, default="{}")
    enabled = Column(Boolean, default=True)
    is_default = Column(Boolean, default=False)
    status = Column(String(40), default="untested")  # connected, error, untested, offline
    last_error = Column(Text, default="")
    last_latency_ms = Column(Integer, nullable=True)
    last_checked = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AiConversation(Base):
    __tablename__ = "ai_conversations"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, default="New conversation")
    provider_id = Column(Integer, nullable=True)
    model = Column(String(150), default="")
    context = Column(String(60), default="Panel")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AiMessage(Base):
    __tablename__ = "ai_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, index=True, nullable=False)
    role = Column(String(20), nullable=False)  # user, assistant, system
    content = Column(Text, nullable=False, default="")
    provider_name = Column(String(120), default="")
    model = Column(String(150), default="")
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    tool_calls_json = Column(Text, default="[]")
    pending_actions_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)


class AiUsageLog(Base):
    __tablename__ = "ai_usage_logs"

    id = Column(Integer, primary_key=True, index=True)
    date_key = Column(String(16), index=True, nullable=False)  # YYYY-MM-DD
    provider_id = Column(Integer, nullable=True)
    provider_name = Column(String(120), default="")
    model = Column(String(150), default="")
    messages_count = Column(Integer, default=1)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    tool_calls = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    status = Column(String(30), default="success")  # success, error
    created_at = Column(DateTime, default=datetime.utcnow)
