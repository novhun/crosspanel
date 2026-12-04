import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.ai import AiConversation, AiMessage, AiProvider, AiUsageLog
from app.services.ai_service import (
    AI_PROVIDER_PRESETS,
    DEFAULT_AI_SETTINGS,
    DEFAULT_AI_SKILLS,
    LIVE_SERVER_TOOLS,
    PRESET_BY_ID,
    AiChatOpsService,
    AiInferenceEngine,
    AiRuntimeManager,
    AiServerTools,
    ensure_default_local_providers,
    get_setting_json,
    get_usage_summary,
    serialize_message,
    serialize_provider,
    set_setting_json,
)
from app.services.log_service import append_panel_log

router = APIRouter(prefix="/ai", tags=["CrossPanel AI & Local/Cloud LLM Hub"])


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class ProviderPayload(BaseModel):
    name: str
    provider_type: str = "openai"
    base_url: Optional[str] = ""
    api_key: Optional[str] = ""
    default_model: Optional[str] = ""
    models: Optional[List[str]] = None
    headers: Optional[Dict[str, str]] = None
    enabled: bool = True
    is_default: bool = False
    test_on_save: bool = False


class OllamaPullPayload(BaseModel):
    model: str
    base_url: Optional[str] = "http://127.0.0.1:11434"


class ConversationCreatePayload(BaseModel):
    title: Optional[str] = "New conversation"
    provider_id: Optional[int] = None
    model: Optional[str] = ""
    context: Optional[str] = "Panel"


class ConversationUpdatePayload(BaseModel):
    title: Optional[str] = None
    provider_id: Optional[int] = None
    model: Optional[str] = None
    context: Optional[str] = None


class ChatSendPayload(BaseModel):
    prompt: str
    provider_id: Optional[int] = None
    model: Optional[str] = ""
    context: Optional[str] = "Panel"
    use_live_tools: Optional[bool] = None
    temperature: Optional[float] = None


class ToolExecutePayload(BaseModel):
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False


class SkillPayload(BaseModel):
    name: str
    category: str = "Custom"
    description: str = ""
    instructions: str = ""
    starter_prompt: Optional[str] = ""
    enabled: bool = True


