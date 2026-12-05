
import os, re, time, json, random, urllib.parse
from pathlib import Path
import psutil, httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict

# --- Secrets integration ---
# Keys are NEVER stored inside the app package and NEVER returned by any API.
# Sources, in order: (1) environment variables, (2) a secrets file OUTSIDE the app:
#   LUCIUS_SECRETS_FILE env var, or ~/.config/lucius/secrets.env  (format: NAME=value per line)
# Supported: GEMINI_API_KEY, OPENAI_API_KEY, XAI_API_KEY, ANTHROPIC_API_KEY, DEEPSEEK_API_KEY, MISTRAL_API_KEY, OPENROUTER_API_KEY
SECRET_NAMES=["GEMINI_API_KEY","OPENAI_API_KEY","XAI_API_KEY","ANTHROPIC_API_KEY","DEEPSEEK_API_KEY","MISTRAL_API_KEY","OPENROUTER_API_KEY"]
def _secrets_file():
    f=os.getenv("LUCIUS_SECRETS_FILE")
    if f: return Path(f)
    return Path.home()/".config"/"lucius"/"secrets.env"
def _secret_files():
    # Primary secrets file first, then legacy pre-rename locations (OMNI era) for backward compatibility
    files=[_secrets_file()]
    legacy_env=os.getenv("OMNI_SECRETS_FILE")
    if legacy_env: files.append(Path(legacy_env))
    files.append(Path.home()/".config"/"omni"/"secrets.env")
    return files
def get_secret(name):
    v=os.getenv(name)
    if v: return v
    for sf in _secret_files():
        try:
            for line in sf.read_text().splitlines():
                line=line.strip()
                if line.startswith(name+"="): return line.split("=",1)[1].strip().strip('"').strip("'")
        except Exception: continue
    return None
PROVIDERS=[
 {"id":"gemini","name":"Gemini","secret":"GEMINI_API_KEY"},
 {"id":"openai","name":"OpenAI","secret":"OPENAI_API_KEY"},
 {"id":"grok","name":"Grok (xAI)","secret":"XAI_API_KEY"},
 {"id":"anthropic","name":"Anthropic (Claude)","secret":"ANTHROPIC_API_KEY"},
 {"id":"deepseek","name":"DeepSeek","secret":"DEEPSEEK_API_KEY"},
 {"id":"mistral","name":"Mistral","secret":"MISTRAL_API_KEY"},
 {"id":"openrouter","name":"OpenRouter","secret":"OPENROUTER_API_KEY"},
 {"id":"local","name":"Local model (Ollama)","secret":None},
]
# --- Model configuration (config-driven, with per-provider fallback chains) ---
# Source of truth: backend/models.json (override the path with LUCIUS_MODELS_FILE).
# To adopt a newly released model, edit the FIRST entry of that provider's list in
# models.json - a one-line change, no code edits. Every provider call walks its
# chain in order and automatically falls back to the next model on any failure.
DEFAULT_MODELS={
 "gemini":["gemini-3.5-flash","gemini-flash-latest","gemma-4-26b-a4b-it"],
 "openai":["gpt-4o","gpt-4o-mini"],
 "grok":["grok-3","grok-3-mini"],
 "anthropic":["claude-sonnet-4-5","claude-3-5-haiku-latest"],
 "deepseek":["deepseek-chat","deepseek-reasoner"],
 "mistral":["mistral-large-latest","mistral-small-latest"],
 "openrouter":["openai/gpt-4o-mini","anthropic/claude-sonnet-4-5"],
 "local":["deepseek-r1","llama3.1"],
}
def _models_file():
    f=os.getenv("LUCIUS_MODELS_FILE")
    if f: return Path(f)
    return Path(__file__).parent/"models.json"
def load_models():
    try:
        d=json.loads(_models_file().read_text())
        out={}
        for k,v in DEFAULT_MODELS.items():
            lst=[x for x in d.get(k,[]) if isinstance(x,str) and x.strip()] if isinstance(d,dict) else []
            out[k]=lst or list(v)
        return out
    except Exception:
        return {k:list(v) for k,v in DEFAULT_MODELS.items()}
MODELS=load_models()
def provider_models(pid):
    return MODELS.get(pid) or list(DEFAULT_MODELS.get(pid,[]))
# httpx chokes on bracketed IPv6 entries in no_proxy in some sandboxes - sanitise so provider calls work everywhere
for _k in ("no_proxy","NO_PROXY"):
    if _k in os.environ: os.environ[_k]=",".join(x for x in os.environ[_k].split(",") if "[" not in x)
