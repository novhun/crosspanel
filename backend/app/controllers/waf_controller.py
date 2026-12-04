import asyncio
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.services.log_service import append_panel_log
from app.services.waf_service import (
    NGINX_WAF_CONF,
    WafService,
    detect_nginx_status,
    evaluate_request,
    generate_nginx_waf_config,
    validate_ip_or_cidr,
)

router = APIRouter(prefix="/waf", tags=["Web Application Firewall"])


class WafConfigPatch(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    cc_limit: Optional[int] = Field(default=None, ge=1, le=100000)
    block_duration: Optional[int] = Field(default=None, ge=1, le=86400 * 30)
    features: Optional[Dict[str, bool]] = None
    blocked_regions: Optional[List[str]] = None
    site_states: Optional[Dict[str, bool]] = None


class WafIpRuleCreate(BaseModel):
    address: str
    list: str = "Blacklist"  # Blacklist | Whitelist
    note: str = ""
    enabled: bool = True


class WafIpRulePatch(BaseModel):
    address: Optional[str] = None
    list: Optional[str] = None
    note: Optional[str] = None
    enabled: Optional[bool] = None


class WafCustomRuleCreate(BaseModel):
    name: str
    field: str = "URL"  # URL | User-Agent | Body | Header
    operator: str = "Contains"  # Contains | Equals | Regex
    value: str
    action: str = "Block"  # Block | Challenge | Log only
    enabled: bool = True


class WafCustomRulePatch(BaseModel):
    name: Optional[str] = None
    field: Optional[str] = None
    operator: Optional[str] = None
    value: Optional[str] = None
    action: Optional[str] = None
    enabled: Optional[bool] = None


class WafTestPayload(BaseModel):
    ip: str = "203.0.113.24"
    site: str = "panel"
    path: str = "/.env"
    user_agent: str = "Mozilla/5.0"
    body: str = ""
    headers_text: str = ""
    record_event: bool = False


@router.get("/overview")
async def get_waf_overview(db: AsyncSession = Depends(get_db)):
    return await WafService.get_overview(db)


@router.put("/config")
async def update_waf_config(payload: WafConfigPatch, db: AsyncSession = Depends(get_db)):
    patch = payload.model_dump(exclude_none=True)
    if "mode" in patch and patch["mode"] not in ("Block", "Monitor only", "Challenge"):
        raise HTTPException(status_code=400, detail="Invalid mode. Use Block, Monitor only, or Challenge.")
    cfg = await WafService.save_config(db, patch)
    return {"success": True, "config": cfg}


@router.post("/scan")
async def scan_waf_logs(db: AsyncSession = Depends(get_db)):
    result = await WafService.scan_real_logs(db)
    return {"success": True, **result}


@router.get("/events")
async def list_waf_events(
    event_type: str = Query("All"),
    limit: int = Query(100, ge=10, le=500),
    db: AsyncSession = Depends(get_db),
):
    _cfg, _ips, _rules, events = await WafService.load_state(db)
    filtered = [
        e for e in reversed(events)
        if event_type == "All" or e.get("type") == event_type
    ]
    return {"events": filtered[:limit], "total": len(filtered)}


@router.delete("/events")
async def clear_waf_events(db: AsyncSession = Depends(get_db)):
    from app.services.waf_service import _set_setting_json

    await _set_setting_json(db, "waf_events", [], "CrossPanel WAF security events")
    append_panel_log("Panel", "waf/events", "Cleared all WAF security events", "Info")
    return {"success": True}


@router.get("/ip-rules")
async def list_ip_rules(db: AsyncSession = Depends(get_db)):
    _cfg, ip_rules, _rules, _events = await WafService.load_state(db)
    return {"ip_rules": ip_rules}


@router.post("/ip-rules")
async def create_ip_rule(payload: WafIpRuleCreate, db: AsyncSession = Depends(get_db)):
    try:
        addr = validate_ip_or_cidr(payload.address)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid IP or CIDR: {exc}")
    if payload.list not in ("Blacklist", "Whitelist"):
        raise HTTPException(status_code=400, detail="List must be Blacklist or Whitelist.")

    _cfg, ip_rules, _rules, _events = await WafService.load_state(db)
    # Prevent duplicate exact IP/CIDR in same list
    for existing in ip_rules:
        if existing.get("address") == addr and existing.get("list") == payload.list:
            existing["enabled"] = True
            if payload.note:
                existing["note"] = payload.note
            await WafService.save_ip_rules(db, ip_rules)
            return {"success": True, "rule": existing, "ip_rules": ip_rules}

    next_id = max((int(r.get("id", 0)) for r in ip_rules), default=0) + 1
    new_rule = {
        "id": next_id,
        "address": addr,
        "list": payload.list,
        "note": payload.note.strip(),
        "enabled": payload.enabled,
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    ip_rules.append(new_rule)
    await WafService.save_ip_rules(db, ip_rules)
    append_panel_log("Panel", "waf/ip-rules", f"Added {addr} to WAF {payload.list} ({payload.note or 'no note'})", "Info")
    return {"success": True, "rule": new_rule, "ip_rules": ip_rules}


@router.put("/ip-rules/{rule_id}")
async def update_ip_rule(rule_id: int, payload: WafIpRulePatch, db: AsyncSession = Depends(get_db)):
    _cfg, ip_rules, _rules, _events = await WafService.load_state(db)
    target = next((r for r in ip_rules if int(r.get("id", 0)) == rule_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="IP rule not found.")
    patch = payload.model_dump(exclude_none=True)
    if "address" in patch:
        try:
            patch["address"] = validate_ip_or_cidr(patch["address"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid IP or CIDR: {exc}")
    if "list" in patch and patch["list"] not in ("Blacklist", "Whitelist"):
        raise HTTPException(status_code=400, detail="List must be Blacklist or Whitelist.")
    target.update(patch)
    await WafService.save_ip_rules(db, ip_rules)
    return {"success": True, "rule": target, "ip_rules": ip_rules}


@router.delete("/ip-rules/{rule_id}")
async def delete_ip_rule(rule_id: int, db: AsyncSession = Depends(get_db)):
    _cfg, ip_rules, _rules, _events = await WafService.load_state(db)
    remaining = [r for r in ip_rules if int(r.get("id", 0)) != rule_id]
    if len(remaining) == len(ip_rules):
        raise HTTPException(status_code=404, detail="IP rule not found.")
    await WafService.save_ip_rules(db, remaining)
    return {"success": True, "ip_rules": remaining}


@router.get("/rules")
async def list_custom_rules(db: AsyncSession = Depends(get_db)):
    _cfg, _ips, custom_rules, _events = await WafService.load_state(db)
    return {"custom_rules": custom_rules}


@router.post("/rules")
async def create_custom_rule(payload: WafCustomRuleCreate, db: AsyncSession = Depends(get_db)):
    if not payload.name.strip() or not payload.value.strip():
        raise HTTPException(status_code=400, detail="Rule name and value are required.")
    _cfg, _ips, custom_rules, _events = await WafService.load_state(db)
    next_id = max((int(r.get("id", 0)) for r in custom_rules), default=0) + 1
    rule = {
        "id": next_id,
        "name": payload.name.strip(),
        "field": payload.field,
        "operator": payload.operator,
        "value": payload.value.strip(),
        "action": payload.action,
        "enabled": payload.enabled,
    }
    custom_rules.append(rule)
    await WafService.save_custom_rules(db, custom_rules)
    append_panel_log("Panel", "waf/rules", f"Created custom WAF rule '{rule['name']}' ({rule['field']} {rule['operator']} {rule['value']})", "Info")
    return {"success": True, "rule": rule, "custom_rules": custom_rules}


@router.put("/rules/{rule_id}")
async def update_custom_rule(rule_id: int, payload: WafCustomRulePatch, db: AsyncSession = Depends(get_db)):
    _cfg, _ips, custom_rules, _events = await WafService.load_state(db)
    target = next((r for r in custom_rules if int(r.get("id", 0)) == rule_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Custom rule not found.")
    target.update(payload.model_dump(exclude_none=True))
    await WafService.save_custom_rules(db, custom_rules)
    return {"success": True, "rule": target, "custom_rules": custom_rules}


@router.delete("/rules/{rule_id}")
async def delete_custom_rule(rule_id: int, db: AsyncSession = Depends(get_db)):
    _cfg, _ips, custom_rules, _events = await WafService.load_state(db)
    remaining = [r for r in custom_rules if int(r.get("id", 0)) != rule_id]
    if len(remaining) == len(custom_rules):
        raise HTTPException(status_code=404, detail="Custom rule not found.")
    await WafService.save_custom_rules(db, remaining)
    return {"success": True, "custom_rules": remaining}


@router.post("/test")
async def test_waf_payload(payload: WafTestPayload, db: AsyncSession = Depends(get_db)):
    cfg, ip_rules, custom_rules, _events = await WafService.load_state(db)
    verdict = evaluate_request(
        ip=payload.ip,
        path=payload.path,
        user_agent=payload.user_agent,
        body=payload.body,
        headers_text=payload.headers_text,
        config=cfg,
        ip_rules=ip_rules,
        custom_rules=custom_rules,
    )
    recorded_event = None
    if payload.record_event and verdict["matched"]:
        recorded_event = await WafService.append_event(
            db,
            {
                "ip": payload.ip,
                "site": payload.site or "panel",
                "type": verdict["type"],
                "path": payload.path,
                "action": verdict["action"],
                "rule": verdict["rule"],
                "user_agent": payload.user_agent,
                "source": "waf-tester",
            },
        )
    return {"verdict": verdict, "recorded_event": recorded_event}


@router.get("/nginx-config")
async def get_nginx_waf_config(db: AsyncSession = Depends(get_db)):
    cfg, ip_rules, custom_rules, _events = await WafService.load_state(db)
    content = await asyncio.to_thread(generate_nginx_waf_config, cfg, ip_rules, custom_rules)
    nginx_info = await asyncio.to_thread(detect_nginx_status)
    return {
        "path": str(NGINX_WAF_CONF),
        "content": content,
        "nginx": nginx_info,
    }