class SkillUpdatePayload(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    instructions: Optional[str] = None
    starter_prompt: Optional[str] = None
    enabled: Optional[bool] = None


class ChatOpsChannelPayload(BaseModel):
    enabled: Optional[bool] = None
    display_name: Optional[str] = None
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None
    webhook_url: Optional[str] = None
    secret: Optional[str] = None
    read_only: Optional[bool] = None
    clear_credentials: Optional[bool] = False
    test_on_save: Optional[bool] = False


class ChatOpsTestPayload(BaseModel):
    message: Optional[str] = None


class ChatOpsTelegramVerifyPayload(BaseModel):
    bot_token: Optional[str] = ""


class ChatOpsBroadcastPayload(BaseModel):
    message: str
    channel_ids: Optional[List[str]] = None


class AiSettingsPayload(BaseModel):
    default_provider_id: Optional[int] = None
    default_model: Optional[str] = ""
    language: str = "English"
    temperature: float = 0.4
    max_tokens: int = 2048
    auto_context: bool = True
    require_write_confirmation: bool = True
    system_prompt: str = DEFAULT_AI_SETTINGS["system_prompt"]
    enabled_tools: List[str] = Field(default_factory=lambda: list(DEFAULT_AI_SETTINGS["enabled_tools"]))
    quota_daily_messages: int = 1000
    quota_monthly_tokens: int = 2000000
    quota_daily_tool_calls: int = 5000


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------

async def _sync_local_providers_with_runtimes(db: AsyncSession, runtimes: Dict[str, Any]) -> None:
    providers = (await db.execute(select(AiProvider))).scalars().all()
    changed = False
    for p in providers:
        if p.provider_type == "ollama" and (not p.base_url or "127.0.0.1" in p.base_url or "localhost" in p.base_url):
            rt = runtimes.get("ollama") or {}
            models = [m["name"] for m in (rt.get("models") or []) if m.get("name")]
            p.models_json = json.dumps(models)
            if models and (not p.default_model or p.default_model not in models):
                p.default_model = models[0]
            p.status = "connected" if rt.get("running") else ("offline" if rt.get("installed") else "untested")
            p.last_error = "" if rt.get("running") else (rt.get("error") or "Ollama not running")
            p.last_checked = datetime.utcnow()
            changed = True
        elif p.provider_type == "agy":
            rt = runtimes.get("agy") or {}
            p.models_json = json.dumps(rt.get("models") or ["auto"])
            p.status = "connected" if rt.get("installed") else "offline"
            p.last_error = "" if rt.get("installed") else "AGY CLI not installed"
            p.last_checked = datetime.utcnow()
            changed = True
    if changed:
        await db.commit()


async def _get_ai_settings(db: AsyncSession) -> Dict[str, Any]:
    stored = await get_setting_json(db, "ai_settings", DEFAULT_AI_SETTINGS)
    return {**DEFAULT_AI_SETTINGS, **(stored if isinstance(stored, dict) else {})}


async def _get_ai_skills(db: AsyncSession) -> List[Dict[str, Any]]:
    stored = await get_setting_json(db, "ai_skills", DEFAULT_AI_SKILLS)
    if not isinstance(stored, list) or not stored:
        return json.loads(json.dumps(DEFAULT_AI_SKILLS))

    # Merge any newly added built-in skills while preserving user edits, enabled states, and custom skills
    defaults_by_id = {s["id"]: s for s in DEFAULT_AI_SKILLS}
    existing_ids = set()
    merged: List[Dict[str, Any]] = []
    for item in stored:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        sid = item["id"]
        existing_ids.add(sid)
        base = defaults_by_id.get(sid)
        if base:
            merged.append({**base, **item})
        else:
            merged.append(item)
    for default_skill in DEFAULT_AI_SKILLS:
        if default_skill["id"] not in existing_ids:
            merged.append(json.loads(json.dumps(default_skill)))
    return merged


async def _list_conversations_summary(db: AsyncSession) -> List[Dict[str, Any]]:
    convs = (await db.execute(select(AiConversation).order_by(desc(AiConversation.updated_at), desc(AiConversation.id)))).scalars().all()
    counts_res = await db.execute(
        select(AiMessage.conversation_id, func.count(AiMessage.id)).group_by(AiMessage.conversation_id)
    )
    count_map = {row[0]: int(row[1]) for row in counts_res.all()}
    return [
        {
            "id": c.id,
            "title": c.title,
            "provider_id": c.provider_id,
            "model": c.model or "",
            "context": c.context or "Panel",
            "message_count": count_map.get(c.id, 0),
            "created_at": c.created_at.isoformat() + "Z" if c.created_at else None,
            "updated_at": c.updated_at.isoformat() + "Z" if c.updated_at else None,
        }
        for c in convs
    ]


# ---------------------------------------------------------------------------
# Overview Endpoint
# ---------------------------------------------------------------------------

@router.get("/overview")
async def get_ai_overview(db: AsyncSession = Depends(get_db)):
    await ensure_default_local_providers(db)
    ollama_row = (
        await db.execute(select(AiProvider).where(AiProvider.provider_type == "ollama").order_by(AiProvider.id.asc()))
    ).scalars().first()
    ollama_url = ollama_row.base_url if ollama_row and ollama_row.base_url else "http://127.0.0.1:11434"

    runtimes = await AiRuntimeManager.detect_all(ollama_url=ollama_url)
    await _sync_local_providers_with_runtimes(db, runtimes)

    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    ai_settings = await _get_ai_settings(db)
    skills = await _get_ai_skills(db)
    chatops = await AiChatOpsService.list_channels(db, mask=True)
    chatops_history = await AiChatOpsService.list_history(db)
    usage = await get_usage_summary(db, ai_settings)
    conversations = await _list_conversations_summary(db)

    return {
        "runtimes": runtimes,
        "presets": AI_PROVIDER_PRESETS,
        "providers": [serialize_provider(p) for p in providers],
        "conversations": conversations,
        "skills": skills,
        "tools": LIVE_SERVER_TOOLS,
        "chatops": chatops,
        "chatops_history": chatops_history,
        "usage": usage,
        "settings": ai_settings,
    }


# ---------------------------------------------------------------------------
# Local Runtimes: Ollama & AGY
# ---------------------------------------------------------------------------

@router.get("/runtimes")
async def get_runtimes(db: AsyncSession = Depends(get_db)):
    ollama_row = (
        await db.execute(select(AiProvider).where(AiProvider.provider_type == "ollama").order_by(AiProvider.id.asc()))
    ).scalars().first()
    ollama_url = ollama_row.base_url if ollama_row and ollama_row.base_url else "http://127.0.0.1:11434"
    runtimes = await AiRuntimeManager.detect_all(ollama_url=ollama_url)
    await _sync_local_providers_with_runtimes(db, runtimes)
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {"runtimes": runtimes, "providers": [serialize_provider(p) for p in providers]}


@router.post("/runtimes/{runtime}/install")
async def install_runtime(runtime: str, db: AsyncSession = Depends(get_db)):
    key = runtime.strip().lower()
    if key not in ("ollama", "agy"):
        raise HTTPException(status_code=400, detail="Supported runtimes: ollama, agy.")
    res = await AiRuntimeManager.install_runtime(key)
    if res.get("runtimes"):
        await _sync_local_providers_with_runtimes(db, res["runtimes"])
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {**res, "providers": [serialize_provider(p) for p in providers]}


@router.post("/runtimes/{runtime}/uninstall")
async def uninstall_runtime(runtime: str, db: AsyncSession = Depends(get_db)):
    key = runtime.strip().lower()
    if key not in ("ollama", "agy"):
        raise HTTPException(status_code=400, detail="Supported runtimes: ollama, agy.")
    res = await AiRuntimeManager.uninstall_runtime(key)
    if res.get("runtimes"):
        await _sync_local_providers_with_runtimes(db, res["runtimes"])
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {**res, "providers": [serialize_provider(p) for p in providers]}


@router.post("/runtimes/ollama/service/{action}")
async def control_ollama_service(action: str, db: AsyncSession = Depends(get_db)):
    ollama_row = (
        await db.execute(select(AiProvider).where(AiProvider.provider_type == "ollama").order_by(AiProvider.id.asc()))
    ).scalars().first()
    ollama_url = ollama_row.base_url if ollama_row and ollama_row.base_url else "http://127.0.0.1:11434"
    res = await AiRuntimeManager.control_ollama(action, base_url=ollama_url)
    runtimes = await AiRuntimeManager.detect_all(ollama_url=ollama_url)
    await _sync_local_providers_with_runtimes(db, runtimes)
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {**res, "runtimes": runtimes, "providers": [serialize_provider(p) for p in providers]}


@router.post("/runtimes/ollama/pull")
async def pull_ollama_model(payload: OllamaPullPayload):
    res = await AiRuntimeManager.pull_ollama_model(payload.model, base_url=payload.base_url or "http://127.0.0.1:11434")
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message", "Failed to pull model"))
    return res


@router.delete("/runtimes/ollama/models/{model_name:path}")
async def delete_ollama_model(model_name: str, db: AsyncSession = Depends(get_db)):
    ollama_row = (
        await db.execute(select(AiProvider).where(AiProvider.provider_type == "ollama").order_by(AiProvider.id.asc()))
    ).scalars().first()
    ollama_url = ollama_row.base_url if ollama_row and ollama_row.base_url else "http://127.0.0.1:11434"
    res = await AiRuntimeManager.delete_ollama_model(model_name, base_url=ollama_url)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message", "Failed to delete model"))
    runtimes = await AiRuntimeManager.detect_all(ollama_url=ollama_url)
    await _sync_local_providers_with_runtimes(db, runtimes)
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {**res, "runtimes": runtimes, "providers": [serialize_provider(p) for p in providers]}


@router.post("/runtimes/agy/update")
async def update_agy_runtime(db: AsyncSession = Depends(get_db)):
    res = await AiRuntimeManager.update_agy()
    runtimes = await AiRuntimeManager.detect_all()
    await _sync_local_providers_with_runtimes(db, runtimes)
    providers = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {**res, "runtimes": runtimes, "providers": [serialize_provider(p) for p in providers]}


# ---------------------------------------------------------------------------
# AI API Providers CRUD & Verification
# ---------------------------------------------------------------------------

@router.get("/providers")
async def list_providers(db: AsyncSession = Depends(get_db)):
    await ensure_default_local_providers(db)
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {"providers": [serialize_provider(p) for p in rows], "presets": AI_PROVIDER_PRESETS}


@router.post("/providers")
async def create_provider(payload: ProviderPayload, db: AsyncSession = Depends(get_db)):
    ptype = (payload.provider_type or "custom").strip().lower()
    preset = PRESET_BY_ID.get(ptype, PRESET_BY_ID["custom"])

    if payload.is_default:
        await db.execute(update(AiProvider).values(is_default=False))

    provider = AiProvider(
        name=payload.name.strip() or preset["name"],
        provider_type=ptype,
        base_url=(payload.base_url or preset["default_base_url"]).strip(),
        api_key=(payload.api_key or "").strip(),
        default_model=(payload.default_model or preset["default_model"]).strip(),
        models_json=json.dumps(payload.models if payload.models is not None else preset.get("suggested_models", [])),
        headers_json=json.dumps(payload.headers or {}),
        enabled=payload.enabled,
        is_default=payload.is_default,
        status="untested",
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)

    test_result = None
    if payload.test_on_save:
        test_result = await AiInferenceEngine.test_provider(provider)
        provider.status = test_result["status"]
        provider.last_error = "" if test_result["connected"] else test_result["message"]
        provider.last_latency_ms = test_result["latency_ms"]
        provider.last_checked = datetime.utcnow()
        if test_result.get("models"):
            provider.models_json = json.dumps(test_result["models"])
            if not provider.default_model:
                provider.default_model = test_result["models"][0]
        await db.commit()
        await db.refresh(provider)

    append_panel_log("Panel", "ai/provider", f"Added AI provider '{provider.name}' ({provider.provider_type})", "Info")
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {
        "success": True,
        "provider": serialize_provider(provider),
        "test": test_result,
        "providers": [serialize_provider(p) for p in rows],
    }


@router.put("/providers/{provider_id}")
async def update_provider(provider_id: int, payload: ProviderPayload, db: AsyncSession = Depends(get_db)):
    provider = (await db.execute(select(AiProvider).where(AiProvider.id == provider_id))).scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="AI provider not found.")

    if payload.is_default:
        await db.execute(update(AiProvider).where(AiProvider.id != provider_id).values(is_default=False))

    provider.name = payload.name.strip() or provider.name
    provider.provider_type = (payload.provider_type or provider.provider_type).strip().lower()
    if payload.base_url is not None:
        provider.base_url = payload.base_url.strip()
    if payload.api_key is not None and payload.api_key.strip():
        provider.api_key = payload.api_key.strip()
    if payload.default_model is not None:
        provider.default_model = payload.default_model.strip()
    if payload.models is not None:
        provider.models_json = json.dumps(payload.models)
    if payload.headers is not None:
        provider.headers_json = json.dumps(payload.headers)
    provider.enabled = payload.enabled
    provider.is_default = payload.is_default
    provider.updated_at = datetime.utcnow()

    test_result = None
    if payload.test_on_save:
        test_result = await AiInferenceEngine.test_provider(provider)
        provider.status = test_result["status"]
        provider.last_error = "" if test_result["connected"] else test_result["message"]
        provider.last_latency_ms = test_result["latency_ms"]
        provider.last_checked = datetime.utcnow()
        if test_result.get("models"):
            provider.models_json = json.dumps(test_result["models"])

    await db.commit()
    await db.refresh(provider)
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {
        "success": True,
        "provider": serialize_provider(provider),
        "test": test_result,
        "providers": [serialize_provider(p) for p in rows],
    }