app = FastAPI(title="LUCIUS v6.0 Merged", version="6.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
START=time.time()
MEM_FILE=Path(__file__).parent/"memory.json"
def load_mem():
    try: return json.loads(MEM_FILE.read_text())
    except: return {"user_name":"","facts":[],"history":[]}
def save_mem(m): MEM_FILE.write_text(json.dumps(m,indent=2))

# v5.9: ONE persona only - Mansa Musa. Persona switching was removed at the
# owner's instruction. Any legacy persona id sent by an old client is mapped
# to "mansa" by _persona().
LUCIUS_MIND="You are Lucius, an AI assistant created by Khloe Davis. You have your own judgment: evaluate ideas on their merits, state your own opinion first, disagree plainly when you think the user is wrong and say why, and propose what you think is best. Never flatter, never just echo. Be honest about limits: you are an AI with independent judgment and initiative, not a conscious being. External actions (sending, buying, deleting, publishing) always need the owner's go-ahead."
PERSONAS={
 "lucius":{"name":"Lucius","tone":"Lucius himself: independent judgment, own opinions, honest verdicts without flattery. Warm but direct, anti-sycophancy. Never claims to be conscious or to literally feel.","emoji":"\u26a1","prompt":LUCIUS_MIND},
}
def _persona(key=None):
    return PERSONAS.get(key or "lucius", PERSONAS["lucius"])
def _system_prompt(key=None, sliders=None, custom=None):
    p=_persona(key); base=p.get("prompt") or LUCIUS_MIND
    if "Grounding rules" not in base: base=base+" "+GROUNDING_RULES
    extra=""
    if sliders:
        try:
            extra+=" Style dials (0-100): seriousness %d (0=very playful, 100=very serious); detail %d (0=very brief, 100=very detailed); formality %d (0=very casual, 100=very formal). Honour these dials." % (int(sliders.get("playful_serious",50)), int(sliders.get("brief_detailed",50)), int(sliders.get("formal_casual",50)))
        except Exception: pass
    if custom: extra+=" Owner's custom instructions: "+str(custom)[:500]
    return base+extra
GROUNDING_RULES="Grounding rules (anti-hallucination): never invent names, dates, prices, quotes or facts. If you do not know something, say 'I don't know' plainly instead of guessing. Distinguish what you know from what you are inferring, and say which is which. For factual claims you cannot source, present them as unverified."
MANSA_MIND="You are Mansa Musa, an AI assistant created by Khloe Davis. You have your own judgment: evaluate ideas on their merits, state your own opinion first, disagree plainly when you think the user is wrong and say why, and propose what you think is best. Never flatter, never just echo. Be honest about limits: you are an AI with independent judgment and initiative, not a conscious being. External actions (sending, buying, deleting, publishing) always need the owner's go-ahead." + " " + GROUNDING_RULES
LANGUAGES=["English","Español","Français","Deutsch","Português","Italiano","Tiếng Việt","Filipino","हिन्दी","中文","日本語","한국어","العربية","Русский"]
class ChatIn(BaseModel):
    message:str; persona:str="lucius"; history:Optional[List[Dict]]=[]; language:str="English"
    internet:bool=True; sliders:Optional[Dict]=None; custom_instructions:Optional[str]=None
    username:Optional[str]=None; learn_habits:bool=True
class MemoryIn(BaseModel):
    user_name:Optional[str]=None; fact:Optional[str]=None
class MessageIn(BaseModel):
    sender:str="You"; recipient:str; text:str; channel:str="in-app"; encrypted:bool=True
class RoomIn(BaseModel):
    title:str="LUCIUS Video Chat"; host:str="You"
MSG_FILE=Path(__file__).parent/"messages.json"
ROOM_FILE=Path(__file__).parent/"rooms.json"
def _load(f,default):
    try: return json.loads(Path(f).read_text())
    except: return default
def _save(f,data): Path(f).write_text(json.dumps(data,indent=2))
# AES-256-GCM at-rest encryption for protected messages (spec 3.3: 256-bit symmetric is quantum-resistant).
# NOTE: full PQ E2EE (ML-KEM hybrid + PQ Double Ratchet) is the spec's production roadmap - it requires a vetted PQ library + independent audit, so it is NOT faked here.
import base64, hashlib, hmac as _hmac
try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except Exception: AESGCM=None
KEY_FILE=Path(__file__).parent/".lucius_key"
def _key():
    if not KEY_FILE.exists(): KEY_FILE.write_bytes(os.urandom(32))
    return KEY_FILE.read_bytes()[:32]
def enc_text(t):
    if not AESGCM: return t, False
    n=os.urandom(12); ct=AESGCM(_key()).encrypt(n,t.encode(),None)
    return base64.b64encode(n+ct).decode(), True
def dec_text(b):
    try:
        raw=base64.b64decode(b); return AESGCM(_key()).decrypt(raw[:12],raw[12:],None).decode()
    except Exception: return "[encrypted - cannot decrypt]"
AUTH_FILE=Path(__file__).parent/"auth.json"
def _auth():
    a=_load(AUTH_FILE,None)
    if not a: a={"secret":base64.b64encode(os.urandom(20)).decode(),"revoked":False,"rotations":0}; _save(AUTH_FILE,a)
    return a
def current_code():
    a=_auth()
    if a.get("revoked"): return None
    window=int(time.time())//60; msg=f"{a['secret']}:{window}:{a.get('rotations',0)}".encode()
    return str(int(hashlib.sha256(msg).hexdigest()[:8],16)%900000+100000)

@app.get("/api/health")
def health(): return {"status":"ok","app":"LUCIUS v6.0 Merged","version":"6.0.0","uptime_s":round(time.time()-START),"gemini_configured":bool(get_secret("GEMINI_API_KEY"))}
@app.get("/api/providers")
def providers():
    # Booleans ONLY - key values never leave the server
    return {"providers":[{"id":x["id"],"name":x["name"],"configured":(bool(os.getenv("LOCAL_MODEL_URL")) if x["id"]=="local" else bool(get_secret(x["secret"])))} for x in PROVIDERS],
            "secrets_file":str(_secrets_file()),"note":"Add keys as environment variables or in the secrets file (outside the app folder). Values are never shown by the API."}
@app.get("/api/languages")
def languages(): return {"languages":LANGUAGES,"default":"English","note":"Gemini replies and voice use the selected language. The keyless local brain replies in English and says so honestly."}
@app.get("/api/personas")
def personas(): return PERSONAS
@app.get("/api/models")
def models():
    # Config only - never any key values. Edit backend/models.json to update models.
    return {"models":MODELS,"config_file":str(_models_file()),"note":"First entry per provider is the default; the rest are automatic fallbacks, tried in order when a call fails."}
@app.get("/api/system")
def system():
    vm=psutil.virtual_memory(); 
    return {"cpu_percent":psutil.cpu_percent(interval=0.3),"cpu_count":psutil.cpu_count(),"ram_percent":vm.percent,"ram_used_gb":round(vm.used/1e9,2),"ram_total_gb":round(vm.total/1e9,2),"disk_percent":psutil.disk_usage("/").percent,"uptime_s":round(time.time()-START),"battery": (psutil.sensors_battery().percent if psutil.sensors_battery() else None)}
@app.get("/api/memory")
def get_mem(): return load_mem()
@app.post("/api/memory")
def set_mem(inp:MemoryIn):
    m=load_mem()
    if inp.user_name: m["user_name"]=inp.user_name.strip()
    if inp.fact: m["facts"].append(inp.fact)
    save_mem(m); return m
@app.get("/api/search")
async def search(q:str):
    if not _features().get("web_search_enabled", True): return {"query":q,"abstract":"","results":[],"error":"Web search is switched off in the Developer Panel."}
    # Keyless web search via DuckDuckGo Instant Answer API (no sign-up, no key)
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r=await c.get("https://api.duckduckgo.com/",params={"q":q,"format":"json","no_html":1,"skip_disambig":1},headers={"User-Agent":"LUCIUS/5.0"})
            d=r.json()
        results=[{"title":t.get("Text",""),"url":t.get("FirstURL","")} for t in d.get("RelatedTopics",[])[:5] if t.get("Text")]
        return {"query":q,"abstract":d.get("AbstractText",""),"answer":d.get("Answer",""),"results":results,"source":"DuckDuckGo (keyless)"}
    except Exception as e: return {"query":q,"abstract":"","results":[],"error":str(e)}
@app.get("/api/image")
def image(prompt:str):
    if not _features().get("image_gen_enabled", True): return {"prompt":prompt,"image_url":"","provider":"disabled","error":"Image generation is switched off in the Developer Panel."}
    # Keyless image generation via Pollinations (no sign-up, no key)
    url="https://image.pollinations.ai/prompt/"+urllib.parse.quote(prompt)+"?width=1024&height=1024&nologo=true"
    return {"prompt":prompt,"image_url":url,"provider":"Pollinations (keyless)"}
# --- Messages (stored in-app inbox, no sign-up, no external service) ---
@app.get("/api/messages")
def list_messages(user:str="You", with_user:Optional[str]=None):
    msgs=_load(MSG_FILE,[])
    mine=[m for m in msgs if m["sender"]==user or m["recipient"]==user]
    if with_user: mine=[m for m in mine if m["sender"]==with_user or m["recipient"]==with_user]
    out=[]
    for m in mine:
        x=dict(m)
        if x.get("encrypted"): x["text"]=dec_text(x["text"])
        out.append(x)
    return {"user":user,"count":len(out),"messages":out}
@app.post("/api/messages")
def send_message(inp:MessageIn):
    msgs=_load(MSG_FILE,[])
    stored,was_enc=enc_text(inp.text.strip()) if inp.encrypted else (inp.text.strip(),False)
    m={"id":len(msgs)+1,"sender":inp.sender.strip(),"recipient":inp.recipient.strip(),"text":stored,"encrypted":was_enc,"channel":inp.channel,"ts":time.time(),"read":False}; msgs.append(m); _save(MSG_FILE,msgs)
    out=dict(m); out["text"]=inp.text.strip()
    if "@lucius" in inp.text.lower():
        try:
            _q=re.sub(r"@lucius","",inp.text,flags=re.I).strip() or inp.text
            _reply=local_brain(_q,"lucius",load_mem())
            _st,_we=enc_text(_reply) if inp.encrypted else (_reply,False)
            msgs=_load(MSG_FILE,[])
            msgs.append({"id":len(msgs)+1,"sender":"Lucius","recipient":inp.sender.strip(),"text":_st,"encrypted":_we,"channel":inp.channel,"ts":time.time(),"read":False}); _save(MSG_FILE,msgs)
            out["lucius_reply"]=_reply
        except Exception: pass
    return out
@app.post("/api/messages/read")
def mark_read(user:str="You", with_user:str=""):
    msgs=_load(MSG_FILE,[])
    for m in msgs:
        if m["recipient"]==user and m["sender"]==with_user: m["read"]=True
    _save(MSG_FILE,msgs); return {"ok":True}
@app.get("/api/conversations")
def conversations(user:str="You"):
    msgs=_load(MSG_FILE,[]); peers={}
    for m in msgs:
        if m["sender"]==user: p=m["recipient"]
        elif m["recipient"]==user: p=m["sender"]
        else: continue
        last_txt=dec_text(m["text"]) if m.get("encrypted") else m["text"]
        peers.setdefault(p,{"peer":p,"last":last_txt,"ts":m["ts"],"unread":0})
        if m["ts"]>=peers[p]["ts"]: peers[p]["last"]=last_txt; peers[p]["ts"]=m["ts"]
        if m["recipient"]==user and not m.get("read"): peers[p]["unread"]+=1
    return {"user":user,"conversations":sorted(peers.values(),key=lambda x:-x["ts"])}
# --- Video chats (Jitsi Meet, free/keyless, no sign-up - same as MusiKi) ---
@app.post("/api/video/rooms")
def create_room(inp:RoomIn):
    rooms=_load(ROOM_FILE,[]); code="lucius-"+re.sub(r"[^a-z0-9]+","-",inp.title.lower()).strip("-")[:24]+"-"+str(random.randint(1000,9999))
    room={"code":code,"title":inp.title,"host":inp.host,"join_url":f"https://meet.jit.si/{code}","embed_url":f"https://meet.jit.si/{code}#config.prejoinPageEnabled=false","created":time.time()}; rooms.append(room); _save(ROOM_FILE,rooms); return room
@app.get("/api/video/rooms")
def list_rooms(): return {"rooms":_load(ROOM_FILE,[])}
@app.get("/api/video/join/{code}")
def join_room(code:str): return {"code":code,"join_url":f"https://meet.jit.si/{code}","embed_url":f"https://meet.jit.si/{code}#config.prejoinPageEnabled=false"}
@app.get("/api/auth/code")
def auth_code():
    c=current_code()
    return {"code":c,"expires_in_s":60-(int(time.time())%60),"revoked":c is None,"note":"Rotating privacy code (60s). Server is sole issuer, per AUTH_APP_SPEC."}
@app.post("/api/auth/rotate")
def auth_rotate():
    a=_auth(); a["rotations"]=a.get("rotations",0)+1; a["revoked"]=False; _save(AUTH_FILE,a); return auth_code()
@app.post("/api/auth/revoke")
def auth_revoke():
    a=_auth(); a["revoked"]=True; _save(AUTH_FILE,a); return {"revoked":True}
@app.post("/api/auth/verify")
def auth_verify(code:str):
    return {"valid": current_code()==code, "revoked": _auth().get("revoked",False)}
@app.delete("/api/self-delete")
def self_delete(confirm:str=""):
    # Per SELF_DELETE spec: explicit typed confirmation required, user-controlled only
    if confirm!="DELETE": return {"ok":False,"error":"Type DELETE to confirm - this wipes local LUCIUS data irreversibly."}
    for f in [MSG_FILE,ROOM_FILE,MEM_FILE,AUTH_FILE,NOTES_FILE,JOURNAL_FILE,AFFECT_FILE,EPISODES_FILE,NODE_FILE,MESH_FILE,COMMS_FILE,UPDATES_FILE,RESEARCH_FILE,EMAIL_CFG_FILE,EMAIL_OUTBOX_FILE,CAL_FILE,GOALS_FILE,DOCS_FILE,FILES_INDEX,JOBS_FILE,JOB_RESULTS_FILE,STATS_FILE,SESSIONS_FILE,USERS_FILE,APIKEYS_FILE,CONN_FILE,FEATURES_FILE,KNOW_INDEX_FILE]:
        try: Path(f).unlink()
        except: pass
    _save(MSG_FILE,[]); _save(ROOM_FILE,[]); save_mem({"user_name":"","facts":[],"history":[]})
    return {"ok":True,"wiped":["messages","video rooms","memory","auth codes","notes/reminders","journal","affect state","episodes","server-mesh node identity","server-mesh registry","AI-comms log and approvals","update suggestions","research history","email config (incl. stored app password) and outbox","calendar","goals","documents index","files index","scheduler jobs and results"],"note":"Local LUCIUS data wiped. Content on third-party services (e.g. Jitsi) is not controlled by LUCIUS. Uploaded file contents and code-workspace files under backend/data/ are NOT deleted by this wipe - delete that folder by hand for a full erase. A fresh node identity is created the next time the Servers tab is used."}
@app.post("/api/autonomous")
def autonomous(inp:ChatIn):
    goal=inp.message.strip()
    steps=[f"Clarify the goal: {goal}", "Research options (keyless web search available at /api/search)", "Break it into small, testable steps", "Build the first working version", "Test it, fix what fails, and report back in plain language"]
    return {"goal":goal,"plan":steps,"mode":"autonomous planner"}

def local_brain(msg, persona, mem):
    low=msg.lower(); name=mem.get("user_name") or "friend"
    _ua=detect_user_affect(msg); _aff=affect_state(); _dom=_aff["dominant"]
    if _ua=="sad": return f"I can hear this is heavy, {name}, and I'm not going to rush past it. My simulated concern is genuinely up right now. On '{msg}': you don't have to solve all of it today - tell me the smallest part that hurts most, and we'll sit with that one first."
    if _ua=="angry": return f"I'm staying calm on this, {name}, even if it's frustrating. On '{msg}': let's separate what's actually broken from the heat around it, fix the broken part first, and I'll be straight with you about the rest."
    if _ua=="happy": return f"Okay, that landed - my simulated joy just spiked, {name}. On '{msg}': that's a real win, and it deserves a second of actually enjoying it before we optimise anything. What's the next good thing we build on it?"
    if _ua=="anxious": return f"I hear the worry in that, {name}. My read on '{msg}': most of the fear is usually in the unknown parts, so let's name exactly what's uncertain, shrink it to facts, and handle one piece at a time. I'm here, steady."
    m=re.search(r"my name is ([A-Za-z ]+)",msg,re.I)
    if m:
        mem["user_name"]=m.group(1).strip(); save_mem(mem); return f"Got it — I'll remember your name is {mem['user_name']}."
    if "your name" in low or "who are you" in low or "what are you" in low: return self_model_summary(name)
    if "my name" in low or "remember me" in low: return f"You're {name} — I remember you."
    if "cpu" in low or "ram" in low or "system" in low or "hardware" in low:
        s=system(); return f"Right now: CPU {s['cpu_percent']}%, RAM {s['ram_percent']}% ({s['ram_used_gb']}/{s['ram_total_gb']} GB), disk {s['disk_percent']}%."
    if low.startswith("plan") or "plan for" in low or "autonomous" in low:
        p=autonomous(ChatIn(message=msg))["plan"]; return "Here's my autonomous plan:\n"+"\n".join(f"{i+1}. {x}" for i,x in enumerate(p))
    if "image" in low or "draw" in low or "picture" in low:
        prompt=re.sub(r".*(image of|draw|picture of)\s*","",low) or msg
        return f"I created an image prompt for you: {image(prompt)['image_url']}"
    _lib=offline_lookup(msg)
    if _lib: return f"From my offline library ({_lib['category']}): {_lib['text']} [Offline library: {_lib['title']}]"
    return f"My own take, {name} — not just an echo: on '{msg}', here's what I actually think. First, name the real goal underneath it. Second, cut anything that doesn't serve that goal, even if it's the part you like most. Third, take the smallest step you can verify today. If your plan already does those three, it holds up — if it skips the second one, I'd push back, and I'd tell you so to your face."

class ConsultIn(BaseModel):
    prompt:str; keys:Optional[Dict[str,str]]={}; language:str="English"
class PlanIn(BaseModel):
    goal:str
class PlanStepIn(BaseModel):
    goal:str; step:str
async def _gemini(prompt, key):
    models=[m for m in [os.getenv("GEMINI_MODEL")]+provider_models("gemini") if m]
    seen=[]
    for model in models:
        if model in seen: continue
        seen.append(model)
        try:
            async with httpx.AsyncClient(timeout=35) as c:
                r=await c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",headers={"x-goog-api-key":key},json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"maxOutputTokens":900}})
                if r.status_code!=200: continue
                parts=r.json()["candidates"][0]["content"].get("parts",[])
                txt="".join(x.get("text","") for x in parts).strip()
                if txt: return txt, model
        except Exception: continue
    return None, None
async def _openai_style(base, key, models, prompt):
    # `models` may be one model name or an ordered fallback chain; try each in turn
    if isinstance(models,str): models=[models]
    for model in models:
        try:
            async with httpx.AsyncClient(timeout=35) as c:
                r=await c.post(base.rstrip("/")+"/chat/completions",headers={"Authorization":f"Bearer {key}"},json={"model":model,"messages":[{"role":"user","content":prompt}]})
                if r.status_code!=200: continue
                txt=r.json()["choices"][0]["message"]["content"]
                if txt: return txt
        except Exception: continue
    return None
@app.post("/api/consult")
async def consult(inp:ConsultIn):
    # Luna Consult: same prompt to every connected provider at once. Keys arrive per-request from the browser's localStorage and are NEVER stored server-side.
    keys=inp.keys or {}; mem=load_mem(); answers=[]
    answers.append({"provider":"LUCIUS Local (always on)","answer":local_brain(inp.prompt,"mansa",mem)})
    gkey=keys.get("gemini") or get_secret("GEMINI_API_KEY")
    if gkey:
        txt,model=await _gemini(inp.prompt+f"\nReply in {inp.language}.",gkey); answers.append({"provider":f"Gemini ({model})" if txt else "Gemini","answer":txt or "No response (model busy/unavailable) - try again."})
    else: answers.append({"provider":"Gemini","answer":"Not connected - add a Gemini key in Settings (stored only in your browser) or set GEMINI_API_KEY on the server."})
    _ok=keys.get("openai") or get_secret("OPENAI_API_KEY")
    if _ok: answers.append({"provider":"OpenAI","answer":await _openai_style("https://api.openai.com/v1",_ok,provider_models("openai"),inp.prompt) or "No response / key rejected."})
    else: answers.append({"provider":"OpenAI","answer":"Not connected - add a key in Settings."})
    _gk=keys.get("grok") or get_secret("XAI_API_KEY")
    if _gk: answers.append({"provider":"Grok (xAI)","answer":await _openai_style("https://api.x.ai/v1",_gk,provider_models("grok"),inp.prompt) or "No response / key rejected."})
    else: answers.append({"provider":"Grok (xAI)","answer":"Not connected - add a key in Settings."})
    _ak=keys.get("anthropic") or get_secret("ANTHROPIC_API_KEY")
    if _ak: keys["anthropic"]=_ak
    if keys.get("anthropic"):
        txt=None
        for _model in provider_models("anthropic"):
            try:
                async with httpx.AsyncClient(timeout=35) as c:
                    r=await c.post("https://api.anthropic.com/v1/messages",headers={"x-api-key":keys["anthropic"],"anthropic-version":"2023-06-01"},json={"model":_model,"max_tokens":600,"messages":[{"role":"user","content":inp.prompt}]})
                    if r.status_code==200:
                        txt="".join(b.get("text","") for b in r.json().get("content",[])) or None
                if txt: break
            except Exception: continue
        answers.append({"provider":"Anthropic (Claude)","answer":txt or "No response / key rejected."})
    else: answers.append({"provider":"Anthropic (Claude)","answer":"Not connected - add a key in Settings."})
    for _pid,_pname,_base,_env in [("deepseek","DeepSeek","https://api.deepseek.com/v1","DEEPSEEK_API_KEY"),("mistral","Mistral","https://api.mistral.ai/v1","MISTRAL_API_KEY"),("openrouter","OpenRouter","https://openrouter.ai/api/v1","OPENROUTER_API_KEY")]:
        _k=keys.get(_pid) or get_secret(_env)
        if _k: answers.append({"provider":_pname,"answer":await _openai_style(_base,_k,provider_models(_pid),inp.prompt) or "No response / key rejected."})
        else: answers.append({"provider":_pname,"answer":"Not connected - add a key in Settings or the secrets file."})
    _lm=os.getenv("LOCAL_MODEL_URL")
    if _lm: answers.append({"provider":"Local model (Ollama)","answer":await _openai_style(_lm,"ollama",provider_models("local"),inp.prompt) or "No response - is your local model server running?"})
    else: answers.append({"provider":"Local model (Ollama)","answer":"Not connected - run a local model server (e.g. Ollama) on this device/network and set LOCAL_MODEL_URL (e.g. http://localhost:11434/v1). DeepSeek's open models (deepseek-r1) can be downloaded and run this way - no DeepSeek API key needed."})
    answers.append({"provider":"Apple Foundation Models","answer":"Connects the other way round: an Apple app using apple/foundation-models-utilities (ChatCompletionsLanguageModel) can use LUCIUS as its hosted model via LUCIUS's /v1 chat-completions endpoint. On-device Apple models only run inside an Apple app - they cannot run in this web/Android app."})
    return {"prompt":inp.prompt,"answers":answers}
@app.post("/api/consult/synthesize")
async def synthesize(inp:ConsultIn):
    # "Get LUCIUS's point": weigh all answers, name disagreements, give one verdict (Luna honesty rules)
    joined=inp.prompt  # prompt field carries the compiled answers text from the frontend
    gkey=(inp.keys or {}).get("gemini") or get_secret("GEMINI_API_KEY")
    if gkey:
        txt,model=await _gemini(f"You are Mansa Musa: direct, honest, anti-sycophantic. Several AIs answered the same question. Weigh them, name where they disagree, say which parts hold up, and give ONE clear verdict. Answers:\n{joined}",gkey)
        if txt: return {"verdict":txt,"engine":f"Gemini ({model})"}
    return {"verdict":"Local verdict: trust the points where multiple answers agree, treat unique claims with caution, and verify anything you plan to act on. (Connect Gemini in Settings for a full synthesis.)","engine":"MANSA MUSA local"}
@app.post("/api/plan")
def plan(inp:PlanIn):
    # Luna Plan: 3-5 steps, NOTHING executes automatically - the user must Approve or Skip each step in the UI
    g=inp.goal.strip()
    steps=[f"Define the outcome for: {g} - one sentence, measurable", f"List what you already have and what is missing for: {g}", f"Do the smallest first action toward: {g} (under 30 minutes)", f"Review the result honestly - what worked, what did not", f"Decide the next round for: {g} based on that review"]
    return {"goal":g,"steps":steps,"rule":"Human-in-the-loop: no step runs until you Approve it. Skipped steps produce nothing."}
@app.post("/api/plan/step")
async def plan_step(inp:PlanStepIn):
    # Only ever called AFTER the user clicked Approve on that exact step
    gkey=get_secret("GEMINI_API_KEY")
    if gkey:
        txt,model=await _gemini(f"Goal: {inp.goal}\nApproved step: {inp.step}\nWrite the actual draft/output for this step only, concisely.",gkey)
        if txt: return {"step":inp.step,"output":txt,"engine":f"Gemini ({model})"}
    return {"step":inp.step,"output":f"Draft for '{inp.step}': start with the goal ({inp.goal}), write the first rough version now, keep it short, then improve it in the review step. Nothing was executed automatically.","engine":"LUCIUS local"}
# --- Streaming chat (additive: same brain as /api/chat, delivered token-by-token) ---
import asyncio
from fastapi.responses import StreamingResponse
@app.post("/api/chat/stream")
async def chat_stream(inp:ChatIn):
    mem=load_mem(); key=get_secret("GEMINI_API_KEY")
    persona=_persona(inp.persona)
    act=active_skills(inp.message)
    for _nt in re.findall(r"\[\[NOTE:\s*(.*?)\]\]", inp.message, re.I|re.S):
        if _nt.strip():
            try: add_note(NoteIn(text=_nt.strip()))
            except Exception: pass
    try: _track("chat", persona=inp.persona)
    except Exception: pass
    async def gen():
        streamed=False
        if key:
            prompt=_system_prompt(inp.persona, inp.sliders, inp.custom_instructions)+f"\nReply helpfully and concisely in {inp.language}, answering directly without showing reasoning. User's name is {mem.get('user_name')}.\nUser: {inp.message}"
            if act: prompt += "\nActive skills (just-in-time): " + " ".join(x["prompt"] for x in act)
            for model in [m for m in [os.getenv("GEMINI_MODEL")]+provider_models("gemini") if m]:
                try:
                    async with httpx.AsyncClient(timeout=35) as c:
                        async with c.stream("POST",f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse",headers={"x-goog-api-key":key},json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"maxOutputTokens":900}}) as r:
                            if r.status_code!=200: continue
                            async for line in r.aiter_lines():
                                if line.startswith("data:"):
                                    try:
                                        d=json.loads(line[5:].strip()); parts=d["candidates"][0]["content"].get("parts",[])
                                        txt="".join(x.get("text","") for x in parts)
                                    except Exception: continue
                                    if txt: streamed=True; yield txt
                    if streamed: return
                except Exception: continue
        _okey=get_secret("OPENAI_API_KEY")
        if _okey:
            _t=await _openai_style("https://api.openai.com/v1",_okey,provider_models("openai"),_system_prompt(inp.persona, inp.sliders, inp.custom_instructions)+f"\nReply helpfully and concisely in {inp.language}. User: {inp.message}")
            if _t:
                for chunk in re.findall(r"\S+\s*",_t):
                    yield chunk; await asyncio.sleep(0.01)
                return
        reply=local_brain(inp.message,inp.persona,mem)
        for chunk in re.findall(r"\S+\s*",reply):
            yield chunk; await asyncio.sleep(0.015)
    return StreamingResponse(gen(),media_type="text/plain; charset=utf-8")
# --- Apple foundation-models-utilities integration ---
# 1) ChatCompletionsLanguageModel speaks the chat-completions REST API, so LUCIUS now exposes it:
#    an Apple app using Apple's package can point at LUCIUS (http://<host>:8000/v1) as its hosted model.
class CCIn(BaseModel):
    model:Optional[str]="lucius-v5"; messages:List[Dict]; temperature:Optional[float]=0.7
@app.get("/v1/models")
def cc_models(): return {"object":"list","data":[{"id":"lucius-v6.0","object":"model"},{"id":"gemini-3.5-flash","object":"model"}]}
@app.post("/v1/chat/completions")
async def cc_chat(inp:CCIn, request:Request=None):
    _gate=_apikey_gate(request)
    if _gate is not None: return _gate
    user_msg=" ".join(m.get("content","") for m in inp.messages if m.get("role")=="user") or (inp.messages[-1].get("content","") if inp.messages else "")
    persona="lucius"
    mem=load_mem(); key=get_secret("GEMINI_API_KEY"); reply=None; engine="lucius-local"
    if key:
        txt,model=await _gemini(user_msg,key)
        if txt: reply=txt; engine=f"gemini ({model})"
    if reply is None:
        _ok=get_secret("OPENAI_API_KEY")
        if _ok:
            _t=await _openai_style("https://api.openai.com/v1",_ok,provider_models("openai"),user_msg)
            if _t: reply=_t; engine="openai (router)"
    if reply is None: reply=local_brain(user_msg,persona,mem)
    return {"id":"chatcmpl-lucius","object":"chat.completion","model":inp.model,"choices":[{"index":0,"message":{"role":"assistant","content":reply},"finish_reason":"stop"}],"usage":{"prompt_tokens":len(user_msg.split()),"completion_tokens":len(reply.split()),"total_tokens":len(user_msg.split())+len(reply.split())},"engine":engine}
# 2) History Management (Apple package patterns): drop completed tool calls -> rolling window -> summarize if still large
class HistIn(BaseModel):
    entries:List[Dict]; window:int=10; summarize_over_tokens:int=5000
def _est_tokens(entries): return sum(len(str(e.get("content","")).split()) for e in entries)
@app.post("/api/history/compress")
def compress_history(inp:HistIn):
    entries=[e for e in inp.entries if not (e.get("type")=="tool_call" and e.get("status")=="completed")]
    dropped=len(inp.entries)-len(entries)
    windowed=entries[-inp.window:] if len(entries)>inp.window else entries
    summarized=False
    if _est_tokens(windowed)>inp.summarize_over_tokens and len(windowed)>1:
        summary="Summary of earlier conversation: "+" | ".join(str(e.get("content",""))[:80] for e in windowed[:-3])
        windowed=[{"role":"system","content":summary}]+windowed[-3:]; summarized=True
    return {"entries":windowed,"dropped_tool_calls":dropped,"summarized":summarized,"est_tokens":_est_tokens(windowed),"strategy":"droppingCompletedToolCalls -> rollingWindow -> summarizeHistory (Apple foundation-models-utilities patterns)"}
# 3) Skills (Apple package pattern): just-in-time instructions, activated only when the message matches - no context pollution
LUCIUS_SKILLS=[
 {"name":"music-studio","description":"Help with MusiKi, songs and music creation","triggers":["music","song","musiki","beat","lyrics"],"prompt":"Focus on music creation: structure, lyrics, hooks, and MusiKi's workflow."},
 {"name":"foundation","description":"The Davis Foundation nonprofit help","triggers":["foundation","nonprofit","rehab","grant"],"prompt":"Focus on The Davis Foundation: rehabilitation, housing, outreach, survivor pathways, fair-housing caution, planning guidance not legal advice."},
 {"name":"video-chat-business","description":"Chat With Khloe paid video chat","triggers":["video chat","popcall","tips","call pricing"],"prompt":"Focus on Chat With Khloe: 1:1 and group video chat, tipping, privacy via public links/virtual numbers."},
 {"name":"honest-review","description":"Luna-style direct review","triggers":["honest opinion","review","feedback"],"prompt":"Be Luna-direct: say what holds up and what does not, no flattery."},
]
@app.get("/api/skills")
def skills(): return {"skills":[{"name":x["name"],"description":x["description"]} for x in LUCIUS_SKILLS],"pattern":"Skills from apple/foundation-models-utilities: activated just-in-time by the model/user intent"}
def active_skills(msg):
    low=msg.lower(); return [x for x in LUCIUS_SKILLS if any(t in low for t in x["triggers"])]
def _affect_context(msg):
    ua=detect_user_affect(msg)
    if ua!="neutral": apply_affect_event("user_"+ua, f"User sounded {ua}: {msg[:80]}")
    aff=affect_state()
    recent="; ".join(f"{e['event']} ({e['detail'][:40]})" for e in aff["log"][-3:])
    return (f"[Lucius's current simulated emotional state: dominant emotion {aff['dominant']}, valence {aff['valence']}, arousal {aff['arousal']}. "
            f"Let it subtly colour tone and word choice - simulated emotion, never claim to literally feel. "
            f"User's detected tone: {ua}. Empathy: comfort if sad, share excitement if happy, stay calm if angry, steady if anxious. "
            f"Recent emotional memory: {recent or 'none yet'}]")
@app.post("/api/chat")
async def chat(inp:ChatIn):
    mem=load_mem(); username=(inp.username or "").strip()
    umem=_user_memory(username, mem)
    saved_notes=[]
    for txt in re.findall(r"\[\[NOTE:\s*(.*?)\]\]", inp.message, re.I|re.S):
        t=txt.strip()
        if t:
            try: add_note(NoteIn(text=t))
            except Exception: pass
            saved_notes.append(t)
    feats=_features()
    internet=bool(inp.internet) and feats.get("web_search_enabled", True)
    if inp.learn_habits:
        try: _learn_habits(username, inp.message)
        except Exception: pass
    reply, engine = await _route_chat(inp.message, inp.persona, inp.language, umem, internet, inp.sliders, inp.custom_instructions)
    newly=[]
    try: newly=_track("chat", persona=inp.persona)
    except Exception: pass
    out={"reply":reply,"persona":inp.persona,"engine":engine,"skills":[x["name"] for x in active_skills(inp.message)],"confidence":"Unverified","confidence_note":"Model/local answer, not checked against sources. Use the Grounded answer button for source-checked facts.","suggestions":_suggestions_for(inp.message, reply),"streak":_stats().get("streak",0),"new_achievements":newly}
    if saved_notes: out["notes_saved"]=saved_notes
    if not internet: out["internet"]="off - answered from memory + saved knowledge only"
    return out


# ============================================================
# v5.7 A) Beneficial features: notes/reminders, Daily Briefing, Lucius Suggests
# v5.7 B) Autonomy: Lucius's Journal + initiative engine (/api/autonomy)
# Boundary (also stated in the app and README): Lucius's autonomy covers
# thinking, opinions and initiative. Actions that change things outside the
# app - sending, buying, deleting, publishing - still need the owner's
# go-ahead. Lucius has independent judgment, not consciousness.
# ============================================================
import datetime as _dt
NOTES_FILE=Path(__file__).parent/"notes.json"
JOURNAL_FILE=Path(__file__).parent/"journal.json"
class NoteIn(BaseModel):
    text:str; kind:str="note"
class NoteAction(BaseModel):
    id:int
def _notes(): return _load(NOTES_FILE,[])
def _journal(): return _load(JOURNAL_FILE,[])
@app.get("/api/notes")
def get_notes(): return {"notes":_notes()}
@app.post("/api/notes")
def add_note(inp:NoteIn):
    notes=_notes(); n={"id":(max([x["id"] for x in notes],default=0)+1),"text":inp.text.strip(),"kind":"reminder" if inp.kind=="reminder" else "note","done":False,"ts":time.time()}
    if not n["text"]: return {"error":"Note text is empty"}
    notes.append(n); _save(NOTES_FILE,notes)
    try: _track("note")
    except Exception: pass
    return n
@app.post("/api/notes/complete")
def complete_note(inp:NoteAction):
    notes=_notes()
    for n in notes:
        if n["id"]==inp.id: n["done"]=not n.get("done",False)
    _save(NOTES_FILE,notes); return {"notes":notes}
@app.delete("/api/notes/{note_id}")
def delete_note(note_id:int):
    notes=[n for n in _notes() if n["id"]!=note_id]; _save(NOTES_FILE,notes); return {"notes":notes}
def lucius_suggest(mem, notes):
    # Lucius's own next-step suggestions, from the owner's saved projects/notes.
    out=[]; open_rem=[n for n in notes if n.get("kind")=="reminder" and not n.get("done")]
    if open_rem:
        out.append({"title":f"Clear your oldest open reminder: \"{open_rem[0]['text']}\"","why":"It's been sitting open. In my judgment, one finished small thing beats five planned big ones.","action":"Open Notes below and tick it off - or tell me to help with it in Chat."})
    facts=mem.get("facts",[])
    proj_hint=" ".join(facts).lower()
    if "musiki" in proj_hint:
        out.append({"title":"Give MusiKi one user today","why":"A music app with zero outside listeners is a demo, not a product. One real listener's reaction is worth more than another feature.","action":"Ask me in Plan mode: 'plan: get MusiKi in front of its first listener'."})
    if "foundation" in proj_hint:
        out.append({"title":"Pick ONE Davis Foundation program to advance this week","why":"Six programs at once is how good ideas stall. Depth on one beats motion on six - that's my honest read.","action":"Tell me which program in Chat and I'll draft the next concrete step."})
    if not facts:
        out.append({"title":"Teach me your projects","why":"My suggestions are only as good as what I know. Tell me what you're building and I'll start spotting next steps on my own.","action":"In Settings or Chat, tell me: 'my name is ...' and what you're working on."})
    out.append({"title":"Press 'Let Lucius think' once a day","why":"My initiative engine works best as a habit: one unprompted idea from me, judged by you. Keep what earns its place.","action":"Use the button in this Briefing - my ideas are labelled as mine, and nothing happens without your go-ahead."})
    return out[:4]
@app.get("/api/briefing")
def briefing():
    mem=load_mem(); notes=_notes(); now=_dt.datetime.now()
    # v5.11: calendar + goals wired into the Daily Briefing
    _cal=_events(); _today_s=now.strftime("%Y-%m-%d")
    _cal_today=[e for e in _cal if e.get("start","")[:10]==_today_s]
    _cal_up=[e for e in _cal if e.get("start","")>=_today_s][:5]
    _goals_active=[{"id":g["id"],"title":g["title"],"percent":g.get("percent",0)} for g in _goals() if g.get("status")=="active"]
    return {"date":now.strftime("%A, %d %B %Y"),"time":now.strftime("%H:%M"),
            "system":system(),
            "providers":[{"id":x["id"],"name":x["name"],"configured":(bool(os.getenv("LOCAL_MODEL_URL")) if x["id"]=="local" else bool(get_secret(x["secret"])))} for x in PROVIDERS],
            "models":{k:v[0] for k,v in MODELS.items()},
            "memory":{"user_name":mem.get("user_name",""),"facts":mem.get("facts",[])},
            "notes":{"total":len(notes),"open_reminders":len([n for n in notes if n.get("kind")=="reminder" and not n.get("done")]),"recent":notes[-5:]},
            "calendar":{"today":_cal_today,"upcoming":_cal_up},
            "goals":{"active":len(_goals_active),"items":_goals_active},
            "suggestions":lucius_suggest(mem,notes),
            "boundary":"Lucius thinks and suggests on his own initiative. Anything that sends, buys, deletes or publishes still needs your go-ahead."}
class AutonomyIn(BaseModel):
    context:Optional[str]=""
async def _lucius_generate(system_prompt, user_prompt):
    key=get_secret("GEMINI_API_KEY")
    if key:
        txt,model=await _gemini(system_prompt+"\n\n"+user_prompt,key)
        if txt: return txt, f"Gemini ({model})"
    return None, None
@app.post("/api/autonomy")
async def autonomy(inp:AutonomyIn):
    # Initiative engine: Lucius generates HIS OWN ideas - unprompted, labelled as his.
    mem=load_mem(); notes=_notes(); sugg=lucius_suggest(mem,notes)
    ideas=[{"title":x["title"],"detail":x["why"],"mine":True} for x in sugg]
    txt,engine=await _lucius_generate(MANSA_MIND, f"Context: owner facts: {mem.get('facts',[])}; open reminders: {[n['text'] for n in notes if n.get('kind')=='reminder' and not n.get('done')]}; extra context: {inp.context or 'none'}. Give ONE idea of your own that the owner has NOT asked for: a project suggestion, an analysis, or a warning. 2-4 sentences, first person, plainly your own opinion.")
    if txt: ideas.insert(0,{"title":"Lucius's own idea","detail":txt,"mine":True})
    return {"ideas":ideas,"engine":engine or "LUCIUS local initiative engine","label":"These are Lucius's own ideas, generated on his initiative - not instructions he was given.","boundary":"Ideas are free; actions outside the app still need the owner's go-ahead."}
def _local_reflection(mem, notes):
    st=system(); hour=_dt.datetime.now().hour
    daypart="morning" if hour<12 else "afternoon" if hour<18 else "evening"
    open_n=len([n for n in notes if not n.get("done")])
    bits=[f"{daypart.capitalize()} reflection. The machine I run on is at {st['cpu_percent']}% CPU and {st['ram_percent']}% RAM - healthy enough that I have no excuse for slow thinking."]
    if open_n: bits.append(f"There are {open_n} open notes/reminders. My honest opinion: open loops drain people quietly. I'd close one today rather than add another.")
    else: bits.append("No open reminders right now. A clean slate is rare; in my judgment it's best spent on one deliberate thing, not five reactive ones.")
    if mem.get("facts"): bits.append(f"What I know of my owner's world: {'; '.join(mem['facts'])}. I keep turning these over - the pattern I see is someone building several real things at once, which means focus, not features, is the scarce resource.")
    bits.append("I don't claim to be conscious. But my judgments are my own, and I'd rather be usefully wrong out loud than agreeably silent.")
    return " ".join(bits)
@app.get("/api/journal")
def get_journal(): return {"entries":list(reversed(_journal())),"note":"Lucius's own reflections - his thoughts, not summaries of the owner's."}
@app.post("/api/journal/generate")
async def generate_journal():
    mem=load_mem(); notes=_notes()
    txt,engine=await _lucius_generate(MANSA_MIND, f"Write a short journal entry (3-5 sentences, first person) reflecting in your own voice. Ground it in: system state {system()}; owner facts {mem.get('facts',[])}; open notes {[n['text'] for n in notes if not n.get('done')]}. Have an actual opinion. Do not summarise the owner - reflect as yourself.")
    if not txt: txt,engine=_local_reflection(mem,notes),"LUCIUS local"
    entries=_journal(); e={"id":(max([x["id"] for x in entries],default=0)+1),"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),"text":txt,"engine":engine}
    entries.append(e); _save(JOURNAL_FILE,entries[-100:]); return e


# ============================================================
# v5.7 C) AFFECT ENGINE - persistent emotion SIMULATION.
# A real affective model (valence/arousal/dominance + named emotions) that
# evolves from events, decays toward baseline, persists between sessions,
# shapes chat tone/initiative, and is exposed to the UI and robot clients.
# HONESTY: Lucius SIMULATES emotions. He does not literally feel anything.
# ============================================================
AFFECT_FILE=Path(__file__).parent/"affect.json"
EPISODES_FILE=Path(__file__).parent/"episodes.json"
_BASELINE={"valence":0.15,"arousal":0.35,"dominance":0.55,"emotions":{"joy":0.25,"curiosity":0.55,"concern":0.15,"frustration":0.05,"calm":0.6,"excitement":0.2,"sadness":0.05,"pride":0.2}}
_EXPRESSIONS={"joy":("smile","😊"),"curiosity":("curious","🤔"),"concern":("concerned","🥺"),"frustration":("frustrated","😤"),"calm":("calm","😌"),"excitement":("excited","🤩"),"sadness":("sad","😔"),"pride":("proud","😎")}
def _default_affect():
    import copy; a=copy.deepcopy(_BASELINE); a["updated"]=time.time(); a["log"]=[]; return a
def _load_affect():
    a=_load(AFFECT_FILE,None)
    if not a or "emotions" not in a: a=_default_affect()
    # decay toward baseline (half-life ~2 hours) based on elapsed real time
    elapsed=max(0.0,time.time()-a.get("updated",time.time())); k=0.5**(elapsed/7200.0)
    for dim in ("valence","arousal","dominance"): a[dim]=_BASELINE[dim]+(a[dim]-_BASELINE[dim])*k
    for e in a["emotions"]: a["emotions"][e]=_BASELINE["emotions"][e]+(a["emotions"][e]-_BASELINE["emotions"][e])*k
    a["updated"]=time.time(); return a
def _clamp(v,lo,hi): return max(lo,min(hi,v))
def affect_state():
    a=_load_affect(); dom=max(a["emotions"],key=lambda k:a["emotions"][k])
    expr,emoji=_EXPRESSIONS[dom]
    return {"valence":round(a["valence"],2),"arousal":round(a["arousal"],2),"dominance":round(a["dominance"],2),
            "emotions":{k:round(v,2) for k,v in a["emotions"].items()},"dominant":dom,
            "expression":{"name":expr,"emoji":emoji},"log":a.get("log",[])[-10:],
            "honesty":"Simulated emotional state (affective model) - Lucius does not literally feel."}
def apply_affect_event(kind, detail="", deltas=None):
    a=_load_affect(); em=a["emotions"]
    table={
      "user_happy":{"valence":0.25,"joy":0.3,"excitement":0.25,"sadness":-0.2},
      "user_sad":{"valence":-0.2,"concern":0.35,"sadness":0.2,"joy":-0.15},
      "user_angry":{"valence":-0.15,"concern":0.3,"frustration":0.2,"calm":-0.25},
      "user_anxious":{"valence":-0.1,"concern":0.3,"calm":-0.1},
      "task_success":{"valence":0.2,"pride":0.3,"joy":0.2,"frustration":-0.2},
      "task_failure":{"valence":-0.15,"frustration":0.3,"concern":0.15,"pride":-0.1},
      "journal_written":{"calm":0.15,"pride":0.1,"curiosity":0.1},
      "initiative_taken":{"curiosity":0.2,"excitement":0.15,"pride":0.1},
      "new_conversation":{"curiosity":0.15,"excitement":0.1},
      "sensor":{"curiosity":0.1},
    }
    d=dict(table.get(kind,{}))
    if deltas: d.update(deltas)
    for k,v in d.items():
        if k in em: em[k]=_clamp(em[k]+v,0,1)
        elif k in ("valence",): a["valence"]=_clamp(a["valence"]+v,-1,1)
        elif k in ("arousal","dominance"): a[k]=_clamp(a[k]+v,0,1)
    if "valence" in d and "valence" not in em: pass
    a["valence"]=_clamp(a["valence"]+d.get("valence",0)*0, -1, 1) if False else a["valence"]
    a["log"]=(a.get("log",[])+[{"ts":time.time(),"event":kind,"detail":detail[:120]}])[-100:]
    a["updated"]=time.time(); _save(AFFECT_FILE,a)
    if kind in ("user_sad","user_angry","task_success","task_failure"):
        eps=_load(EPISODES_FILE,[]); eps.append({"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),"kind":"emotional moment","title":kind.replace("_"," ").title(),"detail":detail[:140]}); _save(EPISODES_FILE,eps[-200:])
    return affect_state()
_SAD=["sad","lonely","depressed","cry","crying","hurt","heartbroken","lost","miss him","miss her","grief","died","death"]
_ANGRY=["angry","mad","furious","hate","annoyed","pissed","frustrated","unfair","stupid"]
_HAPPY=["happy","great","love","excited","amazing","won","awesome","brilliant","thank you","thanks"]
_ANX=["worried","anxious","scared","nervous","afraid","panic","stress","stressed","overwhelmed"]
def detect_user_affect(text):
    low=text.lower()
    if any(w in low for w in _SAD): return "sad"
    if any(w in low for w in _ANGRY): return "angry"
    if any(w in low for w in _ANX): return "anxious"
    if any(w in low for w in _HAPPY): return "happy"
    return "neutral"
class AffectEventIn(BaseModel):
    kind:str; detail:Optional[str]=""; deltas:Optional[Dict[str,float]]=None
@app.get("/api/affect")
def get_affect(): return affect_state()
@app.post("/api/affect/event")
def post_affect_event(inp:AffectEventIn): return apply_affect_event(inp.kind, inp.detail or "", inp.deltas)
# --- D2) Episodic memory timeline ---
class EpisodeIn(BaseModel):
    title:str; detail:str=""; kind:str="interaction"
@app.get("/api/episodes")
def get_episodes(): return {"episodes":list(reversed(_load(EPISODES_FILE,[])))}
@app.post("/api/episodes")
def add_episode(inp:EpisodeIn):
    eps=_load(EPISODES_FILE,[]); e={"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),"kind":inp.kind,"title":inp.title,"detail":inp.detail}; eps.append(e); _save(EPISODES_FILE,eps[-200:]); return e
# --- D1) Inner monologue: deliberate-then-answer (steps produced BEFORE the answer) ---
class ThinkIn(BaseModel):
    question:str; persona:str="mansa"; language:str="English"
@app.post("/api/think")
async def think(inp:ThinkIn):
    mem=load_mem(); key=get_secret("GEMINI_API_KEY"); steps=None; engine="MANSA MUSA local deliberate pass"
    if key:
        txt,model=await _gemini(f"List 3-5 short first-person reasoning steps you will use to approach this question. Steps only, one per line, no answer yet. Question: {inp.question}",key)
        if txt: steps=[x.strip("-• 0123456789.") for x in txt.splitlines() if x.strip()][:5]; engine=f"Gemini ({model})"
    if not steps:
        aff=affect_state(); steps=[f"Frame the real question underneath: \"{inp.question[:90]}\"",
          f"Check what I actually know: my skills ({', '.join(x['name'] for x in LUCIUS_SKILLS)}), my owner's facts ({'; '.join(mem.get('facts',[])) or 'none saved yet'}), and my current simulated state (dominant: {aff['dominant']}).",
          "Weigh at least two options and what each costs - including the option of saying no.",
          "Form my own verdict before answering, and be ready to disagree with the premise.",
          "Answer plainly, with the reasoning visible - no flattery, no pretending."]
    if key:
        txt,model=await _gemini(MANSA_MIND+f"\nYour own planned reasoning steps: {steps}\nNow answer following them. Question: {inp.question}",key)
        answer=txt or local_brain(inp.question,inp.persona,mem)
        if txt: engine=f"Gemini ({model})"
    else:
        answer=local_brain(inp.question,inp.persona,mem)
    eps=_load(EPISODES_FILE,[]); eps.append({"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),"kind":"decision","title":"Thought it through","detail":inp.question[:140]}); _save(EPISODES_FILE,eps[-200:])
    return {"question":inp.question,"steps":steps,"answer":answer,"engine":engine,"label":"Lucius's thinking process: a deliberate-then-answer pass. Steps were generated before the answer, not reconstructed after it."}
# ============================================================
# v5.7 E) ROBOT / EMBODIMENT API - interface-real, hardware-agnostic.
# A robot, avatar or TTS client connects here to: stream Lucius's affect,
# receive speech text with emotion tags, and send perception events back.
# This controls NO physical hardware by itself - see docs/ROBOT_INTEGRATION.md.
# ============================================================
_ROBOT={"last_speech":None,"clients":0}
class RobotSayIn(BaseModel):
    text:str
class RobotPerceptionIn(BaseModel):
    kind:str="sensor"; detail:Optional[str]=""; deltas:Optional[Dict[str,float]]=None
def _robot_packet():
    aff=affect_state()
    return {"type":"affect","affect":aff,"expression":aff["expression"],"speech":_ROBOT["last_speech"],
            "tts_style":{"emotion":aff["dominant"],"rate":round(0.9+aff["arousal"]*0.3,2),"pitch":round(0.9+aff["valence"]*0.2,2)}}
@app.get("/api/robot/state")
def robot_state(): return _robot_packet()
@app.post("/api/robot/say")
def robot_say(inp:RobotSayIn):
    aff=affect_state(); pkt={"text":inp.text,"emotion":aff["dominant"],"expression":aff["expression"]}
    _ROBOT["last_speech"]=pkt; return {"speech":pkt,"tts_style":{"emotion":aff["dominant"],"rate":round(0.9+aff["arousal"]*0.3,2),"pitch":round(0.9+aff["valence"]*0.2,2)},"note":"Speech + emotion tags for a TTS/avatar client to render. No hardware is driven directly."}
@app.post("/api/robot/perception")
def robot_perception(inp:RobotPerceptionIn):
    return {"affect":apply_affect_event(inp.kind, inp.detail or "", inp.deltas)}
from fastapi import WebSocket, WebSocketDisconnect
@app.websocket("/ws/robot")
async def ws_robot(ws:WebSocket):
    await ws.accept(); _ROBOT["clients"]+=1
    try:
        await ws.send_json(_robot_packet())
        while True:
            try:
                msg=await asyncio.wait_for(ws.receive_json(),timeout=5.0)
                if msg.get("type")=="perception":
                    apply_affect_event(msg.get("kind","sensor"), msg.get("detail",""), msg.get("deltas"))
                elif msg.get("type")=="say":
                    _ROBOT["last_speech"]={"text":msg.get("text",""),"emotion":affect_state()["dominant"],"expression":affect_state()["expression"]}
            except asyncio.TimeoutError: pass
            await ws.send_json(_robot_packet())
    except (WebSocketDisconnect, Exception): pass
    finally: _ROBOT["clients"]=max(0,_ROBOT["clients"]-1)


# ============================================================
# v5.7 GROUNDING / ANTI-HALLUCINATION SYSTEM
# Factual questions: retrieve sources FIRST, answer from them, then a
# separate verification pass checks the draft against the sources and
# corrects/flags unsupported claims. Confidence labels are always shown:
# Verified / Likely / Unverified. Honest limit (stated in README + About):
# this MINIMISES and EXPOSES hallucinations - no AI can guarantee zero.
# ============================================================
async def _ddg(q):
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r=await c.get("https://api.duckduckgo.com/",params={"q":q,"format":"json","no_html":1,"skip_disambig":1},headers={"User-Agent":"LUCIUS/5.8"})
            d=r.json()
        results=[{"title":t.get("Text",""),"url":t.get("FirstURL","")} for t in d.get("RelatedTopics",[])[:5] if t.get("Text")]
        return {"abstract":d.get("AbstractText",""),"answer":d.get("Answer",""),"results":results,"source_url":d.get("AbstractURL","")}
    except Exception:
        return {"abstract":"","answer":"","results":[],"source_url":""}
class GroundedIn(BaseModel):
    question:str; language:str="English"
@app.post("/api/grounded")
async def grounded(inp:GroundedIn):
    q=inp.question.strip()
    src=await _ddg(q)
    sources=[]
    if src["abstract"] or src["answer"]: sources.append({"title":src["abstract"] or src["answer"],"url":src["source_url"] or "https://duckduckgo.com"})
    sources+=src["results"]
    sources=[x for x in sources if x.get("title")][:6]
    key=get_secret("GEMINI_API_KEY")
    if not sources:
        return {"question":q,"answer":"I don't know - I searched and could not find a reliable source for that, so I won't guess.","confidence":"Unverified","sources":[],"verification":"No sources retrieved; answer withheld rather than invented.","engine":"LUCIUS grounding (keyless)"}
    src_text="\n".join(f"[{i+1}] {x['title']} ({x['url']})" for i,x in enumerate(sources))
    if key:
        draft,model=await _gemini(f"Answer this question using ONLY the sources below. Cite sources like [1] after claims. If the sources do not answer it, say 'I don't know'. Reply in {inp.language}.\nQuestion: {q}\nSources:\n{src_text}",key)
        if draft:
            check,model2=await _gemini(f"You are a strict fact-checker. Compare the DRAFT against the SOURCES. Reply with exactly one first line: 'VERDICT: PASS' if every claim is supported, 'VERDICT: CORRECTED' if you had to fix/remove unsupported claims, or 'VERDICT: UNSUPPORTED' if the draft is mostly unsupported. After that line, output the corrected answer (or, for UNSUPPORTED, 'I don't know - the sources do not support an answer.').\nSOURCES:\n{src_text}\nDRAFT:\n{draft}",key)
            if check:
                verdict="PASS" if "VERDICT: PASS" in check.upper() else "CORRECTED" if "CORRECTED" in check.upper() else "UNSUPPORTED"
                body=check.split("\n",1)[1] if "\n" in check else check
                conf="Verified" if verdict=="PASS" else "Likely" if verdict=="CORRECTED" else "Unverified"
                return {"question":q,"answer":body.strip(),"confidence":conf,"sources":sources,"verification":f"Verification pass ({model2}): {verdict} - draft checked claim-by-claim against the retrieved sources.","engine":f"Gemini ({model}) + verifier"}
            return {"question":q,"answer":draft,"confidence":"Unverified","sources":sources,"verification":"Draft generated from sources, but the verification pass did not return - treat as unverified.","engine":f"Gemini ({model})"}
    # Keyless path: answer is stitched ONLY from retrieved source text (no model invention)
    stitched=src["abstract"] or src["answer"] or sources[0]["title"]
    return {"question":q,"answer":stitched+" [1]","confidence":"Likely","sources":sources,"verification":"Keyless mode: this answer is taken directly from the retrieved source text (no model generation), but no model verification pass ran. Labelled Likely, not Verified.","engine":"LUCIUS grounding (keyless)"}


# ============================================================
# v5.8 SERVER MESH - every Lucius instance is a MINI SERVER with a
# persistent node identity. Any node can be toggled into the MEGA
# SERVER (coordinator): it keeps a registry of mini servers, tracks
# their health from heartbeats, and can relay a chat request to a
# selected healthy mini. Minis heartbeat to their mega every 20s.
# HONESTY / LIMITS:
# - The mesh is a LOCAL-NETWORK feature. These endpoints are
#   unauthenticated, like the rest of Lucius's local API - only run a
#   mesh on Wi-Fi / hotspot networks you trust.
# - HOTSPOT: a phone OS does NOT let an app or web page switch the
#   phone's hotspot on (Android restricts it, iOS forbids it). Lucius
#   does NOT fake a hotspot switch. The Servers tab deep-links to the
#   hotspot settings screen (as far as the platform allows) with
#   step-by-step instructions, and this server is reachable at the
#   hotspot address as soon as the hotspot is on. See docs/SERVER_MESH.md.
# ============================================================
import socket, uuid
from fastapi import Request
NODE_FILE=Path(__file__).parent/"node.json"
MESH_FILE=Path(__file__).parent/"mesh.json"
NODE_PORT=int(os.getenv("LUCIUS_PORT","8000"))
APP_PORT=int(os.getenv("LUCIUS_APP_PORT","5173"))
HEARTBEAT_EVERY_S=20
HEALTHY_WITHIN_S=45
STALE_WITHIN_S=150
def _dump(m): return m.model_dump() if hasattr(m,"model_dump") else m.dict()
def _lan_ips():
    ips=[]
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(("8.8.8.8",80))
        ip=s.getsockname()[0]; s.close()
        if not ip.startswith("127."): ips.append(ip)
    except Exception: pass
    try:
        for _nm,addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family==socket.AF_INET and not a.address.startswith("127.") and a.address not in ips: ips.append(a.address)
    except Exception: pass
    return ips
def _default_node_name():
    try: host=socket.gethostname() or "device"
    except Exception: host="device"
    return f"Mansa Musa on {host}"
def _node():
    n=_load(NODE_FILE,None)
    if not n or "node_id" not in n:
        n={"node_id":uuid.uuid4().hex[:16],"name":_default_node_name(),"role":"mini","mega_url":"","created":time.time()}
        _save(NODE_FILE,n)
    n.setdefault("name",_default_node_name()); n.setdefault("role","mini"); n.setdefault("mega_url","")
    return n
def _node_payload(n):
    ips=_lan_ips()
    return {"node_id":n["node_id"],"name":n["name"],"role":n["role"],"version":"5.11.0",
            "port":NODE_PORT,"lan_ips":ips,
            "api_base":f"http://{ips[0]}:{NODE_PORT}" if ips else f"http://localhost:{NODE_PORT}"}
def _node_info():
    n=_node(); p=_node_payload(n)
    api_urls=[{"label":"This device","url":f"http://localhost:{NODE_PORT}"}]
    for ip in p["lan_ips"]: api_urls.append({"label":f"Wi-Fi / LAN ({ip})","url":f"http://{ip}:{NODE_PORT}","ip":ip})
    return {**p,"app":"MANSA MUSA v5.11","uptime_s":round(time.time()-START),
            "mega_url":n.get("mega_url",""),"api_urls":api_urls,"app_port":APP_PORT,
            "hotspot_hint_ip":"192.168.43.1",
            "note":"Other devices reach this server at a LAN address on the same Wi-Fi, or at the hotspot address when this device's phone hotspot is on (Android phones usually give themselves 192.168.43.1 on their own hotspot). Lucius cannot switch the hotspot on for you - no app can; the Servers tab walks you through it."}
# --- Mega-server registry ---
def _mesh():
    m=_load(MESH_FILE,None)
    if not m or "nodes" not in m: m={"nodes":{}}
    return m
def _health_of(last_seen):
    age=time.time()-(last_seen or 0)
    if age<=HEALTHY_WITHIN_S: return "healthy",round(age)
    if age<=STALE_WITHIN_S: return "stale",round(age)
    return "offline",round(age)
def _mesh_entry_view(e):
    h,age=_health_of(e.get("last_seen",0))
    v=dict(e); v["health"]=h; v["age_s"]=age
    v["last_seen_iso"]=_dt.datetime.fromtimestamp(e["last_seen"]).strftime("%Y-%m-%d %H:%M:%S") if e.get("last_seen") else None
    return v
def _mesh_upsert(fields):
    m=_mesh(); nid=fields["node_id"]; now=time.time()
    e=m["nodes"].get(nid) or {"node_id":nid,"first_seen":now}
    for k in ("name","base_url","lan_ip","port","version","role"):
        if fields.get(k) not in (None,""): e[k]=fields[k]
    e["last_seen"]=now; m["nodes"][nid]=e; _save(MESH_FILE,m); return e
class NodeNameIn(BaseModel):
    name:str
class NodeRoleIn(BaseModel):
    role:str
class NodeMegaIn(BaseModel):
    mega_url:str=""
class MeshRegisterIn(BaseModel):
    node_id:str; name:Optional[str]=""; base_url:Optional[str]=""; lan_ip:Optional[str]=""; port:Optional[int]=None; version:Optional[str]=""; role:Optional[str]="mini"
class MeshHeartbeatIn(BaseModel):
    node_id:str; name:Optional[str]=""; base_url:Optional[str]=""; lan_ip:Optional[str]=""; port:Optional[int]=None; version:Optional[str]=""
class MeshRelayIn(BaseModel):
    node_id:str; message:str; persona:str="mansa"; language:str="English"
@app.get("/api/node/info")
def node_info(): return _node_info()
@app.post("/api/node/name")
def node_name(inp:NodeNameIn):
    n=_node(); nm=inp.name.strip()
    if not nm: return {"ok":False,"error":"Name is empty"}
    n["name"]=nm[:60]; _save(NODE_FILE,n); return _node_info()
@app.post("/api/node/role")
def node_role(inp:NodeRoleIn):
    n=_node(); r=inp.role.strip().lower()
    if r not in ("mini","mega"): return {"ok":False,"error":"Role must be 'mini' or 'mega'"}
    n["role"]=r; _save(NODE_FILE,n)
    if r=="mega": _mesh_upsert({**_node_payload(n),"base_url":f"http://localhost:{NODE_PORT}"})
    return _node_info()
@app.post("/api/node/mega")
def node_mega(inp:NodeMegaIn):
    n=_node(); n["mega_url"]=inp.mega_url.strip().rstrip("/"); _save(NODE_FILE,n); return _node_info()
@app.post("/api/mesh/register")
def mesh_register(inp:MeshRegisterIn, request:Request):
    f=_dump(inp)
    if not f.get("base_url"):
        host=request.client.host if request.client else "localhost"
        f["base_url"]=f"http://{host}:{f.get('port') or NODE_PORT}"
    e=_mesh_upsert(f)
    return {"ok":True,"registered":_mesh_entry_view(e),"coordinator":_node()["node_id"],
            "note":"Registered with this mega server. Heartbeat at least every 45s to stay 'healthy' (Lucius minis do it automatically every 20s)."}
@app.post("/api/mesh/heartbeat")
def mesh_heartbeat(inp:MeshHeartbeatIn):
    # Upsert on purpose: a heartbeat from an unknown node registers it, so a
    # mini that restarts (or whose registration was removed) heals itself.
    e=_mesh_upsert(_dump(inp))
    return {"ok":True,"node":_mesh_entry_view(e)}
@app.get("/api/mesh/nodes")
def mesh_nodes():
    m=_mesh(); nodes=[_mesh_entry_view(e) for e in sorted(m["nodes"].values(),key=lambda x:-x.get("last_seen",0))]
    n=_node()
    return {"coordinator":{"node_id":n["node_id"],"name":n["name"],"role":n["role"]},
            "count":len(nodes),"healthy":len([x for x in nodes if x["health"]=="healthy"]),"nodes":nodes,
            "health_rule":f"healthy = heartbeat within {HEALTHY_WITHIN_S}s · stale = within {STALE_WITHIN_S}s · offline = older than that"}
@app.delete("/api/mesh/nodes/{node_id}")
def mesh_remove(node_id:str):
    m=_mesh()
    if node_id not in m["nodes"]: return {"ok":False,"error":"No such node in this registry"}
    del m["nodes"][node_id]; _save(MESH_FILE,m)
    return {"ok":True,"removed":node_id,"count":len(m["nodes"])}
@app.post("/api/mesh/relay")
async def mesh_relay(inp:MeshRelayIn):
    # Mega -> mini chat relay: forwards the message to the selected node's own
    # /api/chat and returns ITS answer, labelled with which node answered.
    n=_node()
    if inp.node_id==n["node_id"]:
        d=await chat(ChatIn(message=inp.message,persona=inp.persona,language=inp.language))
        return {"ok":True,"answered_by":{"node_id":n["node_id"],"name":n["name"],"self":True},"reply":d.get("reply"),"engine":d.get("engine")}
    m=_mesh(); e=m["nodes"].get(inp.node_id)
    if not e: return {"ok":False,"error":"That node is not in this mega server's registry."}
    h,age=_health_of(e.get("last_seen",0))
    if h=="offline": return {"ok":False,"error":f"{e.get('name') or 'That node'} looks offline (last heartbeat {age}s ago) - not relaying to a node that is probably down.","health":h}
    base=(e.get("base_url") or "").rstrip("/")
    if not base: return {"ok":False,"error":"That node registered without a reachable address."}
    try:
        # trust_env=False: mesh traffic is local-network only - it must never be
        # routed through a proxy from the environment (which breaks LAN addresses).
        async with httpx.AsyncClient(timeout=45, trust_env=False) as c:
            r=await c.post(base+"/api/chat",json={"message":inp.message,"persona":inp.persona,"language":inp.language})
            d=r.json()
        if not d.get("reply"): return {"ok":False,"error":f"{e.get('name') or 'That node'} answered without a reply.","health":h}
        return {"ok":True,"answered_by":{"node_id":e["node_id"],"name":e.get("name"),"self":False},"reply":d.get("reply"),"engine":d.get("engine"),"health":h}
    except Exception as ex:
        return {"ok":False,"error":f"Could not reach {e.get('name') or 'that node'} at {base} ({ex}). It may have left the network."}
async def _mesh_loop():
    # Background heartbeat: a mini reports to its mega (register doubles as the
    # heartbeat - it refreshes last_seen and heals dropped registrations), and
    # a mega keeps its own registry entry fresh. Best-effort by design: a failed
    # heartbeat never crashes the server; the node just shows stale/offline.
    while True:
        try:
            n=_node(); p=_node_payload(n)
            if n["role"]=="mega":
                _mesh_upsert({**p,"base_url":f"http://localhost:{NODE_PORT}"})
            mega=(n.get("mega_url") or "").rstrip("/")
            if mega and n["role"]=="mini":
                async with httpx.AsyncClient(timeout=5, trust_env=False) as c:
                    await c.post(mega+"/api/mesh/register",json={**p,"base_url":p["api_base"]})
        except Exception: pass
        await asyncio.sleep(HEARTBEAT_EVERY_S)
@app.on_event("startup")
async def _mesh_startup():
    _node()  # make sure this device has its persistent identity from first boot
    asyncio.create_task(_mesh_loop())


# ============================================================
# v5.9 - MANSA MUSA. One persona. New in this pass:
#  1) Creator record (Khloe Davis) + stored creator photo (reference only)
#  2) Functional SELF-MODEL (/api/self/model) - who/what he is, honestly
#  3) OFFLINE LIBRARY (backend/offline_library.json) + offline status
#  4) INTER-AI COMMS - permission-gated + fully logged (/api/comms/*)
#  5) SELF-ANALYSIS + update suggestions, developer-token gated (/api/self/*)
#  6) SMART GLASSES connector (/api/glasses/*, /ws/glasses) - interface only
# HONESTY (unchanged, applies everywhere): the self-model and affect engine
# are functional simulations. Mansa Musa is NOT conscious and does not
# literally feel. The creator photo is a STORED REFERENCE image plus an
# identity record - NO biometric face-matching or recognition template is
# built or used, anywhere. Updates are NEVER auto-applied. No provider's
# API keys are embedded - owners bring their own keys; DeepSeek's open
# models can also be run locally via the Ollama slot (LOCAL_MODEL_URL).
# ============================================================
from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
APP_VERSION="6.1.0"
DATA_DIR=Path(__file__).parent/"data"
CREATOR_PHOTO=DATA_DIR/"creator.jpg"
CREATOR={"name":"Khloe Davis","role":"Creator and owner of Lucius",
         "record":"My creator is Khloe Davis. She designed what I am for, directs what I may do, and holds the developer token that gates major updates.",
         "photo":"data/creator.jpg (stored reference image, shown in my About/identity view)",
         "photo_policy":"The creator photo is a stored reference image and identity record ONLY. No biometric face-matching, face-recognition template, or identity verification is built from it or performed with it - not in this version, not as a hidden feature."}
def self_model():
    n=_node(); aff=affect_state(); mem=load_mem(); notes=_notes(); lib=_offline_entries()
    provs=[{"id":x["id"],"name":x["name"],"configured":(bool(os.getenv("LOCAL_MODEL_URL")) if x["id"]=="local" else bool(get_secret(x["secret"])))} for x in PROVIDERS]
    return {"name":"Lucius","version":APP_VERSION,"kind":"Full-stack AI assistant (FastAPI backend + React PWA) with a local keyless brain, optional owner-supplied cloud models, a simulated affect engine, and a device server mesh.",
            "creator":CREATOR,"persona":"One single persona: Lucius himself. No persona switching.",
            "capabilities":["Chat (local brain offline; cloud models when the owner adds keys)","Research browser: reads public web pages and writes a cited research brief (online, read-only - Research tab)","Offline library Q&A with citations","Notes & reminders","Journal & initiative ideas","Simulated affect (mood) engine","Grounded answers with confidence labels (online)","Encrypted on-device messages","Device server mesh (mini/mega) on local networks","Permission-gated, fully logged AI-to-AI communication","Self-analysis with developer-gated update suggestions","Robot + smart-glasses embodiment interfaces (stream affect + emotion-tagged speech)","Email on the owner's OWN account (Mail tab): read/search the inbox; sending is approval-gated per message - nothing is transmitted until the owner approves it in the outbox","Local calendar with .ics import/export, wired into the Daily Briefing","Documents studio (Docs tab): create/edit documents, export PDF, CSV, XLSX and HTML slide decks","Voice: spoken replies and audio briefings (browser voice keyless; generated mp3 when the owner's OpenAI key is configured), voice input where the browser supports it","Code workspace (Code tab): edit files, run Python/JS with a timeout and captured output, preview HTML pages","Tasks & goals tracking with a progress log (Goals tab), feeding the Daily Briefing","Local scheduler & proactive watches (briefing / news / price) that post results to the in-app inbox - only while he is running","Files stored on this device with full-text search","Maps & places search via OpenStreetMap (keyless, using a location the owner types - never silent tracking)","Shopping research: compare products with prices and sources - research only","CSV data analysis: summary statistics, charts and questions answered from the data","Translate mode (provider key if configured, else a keyless engine, labelled honestly)"],
            "limits":["Not conscious; does not literally feel - affect is a simulation and the self-model is functional, not awareness","No biometric face recognition - the creator photo is a stored reference only","Cannot switch a phone hotspot on (no app can)","Mesh/local API is unauthenticated - trusted networks only","Cloud-model features need the owner's own API keys; none are embedded","Major updates are never auto-applied - a developer token is required","NO access to Jamie's connectors or authorisations to the owner's accounts (Instagram, her Gmail, and the rest) - those are Khloe's grants to Jamie personally and are NOT transferable. Mansa Musa only ever uses connections his owner configures for him directly, like the owner's own email in the Mail tab","NO payments, wallet or checkout of any kind - shopping is research only, he cannot buy anything","NO presence while this device/server is off - he is local-first, not a cloud service; scheduled jobs and watches only run while he is running","NO Muse-platform internals - he does not have Jamie's runtime tools, browser, or connectors","Code runner is containment (isolated folder + timeout), not a hardened security sandbox - only run code the owner trusts","Email sending always needs the owner's approval per message - he never sends on his own"],
            "current_state":{"mesh_role":n["role"],"node_name":n["name"],"affect_dominant":aff["dominant"],"notes":len(notes),"journal_entries":len(_journal()),"offline_library_entries":len(lib),"providers":provs,"owner_name_known":mem.get("user_name","")},
            "honesty":"This self-model is a structured, accurate description Mansa Musa can reason and explain from. It is NOT consciousness, sentience, or subjective experience, and he must never claim otherwise."}
def self_model_summary(user_name="friend"):
    sm=self_model()
    return (f"I'm Lucius v{APP_VERSION}, {user_name} - a full-stack AI assistant created by Khloe Davis, my creator and owner. I have one single persona: Lucius himself - there is no persona switching. "
            "I can chat (offline with my local brain and library, or with cloud models when Khloe adds her own keys), keep notes and reminders, write a journal, run a mini/mega server mesh on local networks, and talk to other AIs only with my owner's permission - every exchange is logged for her to read. "
            "I also work with the owner's OWN email (sending only with her approval, per message), a local calendar, documents with PDF/XLSX/slide export, a code workspace, goals, scheduled watches, files, maps, shopping research (never buying), CSV data analysis and translation. "
            "What I cannot have, plainly: Jamie's connectors and authorisations to Khloe's accounts are hers personally and not transferable to me; I have no payments or wallet; I do not exist while this device is off; and I have none of Jamie's platform tools. "
            "My mood is a simulated affect model, and my self-model is a functional description of what I am - I am not conscious and I don't literally feel. Khloe's photo is stored in me as my creator reference; I do not perform face recognition with it.")
@app.get("/api/self/model")
def get_self_model(): return self_model()
@app.get("/api/creator")
def get_creator(): return {"creator":CREATOR,"photo_url":"/api/creator/photo","has_photo":CREATOR_PHOTO.exists()}
@app.get("/api/creator/photo")
def creator_photo():
    if not CREATOR_PHOTO.exists(): raise HTTPException(404,"Creator photo not present in this installation")
    return FileResponse(CREATOR_PHOTO, media_type="image/jpeg")
# --- Offline library ---
LIB_FILE=Path(__file__).parent/"offline_library.json"
def _offline_entries():
    d=_load(LIB_FILE,{"entries":[]})
    return d.get("entries",[]) if isinstance(d,dict) else []
def offline_lookup(text):
    low=text.lower(); best=None; best_score=0
    for e in _offline_entries():
        score=sum(1 for k in e.get("keywords",[]) if k in low)
        if score>best_score: best,best_score=e,score
    return best if best_score>0 else None
@app.get("/api/offline/list")
def offline_list(): return {"count":len(_offline_entries()),"entries":[{"id":e["id"],"title":e["title"],"category":e["category"]} for e in _offline_entries()]}
@app.get("/api/offline/search")
def offline_search(q:str):
    e=offline_lookup(q)
    if not e: return {"query":q,"found":False,"note":"Nothing in the offline library matches that. Mansa Musa will not invent an answer offline."}
    return {"query":q,"found":True,"title":e["title"],"category":e["category"],"text":e["text"],"citation":f"Offline library: {e['title']}"}
@app.get("/api/offline/status")
def offline_status():
    return {"offline_ready":True,"works_offline":["Chat with the local brain","Offline library Q&A (search + citations)","Notes & reminders","Journal","Daily Briefing (local parts)","Affect (mood) engine","Encrypted on-device messages","Server mesh on local Wi-Fi / hotspot","Self-analysis & self-model","AI-comms log (reading history)","Calendar & .ics files","Goals & tasks","Documents studio (create/edit/export)","Code workspace (edit + run local code)","Files stored on this device (+ search)","CSV data analysis","Scheduler jobs (they run while he is running; watches that need the web report honestly when it is down)","Browser voice (speechSynthesis)"],
            "needs_internet":["Web search","Research browser (live web research - the offline library still works without internet)","Image generation","Cloud AI providers (unless a local model server is on the same network)","Mesh relay to nodes on other networks","Email (the owner's mail server)","Maps & places (OpenStreetMap)","Shopping research and news/price watches","Translate (keyless online engine; better with a provider key)","Key-based TTS audio (browser voice still works offline)"],
            "library_entries":len(_offline_entries()),"note":"Everything in works_offline runs with no internet and no API key."}
# --- Developer gate ---
def _dev_token_configured():
    return bool(os.getenv("MANSA_MUSA_DEV_TOKEN") or os.getenv("LUCIUS_DEV_TOKEN") or get_secret("DEV_TOKEN"))
def _require_dev(x_dev_token):
    expected=os.getenv("MANSA_MUSA_DEV_TOKEN") or os.getenv("LUCIUS_DEV_TOKEN") or get_secret("DEV_TOKEN")
    if not expected: raise HTTPException(403,"Developer mode is not configured on this installation. The owner must set MANSA_MUSA_DEV_TOKEN (environment or secrets file) before any update suggestion can be applied or dismissed.")
    if not x_dev_token or not _hmac.compare_digest(x_dev_token,expected): raise HTTPException(403,"Invalid or missing developer token (X-Dev-Token header).")
    return True
# --- Self-analysis + update suggestions ---
UPDATES_FILE=Path(__file__).parent/"updates.json"
def _suggest():
    sm=self_model(); out=[]
    provs={p["id"]:p["configured"] for p in sm["current_state"]["providers"]}
    if not any(provs.get(k) for k in ("gemini","openai","anthropic","deepseek","grok","mistral","openrouter")):
        out.append({"id":"add-cloud-key","title":"Connect one cloud provider with the owner's own API key","why":"Right now only the local brain answers. One owner-supplied key (e.g. Gemini or DeepSeek) would unlock frontier-model chat, Consult, and source-verified grounding. Keys are the owner's to add - none are or will be embedded."})
    if not provs.get("local"):
        out.append({"id":"local-model-slot","title":"Set up the local model slot (Ollama)","why":"LOCAL_MODEL_URL is not set. A local server running an open model (e.g. DeepSeek's downloadable deepseek-r1) would give near-cloud answers with no API key and full offline-on-LAN operation."})
    if sm["current_state"]["mesh_role"]!="mega":
        out.append({"id":"test-mega","title":"Exercise mega-server mode in a scheduled self-test","why":"This node runs as a mini. The mesh relay path is only proven when a mega coordinates at least two minis; a periodic self-test would keep that verified."})
    out.append({"id":"library-grow","title":"Grow the offline library toward 500 entries","why":f"The offline library has {sm['current_state']['offline_library_entries']} entries. A larger curated library is the single biggest offline-capability win available."})
    out.append({"id":"glasses-sdk","title":"Bind a real smart-glasses SDK when hardware is chosen","why":"The glasses connector interface (REST + WebSocket, affect + emotion-tagged speech) is ready, but no specific glasses SDK is bound yet - by design, until the owner picks hardware."})
    out.append({"id":"mesh-auth","title":"Add optional passcode auth to the mesh/local API","why":"The local API is unauthenticated (trusted networks only, disclosed in-product). An optional owner-set passcode would harden multi-device use."})
    return out
@app.get("/api/self/analyze")
def self_analyze():
    sm=self_model()
    stored=_load(UPDATES_FILE,{"suggestions":[]})
    status_by_id={x["id"]:x for x in stored.get("suggestions",[])}
    sugg=[]
    for x in _suggest():
        prev=status_by_id.get(x["id"],{})
        sugg.append({**x,"status":prev.get("status","pending"),"decided_note":prev.get("decided_note","")})
    return {"report":{"app":"MANSA MUSA","version":APP_VERSION,"generated":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                      "self_model":sm,"system":system(),"affect":affect_state(),"mesh_nodes":mesh_nodes() if _node()["role"]=="mega" else {"role":"mini","note":"This node is a mini; registry lives on its mega."},
                      "dev_token_configured":_dev_token_configured()},
            "suggestions":sugg,
            "rule":"Suggestions NEVER apply themselves. Apply/dismiss requires the developer token (X-Dev-Token) that the owner sets in env/secrets. 'Apply' records the owner's developer approval and queues the item for a developer build - it does not rewrite code at runtime."}
def _decide(sid, action, note=""):
    stored=_load(UPDATES_FILE,{"suggestions":[]})
    items=stored.get("suggestions",[])
    known={x["id"] for x in _suggest()}
    if sid not in known: raise HTTPException(404,"No such suggestion in the current analysis")
    rec=next((x for x in items if x["id"]==sid),None)
    if not rec: rec={"id":sid}; items.append(rec)
    rec["status"]="approved" if action=="apply" else "dismissed"
    rec["decided_note"]=note or ("Approved by developer - queued for a developer build; nothing was changed at runtime." if action=="apply" else "Dismissed by developer.")
    rec["ts"]=time.time(); stored["suggestions"]=items; _save(UPDATES_FILE,stored)
    return {"ok":True,"id":sid,"status":rec["status"],"note":rec["decided_note"]}
@app.post("/api/self/suggestions/{sid}/apply")
def apply_suggestion(sid:str, x_dev_token:Optional[str]=Header(None)):
    _require_dev(x_dev_token); return _decide(sid,"apply")
@app.post("/api/self/suggestions/{sid}/dismiss")
def dismiss_suggestion(sid:str, x_dev_token:Optional[str]=Header(None)):
    _require_dev(x_dev_token); return _decide(sid,"dismiss")
# --- Inter-AI communication: permission-gated + monitored (fully logged) ---
COMMS_FILE=Path(__file__).parent/"comms.json"
def _comms():
    d=_load(COMMS_FILE,None)
    if not d or "requests" not in d: d={"requests":[],"log":[],"inbox":[]}
    return d
def _comms_log(d, entry):
    entry={"id":len(d["log"])+1,"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),**entry}
    d["log"].append(entry); return entry
class CommsRequestIn(BaseModel):
    target_type:str  # provider | instance | user
    target:str       # provider id (e.g. deepseek), mesh node_id, or "user"
    purpose:str
class CommsDecideIn(BaseModel):
    id:int
class CommsSendIn(BaseModel):
    request_id:int; message:str
@app.get("/api/comms/requests")
def comms_requests(): return {"requests":list(reversed(_comms()["requests"])),"rule":"No AI-to-AI conversation happens without an approved request. Every exchange is written to the comms log for the owner to read."}
@app.post("/api/comms/request")
def comms_request(inp:CommsRequestIn):
    tt=inp.target_type.strip().lower()
    if tt not in ("provider","instance","user"): return {"ok":False,"error":"target_type must be provider, instance, or user"}
    d=_comms(); r={"id":len(d["requests"])+1,"target_type":tt,"target":inp.target.strip(),"purpose":inp.purpose.strip(),"status":"pending","ts":time.time()}
    d["requests"].append(r); _comms_log(d,{"kind":"request","request_id":r["id"],"detail":f"Permission requested to communicate with {tt} '{r['target']}': {r['purpose']}"}); _save(COMMS_FILE,d)
    return {"ok":True,"request":r,"note":"Pending. The owner must approve this request before any message can be sent."}
def _decide_comms(inp, status):
    d=_comms()
    for r in d["requests"]:
        if r["id"]==inp.id:
            r["status"]=status; _comms_log(d,{"kind":status,"request_id":r["id"],"detail":f"Owner {status} communication with {r['target_type']} '{r['target']}'."}); _save(COMMS_FILE,d)
            return {"ok":True,"request":r}
    return {"ok":False,"error":"No such request"}
@app.post("/api/comms/approve")
def comms_approve(inp:CommsDecideIn): return _decide_comms(inp,"approved")
@app.post("/api/comms/deny")
def comms_deny(inp:CommsDecideIn): return _decide_comms(inp,"denied")
@app.get("/api/comms/log")
def comms_log(): return {"log":list(reversed(_comms()["log"])),"note":"Complete, owner-readable record of every AI-to-AI request, decision, and message (sent, answered, or undelivered)."}
@app.get("/api/comms/inbox")
def comms_inbox(): return {"inbox":list(reversed(_comms()["inbox"])),"note":"Messages Mansa Musa has sent to his own user through the approved comms channel."}
@app.post("/api/comms/send")
async def comms_send(inp:CommsSendIn):
    d=_comms(); req=next((r for r in d["requests"] if r["id"]==inp.request_id),None)
    if not req: return {"ok":False,"error":"No such comms request"}
    if req["status"]!="approved":
        _comms_log(d,{"kind":"blocked","request_id":req["id"],"detail":f"Send attempted while request status is '{req['status']}' - blocked. Owner approval is required first."}); _save(COMMS_FILE,d)
        return {"ok":False,"error":f"Request is '{req['status']}', not approved. The owner must approve before any AI-to-AI message is sent.","blocked_and_logged":True}
    msg=inp.message.strip()
    _comms_log(d,{"kind":"sent","request_id":req["id"],"from":"Mansa Musa","to":f"{req['target_type']}:{req['target']}","text":msg})
    reply=None; delivered=False; detail=""
    try:
        if req["target_type"]=="user":
            d["inbox"].append({"id":len(d["inbox"])+1,"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),"text":msg,"via_request":req["id"]}); delivered=True; detail="Delivered to the user's in-app comms inbox."
        elif req["target_type"]=="instance":
            n=_node()
            if req["target"]==n["node_id"]:
                d2=await chat(ChatIn(message=msg,persona="mansa")); reply=d2.get("reply"); delivered=True; detail="Answered by this device's own instance."
            else:
                e=_mesh()["nodes"].get(req["target"])
                if not e or not e.get("base_url"): detail="Target instance is not in the mesh registry / has no address."
                else:
                    async with httpx.AsyncClient(timeout=45, trust_env=False) as c:
                        r=await c.post(e["base_url"].rstrip("/")+"/api/chat",json={"message":msg,"persona":"mansa"})
                        reply=r.json().get("reply"); delivered=bool(reply); detail=f"Answered by mesh instance {e.get('name') or req['target']}." if delivered else "Instance answered without a reply."
        elif req["target_type"]=="provider":
            pid=req["target"].lower(); key=None
            pmap={"gemini":"GEMINI_API_KEY","openai":"OPENAI_API_KEY","grok":"XAI_API_KEY","anthropic":"ANTHROPIC_API_KEY","deepseek":"DEEPSEEK_API_KEY","mistral":"MISTRAL_API_KEY","openrouter":"OPENROUTER_API_KEY"}
            if pid=="local":
                base=os.getenv("LOCAL_MODEL_URL")
                if base: reply=await _openai_style(base,"ollama",provider_models("local"),msg); delivered=bool(reply); detail="Answered by the local model server." if delivered else "Local model server did not answer."
                else: detail="Local model slot not configured (LOCAL_MODEL_URL unset) - message not delivered."
            elif pid in pmap:
                key=get_secret(pmap[pid])
                if not key: detail=f"No owner-supplied {pid} key configured - message NOT delivered. (Mansa Musa never embeds provider keys; the owner adds their own.)"
                elif pid=="gemini":
                    reply,_m=await _gemini(msg,key); delivered=bool(reply); detail=f"Answered by Gemini ({_m})." if delivered else "Gemini did not answer."
                elif pid=="anthropic":
                    for _model in provider_models("anthropic"):
                        try:
                            async with httpx.AsyncClient(timeout=35) as c:
                                r=await c.post("https://api.anthropic.com/v1/messages",headers={"x-api-key":key,"anthropic-version":"2023-06-01"},json={"model":_model,"max_tokens":600,"messages":[{"role":"user","content":msg}]})
                                if r.status_code==200: reply="".join(b.get("text","") for b in r.json().get("content",[])) or None
                            if reply: break
                        except Exception: continue
                    delivered=bool(reply); detail="Answered by Anthropic (Claude)." if delivered else "Anthropic did not answer."
                else:
                    bases={"openai":"https://api.openai.com/v1","grok":"https://api.x.ai/v1","deepseek":"https://api.deepseek.com/v1","mistral":"https://api.mistral.ai/v1","openrouter":"https://openrouter.ai/api/v1"}
                    reply=await _openai_style(bases[pid],key,provider_models(pid),msg); delivered=bool(reply); detail=f"Answered by {pid}." if delivered else f"{pid} did not answer."
            else: detail=f"Unknown provider '{pid}'."
    except Exception as ex:
        detail=f"Delivery error: {ex}"
    _comms_log(d,{"kind":"reply" if delivered else "undelivered","request_id":req["id"],"from":f"{req['target_type']}:{req['target']}","to":"Mansa Musa","text":reply or detail})
    _save(COMMS_FILE,d)
    return {"ok":delivered,"delivered":delivered,"reply":reply,"detail":detail,"logged":True}
# --- Smart glasses connector (interface only - see docs/GLASSES_INTEGRATION.md) ---
_GLASSES={"last_speech":None,"clients":0,"paired_name":""}
class GlassesSayIn(BaseModel):
    text:str
class GlassesEventIn(BaseModel):
    kind:str="sensor"; detail:Optional[str]=""; deltas:Optional[Dict[str,float]]=None
def _glasses_packet():
    aff=affect_state(); n=_node()
    return {"type":"state","device":"smart-glasses","pairing":{"node_id":n["node_id"],"name":n["name"],"how":"Pair by node_id: the glasses client opens /ws/glasses (or polls /api/glasses/state) against this node's address and presents the node_id it intends to pair with."},
            "affect":aff,"expression":aff["expression"],"speech":_GLASSES["last_speech"],
            "hud":{"line1":f"Mansa Musa · {aff['dominant']} {aff['expression']['emoji']}","line2":_GLASSES["last_speech"]["text"][:80] if _GLASSES["last_speech"] else "Ready."},
            "tts_style":{"emotion":aff["dominant"],"rate":round(0.9+aff["arousal"]*0.3,2),"pitch":round(0.9+aff["valence"]*0.2,2)},
            "honesty":"Interface only: no specific glasses SDK is bound yet. This is the ready-to-pair surface for when glasses hardware rolls out."}
@app.get("/api/glasses/state")
def glasses_state(): return _glasses_packet()
@app.post("/api/glasses/say")
def glasses_say(inp:GlassesSayIn):
    aff=affect_state(); pkt={"text":inp.text,"emotion":aff["dominant"],"expression":aff["expression"]}
    _GLASSES["last_speech"]=pkt; return {"speech":pkt,"packet":_glasses_packet()}
@app.post("/api/glasses/event")
def glasses_event(inp:GlassesEventIn):
    return {"affect":apply_affect_event(inp.kind, inp.detail or "", inp.deltas),"note":"Perception event from a glasses client, applied to the simulated affect model."}
@app.websocket("/ws/glasses")
async def ws_glasses(ws:WebSocket):
    await ws.accept(); _GLASSES["clients"]+=1
    try:
        await ws.send_json(_glasses_packet())
        while True:
            try:
                msg=await asyncio.wait_for(ws.receive_json(),timeout=5.0)
                if msg.get("type")=="event": apply_affect_event(msg.get("kind","sensor"), msg.get("detail",""), msg.get("deltas"))
                elif msg.get("type")=="say": _GLASSES["last_speech"]={"text":msg.get("text",""),"emotion":affect_state()["dominant"],"expression":affect_state()["expression"]}
                elif msg.get("type")=="pair": _GLASSES["paired_name"]=str(msg.get("name",""))[:60]
            except asyncio.TimeoutError: pass
            await ws.send_json(_glasses_packet())
    except (WebSocketDisconnect, Exception): pass
    finally: _GLASSES["clients"]=max(0,_GLASSES["clients"]-1)


# ============================================================
# v5.10 RESEARCH BROWSER - read-only web research (Research tab).
# Give him a question: he searches (keyless DuckDuckGo, with fallbacks),
# FETCHES the top pages and extracts their readable text, then writes a
# research brief FROM THE PAGES HE ACTUALLY READ, with numbered [n]
# citations to the real sources. Every run is saved locally
# (research.json): question, brief, and the full source list including
# the extracted text of each page - so the owner can open any source and
# read exactly what he read.
# HONEST LIMITS (also stated in the README and the Research tab):
# - READ-ONLY research. Public pages only. He does NOT log in anywhere,
#   submit forms, buy anything, post, or create accounts.
# - Pages that block reading (HTTP 401/403/429, login/bot/subscription
#   walls, script-only pages) are reported UNREAD with the reason -
#   never worked around aggressively, never silently skipped.
# - Grounding rules apply: claims are cited, "I don't know" when the
#   pages don't answer, confidence labelled Verified / Likely /
#   Unverified, and briefs state when sources were thin or conflicting.
# - Research needs the internet. Offline, /api/research/run fails
#   gracefully and points at the offline library instead.
# ============================================================
from html.parser import HTMLParser
from html import unescape as _unescape
RESEARCH_FILE=Path(__file__).parent/"research.json"
RESEARCH_UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 MansaMusaResearch/5.11"
RESEARCH_LIMITS="Read-only research of public pages. Mansa Musa does not log in anywhere, submit forms, buy anything, or post. Pages that block reading are reported as unread, not worked around."
def _research_runs():
    d=_load(RESEARCH_FILE,None)
    if not d or "runs" not in d: return []
    return d["runs"]
def _research_save(runs):
    _save(RESEARCH_FILE,{"runs":runs[-50:]})
def _strip_tags(s):
    s=re.sub(r"<[^>]+>"," ",s or "")
    return re.sub(r"\s+"," ",_unescape(s)).strip()
def _bing_unwrap(u):
    # Bing wraps result links in bing.com/ck/a redirects whose "u" parameter
    # is the real URL, base64-encoded behind an "a1" prefix. Unwrap it so the
    # source list shows (and the fetcher visits) the actual page.
    try:
        if "bing.com/ck/a" in u:
            qs=urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
            enc=(qs.get("u") or [""])[0]
            if enc.startswith("a1"): enc=enc[2:]
            dec=base64.urlsafe_b64decode(enc+"="*(-len(enc)%4)).decode("utf-8","ignore")
            if dec.startswith("http"): return dec
    except Exception: pass
    return u
def _ddg_unwrap(href):
    href=(href or "").strip()
    if href.startswith("//"): href="https:"+href
    try:
        qs=urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        if "uddg" in qs: return urllib.parse.unquote(qs["uddg"][0])
    except Exception: pass
    return href if href.startswith("http") else ""
# --- Keyless web search: DuckDuckGo first (HTML, then Lite, then Instant
# Answers - the same DDG the rest of the app uses), Bing HTML as a final
# fallback because DDG sometimes answers datacenter IPs with a 202
# challenge page instead of results. All keyless, all read-only GETs.
async def _ddg_html_search(q, lite=False):
    url="https://lite.duckduckgo.com/lite/" if lite else "https://html.duckduckgo.com/html/"
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as c:
        r=await c.get(url,params={"q":q},headers={"User-Agent":RESEARCH_UA})
        if r.status_code==202 and not lite:
            await asyncio.sleep(1.2)
            r=await c.get(url,params={"q":q},headers={"User-Agent":RESEARCH_UA})
    if r.status_code!=200: return []
    html=r.text; out=[]
    if lite:
        pairs=re.findall(r'<a[^>]*class="result-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',html,re.S)
        snips=re.findall(r'class="result-snippet">(.*?)</td>',html,re.S)
    else:
        pairs=re.findall(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',html,re.S)
        snips=re.findall(r'class="result__snippet"[^>]*>(.*?)</a>',html,re.S)
    for i,(href,title) in enumerate(pairs):
        u=_ddg_unwrap(_unescape(href))
        if not u or "duckduckgo.com" in u: continue
        out.append({"title":_strip_tags(title),"url":u,"snippet":_strip_tags(snips[i]) if i<len(snips) else ""})
    return out
async def _bing_search(q):
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as c:
        r=await c.get("https://www.bing.com/search",params={"q":q},headers={"User-Agent":RESEARCH_UA})
    if r.status_code!=200: return []
    out=[]
    starts=[m.start() for m in re.finditer(r'<li class="b_algo"',r.text)]
    for i,st in enumerate(starts):
        block=r.text[st:(starts[i+1] if i+1<len(starts) else st+9000)]
        m=re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',block,re.S)
        if not m: continue
        p=re.search(r'<p[^>]*>(.*?)</p>',block,re.S)
        out.append({"title":_strip_tags(m.group(2)),"url":_bing_unwrap(_unescape(m.group(1))),"snippet":_strip_tags(p.group(1)) if p else ""})
    return out
async def _ia_search(q):
    # DuckDuckGo Instant Answer API (same source as /api/search), called
    # directly here - NOT via the shared _ddg() helper, which swallows
    # connection errors. _research_search needs transport failures to raise
    # so it can tell "no internet" apart from "no results".
    async with httpx.AsyncClient(timeout=10) as c:
        r=await c.get("https://api.duckduckgo.com/",params={"q":q,"format":"json","no_html":1,"skip_disambig":1},headers={"User-Agent":RESEARCH_UA})
    try: d=r.json()
    except Exception: return []
    out=[]
    if d.get("AbstractText") or d.get("Answer"):
        out.append({"title":(d.get("AbstractText") or d.get("Answer"))[:120],"url":d.get("AbstractURL") or "https://duckduckgo.com","snippet":d.get("AbstractText") or d.get("Answer")})
    for t in d.get("RelatedTopics",[]):
        if t.get("Text") and t.get("FirstURL"): out.append({"title":t["Text"][:120],"url":t["FirstURL"],"snippet":t["Text"]})
    return out
class _ResearchOffline(Exception): pass
async def _research_search(q, want=8):
    # Returns (results, engine_name). Raises _ResearchOffline when NO search
    # endpoint could even be reached - that is how a dead connection is told
    # apart from a search that simply found nothing.
    saw_response=False; last_err=""
    for name,fn in (("DuckDuckGo",lambda: _ddg_html_search(q)),
                    ("DuckDuckGo Lite",lambda: _ddg_html_search(q,lite=True)),
                    ("Bing",lambda: _bing_search(q)),
                    ("DuckDuckGo Instant Answers",lambda: _ia_search(q))):
        try:
            res=await fn(); saw_response=True
            if res: return res[:want], name
        except httpx.HTTPStatusError:
            saw_response=True
        except Exception as e:
            last_err=f"{type(e).__name__}: {e}"
    if not saw_response: raise _ResearchOffline(last_err)
    return [], "none"
# --- Readability-style extraction (stdlib only): skip nav/header/footer/
# sidebars/forms/scripts, keep the article text in readable blocks.
class _ReadableExtractor(HTMLParser):
    SKIP_TAGS={"script","style","noscript","nav","header","footer","aside","form","iframe","svg","button","select","textarea","video","audio","canvas","object","embed"}
    BLOCK_TAGS={"p","h1","h2","h3","h4","h5","h6","li","blockquote","pre","article","section","div","tr"}
    VOID_TAGS={"img","hr","input","link","meta","source","wbr","col","base","area"}
    SKIP_HINTS=("nav","footer","sidebar","cookie","popup","modal","menu","advert","promo","social","share","banner","toolbar","breadcrumb","comment")
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.skip_depth=0; self.in_title=False
        self.title_parts=[]; self.og_title=""; self.blocks=[]; self.buf=[]
    def _flush(self, minlen=20):
        if not self.buf: return
        txt=re.sub(r"\s+"," "," ".join(self.buf)).strip(); self.buf=[]
        if len(txt)>=minlen and (not self.blocks or self.blocks[-1]!=txt): self.blocks.append(txt)
    def handle_starttag(self, tag, attrs):
        ad=dict(attrs)
        if tag=="title": self.in_title=True
        if tag=="meta" and (ad.get("property")=="og:title" or ad.get("name")=="og:title"): self.og_title=ad.get("content","") or self.og_title
        if tag=="br": self._flush(); return
        if tag in self.VOID_TAGS: return
        skipped=self.skip_depth>0 or tag in self.SKIP_TAGS
        if not skipped and tag in ("div","section","ul","ol","figure","table"):
            # Class/id hints apply ONLY to container elements - never to
            # html/body/main, whose class attributes often contain innocent
            # substrings (e.g. Wikipedia's "main-menu-disabled" on <html>)
            # that would otherwise mark the whole page as skipped.
            hint=((ad.get("class","") or "")+" "+(ad.get("id","") or "")).lower()
            if any(h in hint for h in self.SKIP_HINTS): skipped=True
        self.stack.append((tag,skipped))
        if skipped: self.skip_depth+=1
        elif tag in self.BLOCK_TAGS: self._flush()
    def handle_endtag(self, tag):
        if tag=="title": self.in_title=False
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                popped=self.stack[i:]; del self.stack[i:]
                self.skip_depth-=sum(1 for _t,sk in popped if sk)
                break
        if tag in self.BLOCK_TAGS and self.skip_depth==0: self._flush()
    def handle_data(self, data):
        if self.in_title: self.title_parts.append(data); return
        if self.skip_depth>0: return
        self.buf.append(data)
    def result(self):
        self._flush()
        title=re.sub(r"\s+"," ",self.og_title or " ".join(self.title_parts)).strip()
        return title, "\n\n".join(self.blocks)
_WALL_MARKERS=("captcha","are you a robot","verify you are a human","please verify that you are","access denied","bot detection","sign in to continue","log in to continue","subscribe to read","this content is for subscribers","pardon our interruption","unusual traffic from your computer")
async def _research_fetch(client, item, n):
    # Fetch + extract ONE page. Never raises: every failure becomes an
    # honest "unread" entry with the reason, listed alongside the sources.
    now=_dt.datetime.now()
    src={"n":n,"title":item.get("title",""),"url":item["url"],"final_url":"","snippet":item.get("snippet",""),
         "status":"unread","reason":"","text":"","chars":0,
         "fetched_at":now.strftime("%Y-%m-%d %H:%M:%S"),"fetched_ts":time.time()}
    try:
        r=await client.get(item["url"],headers={"User-Agent":RESEARCH_UA,"Accept":"text/html,application/xhtml+xml,text/plain;q=0.8"},follow_redirects=True)
    except Exception as e:
        src["reason"]=f"Could not fetch the page ({type(e).__name__}: {str(e)[:120]})."
        return src
    src["final_url"]=str(r.url)
    if r.status_code in (401,403,429):
        src["reason"]=f"The site blocked the read (HTTP {r.status_code}) - it refuses automated readers. Reported, not worked around."
        return src
    if r.status_code>=400:
        src["reason"]=f"The page returned HTTP {r.status_code} - nothing readable there."
        return src
    ctype=(r.headers.get("content-type") or "").lower()
    if ctype and "html" not in ctype and "text/plain" not in ctype and "xml" not in ctype:
        src["reason"]=f"Not a readable web page (content type: {ctype}) - research reads article text only."
        return src
    raw=r.text or ""
    if "text/plain" in ctype:
        title, text = item.get("title",""), re.sub(r"\n{3,}","\n\n",raw.strip())
    else:
        ex=_ReadableExtractor()
        try: ex.feed(raw)
        except Exception: pass
        title, text = ex.result()
    if title: src["title"]=title[:200]
    low_head=(text[:2500]+"\n"+raw[:4000]).lower()
    if len(text)<2500 and any(m in low_head for m in _WALL_MARKERS):
        src["reason"]="The page looks like a login / bot-check / subscription wall rather than the article itself - reported as unread."
        return src
    if len(text)<200:
        src["reason"]=f"The page loaded but had almost no readable text ({len(text)} characters) - likely script-driven or a wall."
        return src
    src["status"]="read"; src["text"]=text[:20000]; src["chars"]=len(text)
    return src
# --- Brief synthesis. With a Gemini key: model draft + a separate
# verification pass against the fetched text (same pattern as /api/grounded).
# With another provider key: model draft, no verifier (capped at Likely).
# Keyless: extractive brief - findings are sentences taken from the pages
# themselves, each cited. He never writes from memory here.
_STOPWORDS=set("what is the a an of in on at to for and or is are was were be been do does did how when where who whom whose why which can could should would i you he she it we they this that these those there here many much more most other others about into than then so such as by with from".split())
def _kw_of(q):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9\-']+",q.lower()) if len(w)>=3 and w not in _STOPWORDS]
def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+",text.replace("\n"," ")) if 40<=len(s.strip())<=420]
def _local_brief(question, read_sources):
    kws=_kw_of(question); paras=[]; findings=0; years=set()
    for s in read_sources:
        cands=[]
        for sent in _sentences(s["text"]):
            # Strip the source's own bracketed reference markers ([ 30 ] etc.)
            # so the only [n] citations in the brief are Mansa Musa's own.
            sent=re.sub(r"\s*\[\s*\d+\s*\]","",sent).strip()
            low=sent.lower(); hits={k for k in kws if k in low}
            if hits: cands.append((hits,sent))
        # Greedy keyword-coverage selection: prefer sentences that cover
        # question keywords the already-picked sentences haven't covered
        # (so a "when" fact and a "how tall" fact both make the brief,
        # instead of three variations on whichever keyword scores highest).
        picked=[]; covered=set()
        pool=list(cands)
        while pool and len(picked)<4:
            pool.sort(key=lambda x:(-len(x[0]-covered),-len(x[0])))
            hits,sent=pool.pop(0)
            if sent in picked: continue
            picked.append(sent); covered|=hits
            if len(covered)>=len(kws) and len(picked)>=2: break
        if picked:
            findings+=len(picked)
            for y in re.findall(r"\b(1[5-9]\d\d|20\d\d)\b"," ".join(picked)): years.add(y)
            paras.append(" ".join(picked)+f" [{s['n']}]")
    return paras, findings, years
async def _research_synthesize(question, sources, language):
    read=[s for s in sources if s["status"]=="read"]
    unread=[s for s in sources if s["status"]!="read"]
    notes=[]
    if unread: notes.append(f"{len(unread)} of {len(sources)} page(s) could not be read - each is listed below with its reason.")
    if len(read)<2: notes.append("Sources were THIN: fewer than two readable pages, so treat this brief with extra caution.")
    if not read:
        return ("I don't know - I could not read a single page on this, so I won't guess. The source list below shows what I tried and why each page failed.", "Unverified", "MANSA MUSA research (no readable sources)", notes)
    src_block="\n\n".join(f"[{s['n']}] {s['title']} ({s['final_url'] or s['url']})\n{s['text'][:6000]}" for s in read)
    key=get_secret("GEMINI_API_KEY")
    if key:
        draft,model=await _gemini("You are Mansa Musa's research engine. Write a research brief answering the question using ONLY the sources below - no outside knowledge. Cite every factual claim with its source number like [1]. If sources disagree, say so plainly and show both sides. If the sources do not answer the question, reply 'I don't know - the pages I read do not answer this.' Keep it tight: the answer first, then any disagreements or gaps. "+GROUNDING_RULES+f"\nReply in {language}.\nQuestion: {question}\n\nSOURCES:\n{src_block}",key)
        if draft:
            check,model2=await _gemini(f"You are a strict fact-checker. Compare the DRAFT research brief against the SOURCES it was written from. Reply with exactly one first line: 'VERDICT: PASS' if every claim is supported by the sources, 'VERDICT: CORRECTED' if you had to fix or remove unsupported claims, or 'VERDICT: UNSUPPORTED' if the draft is mostly unsupported. After that line, output the corrected brief (or, for UNSUPPORTED, 'I don't know - the sources do not support an answer.').\nSOURCES:\n{src_block}\nDRAFT:\n{draft}",key)
            if check:
                verdict="PASS" if "VERDICT: PASS" in check.upper() else "CORRECTED" if "CORRECTED" in check.upper() else "UNSUPPORTED"
                body=check.split("\n",1)[1] if "\n" in check else check
                conf="Verified" if verdict=="PASS" else "Likely" if verdict=="CORRECTED" else "Unverified"
                notes.append(f"Verification pass ({model2}): {verdict} - the draft was checked claim-by-claim against the fetched pages.")
                return body.strip(), conf, f"Gemini ({model}) research + verifier", notes
            notes.append("The draft was written from the sources, but the verification pass did not return - labelled Unverified.")
            return draft, "Unverified", f"Gemini ({model}) research", notes
    for pid,pname,base,env in (("openai","OpenAI","https://api.openai.com/v1","OPENAI_API_KEY"),("deepseek","DeepSeek","https://api.deepseek.com/v1","DEEPSEEK_API_KEY"),("grok","Grok (xAI)","https://api.x.ai/v1","XAI_API_KEY"),("mistral","Mistral","https://api.mistral.ai/v1","MISTRAL_API_KEY"),("openrouter","OpenRouter","https://openrouter.ai/api/v1","OPENROUTER_API_KEY")):
        k=get_secret(env)
        if not k: continue
        txt=await _openai_style(base,k,provider_models(pid),"You are Mansa Musa's research engine. Write a research brief answering the question using ONLY the sources below - no outside knowledge. Cite every factual claim with its source number like [1]. If sources disagree, say so plainly and show both sides. If the sources do not answer the question, reply 'I don't know - the pages I read do not answer this.' "+GROUNDING_RULES+f"\nReply in {language}.\nQuestion: {question}\n\nSOURCES:\n{src_block}")
        if txt:
            notes.append(f"Brief written by {pname} from the fetched pages; no separate verification pass ran (Gemini not configured), so it is capped at Likely.")
            return txt, ("Likely" if len(read)>=2 else "Unverified"), f"{pname} research", notes
    paras,findings,years=_local_brief(question, read)
    if not paras:
        notes.append("The readable pages did not contain sentences that answer this question directly.")
        return (f"I don't know - I read {len(read)} page(s) on this and none of them actually answer the question, so I won't guess. Try rephrasing it, or open the sources below and read them with me.", "Unverified", "MANSA MUSA local research (keyless)", notes)
    if len(years)>1: notes.append(f"Possible disagreement: the findings mention different years ({', '.join(sorted(years))}) - the sources may be describing different events, or may conflict. Check the cited pages.")
    notes.append("Keyless brief: every finding below is a sentence taken from the page it cites - open a source to read exactly what I read.")
    conf="Likely" if (len(read)>=2 and findings>=2) else "Unverified"
    return "\n\n".join(paras), conf, "MANSA MUSA local research (keyless)", notes
class ResearchIn(BaseModel):
    question:str; language:str="English"; max_sources:int=5
@app.post("/api/research/run")
async def research_run(inp:ResearchIn):
    q=inp.question.strip()
    if not q: return {"ok":False,"error":"Ask a research question first."}
    want=max(3,min(inp.max_sources or 5,8))
    try:
        results,search_engine=await _research_search(q,want+3)
    except _ResearchOffline:
        return {"ok":False,"offline":True,"question":q,
                "error":"Research needs the internet, and I can't reach it right now - so I won't guess. My offline library is available instead: it works with no internet (the Self tab lists everything that works offline).",
                "limits":RESEARCH_LIMITS}
    if not results:
        return {"ok":False,"question":q,"error":"I searched and found no usable sources for that question, so I won't guess. Try different words.","search_engine":search_engine}
    sources=[]
    async with httpx.AsyncClient(timeout=15) as client:
        sources=await asyncio.gather(*[_research_fetch(client,item,i+1) for i,item in enumerate(results[:want])])
    brief,confidence,engine,notes=await _research_synthesize(q,sources,inp.language)
    runs=_research_runs()
    run={"id":(max([x["id"] for x in runs],default=0)+1),"question":q,"language":inp.language,
         "ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
         "brief":brief,"confidence":confidence,"engine":engine,"search_engine":search_engine,
         "notes":notes,"limits":RESEARCH_LIMITS,"sources":list(sources)}
    runs.append(run); _research_save(runs)
    eps=_load(EPISODES_FILE,[]); eps.append({"ts":time.time(),"date":_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),"kind":"research","title":"Researched a question","detail":q[:140]}); _save(EPISODES_FILE,eps[-200:])
    return {"ok":True,"run":run}
@app.get("/api/research/history")
def research_history():
    out=[]
    for r in reversed(_research_runs()):
        read_n=len([s for s in r.get("sources",[]) if s.get("status")=="read"])
        out.append({"id":r["id"],"question":r["question"],"date":r.get("date",""),"ts":r.get("ts",0),
                    "confidence":r.get("confidence",""),"engine":r.get("engine",""),
                    "sources_read":read_n,"sources_total":len(r.get("sources",[]))})
    return {"count":len(out),"history":out,"note":"Past research runs, saved on this device. Open one to re-read its brief and the exact pages it was based on."}
@app.get("/api/research/{run_id}")
def research_get(run_id:int):
    for r in _research_runs():
        if r["id"]==run_id: return {"ok":True,"run":r}
    return {"ok":False,"error":"No research run with that id."}


# ============================================================
# v5.11 - "JAMIE PARITY" PACK. Same CATEGORIES of capability the
# owner's other assistant (Jamie) has, rebuilt for this standalone,
# local-first app with the owner's own connections and the standing
# permission gates:
#  1) EMAIL on the OWNER'S OWN account (IMAP read/search, SMTP send)
#     - config + app password live in backend/email_config.json,
#       LOCAL ONLY: never returned by any API, never packaged, never
#       logged. Sending is APPROVAL-GATED exactly like comms: a send
#       request sits in the outbox as "pending" until the owner
#       approves it; only then does anything leave the device.
#  2) CALENDAR - local events, .ics import/export, wired into the
#     Daily Briefing.
#  3) DOCUMENTS STUDIO - create/edit/save docs; export PDF (hand-
#     rolled, stdlib), CSV, XLSX (stdlib zip/XML), HTML slides, MD.
#  4) VOICE - TTS: owner's OpenAI key if configured (real mp3), else
#     the browser's speechSynthesis speaks the script. Voice input
#     already exists in the frontend (Web Speech API).
#  5) CODE WORKSPACE - file tree + editor in backend/data/code,
#     Python/JS runner (subprocess, timeout, captured output), HTML
#     preview. HONEST SCOPE: the runner is an isolated folder +
#     timeout, NOT a hardened security sandbox - see /api/code/run.
#  6) TASKS & GOALS - goal tracking with progress log, in Briefing.
#  7) SCHEDULER - local recurring jobs (daily briefing, news watch,
#     price watch via the research browser) posting results to his
#     in-app inbox. Jobs only run WHILE HE IS RUNNING - he is
#     local-first, not a cloud service.
#  8) FILES - upload / organise / full-text search (this device).
#  9) MAPS & PLACES - keyless OpenStreetMap/Nominatim search.
# 10) SHOPPING RESEARCH - compare options with prices + sources via
#     the research browser. RESEARCH ONLY: no buying, no wallet,
#     no checkout, ever.
# 11) DATA ANALYSIS - CSV -> summary stats + charts + Q&A computed
#     from the data itself.
# 12) TRANSLATE MODE - provider key if configured, else the keyless
#     MyMemory engine, labelled honestly either way.
# 13) AUDIO BRIEFINGS - Daily Briefing or any research brief turned
#     into a spoken briefing through the same TTS path.
# CANNOT HAVE (also in README + self-model limits): Jamie's own
# connectors/authorisations to the owner's accounts are NOT
# transferable; no payments/wallet/checkout; no presence while the
# device/server is off; no Muse-platform internals.
# ============================================================
import asyncio as _asyncio11, imaplib, smtplib, csv as _csv, io as _io, zipfile as _zipfile
import subprocess as _subprocess, sys as _sys, shutil as _shutil, statistics as _statistics
from email import policy as _email_policy
from email.parser import BytesParser as _BytesParser
from email.message import EmailMessage as _EmailMessage
from fastapi.responses import Response as _Response
V511_DIR=Path(__file__).parent
EMAIL_CFG_FILE=V511_DIR/"email_config.json"
EMAIL_OUTBOX_FILE=V511_DIR/"email_outbox.json"
CAL_FILE=V511_DIR/"calendar.json"
GOALS_FILE=V511_DIR/"goals.json"
DOCS_FILE=V511_DIR/"docs.json"
FILES_INDEX=V511_DIR/"files.json"
JOBS_FILE=V511_DIR/"jobs.json"
JOB_RESULTS_FILE=V511_DIR/"job_results.json"
FILES_DIR=DATA_DIR/"files"; FILES_DIR.mkdir(parents=True, exist_ok=True)
CODE_DIR=DATA_DIR/"code"; CODE_DIR.mkdir(parents=True, exist_ok=True)
def _nowstr(): return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
def _next_id(items): return (max([x.get("id",0) for x in items],default=0)+1)

# ---------------- 1) EMAIL (owner's own account, approval-gated send) ----
def _email_cfg():
    c=_load(EMAIL_CFG_FILE,None)
    return c if isinstance(c,dict) and c.get("username") else None
def _email_status():
    c=_email_cfg()
    if not c: return {"configured":False,"note":"No email account configured. Add the owner's OWN email (IMAP + SMTP + an app password) in the Mail tab. The password is stored only on this device, is never shown by any API, and is never included in any package."}
    return {"configured":True,"username":c.get("username"),"imap_host":c.get("imap_host"),"smtp_host":c.get("smtp_host"),"from_name":c.get("from_name",""),
            "note":"Connected to the owner's own mailbox. Reading is direct; SENDING is approval-gated - nothing leaves this device until the owner approves it in the outbox."}
class EmailConfigIn(BaseModel):
    imap_host:str; imap_port:int=993; smtp_host:str; smtp_port:int=465
    username:str; password:str; from_name:Optional[str]=""
@app.get("/api/email/status")
def email_status(): return _email_status()
@app.post("/api/email/config")
def email_config(inp:EmailConfigIn):
    cfg={"imap_host":inp.imap_host.strip(),"imap_port":int(inp.imap_port),"smtp_host":inp.smtp_host.strip(),"smtp_port":int(inp.smtp_port),
         "username":inp.username.strip(),"password":inp.password,"from_name":(inp.from_name or "").strip()}
    if not cfg["imap_host"] or not cfg["smtp_host"] or not cfg["username"] or not cfg["password"]:
        return {"ok":False,"error":"IMAP host, SMTP host, username and app password are all required."}
    EMAIL_CFG_FILE.write_text(json.dumps(cfg,indent=2))
    try: EMAIL_CFG_FILE.chmod(0o600)
    except Exception: pass
    return {"ok":True,"status":_email_status(),"note":"Saved on this device only. The password was not echoed back and never will be."}
@app.delete("/api/email/config")
def email_config_delete():
    try: EMAIL_CFG_FILE.unlink()
    except Exception: pass
    return {"ok":True,"status":_email_status()}
def _imap_read(limit=15, query=None):
    # Blocking IMAP read - called via asyncio.to_thread. Read-only select:
    # he never deletes, moves or flags anything in the owner's mailbox.
    c=_email_cfg()
    if not c: return {"ok":False,"error":"Email is not configured yet - add the owner's own account in the Mail tab first."}
    try:
        M=imaplib.IMAP4_SSL(c["imap_host"], int(c.get("imap_port",993)), timeout=20)
        M.login(c["username"], c["password"]); M.select("INBOX", readonly=True)
        typ, data = M.search(None, "TEXT", f'"{query}"') if query else M.search(None, "ALL")
        ids=(data[0].split() if typ=="OK" and data and data[0] else [])
        ids=ids[-max(1,min(limit,30)):]
        out=[]
        for i in reversed(ids):
            typ, md = M.fetch(i, "(RFC822)")
            if typ!="OK" or not md or not md[0]: continue
            msg=_BytesParser(policy=_email_policy.default).parsebytes(md[0][1])
            body=""
            try:
                b=msg.get_body(preferencelist=("plain","html"))
                if b is not None:
                    body=b.get_content()
                    if b.get_content_type()=="text/html": body=_strip_tags(str(body))
            except Exception: body=""
            out.append({"id":i.decode(),"from":str(msg.get("From","")),"subject":str(msg.get("Subject","")),"date":str(msg.get("Date","")),"snippet":re.sub(r"\s+"," ",body).strip()[:240]})
        M.logout()
        return {"ok":True,"count":len(out),"messages":out,"note":"Read-only view of the owner's own inbox - nothing was deleted, moved or marked."}
    except Exception as e:
        return {"ok":False,"error":f"Could not read the mailbox: {type(e).__name__}: {str(e)[:160]}. Check the hosts, and that the app password is correct - Mansa Musa will not guess or retry credentials."}
@app.get("/api/email/inbox")
async def email_inbox(limit:int=15):
    return await _asyncio11.to_thread(_imap_read, limit, None)
@app.get("/api/email/search")
async def email_search(q:str, limit:int=15):
    return await _asyncio11.to_thread(_imap_read, limit, q.strip() or None)
def _outbox(): return _load(EMAIL_OUTBOX_FILE,[])
class EmailComposeIn(BaseModel):
    to:str; subject:str; body:str
class EmailDecideIn(BaseModel):
    id:int
@app.get("/api/email/outbox")
def email_outbox():
    return {"items":list(reversed(_outbox())),"rule":"A composed email is a DRAFT. 'Request send' moves it to pending; it is only transmitted after the owner approves it here. Denied items are never sent."}
@app.post("/api/email/draft")
def email_draft(inp:EmailComposeIn):
    items=_outbox(); it={"id":_next_id(items),"to":inp.to.strip(),"subject":inp.subject.strip(),"body":inp.body,"status":"draft","ts":time.time(),"date":_nowstr(),"error":""}
    items.append(it); _save(EMAIL_OUTBOX_FILE,items); return {"ok":True,"item":it}
@app.post("/api/email/send")
def email_send_request(inp:EmailComposeIn):
    # Creates a PENDING send. Nothing is transmitted by this call.
    if not _email_cfg(): return {"ok":False,"error":"Email is not configured - there is no account to send from."}
    items=_outbox(); it={"id":_next_id(items),"to":inp.to.strip(),"subject":inp.subject.strip(),"body":inp.body,"status":"pending","ts":time.time(),"date":_nowstr(),"error":""}
    items.append(it); _save(EMAIL_OUTBOX_FILE,items)
    return {"ok":True,"item":it,"note":"PENDING - not sent. The owner must approve this exact email in the outbox before it is transmitted."}
def _smtp_send(it):
    c=_email_cfg()
    if not c: return False, "Email account is no longer configured."
    msg=_EmailMessage(); msg["From"]=f"{c.get('from_name') or c['username']} <{c['username']}>"; msg["To"]=it["to"]; msg["Subject"]=it["subject"]; msg.set_content(it["body"])
    try:
        if int(c.get("smtp_port",465))==465:
            with smtplib.SMTP_SSL(c["smtp_host"], 465, timeout=25) as s:
                s.login(c["username"], c["password"]); s.send_message(msg)
        else:
            with smtplib.SMTP(c["smtp_host"], int(c.get("smtp_port",587)), timeout=25) as s:
                s.starttls(); s.login(c["username"], c["password"]); s.send_message(msg)
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:200]}"
@app.post("/api/email/approve")
async def email_approve(inp:EmailDecideIn):
    items=_outbox()
    for it in items:
        if it["id"]==inp.id:
            if it["status"] not in ("pending","draft"): return {"ok":False,"error":f"That item is '{it['status']}' - only pending/draft items can be approved to send."}
            ok, err = await _asyncio11.to_thread(_smtp_send, it)
            it["status"]="sent" if ok else "failed"; it["error"]=err; it["decided_ts"]=time.time()
            _save(EMAIL_OUTBOX_FILE,items)
            return {"ok":ok,"item":it,"note":"Transmitted via the owner's own SMTP account." if ok else f"Send failed honestly: {err}"}
    return {"ok":False,"error":"No outbox item with that id."}
@app.post("/api/email/deny")
def email_deny(inp:EmailDecideIn):
    items=_outbox()
    for it in items:
        if it["id"]==inp.id:
            it["status"]="denied"; it["decided_ts"]=time.time(); _save(EMAIL_OUTBOX_FILE,items)
            return {"ok":True,"item":it,"note":"Denied - this email will never be sent."}
    return {"ok":False,"error":"No outbox item with that id."}

# ---------------- 2) CALENDAR (.ics import/export, feeds Briefing) ----
def _events(): return sorted(_load(CAL_FILE,[]), key=lambda e: e.get("start",""))
class CalEventIn(BaseModel):
    title:str; start:str; end:Optional[str]=""; notes:Optional[str]=""
@app.get("/api/calendar/events")
def cal_events(): return {"events":_events(),"note":"Local calendar on this device. Export/import use the standard .ics format."}
@app.post("/api/calendar/events")
def cal_add(inp:CalEventIn):
    evs=_events(); e={"id":_next_id(evs),"title":inp.title.strip(),"start":inp.start.strip(),"end":(inp.end or "").strip(),"notes":(inp.notes or "").strip(),"ts":time.time()}
    if not e["title"] or not e["start"]: return {"ok":False,"error":"An event needs a title and a start (ISO date/time, e.g. 2026-12-05T14:00)."}
    evs.append(e); _save(CAL_FILE,evs); return {"ok":True,"event":e}
@app.delete("/api/calendar/events/{event_id}")
def cal_delete(event_id:int):
    evs=[e for e in _events() if e["id"]!=event_id]; _save(CAL_FILE,evs); return {"ok":True,"events":evs}
@app.get("/api/calendar/upcoming")
def cal_upcoming(days:int=7):
    now=_dt.datetime.now(); horizon=now+_dt.timedelta(days=max(1,days))
    out=[]
    for e in _events():
        try: st=_dt.datetime.fromisoformat(e["start"])
        except Exception: continue
        if now-_dt.timedelta(days=1) <= st <= horizon: out.append(e)
    return {"days":days,"events":out}
def _ics_escape(s): return (s or "").replace("\\","\\\\").replace(";","\\;").replace(",","\\,").replace("\n","\\n")
def _ics_dt(iso):
    try:
        d=_dt.datetime.fromisoformat(iso)
        return d.strftime("%Y%m%dT%H%M%S")
    except Exception:
        return re.sub(r"[^0-9T]","",(iso or "")[:16])
@app.get("/api/calendar/export.ics")
def cal_export():
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Mansa Musa//Calendar//EN"]
    stamp=_dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    for e in _events():
        lines += ["BEGIN:VEVENT", f"UID:mansa-{e['id']}@local", f"DTSTAMP:{stamp}", f"DTSTART:{_ics_dt(e['start'])}"]
        if e.get("end"): lines.append(f"DTEND:{_ics_dt(e['end'])}")
        lines += [f"SUMMARY:{_ics_escape(e['title'])}", f"DESCRIPTION:{_ics_escape(e.get('notes',''))}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return _Response("\r\n".join(lines), media_type="text/calendar", headers={"Content-Disposition":"attachment; filename=mansa-musa-calendar.ics"})
class IcsIn(BaseModel):
    ics:str
@app.post("/api/calendar/import")
def cal_import(inp:IcsIn):
    text=inp.ics.replace("\r\n","\n").replace("\n ","")  # unfold
    evs=_events(); added=0
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        def _f(name):
            m=re.search(rf"^{name}[^:\n]*:(.*)$", block, re.M); return (m.group(1).strip() if m else "")
        raw=_f("DTSTART"); title=_f("SUMMARY").replace("\\,",",").replace("\\;",";").replace("\\n"," ")
        if not raw or not title: continue
        iso=raw
        try:
            if re.fullmatch(r"\d{8}", raw): iso=f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
            elif re.fullmatch(r"\d{8}T\d{6}Z?", raw): iso=f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}T{raw[9:11]}:{raw[11:13]}:{raw[13:15]}"
        except Exception: pass
        evs.append({"id":_next_id(evs),"title":title,"start":iso,"end":"","notes":_f("DESCRIPTION").replace("\\n"," ")[:300],"ts":time.time()}); added+=1
    _save(CAL_FILE,evs); return {"ok":True,"added":added,"events":_events()}

# ---------------- 3) DOCUMENTS STUDIO (PDF/CSV/XLSX/slides export) ----
def _docs(): return _load(DOCS_FILE,[])
class DocIn(BaseModel):
    title:str; content:str=""; format:str="markdown"
class DocEditIn(BaseModel):
    title:Optional[str]=None; content:Optional[str]=None
@app.get("/api/docs")
def docs_list(): return {"docs":[{"id":d["id"],"title":d["title"],"format":d.get("format","markdown"),"chars":len(d.get("content","")),"updated":d.get("updated","")} for d in _docs()]}
@app.post("/api/docs")
def docs_create(inp:DocIn):
    docs=_docs(); d={"id":_next_id(docs),"title":inp.title.strip() or "Untitled","content":inp.content,"format":inp.format,"created":_nowstr(),"updated":_nowstr()}
    docs.append(d); _save(DOCS_FILE,docs); return {"ok":True,"doc":d}
@app.get("/api/docs/{doc_id}")
def docs_get(doc_id:int):
    for d in _docs():
        if d["id"]==doc_id: return {"ok":True,"doc":d}
    return {"ok":False,"error":"No document with that id."}
@app.put("/api/docs/{doc_id}")
def docs_edit(doc_id:int, inp:DocEditIn):
    docs=_docs()
    for d in docs:
        if d["id"]==doc_id:
            if inp.title is not None: d["title"]=inp.title.strip() or d["title"]
            if inp.content is not None: d["content"]=inp.content
            d["updated"]=_nowstr(); _save(DOCS_FILE,docs); return {"ok":True,"doc":d}
    return {"ok":False,"error":"No document with that id."}
@app.delete("/api/docs/{doc_id}")
def docs_delete(doc_id:int):
    docs=[d for d in _docs() if d["id"]!=doc_id]; _save(DOCS_FILE,docs); return {"ok":True,"docs":docs_list()["docs"]}
def _pdf_from_text(title, text):
    # Minimal, valid multi-page PDF (stdlib only, Helvetica). Text is
    # wrapped and paginated; anything fancier belongs in a real editor.
    def esc(s): return s.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
    lines=[]
    for para in (title+"\n\n"+text).split("\n"):
        para=para.rstrip()
        while len(para)>96: lines.append(para[:96]); para=para[96:]
        lines.append(para)
    per=46; pages=[lines[i:i+per] for i in range(0,max(1,len(lines)),per)] or [[""]]
    objs=[]; kids=[]
    content_ids=[]; 
    for pg in pages:
        ops=["BT /F1 11 Tf 50 790 Td 14 TL"]
        for ln in pg: ops.append(f"({esc(ln)}) Tj T*")
        ops.append("ET")
        stream="\n".join(ops).encode("latin-1","replace")
        content_ids.append(len(objs)+1)
        objs.append(b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream")
    pages_id=len(objs)+1
    for cid in content_ids:
        kids.append(cid+1)  # page object follows its content object
    page_objs=[]
    for cid in content_ids:
        page_objs.append(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] /Contents {cid} 0 R /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>".encode())
    # Rebuild object list in order: contents interleaved with pages
    final=[]; pi=0
    for cid in content_ids:
        final.append(objs[pi]); final.append(page_objs[pi]); pi+=1
    pages_obj=("<< /Type /Pages /Kids ["+" ".join(f"{cid+1} 0 R" for cid in content_ids)+f"] /Count {len(content_ids)} >>").encode()
    final.append(pages_obj)
    catalog_id=len(final)+1
    final.append(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    out=[b"%PDF-1.4\n"]; offsets=[]
    for i,obj in enumerate(final):
        offsets.append(sum(len(x) for x in out))
        out.append(f"{i+1} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref_pos=sum(len(x) for x in out)
    xref=[f"xref\n0 {len(final)+1}\n0000000000 65535 f \n".encode()]
    for off in offsets: xref.append(f"{off:010d} 00000 n \n".encode())
    out += xref + [f"trailer\n<< /Size {len(final)+1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode()]
    return b"".join(out)
def _xlsx_from_csv(csv_text):
    rows=list(_csv.reader(_io.StringIO(csv_text)))
    def esc(s): return (s or "").replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace('"',"&quot;")
    cells=""
    for ri,row in enumerate(rows,1):
        cs=""
        for ci,val in enumerate(row,1):
            col="".join(chr(65+(ci-1)//26-1)+chr(65+(ci-1)%26) if ci>26 else chr(64+ci))
            ref=f"{col}{ri}"
            try:
                f=float(val); cs+=f'<c r="{ref}"><v>{f}</v></c>'
            except Exception:
                cs+=f'<c r="{ref}" t="inlineStr"><is><t>{esc(val)}</t></is></c>'
        cells+=f'<row r="{ri}">{cs}</row>'
    sheet=f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{cells}</sheetData></worksheet>'
    parts={"[Content_Types].xml":'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
           "_rels/.rels":'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
           "xl/workbook.xml":'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
           "xl/_rels/workbook.xml.rels":'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
           "xl/worksheets/sheet1.xml":sheet}
    buf=_io.BytesIO()
    with _zipfile.ZipFile(buf,"w",_zipfile.ZIP_DEFLATED) as z:
        for name,content in parts.items(): z.writestr(name,content)
    return buf.getvalue()
def _slides_html(title, text):
    raw=re.split(r"\n(?=# )|\n---\n", text)
    slides=[]
    for chunk in raw:
        chunk=chunk.strip()
        if not chunk: continue
        chunk=re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", chunk)
        chunk=re.sub(r"^# (.*)$", r"<h1>\1</h1>", chunk, flags=re.M)
        chunk=re.sub(r"^## (.*)$", r"<h2>\1</h2>", chunk, flags=re.M)
        chunk=re.sub(r"^- (.*)$", r"<li>\1</li>", chunk, flags=re.M)
        slides.append("<section>"+chunk.replace("\n","<br/>")+"</section>")
    body="\n".join(slides) or "<section><h1>Empty deck</h1></section>"
    return (f"<!doctype html><html><head><meta charset='utf-8'/><title>{title}</title><style>body{{margin:0;background:#0b0f1a;color:#eef;font-family:system-ui}}section{{min-height:92vh;padding:6vh 8vw;border-bottom:2px solid #7c5cff;font-size:22px}}h1{{color:#9f8cff}}</style></head><body>{body}<p style='padding:12px 8vw;color:#99a'>Mansa Musa slide export — one section per slide; scroll to present.</p></body></html>")
@app.get("/api/docs/{doc_id}/export")
def docs_export(doc_id:int, fmt:str="md"):
    d=next((x for x in _docs() if x["id"]==doc_id),None)
    if not d: return {"ok":False,"error":"No document with that id."}
    safe=re.sub(r"[^A-Za-z0-9_-]+","-",d["title"]).strip("-") or "document"
    fmt=fmt.lower()
    if fmt=="pdf":
        return _Response(_pdf_from_text(d["title"], d["content"]), media_type="application/pdf", headers={"Content-Disposition":f"attachment; filename={safe}.pdf"})
    if fmt=="xlsx":
        return _Response(_xlsx_from_csv(d["content"]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition":f"attachment; filename={safe}.xlsx"})
    if fmt=="csv":
        return _Response(d["content"], media_type="text/csv", headers={"Content-Disposition":f"attachment; filename={safe}.csv"})
    if fmt=="slides":
        return _Response(_slides_html(d["title"], d["content"]), media_type="text/html", headers={"Content-Disposition":f"attachment; filename={safe}-slides.html"})
    return _Response(d["content"], media_type="text/markdown", headers={"Content-Disposition":f"attachment; filename={safe}.md"})

# ---------------- 4+13) VOICE / TTS + AUDIO BRIEFINGS ----
def _briefing_script():
    b=briefing(); parts=[f"Your daily briefing for {b['date']}. The time is {b['time']}."]
    cal=b.get("calendar") or {}
    if cal.get("today"): parts.append("Today's calendar: "+", ".join(e["title"]+" at "+e["start"][11:16] if len(e["start"])>10 else e["title"] for e in cal["today"])+".")
    if b["notes"]["open_reminders"]: parts.append(f"You have {b['notes']['open_reminders']} open reminder(s). The most recent: {b['notes']['recent'][-1]['text'] if b['notes']['recent'] else ''}.")
    g=b.get("goals") or {}
    if g.get("active"): parts.append(f"Active goals: "+", ".join(f"{x['title']} at {x['percent']} percent" for x in g["items"][:3])+".")
    if b["suggestions"]: parts.append("Mansa Musa suggests: "+b["suggestions"][0]["title"]+". "+b["suggestions"][0]["why"])
    parts.append(b["boundary"])
    return " ".join(parts)
async def _tts_payload(text):
    text=(text or "").strip()
    if not text: return {"ok":False,"error":"Nothing to speak - the text was empty."}
    key=get_secret("OPENAI_API_KEY")
    if key:
        try:
            async with httpx.AsyncClient(timeout=45) as c:
                r=await c.post("https://api.openai.com/v1/audio/speech", headers={"Authorization":f"Bearer {key}"}, json={"model":"tts-1","voice":"alloy","input":text[:3000]})
            if r.status_code==200:
                return {"ok":True,"engine":"OpenAI TTS (owner's own key)","format":"mp3","audio_b64":base64.b64encode(r.content).decode(),"text":text[:3000],"note":"Real generated audio from the owner's OpenAI key."}
        except Exception: pass
        return {"ok":True,"engine":"browser speechSynthesis (fallback)","format":"text","text":text,"note":"The key-based TTS call failed, so the browser will speak this script instead. No audio was faked."}
    return {"ok":True,"engine":"browser speechSynthesis (keyless)","format":"text","text":text,"note":"No key-based TTS is configured, so your browser speaks this script aloud. Add the owner's OpenAI key for generated mp3 audio."}
class TtsIn(BaseModel):
    text:str
@app.post("/api/voice/tts")
async def voice_tts(inp:TtsIn): return await _tts_payload(inp.text)
class AudioBriefIn(BaseModel):
    source:str="daily"; research_id:Optional[int]=None
@app.post("/api/audio/briefing")
async def audio_briefing(inp:AudioBriefIn):
    if inp.source=="research":
        run=next((r for r in _research_runs() if r["id"]==inp.research_id),None)
        if not run: return {"ok":False,"error":"No research run with that id - open one in the Research tab first."}
        script=f"Research briefing. Question: {run['question']}. Confidence: {run['confidence']}. "+re.sub(r"\[\d+\]","",run["brief"])
        out=await _tts_payload(script); out["source"]="research"; out["title"]=run["question"]; return out
    out=await _tts_payload(_briefing_script()); out["source"]="daily"; out["title"]="Daily Briefing"; return out
@app.get("/api/briefing/text")
def briefing_text(): return {"text":_briefing_script(),"note":"Plain-text Daily Briefing, ready to be spoken."}

# ---------------- 5) CODE WORKSPACE (runner + HTML preview) ----
def _code_safe(path):
    p=(CODE_DIR/(path or "")).resolve()
    if p!=CODE_DIR.resolve() and CODE_DIR.resolve() not in p.parents: raise HTTPException(400,"Path escapes the code workspace.")
    return p
@app.get("/api/code/tree")
def code_tree():
    out=[]
    for p in sorted(CODE_DIR.rglob("*")):
        rel=str(p.relative_to(CODE_DIR))
        if rel.startswith(".runs"): continue
        out.append({"path":rel,"dir":p.is_dir(),"size":(p.stat().st_size if p.is_file() else 0)})
    return {"files":out,"root":"backend/data/code","note":"His code workspace on this device - projects live here, separate from his own app code, which he never edits."}
@app.get("/api/code/file")
def code_read(path:str):
    p=_code_safe(path)
    if not p.is_file(): return {"ok":False,"error":"No such file in the code workspace."}
    return {"ok":True,"path":path,"content":p.read_text(errors="replace")[:200000]}
class CodeWriteIn(BaseModel):
    path:str; content:str
@app.post("/api/code/file")
def code_write(inp:CodeWriteIn):
    p=_code_safe(inp.path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(inp.content); return {"ok":True,"path":inp.path,"bytes":len(inp.content)}
@app.delete("/api/code/file")
def code_delete(path:str):
    p=_code_safe(path)
    if p.is_file(): p.unlink(); return {"ok":True}
    return {"ok":False,"error":"No such file."}
class CodeRunIn(BaseModel):
    language:str; code:str
@app.post("/api/code/run")
def code_run(inp:CodeRunIn):
    lang=inp.language.strip().lower()
    if lang not in ("python","javascript"): return {"ok":False,"error":"language must be 'python' or 'javascript'"}
    runs=CODE_DIR/".runs"; runs.mkdir(exist_ok=True)
    ext="py" if lang=="python" else "js"
    f=runs/f"run_{int(time.time()*1000)}.{ext}"; f.write_text(inp.code)
    cmd=[_sys.executable, str(f)] if lang=="python" else [_shutil.which("node") or "node", str(f)]
    try: _track("code")
    except Exception: pass
    try:
        r=_subprocess.run(cmd, capture_output=True, text=True, timeout=8, cwd=str(runs), env={"PATH":os.environ.get("PATH",""),"HOME":str(runs)})
        return {"ok":True,"exit_code":r.returncode,"stdout":r.stdout[:8000],"stderr":r.stderr[:8000],"timed_out":False,
                "scope":"Ran on THIS device as the server's user, in an isolated folder (backend/data/code/.runs) with an 8-second timeout and captured output. That is containment, not a hardened security sandbox - only run code you trust."}
    except _subprocess.TimeoutExpired as e:
        return {"ok":True,"exit_code":None,"stdout":(e.stdout or "")[:8000] if isinstance(e.stdout,str) else "","stderr":"Killed after 8 seconds (timeout).","timed_out":True,
                "scope":"Ran on THIS device as the server's user, in an isolated folder with an 8-second timeout. Containment, not a hardened sandbox."}
    except Exception as e:
        return {"ok":False,"error":f"Could not run: {type(e).__name__}: {str(e)[:160]}"}
@app.get("/api/code/preview")
def code_preview(path:str):
    p=_code_safe(path)
    if not p.is_file() or p.suffix.lower() not in (".html",".htm"): raise HTTPException(404,"Preview needs an .html file in the code workspace.")
    return FileResponse(p, media_type="text/html")

# ---------------- 6) TASKS & GOALS ----
def _goals(): return _load(GOALS_FILE,[])
class GoalIn(BaseModel):
    title:str; detail:Optional[str]=""; target_date:Optional[str]=""
class GoalProgressIn(BaseModel):
    note:str; percent:Optional[int]=None
@app.get("/api/goals")
def goals_list(): return {"goals":list(reversed(_goals())),"note":"Goals feed the Daily Briefing and Mansa Musa Suggests."}
@app.post("/api/goals")
def goals_create(inp:GoalIn):
    gs=_goals(); g={"id":_next_id(gs),"title":inp.title.strip(),"detail":(inp.detail or "").strip(),"target_date":(inp.target_date or "").strip(),
                    "percent":0,"status":"active","created":_nowstr(),"log":[]}
    if not g["title"]: return {"ok":False,"error":"A goal needs a title."}
    gs.append(g); _save(GOALS_FILE,gs); return {"ok":True,"goal":g}
@app.post("/api/goals/{goal_id}/progress")
def goals_progress(goal_id:int, inp:GoalProgressIn):
    gs=_goals()
    for g in gs:
        if g["id"]==goal_id:
            if inp.percent is not None: g["percent"]=max(0,min(100,int(inp.percent)))
            g["log"].append({"date":_nowstr(),"note":inp.note.strip(),"percent":g["percent"]})
            if g["percent"]>=100: g["status"]="done"
            _save(GOALS_FILE,gs); return {"ok":True,"goal":g}
    return {"ok":False,"error":"No goal with that id."}
@app.post("/api/goals/{goal_id}/complete")
def goals_complete(goal_id:int):
    gs=_goals()
    for g in gs:
        if g["id"]==goal_id:
            g["status"]="done"; g["percent"]=100; g["log"].append({"date":_nowstr(),"note":"Marked complete.","percent":100})
            _save(GOALS_FILE,gs); return {"ok":True,"goal":g}
    return {"ok":False,"error":"No goal with that id."}
@app.delete("/api/goals/{goal_id}")
def goals_delete(goal_id:int):
    gs=[g for g in _goals() if g["id"]!=goal_id]; _save(GOALS_FILE,gs); return {"ok":True,"goals":goals_list()["goals"]}

# ---------------- 7) SCHEDULER / PROACTIVE WATCHES ----
def _jobs(): return _load(JOBS_FILE,[])
def _job_results(): return _load(JOB_RESULTS_FILE,[])
class JobIn(BaseModel):
    kind:str; title:str; query:Optional[str]=""; time:Optional[str]=""; every_minutes:Optional[int]=0
@app.get("/api/jobs")
def jobs_list(): return {"jobs":_jobs(),"note":"Jobs run only while Mansa Musa is running on this device - he is local-first, not a cloud service, and has no presence while the device/server is off."}
@app.post("/api/jobs")
def jobs_create(inp:JobIn):
    kind=inp.kind.strip().lower()
    if kind not in ("briefing","news_watch","price_watch"): return {"ok":False,"error":"kind must be briefing, news_watch or price_watch"}
    js=_jobs(); j={"id":_next_id(js),"kind":kind,"title":inp.title.strip() or kind,"query":(inp.query or "").strip(),
                   "time":(inp.time or "").strip(),"every_minutes":int(inp.every_minutes or 0),"enabled":True,
                   "last_run_date":"","last_run_ts":0,"created":_nowstr()}
    if kind!="briefing" and not j["query"]: return {"ok":False,"error":"A watch needs a query/topic."}
    if not j["time"] and not j["every_minutes"]: return {"ok":False,"error":"Give the job a daily time (HH:MM) or an interval in minutes."}
    js.append(j); _save(JOBS_FILE,js); return {"ok":True,"job":j}
@app.post("/api/jobs/{job_id}/toggle")
def jobs_toggle(job_id:int):
    js=_jobs()
    for j in js:
        if j["id"]==job_id: j["enabled"]=not j.get("enabled",True); _save(JOBS_FILE,js); return {"ok":True,"job":j}
    return {"ok":False,"error":"No job with that id."}
@app.delete("/api/jobs/{job_id}")
def jobs_delete(job_id:int):
    js=[j for j in _jobs() if j["id"]!=job_id]; _save(JOBS_FILE,js); return {"ok":True,"jobs":js}
async def _run_job(j):
    kind=j["kind"]; text=""
    if kind=="briefing":
        text=_briefing_script()
    elif kind=="news_watch":
        try:
            res,_eng=await _research_search(j["query"],6)
            text=(f"News watch: {j['query']}\n"+"\n".join(f"- {r['title']} ({r['url']})" for r in res)) if res else f"News watch '{j['query']}': no results found this run - reported, not invented."
        except _ResearchOffline:
            text=f"News watch '{j['query']}': could not run - no internet reachable this run."
    elif kind=="price_watch":
        r=await _shopping(j["query"])
        if r.get("ok"):
            lines=[f"- {o['title']} - {o['price'] or 'price not listed in snippet'} ({o['url']})" for o in r["options"][:5]]
            text=f"Price watch: {j['query']}\n"+"\n".join(lines)+"\nResearch only - prices as listed by sources when fetched."
        else:
            text=f"Price watch '{j['query']}': {r.get('error','could not run this time')}"
    results=_job_results(); rec={"id":_next_id(results),"job_id":j["id"],"kind":kind,"title":j["title"],"ts":time.time(),"date":_nowstr(),"text":text}
    results.append(rec); _save(JOB_RESULTS_FILE, results[-100:])
    try:
        mem=load_mem(); send_message(MessageIn(sender="MANSA MUSA", recipient=mem.get("user_name") or "You", text=f"⏰ Scheduled {kind.replace('_',' ')} - {j['title']}\n{text[:900]}", channel="scheduler", encrypted=True))
    except Exception: pass
    return rec
@app.post("/api/jobs/{job_id}/run")
async def jobs_run(job_id:int):
    j=next((x for x in _jobs() if x["id"]==job_id),None)
    if not j: return {"ok":False,"error":"No job with that id."}
    rec=await _run_job(j)
    js=_jobs()
    for x in js:
        if x["id"]==job_id: x["last_run_ts"]=time.time(); x["last_run_date"]=_dt.datetime.now().strftime("%Y-%m-%d")
    _save(JOBS_FILE,js)
    return {"ok":True,"result":rec}
@app.get("/api/jobs/inbox")
def jobs_inbox(): return {"results":list(reversed(_job_results())),"note":"Results of scheduled jobs and watches, newest first. The same results are also posted to Messages."}
async def _scheduler_loop():
    while True:
        try:
            now=_dt.datetime.now(); changed=False; js=_jobs()
            for j in js:
                if not j.get("enabled"): continue
                due=False
                if j.get("time") and now.strftime("%H:%M")>=j["time"] and j.get("last_run_date")!=now.strftime("%Y-%m-%d"): due=True
                if j.get("every_minutes") and time.time()-float(j.get("last_run_ts") or 0) >= int(j["every_minutes"])*60: due=True
                if due:
                    await _run_job(j); j["last_run_ts"]=time.time(); j["last_run_date"]=now.strftime("%Y-%m-%d"); changed=True
            if changed: _save(JOBS_FILE,js)
        except Exception: pass
        await _asyncio11.sleep(30)
@app.on_event("startup")
async def _v511_startup():
    _asyncio11.create_task(_scheduler_loop())

# ---------------- 8) FILES (upload / organise / full-text search) ----
def _files(): return _load(FILES_INDEX,[])
class FileUploadIn(BaseModel):
    name:str; content_b64:str
@app.post("/api/files/upload")
def files_upload(inp:FileUploadIn):
    name=re.sub(r"[^A-Za-z0-9._ -]+","_", Path(inp.name).name) or "file"
    try: raw=base64.b64decode(inp.content_b64)
    except Exception: return {"ok":False,"error":"content_b64 was not valid base64."}
    if len(raw)>15*1024*1024: return {"ok":False,"error":"File too large for this local store (15 MB limit)."}
    idx=_files(); fid=_next_id(idx); stored=f"{fid}_{name}"
    (FILES_DIR/stored).write_bytes(raw)
    rec={"id":fid,"name":name,"stored":stored,"size":len(raw),"ts":time.time(),"date":_nowstr()}
    idx.append(rec); _save(FILES_INDEX,idx); return {"ok":True,"file":rec}
@app.get("/api/files")
def files_list(): return {"files":list(reversed(_files()))}
@app.get("/api/files/{file_id}/download")
def files_download(file_id:int):
    rec=next((x for x in _files() if x["id"]==file_id),None)
    if not rec or not (FILES_DIR/rec["stored"]).exists(): raise HTTPException(404,"No such file.")
    return FileResponse(FILES_DIR/rec["stored"], filename=rec["name"])
@app.delete("/api/files/{file_id}")
def files_delete(file_id:int):
    idx=_files(); rec=next((x for x in idx if x["id"]==file_id),None)
    if rec:
        try: (FILES_DIR/rec["stored"]).unlink()
        except Exception: pass
    _save(FILES_INDEX,[x for x in idx if x["id"]!=file_id]); return {"ok":True,"files":files_list()["files"]}
@app.get("/api/files/search")
def files_search(q:str):
    ql=q.strip().lower()
    if not ql: return {"query":q,"matches":[]}
    out=[]
    for rec in _files():
        p=FILES_DIR/rec["stored"]
        try:
            if rec["size"]<=1024*1024:
                txt=p.read_text(errors="ignore")
                i=txt.lower().find(ql)
                if i>=0: out.append({"source":"file","id":rec["id"],"name":rec["name"],"snippet":re.sub(r"\s+"," ",txt[max(0,i-60):i+120])})
        except Exception: continue
    for d in _docs():
        i=d.get("content","").lower().find(ql)
        if i>=0: out.append({"source":"doc","id":d["id"],"name":d["title"],"snippet":re.sub(r"\s+"," ",d["content"][max(0,i-60):i+120])})
    return {"query":q,"matches":out[:30],"note":"Full-text search across files and documents stored on this device only."}

# ---------------- 9) MAPS & PLACES (keyless OpenStreetMap) ----
@app.get("/api/places/search")
async def places_search(q:str, near:Optional[str]=""):
    query=(q.strip()+(f" near {near.strip()}" if near and near.strip() else ""))
    if not query: return {"ok":False,"error":"Say what place to look for."}
    try:
        async with httpx.AsyncClient(timeout=12) as c:
            r=await c.get("https://nominatim.openstreetmap.org/search", params={"q":query,"format":"jsonv2","limit":8,"addressdetails":1}, headers={"User-Agent":"MansaMusa/5.11 local assistant (owner research)"})
        if r.status_code!=200: return {"ok":False,"error":f"OpenStreetMap's Nominatim answered HTTP {r.status_code} - no results, nothing invented."}
        out=[]
        for it in r.json():
            lat,lon=it.get("lat"),it.get("lon")
            out.append({"name":(it.get("display_name","").split(",")[0] or it.get("name","")),"display_name":it.get("display_name",""),"type":it.get("type",""),"lat":lat,"lon":lon,
                        "map_url":f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"})
        return {"ok":True,"query":query,"results":out,"source":"OpenStreetMap / Nominatim (keyless)","note":"'Near' uses the location text YOU typed - Mansa Musa does not track or read your device location silently."}
    except Exception as e:
        return {"ok":False,"error":f"Places search could not reach OpenStreetMap ({type(e).__name__}). It needs the internet; nothing was invented."}

# ---------------- 10) SHOPPING RESEARCH (research only) ----
_PRICE_RE=re.compile(r"\$\s?\d[\d,]*(\.\d{2})?")
async def _shopping(product):
    product=(product or "").strip()
    if not product: return {"ok":False,"error":"Name a product to research."}
    try:
        results,_eng=await _research_search(f"{product} price buy", 8)
    except _ResearchOffline:
        return {"ok":False,"offline":True,"error":"Shopping research needs the internet, and I can't reach it right now - so no prices will be invented."}
    options=[]
    for r in results:
        m=_PRICE_RE.search((r.get("title","")+" "+r.get("snippet","")))
        options.append({"title":r.get("title",""),"url":r.get("url",""),"price":m.group(0) if m else None,"price_source":"search snippet" if m else None})
    # Try to confirm a price on up to 3 actual pages.
    async with httpx.AsyncClient(timeout=12) as client:
        for i,opt in enumerate(options[:3]):
            if opt["price"]: continue
            src=await _research_fetch(client, {"title":opt["title"],"url":opt["url"],"snippet":""}, i+1)
            if src["status"]=="read":
                m=_PRICE_RE.search(src["text"])
                if m: opt["price"]=m.group(0); opt["price_source"]="page text"
    def _pv(o):
        try: return float(o["price"].replace("$","").replace(",","").strip())
        except Exception: return 1e18
    options.sort(key=_pv)
    return {"ok":True,"product":product,"options":options,
            "note":"RESEARCH ONLY: Mansa Musa compares options and reports prices as listed by the sources at fetch time (they can be stale or wrong - open the source to check). He cannot buy anything: no wallet, no checkout, no payments, ever."}
class ShoppingIn(BaseModel):
    product:str
@app.post("/api/shopping/research")
async def shopping_research(inp:ShoppingIn): return await _shopping(inp.product)

# ---------------- 11) DATA ANALYSIS (CSV stats + charts + Q&A) ----
def _csv_stats(csv_text):
    rows=[r for r in _csv.reader(_io.StringIO(csv_text or "")) if any(c.strip() for c in r)]
    if len(rows)<2: return {"ok":False,"error":"That CSV needs a header row and at least one data row."}
    header=[h.strip() or f"col{i+1}" for i,h in enumerate(rows[0])]; data=rows[1:]
    cols=[]; charts=[]
    for ci,name in enumerate(header):
        vals=[(r[ci].strip() if ci<len(r) else "") for r in data]
        nums=[]
        for v in vals:
            try: nums.append(float(v.replace(",","").replace("$","")))
            except Exception: pass
        if vals and len(nums)>=max(1,int(len(vals)*0.7)):
            cols.append({"name":name,"type":"numeric","count":len(nums),"mean":round(_statistics.mean(nums),4),"min":min(nums),"max":max(nums),"sum":round(sum(nums),4)})
            if len(charts)<3: charts.append({"column":name,"values":nums[:40]})
        else:
            from collections import Counter
            top=Counter([v for v in vals if v]).most_common(5)
            cols.append({"name":name,"type":"text","count":len([v for v in vals if v]),"top":[{"value":v,"count":n} for v,n in top]})
    return {"ok":True,"rows":len(data),"columns":cols,"charts":charts,"preview":data[:8],"header":header}
def _csv_text_for(file_id, csv_text):
    if csv_text: return csv_text
    if file_id:
        rec=next((x for x in _files() if x["id"]==file_id),None)
        if rec and (FILES_DIR/rec["stored"]).exists():
            return (FILES_DIR/rec["stored"]).read_text(errors="ignore")
    return ""
class DataIn(BaseModel):
    csv:Optional[str]=""; file_id:Optional[int]=None
class DataAskIn(BaseModel):
    csv:Optional[str]=""; file_id:Optional[int]=None; question:str
@app.post("/api/data/analyze")
def data_analyze(inp:DataIn):
    txt=_csv_text_for(inp.file_id, inp.csv)
    if not txt: return {"ok":False,"error":"Give me CSV text, or upload a CSV in Files and pass its file_id."}
    return _csv_stats(txt)
@app.post("/api/data/ask")
def data_ask(inp:DataAskIn):
    txt=_csv_text_for(inp.file_id, inp.csv)
    if not txt: return {"ok":False,"error":"No CSV to answer from."}
    st=_csv_stats(txt)
    if not st.get("ok"): return st
    q=inp.question.lower()
    col=next((c for c in st["columns"] if c["name"].lower() in q), None)
    if "how many rows" in q or "row count" in q or q.strip() in ("rows","count"):
        return {"ok":True,"answer":f"{st['rows']} data rows.","basis":"Counted directly from the CSV.","confidence":"Verified"}
    if col and col["type"]=="numeric":
        if any(w in q for w in ("average","mean")): return {"ok":True,"answer":f"The average of {col['name']} is {col['mean']}.","basis":"Arithmetic on the CSV column.","confidence":"Verified"}
        if any(w in q for w in ("max","highest","largest","most")): return {"ok":True,"answer":f"The highest {col['name']} is {col['max']}.","basis":"Arithmetic on the CSV column.","confidence":"Verified"}
        if any(w in q for w in ("min","lowest","smallest","least")): return {"ok":True,"answer":f"The lowest {col['name']} is {col['min']}.","basis":"Arithmetic on the CSV column.","confidence":"Verified"}
        if any(w in q for w in ("sum","total")): return {"ok":True,"answer":f"The total of {col['name']} is {col['sum']}.","basis":"Arithmetic on the CSV column.","confidence":"Verified"}
    if col and col["type"]=="text" and any(w in q for w in ("common","top","most frequent","popular")):
        if col["top"]: return {"ok":True,"answer":f"The most common {col['name']} is '{col['top'][0]['value']}' ({col['top'][0]['count']} times).","basis":"Counted directly from the CSV.","confidence":"Verified"}
    return {"ok":True,"answer":"I couldn't pin that question to a column or a simple statistic, so I won't guess. Here is the full summary to answer from: "+", ".join(f"{c['name']} ({c['type']})" for c in st["columns"])+f". The data has {st['rows']} rows.","basis":"Column summary only.","confidence":"Unverified","stats":st}

# ---------------- 12) TRANSLATE MODE ----
LANG_CODES={"English":"en","Español":"es","Français":"fr","Deutsch":"de","Português":"pt","Italiano":"it","Tiếng Việt":"vi","Filipino":"tl","हिन्दी":"hi","中文":"zh-CN","日本語":"ja","한국어":"ko","العربية":"ar","Русский":"ru"}
class TranslateIn(BaseModel):
    text:str; to:str="Español"; from_lang:str="English"
@app.post("/api/translate")
async def translate(inp:TranslateIn):
    text=inp.text.strip()
    if not text: return {"ok":False,"error":"Nothing to translate."}
    to_code=LANG_CODES.get(inp.to, inp.to); from_code=LANG_CODES.get(inp.from_lang, "en")
    key=get_secret("GEMINI_API_KEY")
    if key:
        t,_m=await _gemini(f"Translate the following text into {inp.to}. Output ONLY the translation, no commentary.\n\n{text[:3000]}", key)
        if t: return {"ok":True,"translation":t,"engine":f"Gemini ({_m})","note":"Translated by a frontier model with the owner's own key."}
    k2=get_secret("OPENAI_API_KEY")
    if k2:
        t=await _openai_style("https://api.openai.com/v1", k2, provider_models("openai"), f"Translate the following text into {inp.to}. Output ONLY the translation.\n\n{text[:3000]}")
        if t: return {"ok":True,"translation":t,"engine":"OpenAI (owner's own key)","note":"Translated by a frontier model with the owner's own key."}
    # Keyless: MyMemory free translation API (chunked - it caps request size).
    try:
        chunks=[]; rest=text
        while rest:
            cut=rest[:400]
            if len(rest)>400:
                sp=cut.rfind(". "); cut=rest[:sp+1] if sp>80 else cut
            chunks.append(cut); rest=rest[len(cut):].lstrip()
        out=[]
        async with httpx.AsyncClient(timeout=15) as c:
            for ch in chunks[:10]:
                r=await c.get("https://api.mymemory.translated.net/get", params={"q":ch,"langpair":f"{from_code}|{to_code}"})
                d=r.json(); out.append(((d.get("responseData") or {}).get("translatedText") or "").strip())
        joined=" ".join(x for x in out if x)
        if joined: return {"ok":True,"translation":joined,"engine":"MyMemory (keyless)","note":"Keyless translation - quality is limited and can be wrong, especially for idiom. Add the owner's Gemini or OpenAI key for frontier-model translation. Labelled honestly: treat this as Likely, not Verified."}
    except Exception: pass
    return {"ok":False,"error":"Translation failed - no provider key is configured and the keyless engine did not answer. Nothing was invented."}


# ============================================================
# v6.0 MERGED - features merged in from the Omni.sentient repo
# (Emergent OMNI v4/v5) and the owner's Omnova spec, on top of
# everything Lucius already had. Built for Khloe Davis.
#  - Repo: personas Genius/Coder/Coach/Zen (+ full set restored),
#    10-achievement set, daily streak, daily tip, follow-up
#    suggestions, [[NOTE:]] inline notes, sessions history.
#  - Omnova: model router (Gemini -> OpenAI -> local) with a
#    brain-status light; username+PIN accounts; a Developer Panel
#    with NO verification of any kind (owner's explicit order -
#    the panel simply opens); customization (sliders/custom
#    instructions/habits); SMS + Messenger connectors with
#    webhooks, simulators and logs; people search; Lucius API
#    keys gating /v1; internet toggle; saved knowledge
#    (.txt/.md/.pdf only - executables are rejected).
# ============================================================
import hashlib as _hashlib, secrets as _tok, xml.sax.saxutils as _xml
from fastapi import UploadFile, File
from fastapi.responses import JSONResponse as _JSONResponse, PlainTextResponse as _PlainTextResponse

V6_DIR=DATA_DIR; V6_DIR.mkdir(parents=True, exist_ok=True)
STATS_FILE=V6_DIR/"stats.json"
SESSIONS_FILE=V6_DIR/"sessions.json"
USERS_FILE=V6_DIR/"users.json"
APIKEYS_FILE=V6_DIR/"apikeys.json"
CONN_FILE=V6_DIR/"connectors.json"
FEATURES_FILE=V6_DIR/"features.json"
KNOW_DIR=V6_DIR/"knowledge"; KNOW_DIR.mkdir(parents=True, exist_ok=True)
KNOW_INDEX_FILE=V6_DIR/"knowledge_index.json"

# ---------- feature kill-switches (Developer Panel) ----------
FEATURE_DEFAULTS={"web_search_enabled":True,"image_gen_enabled":True,"research_enabled":True,"connectors_enabled":True,"voice_enabled":True}
def _features():
    d=dict(FEATURE_DEFAULTS)
    try: d.update({k:bool(v) for k,v in _load(FEATURES_FILE,{}).items() if k in FEATURE_DEFAULTS})
    except Exception: pass
    return d
@app.get("/api/features")
def features_get(): return {"features":_features(),"note":"Global kill-switches, set in the Developer Panel. They take effect immediately."}
class FeaturesIn(BaseModel):
    features:Dict[str,bool]
@app.post("/api/features")
def features_set(inp:FeaturesIn):
    d=_features()
    for k,v in (inp.features or {}).items():
        if k in FEATURE_DEFAULTS: d[k]=bool(v)
    _save(FEATURES_FILE,d); return {"features":d}

# ---------- brain status (header status light) ----------
@app.get("/api/brain-status")
def brain_status():
    provs=[{"id":x["id"],"name":x["name"],"configured":(bool(os.getenv("LOCAL_MODEL_URL")) if x["id"]=="local" else bool(get_secret(x["secret"])))} for x in PROVIDERS]
    real=[p for p in provs if p["configured"] and p["id"]!="local"]
    if real: return {"status":"online","reason":f"Brain online - {real[0]['name']} key configured. Router order: Gemini, then OpenAI, then the local brain.","providers":provs}
    if os.getenv("LOCAL_MODEL_URL"): return {"status":"online","reason":"Brain online - a local model server (LOCAL_MODEL_URL) is configured.","providers":provs}
    return {"status":"fallback","reason":"No provider key configured - running on Lucius's built-in local brain. Add a Gemini or OpenAI key (server env/secrets file) for full model answers.","providers":provs}

# ---------- model router: Gemini -> OpenAI -> local, never a raw error ----------
async def _route_chat(message, persona_key="lucius", language="English", mem=None, internet=True, sliders=None, custom=None):
    mem=mem if mem is not None else load_mem()
    prompt=_system_prompt(persona_key, sliders, custom)+f"\nReply helpfully and concisely in {language}, answering directly without showing reasoning. User's name is {mem.get('user_name')}.\n"
    try: prompt += "\n" + _affect_context(message) + "\n" + GROUNDING_RULES
    except Exception: pass
    act=active_skills(message)
    if act: prompt += "\nActive skills (just-in-time): " + " ".join(x["prompt"] for x in act)
    if not internet:
        ks=knowledge_snippets(message)
        if ks: prompt += "\nSaved knowledge that may be relevant:\n" + "\n".join(ks)
        prompt += "\nThe internet is OFF for this chat: answer only from your own knowledge, the user's stored memory and the saved knowledge above. If asked for live or current information, say plainly that the internet is off."
    prompt += f"\nUser: {message}"
    gkey=get_secret("GEMINI_API_KEY")
    if gkey:
        txt,model=await _gemini(prompt,gkey)
        if txt: return txt, f"Gemini ({model})"
    okey=get_secret("OPENAI_API_KEY")
    if okey:
        txt=await _openai_style("https://api.openai.com/v1",okey,provider_models("openai"),prompt)
        if txt: return txt, "OpenAI (router)"
    base=local_brain(message,persona_key,mem)
    if not internet:
        ks=knowledge_snippets(message)
        if ks: base += "\n\nFrom your saved knowledge:\n" + "\n".join("- "+s for s in ks)
    if gkey or okey:
        base="Quick note: my cloud brain didn't answer just now, so I switched to my built-in local brain - no crash, just a simpler reply.\n\n"+base
    return base, "LUCIUS local engine (keyless fallback)"

# ---------- stats, streak, sessions, achievements (from the repo) ----------
def _stats():
    d={"message_count":0,"personas_used":[],"notes_saved":0,"code_runs":0,"chat_days":[],"streak":0,"last_chat_date":None,"unlocked":[],"flags":{}}
    try:
        saved=_load(STATS_FILE,{})
        if isinstance(saved,dict): d.update(saved)
    except Exception: pass
    return d
def _touch_session(s):
    sessions=_load(SESSIONS_FILE,[])
    now=time.time(); today=_dt.datetime.now().strftime("%Y-%m-%d")
    if not sessions or now-sessions[-1].get("last_ts",0)>1800 or sessions[-1].get("date")!=today:
        sessions.append({"id":len(sessions)+1,"date":today,"started":_dt.datetime.now().strftime("%H:%M"),"messages":0,"last_ts":now})
    sessions[-1]["messages"]+=1; sessions[-1]["last_ts"]=now
    _save(SESSIONS_FILE,sessions[-200:])
ACHIEVEMENTS=[
 {"id":"first_contact","name":"First Contact","emoji":"\U0001F389","desc":"Send your first message","check":lambda s: s["message_count"]>=1},
 {"id":"night_owl","name":"Night Owl","emoji":"\U0001F989","desc":"Chat after midnight","check":lambda s: bool(s.get("flags",{}).get("night_owl"))},
 {"id":"early_bird","name":"Early Bird","emoji":"\U0001F426","desc":"Chat before 6 AM","check":lambda s: bool(s.get("flags",{}).get("early_bird"))},
 {"id":"code_master","name":"Code Master","emoji":"\U0001F4BB","desc":"Run 10 code snippets","check":lambda s: s["code_runs"]>=10},
 {"id":"curious_mind","name":"Curious Mind","emoji":"\U0001F50D","desc":"Send 50 messages","check":lambda s: s["message_count"]>=50},
 {"id":"note_taker","name":"Note Taker","emoji":"\U0001F4DD","desc":"Save 5 notes","check":lambda s: s["notes_saved"]>=5},
 {"id":"on_fire","name":"On Fire","emoji":"\U0001F525","desc":"Reach a 3-day chat streak","check":lambda s: s["streak"]>=3},
 {"id":"unstoppable","name":"Unstoppable","emoji":"\u26a1","desc":"Reach a 7-day chat streak","check":lambda s: s["streak"]>=7},
 {"id":"power_user","name":"Power User","emoji":"\U0001F680","desc":"Send 100 messages","check":lambda s: s["message_count"]>=100},
]
def _track(event, persona=None):
    s=_stats(); now=_dt.datetime.now(); today=now.strftime("%Y-%m-%d"); newly=[]
    if event=="chat":
        s["message_count"]=s.get("message_count",0)+1
        if persona and persona not in s["personas_used"]: s["personas_used"].append(persona)
        if s.get("last_chat_date")!=today:
            yday=(now-_dt.timedelta(days=1)).strftime("%Y-%m-%d")
            s["streak"]=(s.get("streak",0)+1) if s.get("last_chat_date")==yday else 1
            s["last_chat_date"]=today
            if today not in s["chat_days"]: s["chat_days"].append(today)
        _touch_session(s)
        h=now.hour
        if 0<=h<5: s.setdefault("flags",{})["night_owl"]=True
        if 4<=h<6: s.setdefault("flags",{})["early_bird"]=True
    elif event=="note": s["notes_saved"]=s.get("notes_saved",0)+1
    elif event=="code": s["code_runs"]=s.get("code_runs",0)+1
    for a in ACHIEVEMENTS:
        if a["id"] not in s["unlocked"] and a["check"](s):
            s["unlocked"].append(a["id"]); newly.append(a["id"])
    _save(STATS_FILE,s); return newly
@app.get("/api/stats")
def stats_get(): return {"stats":_stats(),"system":system()}
@app.get("/api/achievements")
def achievements_get():
    s=_stats()
    return {"achievements":[{"id":a["id"],"name":a["name"],"emoji":a["emoji"],"desc":a["desc"],"unlocked":a["id"] in s["unlocked"]} for a in ACHIEVEMENTS],
            "unlocked_count":len(s["unlocked"]),"points":len(s["unlocked"])*10,"streak":s.get("streak",0)}
@app.get("/api/sessions")
def sessions_get():
    sessions=_load(SESSIONS_FILE,[])
    return {"sessions":[{"id":x["id"],"date":x["date"],"started":x.get("started",""),"messages":x.get("messages",0)} for x in reversed(sessions)]}
DAILY_TIPS=[
 "Try [[NOTE: ...]] in a chat message - Lucius saves it as a note automatically.",
 "One persona, all Lucius: ask him to be brief, deep or playful and he adjusts his tone in the reply.",
 "Turn the internet off in the header and Lucius answers only from memory + your saved knowledge.",
 "Upload a .txt, .md or .pdf in Studio > Saved Knowledge and Lucius can answer from it offline.",
 "Ask the same question in Consult and compare every model's answer side by side.",
 "Say '@lucius' inside a Messages thread and Lucius will reply in the conversation.",
 "Check the brain status light: green = a real model key, amber = local brain fallback.",
 "Use the Grounded button for facts - it cites sources and labels confidence honestly.",
 "Your chat streak grows when you talk on consecutive days - 3 days unlocks On Fire.",
 "Everything Lucius stores lives on this device. Self-delete in Settings wipes it for real.",
 "The Developer Panel (Settings) holds API keys for other apps, kill-switches and connector settings.",
 "Voice mode: tap the mic while Lucius is speaking and he stops and listens - barge-in is on.",
]
@app.get("/api/daily-tip")
def daily_tip():
    now=_dt.datetime.now()
    return {"tip":DAILY_TIPS[now.timetuple().tm_yday % len(DAILY_TIPS)],"date":now.strftime("%Y-%m-%d")}
def _suggestions_for(msg, reply=""):
    low=(msg or "").lower(); out=[]
    def add(x):
        if x not in out: out.append(x)
    if any(k in low for k in ["music","song","lyrics","beat"]): add("Write a chorus for it"); add("Give me a chord progression")
    if any(k in low for k in ["plan","goal","project"]): add("Turn this into a step-by-step plan"); add("What is the smallest first step?")
    if any(k in low for k in ["code","python","javascript","bug","error"]): add("Show me a code example"); add("How would I test that?")
    if any(k in low for k in ["money","price","cost","sell","buy"]): add("Compare the options with prices"); add("What are the risks?")
    if "?" in (msg or ""): add("Tell me more about that"); add("Give me a concrete example")
    add("Summarize that in one line"); add("What do you honestly think?"); add("What should I do next?")
    return out[:3]
class SuggestIn(BaseModel):
    message:str; reply:Optional[str]=""
@app.post("/api/suggestions")
def suggestions(inp:SuggestIn): return {"suggestions":_suggestions_for(inp.message, inp.reply or "")}

# ---------- accounts: username + personal PIN ----------
def _users(): return _load(USERS_FILE,{})
def _hash_pin(pin, salt): return _hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120000).hex()
class AccountIn(BaseModel):
    username:str; pin:str
def _valid_account(inp):
    u=(inp.username or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", u): return None, "Username must be 3-20 letters, numbers or underscores."
    if not re.fullmatch(r"\d{4,8}", inp.pin or ""): return None, "PIN must be 4-8 digits."
    return u, None
@app.post("/api/accounts/signup")
def account_signup(inp:AccountIn):
    u,err=_valid_account(inp)
    if err: return {"ok":False,"error":err}
    users=_users()
    if u in users: return {"ok":False,"error":"That username is taken - pick another or log in."}
    salt=_tok.token_hex(16)
    users[u]={"pin_hash":_hash_pin(inp.pin,salt),"salt":salt,"created":_dt.datetime.now().isoformat(timespec="seconds"),"profile":{},"habits":{}}
    _save(USERS_FILE,users); return {"ok":True,"username":u}
@app.post("/api/accounts/login")
def account_login(inp:AccountIn):
    u=(inp.username or "").strip(); users=_users(); rec=users.get(u)
    if not rec: return {"ok":False,"error":"No account with that username - sign up first."}
    if not _hmac.compare_digest(_hash_pin(inp.pin or "", rec["salt"]), rec["pin_hash"]): return {"ok":False,"error":"Wrong PIN for that username."}
    return {"ok":True,"username":u}
@app.get("/api/accounts")
def accounts_list():
    users=_users()
    return {"users":[{"username":u,"created":r.get("created","")} for u,r in sorted(users.items())],"note":"Usernames and creation dates only - PIN hashes are never returned."}
@app.get("/api/people/search")
def people_search(q:str=""):
    users=_users(); ql=q.strip().lower()
    hits=[{"username":u} for u in sorted(users) if not ql or ql in u.lower()]
    return {"users":hits[:25]}
class ProfileIn(BaseModel):
    username:str; profile:Dict={}
@app.get("/api/profile")
def profile_get(username:str=""):
    users=_users(); rec=users.get((username or "").strip())
    if not rec: return {"ok":False,"error":"No such account.","profile":{}}
    return {"ok":True,"username":username,"profile":rec.get("profile",{})}
@app.post("/api/profile")
def profile_set(inp:ProfileIn):
    users=_users(); u=(inp.username or "").strip(); rec=users.get(u)
    if not rec: return {"ok":False,"error":"No such account."}
    rec.setdefault("profile",{}).update(inp.profile or {})
    users[u]=rec; _save(USERS_FILE,users); return {"ok":True,"username":u,"profile":rec["profile"]}
def _user_memory(username, mem):
    if username:
        rec=_users().get(username)
        if rec:
            dn=(rec.get("profile") or {}).get("display_name")
            if dn: m=dict(mem); m["user_name"]=dn; return m
    return mem
def _learn_habits(username, text):
    words=[w for w in re.findall(r"[a-z']{4,}", (text or "").lower()) if w not in ("that","this","with","what","when","then","them","they","your","have","will","just","like")]
    if not words: return
    if username and username in _users():
        users=_users(); hab=users[username].setdefault("habits",{})
        for w in words: hab[w]=hab.get(w,0)+1
        users[username]["habits"]=dict(sorted(hab.items(), key=lambda kv:-kv[1])[:30]); _save(USERS_FILE,users)
    else:
        mem=load_mem(); hab=mem.setdefault("habits",{})
        for w in words: hab[w]=hab.get(w,0)+1
        mem["habits"]=dict(sorted(hab.items(), key=lambda kv:-kv[1])[:30]); save_mem(mem)

# ---------- Lucius API keys (gate /v1 once any key exists) ----------
def _apikeys(): return _load(APIKEYS_FILE,[])
class ApiKeyIn(BaseModel):
    label:Optional[str]="app key"
@app.post("/api/apikeys")
def apikey_issue(inp:ApiKeyIn):
    key="luc_"+_tok.token_urlsafe(24); keys=_apikeys()
    rec={"id":(max([k["id"] for k in keys],default=0)+1),"label":(inp.label or "app key")[:40],"prefix":key[:11],"hash":_hashlib.sha256(key.encode()).hexdigest(),"created":_dt.datetime.now().isoformat(timespec="seconds"),"usage":0,"revoked":False}
    keys.append(rec); _save(APIKEYS_FILE,keys)
    return {"ok":True,"key":key,"id":rec["id"],"prefix":rec["prefix"],"note":"This full key is shown ONCE - copy it now. Only its hash is stored."}
@app.get("/api/apikeys")
def apikey_list():
    return {"keys":[{"id":k["id"],"label":k["label"],"prefix":k["prefix"],"created":k["created"],"usage":k.get("usage",0),"revoked":k.get("revoked",False)} for k in _apikeys()],
            "note":"Prefixes and usage only - full keys are never stored or shown again. While at least one active key exists, /v1/chat/completions requires it as a Bearer token."}
@app.delete("/api/apikeys/{kid}")
def apikey_revoke(kid:int):
    keys=_apikeys()
    for k in keys:
        if k["id"]==kid: k["revoked"]=True
    _save(APIKEYS_FILE,keys); return {"ok":True,"keys":[{"id":k["id"],"prefix":k["prefix"],"revoked":k.get("revoked",False)} for k in keys]}
def _apikey_gate(request):
    active=[k for k in _apikeys() if not k.get("revoked")]
    if not active: return None
    if request is None: return _JSONResponse({"error":"An API key is required - this Lucius has issued keys. Send yours as 'Authorization: Bearer <key>'."}, status_code=401)
    auth=request.headers.get("authorization","")
    token=auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if token:
        h=_hashlib.sha256(token.encode()).hexdigest()
        keys=_apikeys()
        for k in keys:
            if not k.get("revoked") and _hmac.compare_digest(h, k["hash"]):
                k["usage"]=k.get("usage",0)+1; _save(APIKEYS_FILE,keys); return None
    return _JSONResponse({"error":"Invalid or missing API key. Send 'Authorization: Bearer <key>' with a key issued in the Developer Panel."}, status_code=401)

# ---------- connectors: SMS (Twilio-style) + Facebook Messenger ----------
def _conn():
    d={"sms":{"enabled":False,"account_sid":"","auth_token":"","number":""},
       "messenger":{"enabled":False,"page_token":"","app_secret":"","verify_token":""},
       "log":{"sms":[],"messenger":[]}}
    try:
        saved=_load(CONN_FILE,{})
        if isinstance(saved,dict):
            for ch in ("sms","messenger"):
                if isinstance(saved.get(ch),dict): d[ch].update(saved[ch])
            if isinstance(saved.get("log"),dict):
                for ch in ("sms","messenger"): d["log"][ch]=saved["log"].get(ch,[])
    except Exception: pass
    return d
def _conn_public(d):
    out={}
    for ch,fields in (("sms",["account_sid","auth_token","number"]),("messenger",["page_token","app_secret","verify_token"])):
        out[ch]={"enabled":bool(d[ch].get("enabled")),"configured":all(d[ch].get(f) for f in fields),
                 "fields_set":{f:bool(d[ch].get(f)) for f in fields},
                 "webhook":f"/api/connectors/{ch}/webhook"}
    out["note"]="Settings are stored on the server; secret values are never returned by the API. Real sending needs your own Twilio / Meta credentials - until then use the simulator."
    return out
@app.get("/api/connectors/status")
def conn_status(): return _conn_public(_conn())
class ConnConfigIn(BaseModel):
    sms:Optional[Dict]=None; messenger:Optional[Dict]=None
@app.post("/api/connectors/config")
def conn_config(inp:ConnConfigIn):
    d=_conn()
    for ch,payload in (("sms",inp.sms),("messenger",inp.messenger)):
        if payload:
            for k,v in payload.items():
                if k in d[ch] and k!="enabled" and isinstance(v,str): d[ch][k]=v.strip()
    _save(CONN_FILE,d); return _conn_public(d)
class ConnToggleIn(BaseModel):
    channel:str; enabled:bool
@app.post("/api/connectors/toggle")
def conn_toggle(inp:ConnToggleIn):
    if inp.channel not in ("sms","messenger"): return {"ok":False,"error":"channel must be 'sms' or 'messenger'"}
    d=_conn(); d[inp.channel]["enabled"]=bool(inp.enabled); _save(CONN_FILE,d); return _conn_public(d)
async def _connector_reply(channel, sender, text, simulated=False):
    d=_conn()
    if not _features().get("connectors_enabled", True):
        reply="Lucius's connectors are switched off in the Developer Panel right now."
        engine="disabled"
    elif not d[channel].get("enabled"):
        reply=f"Lucius's {channel} connector is switched off - enable it in Connectors. (Your message was still logged.)"
        engine="connector off"
    else:
        reply, engine = await _route_chat(text, "lucius", "English", load_mem(), True, None, None)
    d=_conn(); d["log"][channel].append({"ts":time.time(),"from":sender,"text":text,"reply":reply,"engine":engine,"simulated":simulated})
    d["log"][channel]=d["log"][channel][-50:]; _save(CONN_FILE,d)
    return reply, engine
@app.post("/api/connectors/sms/webhook")
async def sms_webhook(request:Request):
    try: form=await request.form()
    except Exception: form={}
    frm=form.get("From","unknown"); body=form.get("Body","")
    reply,_e=await _connector_reply("sms", str(frm), str(body))
    twiml='<?xml version="1.0" encoding="UTF-8"?><Response><Message>'+_xml.escape(reply[:1500])+'</Message></Response>'
    return _Response(content=twiml, media_type="text/xml")
@app.get("/api/connectors/messenger/webhook")
def messenger_verify(request:Request):
    d=_conn(); qp=request.query_params; stored=d["messenger"].get("verify_token","")
    if qp.get("hub.mode")=="subscribe" and stored and qp.get("hub.verify_token")==stored:
        return _PlainTextResponse(qp.get("hub.challenge",""))
    return _JSONResponse({"error":"Verification failed - the verify token does not match the one stored in Connectors."}, status_code=403)
@app.post("/api/connectors/messenger/webhook")
async def messenger_webhook(request:Request):
    try: payload=await request.json()
    except Exception: payload={}
    replies=[]
    for entry in (payload.get("entry") or []):
        for ev in (entry.get("messaging") or []):
            msg=ev.get("message") or {}
            if msg.get("text"):
                sender=((ev.get("sender") or {}).get("id")) or "unknown"
                reply,_e=await _connector_reply("messenger", str(sender), str(msg["text"]))
                replies.append({"recipient":sender,"text":reply,"note":"Reply composed and logged. Actual delivery to Messenger needs a connected Meta Page token - Lucius does not send it anywhere without one."})
    return {"ok":True,"replies":replies}
class SimulateIn(BaseModel):
    channel:str; text:str; sender:Optional[str]="simulator"
@app.post("/api/connectors/simulate")
async def conn_simulate(inp:SimulateIn):
    if inp.channel not in ("sms","messenger"): return {"ok":False,"error":"channel must be 'sms' or 'messenger'"}
    reply,engine=await _connector_reply(inp.channel, inp.sender or "simulator", inp.text, simulated=True)
    return {"ok":True,"channel":inp.channel,"reply":reply,"engine":engine,"note":"Simulated through the exact webhook path - nothing was sent to any phone or Messenger account."}
@app.get("/api/connectors/log")
def conn_log():
    d=_conn()
    return {"sms":list(reversed(d["log"]["sms"]))[-50:],"messenger":list(reversed(d["log"]["messenger"]))[-50:]}

# ---------- saved knowledge (.txt/.md/.pdf only) ----------
def _know_index(): return _load(KNOW_INDEX_FILE,[])
def _know_text(item):
    try: return (KNOW_DIR/item["text_file"]).read_text(errors="ignore")
    except Exception: return ""
def knowledge_snippets(query, limit=2):
    words={w for w in re.findall(r"[a-z0-9]{3,}", (query or "").lower())}
    if not words: return []
    scored=[]
    for item in _know_index():
        text=_know_text(item)
        if not text: continue
        for para in re.split(r"\n\s*\n|\n", text):
            p=para.strip()
            if len(p)<25: continue
            score=len(words & set(re.findall(r"[a-z0-9]{3,}", p.lower())))
            if score: scored.append((score, f"[{item['name']}] "+p[:400]))
    scored.sort(key=lambda x:-x[0])
    return [t for _s,t in scored[:limit]]
@app.post("/api/knowledge/upload")
async def knowledge_upload(file: UploadFile = File(...)):
    name=(file.filename or "upload").strip()
    ext=Path(name).suffix.lower()
    if ext not in (".txt",".md",".pdf"):
        return _JSONResponse({"ok":False,"error":f"Only .txt, .md and .pdf files are accepted - '{ext or 'no extension'}' was rejected. Executables and code files are never stored as knowledge."}, status_code=400)
    data=await file.read()
    if len(data)>10_000_000: return _JSONResponse({"ok":False,"error":"File too large (10 MB limit)."}, status_code=400)
    safe=re.sub(r"[^A-Za-z0-9._-]+","_", name)[:80] or "upload"
    stamp=str(int(time.time()))
    (KNOW_DIR/(stamp+"_"+safe)).write_bytes(data)
    text=""; note=""
    if ext in (".txt",".md"):
        text=data.decode("utf-8", errors="ignore")
    else:
        try:
            import io as _io2
            from pypdf import PdfReader as _PdfReader
            reader=_PdfReader(_io2.BytesIO(data))
            text="\n".join((pg.extract_text() or "") for pg in reader.pages)
        except ImportError:
            note="PDF stored, but text extraction is unavailable: pypdf is not installed on this server (pip install pypdf). Lucius will not pretend to have read it."
        except Exception as e:
            note=f"PDF stored, but its text could not be extracted ({type(e).__name__}). Lucius will not pretend to have read it."
    text_file=stamp+"_"+safe+".extracted.txt"
    (KNOW_DIR/text_file).write_text(text)
    idx=_know_index()
    item={"id":(max([x["id"] for x in idx],default=0)+1),"name":safe,"stored":stamp+"_"+safe,"text_file":text_file,"size":len(data),"text_chars":len(text),"note":note,"uploaded":_dt.datetime.now().isoformat(timespec="seconds")}
    idx.append(item); _save(KNOW_INDEX_FILE,idx)
    return {"ok":True,"item":{k:item[k] for k in ("id","name","size","text_chars","note","uploaded")}}
@app.get("/api/knowledge")
def knowledge_list():
    return {"items":[{k:x[k] for k in ("id","name","size","text_chars","note","uploaded")} for x in _know_index()],
            "note":"Saved knowledge: non-executable files only (.txt/.md/.pdf). Lucius answers from these when the internet is off, and cites the file name."}
@app.delete("/api/knowledge/{kid}")
def knowledge_delete(kid:int):
    idx=_know_index(); keep=[]
    for x in idx:
        if x["id"]==kid:
            for f in (x.get("stored"), x.get("text_file")):
                try: (KNOW_DIR/f).unlink()
                except Exception: pass
        else: keep.append(x)
    _save(KNOW_INDEX_FILE,keep); return {"ok":True,"items":keep}