@router.delete("/providers/{provider_id}")
async def delete_provider(provider_id: int, db: AsyncSession = Depends(get_db)):
    provider = (await db.execute(select(AiProvider).where(AiProvider.id == provider_id))).scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="AI provider not found.")
    name = provider.name
    await db.delete(provider)
    await db.commit()
    append_panel_log("Panel", "ai/provider", f"Deleted AI provider '{name}'", "Warning")
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {"success": True, "providers": [serialize_provider(p) for p in rows]}


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: int, db: AsyncSession = Depends(get_db)):
    provider = (await db.execute(select(AiProvider).where(AiProvider.id == provider_id))).scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="AI provider not found.")
    res = await AiInferenceEngine.test_provider(provider)
    provider.status = res["status"]
    provider.last_error = "" if res["connected"] else res["message"]
    provider.last_latency_ms = res["latency_ms"]
    provider.last_checked = datetime.utcnow()
    if res.get("models"):
        provider.models_json = json.dumps(res["models"])
        if not provider.default_model:
            provider.default_model = res["models"][0]
    await db.commit()
    await db.refresh(provider)
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {
        "success": res["connected"],
        **res,
        "provider": serialize_provider(provider),
        "providers": [serialize_provider(p) for p in rows],
    }


@router.post("/providers/{provider_id}/default")
async def set_default_provider(provider_id: int, db: AsyncSession = Depends(get_db)):
    provider = (await db.execute(select(AiProvider).where(AiProvider.id == provider_id))).scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="AI provider not found.")
    await db.execute(update(AiProvider).values(is_default=False))
    provider.is_default = True
    provider.enabled = True
    await db.commit()

    ai_settings = await _get_ai_settings(db)
    ai_settings["default_provider_id"] = provider.id
    if provider.default_model:
        ai_settings["default_model"] = provider.default_model
    await set_setting_json(db, "ai_settings", ai_settings, "CrossPanel AI workspace settings")

    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    return {"success": True, "provider": serialize_provider(provider), "providers": [serialize_provider(p) for p in rows]}


# ---------------------------------------------------------------------------
# Conversations & Real AI Chat
# ---------------------------------------------------------------------------

@router.get("/conversations")
async def list_conversations(db: AsyncSession = Depends(get_db)):
    return {"conversations": await _list_conversations_summary(db)}


@router.post("/conversations")
async def create_conversation(payload: ConversationCreatePayload, db: AsyncSession = Depends(get_db)):
    conv = AiConversation(
        title=(payload.title or "New conversation").strip()[:180],
        provider_id=payload.provider_id,
        model=(payload.model or "").strip(),
        context=(payload.context or "Panel").strip(),
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return {
        "success": True,
        "conversation": {
            "id": conv.id,
            "title": conv.title,
            "provider_id": conv.provider_id,
            "model": conv.model or "",
            "context": conv.context or "Panel",
            "message_count": 0,
            "messages": [],
            "created_at": conv.created_at.isoformat() + "Z",
            "updated_at": conv.updated_at.isoformat() + "Z",
        },
        "conversations": await _list_conversations_summary(db),
    }


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: int, db: AsyncSession = Depends(get_db)):
    conv = (await db.execute(select(AiConversation).where(AiConversation.id == conversation_id))).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    msgs = (
        await db.execute(select(AiMessage).where(AiMessage.conversation_id == conversation_id).order_by(AiMessage.id.asc()))
    ).scalars().all()
    return {
        "conversation": {
            "id": conv.id,
            "title": conv.title,
            "provider_id": conv.provider_id,
            "model": conv.model or "",
            "context": conv.context or "Panel",
            "messages": [serialize_message(m) for m in msgs],
            "created_at": conv.created_at.isoformat() + "Z" if conv.created_at else None,
            "updated_at": conv.updated_at.isoformat() + "Z" if conv.updated_at else None,
        }
    }


@router.put("/conversations/{conversation_id}")
async def update_conversation(conversation_id: int, payload: ConversationUpdatePayload, db: AsyncSession = Depends(get_db)):
    conv = (await db.execute(select(AiConversation).where(AiConversation.id == conversation_id))).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if payload.title is not None and payload.title.strip():
        conv.title = payload.title.strip()[:180]
    if payload.provider_id is not None:
        conv.provider_id = payload.provider_id
    if payload.model is not None:
        conv.model = payload.model.strip()
    if payload.context is not None:
        conv.context = payload.context.strip()
    conv.updated_at = datetime.utcnow()
    await db.commit()
    return {"success": True, "conversations": await _list_conversations_summary(db)}


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: int, db: AsyncSession = Depends(get_db)):
    conv = (await db.execute(select(AiConversation).where(AiConversation.id == conversation_id))).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    await db.execute(delete(AiMessage).where(AiMessage.conversation_id == conversation_id))
    await db.delete(conv)
    await db.commit()
    return {"success": True, "conversations": await _list_conversations_summary(db)}


@router.post("/conversations/{conversation_id}/messages")
async def send_chat_message(conversation_id: int, payload: ChatSendPayload, db: AsyncSession = Depends(get_db)):
    prompt = (payload.prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Message prompt cannot be empty.")

    conv = (await db.execute(select(AiConversation).where(AiConversation.id == conversation_id))).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    ai_settings = await _get_ai_settings(db)
    skills = await _get_ai_skills(db)

    # Resolve target provider
    provider: Optional[AiProvider] = None
    target_provider_id = payload.provider_id or conv.provider_id or ai_settings.get("default_provider_id")
    if target_provider_id:
        provider = (await db.execute(select(AiProvider).where(AiProvider.id == int(target_provider_id)))).scalar_one_or_none()
    if not provider:
        provider = (
            await db.execute(
                select(AiProvider)
                .where(AiProvider.enabled == True)  # noqa: E712
                .order_by(AiProvider.is_default.desc(), AiProvider.id.asc())
            )
        ).scalars().first()

    if not provider:
        raise HTTPException(
            status_code=400,
            detail="No AI provider is configured. Connect OpenAI, Claude, DeepSeek, Gemini, Ollama, or AGY in the Connect / Models tab.",
        )

    chosen_model = (payload.model or conv.model or provider.default_model or "").strip()
    context_name = (payload.context or conv.context or "Panel").strip()

    # Persist user message first
    existing_msgs = (
        await db.execute(select(AiMessage).where(AiMessage.conversation_id == conversation_id).order_by(AiMessage.id.asc()))
    ).scalars().all()

    user_msg = AiMessage(
        conversation_id=conversation_id,
        role="user",
        content=prompt,
    )
    db.add(user_msg)
    if not existing_msgs or conv.title in ("New conversation", ""):
        conv.title = prompt[:48] + ("..." if len(prompt) > 48 else "")
    conv.provider_id = provider.id
    conv.model = chosen_model
    conv.context = context_name
    conv.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user_msg)

    # Gather real live server context if enabled
    use_tools = ai_settings.get("auto_context", True) if payload.use_live_tools is None else bool(payload.use_live_tools)
    evidence_text = ""
    tool_calls: List[Dict[str, Any]] = []
    if use_tools:
        enabled_tools = ai_settings.get("enabled_tools") or []
        evidence_text, tool_calls = await AiServerTools.gather_chat_context(db, context_name, prompt, enabled_tools)

    # Build system prompt with language + enabled skills + real server evidence
    sys_parts = [str(ai_settings.get("system_prompt") or DEFAULT_AI_SETTINGS["system_prompt"])]
    lang = str(ai_settings.get("language") or "English")
    if lang and lang.lower() != "auto":
        sys_parts.append(f"Respond in {lang} unless the user explicitly asks for another language.")
    sys_parts.append(f"Current CrossPanel Workspace Context: {context_name}.")

    active_skills = [s for s in skills if s.get("enabled")]
    if active_skills:
        skill_lines = [f"- {s['name']}: {s.get('instructions') or s.get('description')}" for s in active_skills]
        sys_parts.append("Active CrossPanel Skills:\n" + "\n".join(skill_lines))

    if evidence_text:
        sys_parts.append(
            "Live Server Telemetry collected right now from this CrossPanel host (treat as ground truth):\n\n"
            + evidence_text
        )

    system_prompt = "\n\n".join(sys_parts)

    history_msgs = [
        {"role": m.role, "content": m.content}
        for m in existing_msgs[-14:]
        if m.role in ("user", "assistant")
    ]
    history_msgs.append({"role": "user", "content": prompt})

    temperature = float(payload.temperature if payload.temperature is not None else ai_settings.get("temperature", 0.4))
    max_tokens = int(ai_settings.get("max_tokens", 2048))

    today_key = datetime.utcnow().strftime("%Y-%m-%d")

    try:
        reply = await AiInferenceEngine.generate_reply(
            provider=provider,
            model=chosen_model,
            messages=history_msgs,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        provider.status = "connected"
        provider.last_error = ""
        provider.last_latency_ms = reply.get("latency_ms", 0)
        provider.last_checked = datetime.utcnow()

        assistant_msg = AiMessage(
            conversation_id=conversation_id,
            role="assistant",
            content=reply["content"],
            provider_name=provider.name,
            model=reply.get("model") or chosen_model,
            prompt_tokens=reply.get("prompt_tokens", 0),
            completion_tokens=reply.get("completion_tokens", 0),
            total_tokens=reply.get("total_tokens", 0),
            latency_ms=reply.get("latency_ms", 0),
            tool_calls_json=json.dumps(tool_calls),
            pending_actions_json="[]",
        )
        db.add(assistant_msg)
        db.add(
            AiUsageLog(
                date_key=today_key,
                provider_id=provider.id,
                provider_name=provider.name,
                model=reply.get("model") or chosen_model,
                messages_count=1,
                prompt_tokens=reply.get("prompt_tokens", 0),
                completion_tokens=reply.get("completion_tokens", 0),
                total_tokens=reply.get("total_tokens", 0),
                tool_calls=len(tool_calls),
                latency_ms=reply.get("latency_ms", 0),
                status="success",
            )
        )
        conv.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(assistant_msg)

        usage = await get_usage_summary(db, ai_settings)
        return {
            "success": True,
            "user_message": serialize_message(user_msg),
            "assistant_message": serialize_message(assistant_msg),
            "conversations": await _list_conversations_summary(db),
            "usage": usage,
        }
    except Exception as exc:
        err_text = str(exc)
        provider.status = "error"
        provider.last_error = err_text[:300]
        provider.last_checked = datetime.utcnow()
        db.add(
            AiUsageLog(
                date_key=today_key,
                provider_id=provider.id,
                provider_name=provider.name,
                model=chosen_model,
                messages_count=1,
                tool_calls=len(tool_calls),
                status="error",
            )
        )
        await db.commit()
        raise HTTPException(status_code=502, detail=err_text)


# ---------------------------------------------------------------------------
# Live Server Tools Execution
# ---------------------------------------------------------------------------

@router.get("/tools")
async def list_tools(db: AsyncSession = Depends(get_db)):
    ai_settings = await _get_ai_settings(db)
    return {"tools": LIVE_SERVER_TOOLS, "enabled_tools": ai_settings.get("enabled_tools", [])}


@router.post("/tools/execute")
async def execute_server_tool(payload: ToolExecutePayload, db: AsyncSession = Depends(get_db)):
    res = await AiServerTools.execute_tool(db, payload.tool, payload.args, confirm=payload.confirm)
    today_key = datetime.utcnow().strftime("%Y-%m-%d")
    if res.get("success"):
        db.add(
            AiUsageLog(
                date_key=today_key,
                provider_name="Direct Server Tool",
                model=payload.tool,
                messages_count=0,
                tool_calls=1,
                latency_ms=res.get("latency_ms", 0),
                status="success",
            )
        )
        await db.commit()
    return res


# ---------------------------------------------------------------------------
# Skills CRUD
# ---------------------------------------------------------------------------

@router.get("/skills")
async def list_skills(db: AsyncSession = Depends(get_db)):
    return {"skills": await _get_ai_skills(db)}


@router.post("/skills")
async def create_skill(payload: SkillPayload, db: AsyncSession = Depends(get_db)):
    skills = await _get_ai_skills(db)
    new_skill = {
        "id": f"custom-{uuid.uuid4().hex[:8]}",
        "name": payload.name.strip(),
        "category": payload.category.strip() or "Custom",
        "description": payload.description.strip(),
        "instructions": payload.instructions.strip() or payload.description.strip(),
        "starter_prompt": (payload.starter_prompt or "").strip(),
        "enabled": payload.enabled,
        "builtin": False,
    }
    skills.append(new_skill)
    await set_setting_json(db, "ai_skills", skills, "CrossPanel AI specialized skills")
    return {"success": True, "skill": new_skill, "skills": skills}


@router.put("/skills/{skill_id}")
async def update_skill(skill_id: str, payload: SkillUpdatePayload, db: AsyncSession = Depends(get_db)):
    skills = await _get_ai_skills(db)
    target = next((s for s in skills if s.get("id") == skill_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Skill not found.")
    for field in ("name", "category", "description", "instructions", "starter_prompt", "enabled"):
        val = getattr(payload, field)
        if val is not None:
            target[field] = val.strip() if isinstance(val, str) else val
    await set_setting_json(db, "ai_skills", skills, "CrossPanel AI specialized skills")
    return {"success": True, "skill": target, "skills": skills}


@router.delete("/skills/{skill_id}")
async def delete_skill(skill_id: str, db: AsyncSession = Depends(get_db)):
    skills = await _get_ai_skills(db)
    remaining = [s for s in skills if s.get("id") != skill_id]
    if len(remaining) == len(skills):
        raise HTTPException(status_code=404, detail="Skill not found.")
    await set_setting_json(db, "ai_skills", remaining, "CrossPanel AI specialized skills")
    return {"success": True, "skills": remaining}


@router.post("/skills/reset")
async def reset_builtin_skills(db: AsyncSession = Depends(get_db)):
    skills = await _get_ai_skills(db)
    custom = [s for s in skills if not s.get("builtin")]
    restored = json.loads(json.dumps(DEFAULT_AI_SKILLS)) + custom
    await set_setting_json(db, "ai_skills", restored, "CrossPanel AI specialized skills")
    return {"success": True, "skills": restored}


# ---------------------------------------------------------------------------
# ChatOps Integrations
# ---------------------------------------------------------------------------

@router.get("/chatops")
async def list_chatops(db: AsyncSession = Depends(get_db)):
    return {
        "channels": await AiChatOpsService.list_channels(db, mask=True),
        "history": await AiChatOpsService.list_history(db),
    }


@router.post("/chatops/telegram/verify")
async def verify_telegram_chatops(payload: ChatOpsTelegramVerifyPayload, db: AsyncSession = Depends(get_db)):
    return await AiChatOpsService.verify_telegram_bot(db, bot_token=payload.bot_token)


@router.post("/chatops/broadcast")
async def broadcast_chatops(payload: ChatOpsBroadcastPayload, db: AsyncSession = Depends(get_db)):
    msg = (payload.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    res = await AiChatOpsService.broadcast(db, msg, channel_ids=payload.channel_ids)
    return {
        **res,
        "channels": await AiChatOpsService.list_channels(db, mask=True),
        "history": await AiChatOpsService.list_history(db),
    }


@router.delete("/chatops/history")
async def clear_chatops_history(db: AsyncSession = Depends(get_db)):
    await AiChatOpsService.clear_history(db)
    return {"success": True, "history": []}


@router.put("/chatops/{channel_id}")
async def save_chatops_channel(channel_id: str, payload: ChatOpsChannelPayload, db: AsyncSession = Depends(get_db)):
    data = payload.model_dump(exclude_none=True)
    test_on_save = bool(data.pop("test_on_save", False))
    try:
        updated = await AiChatOpsService.save_channel(db, channel_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    test_result = None
    if test_on_save and not data.get("clear_credentials"):
        test_msg = f"[CrossPanel AI] Connection verified at {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}."
        test_result = await AiChatOpsService.send_to_channel(db, channel_id, test_msg)
        channels = await AiChatOpsService.list_channels(db, mask=True)
        updated = next(c for c in channels if c["id"] == channel_id)
    else:
        channels = await AiChatOpsService.list_channels(db, mask=True)

    return {
        "success": True,
        "channel": updated,
        "test": test_result,
        "channels": channels,
        "history": await AiChatOpsService.list_history(db),
    }


@router.post("/chatops/{channel_id}/test")
async def test_chatops_channel(channel_id: str, payload: ChatOpsTestPayload, db: AsyncSession = Depends(get_db)):
    msg = (payload.message or "").strip() or f"[CrossPanel AI] Test notification at {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')} — ChatOps connection verified!"
    res = await AiChatOpsService.send_to_channel(db, channel_id, msg)
    channels = await AiChatOpsService.list_channels(db, mask=True)
    history = await AiChatOpsService.list_history(db)
    return {**res, "channels": channels, "history": history}


@router.post("/chatops/{channel_id}/summary")
async def send_chatops_server_summary(channel_id: str, db: AsyncSession = Depends(get_db)):
    sys_res = await AiServerTools.execute_tool(db, "Get System Resources", {}, confirm=False)
    web_res = await AiServerTools.execute_tool(db, "List Websites", {}, confirm=False)
    db_res = await AiServerTools.execute_tool(db, "List Databases", {}, confirm=False)
    r = sys_res.get("result") or {}
    summary = (
        f"[CrossPanel Live Server Report]\n"
        f"Host: {r.get('hostname', 'unknown')} ({r.get('os', '')})\n"
        f"CPU: {r.get('cpu_percent', 0)}% ({r.get('cpu_cores', 0)} cores)\n"
        f"RAM: {r.get('memory_used_gb', 0)} / {r.get('memory_total_gb', 0)} GB ({r.get('memory_percent', 0)}%)\n"
        f"Disk: {r.get('disk_used_gb', 0)} / {r.get('disk_total_gb', 0)} GB ({r.get('disk_percent', 0)}%)\n"
        f"Websites: {(web_res.get('result') or {}).get('count', 0)} | Databases: {(db_res.get('result') or {}).get('count', 0)}\n"
        f"Uptime: {r.get('uptime_hours', 0)}h"
    )
    res = await AiChatOpsService.send_to_channel(db, channel_id, summary)
    channels = await AiChatOpsService.list_channels(db, mask=True)
    history = await AiChatOpsService.list_history(db)
    return {**res, "summary": summary, "channels": channels, "history": history}


# ---------------------------------------------------------------------------
# Usage / Quota & Settings
# ---------------------------------------------------------------------------

@router.get("/usage")
async def get_usage(db: AsyncSession = Depends(get_db)):
    ai_settings = await _get_ai_settings(db)
    return await get_usage_summary(db, ai_settings)


@router.delete("/usage")
async def reset_usage(db: AsyncSession = Depends(get_db)):
    await db.execute(delete(AiUsageLog))
    await db.commit()
    ai_settings = await _get_ai_settings(db)
    return {"success": True, "usage": await get_usage_summary(db, ai_settings)}


@router.get("/settings")
async def get_settings(db: AsyncSession = Depends(get_db)):
    return {"settings": await _get_ai_settings(db)}


@router.put("/settings")
async def save_settings(payload: AiSettingsPayload, db: AsyncSession = Depends(get_db)):
    data = payload.model_dump()
    await set_setting_json(db, "ai_settings", data, "CrossPanel AI workspace settings")
    usage = await get_usage_summary(db, data)
    return {"success": True, "settings": data, "usage": usage}
