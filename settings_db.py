"""Private PostgreSQL settings store. API credentials are separate, mode-0600 files."""
import base64, getpass, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from llm_gateway import PROVIDERS

CONFIG=Path.home()/".config/framecraft"
SOCKET=Path(os.environ.get("FRAMECRAFT_DB_SOCKET",str(CONFIG/"pgsocket")))
PORT=os.environ.get("FRAMECRAFT_DB_PORT","55432")
DB=os.environ.get("FRAMECRAFT_DB_NAME","framecraft")
PROFILE="default"
FIELDS={"topic":4000,"content_purpose":4000,"target_audience":4000,"language":4000,"style":4000,"platform":4000,"tone":4000,"narration":100000,"tts_voice":300,"model":300}
class SettingsUnavailable(ValueError): pass

def sql(statement):
    psql=os.environ.get("FRAMECRAFT_PSQL") or shutil.which("psql") or "/opt/homebrew/opt/postgresql@17/bin/psql"
    env={k:v for k,v in os.environ.items() if not k.startswith("PG")}
    env.update(PGCONNECT_TIMEOUT="3",PGOPTIONS="-c statement_timeout=5000")
    try:
        r=subprocess.run([psql,"-X","-qAt","-w","-h",str(SOCKET),"-p",PORT,"-U",getpass.getuser(),"-d",DB,"-v","ON_ERROR_STOP=1"],input=statement,text=True,capture_output=True,timeout=10,env=env)
        if r.returncode: raise SettingsUnavailable("PostgreSQL settings store unavailable; check the local database service")
        return r.stdout.strip()
    except (OSError,subprocess.TimeoutExpired):
        raise SettingsUnavailable("PostgreSQL settings store unavailable; check the local database service") from None

def initialize():
    sql("""CREATE TABLE IF NOT EXISTS studio_settings (
      profile text PRIMARY KEY,
      config jsonb NOT NULL CHECK (jsonb_typeof(config)='object'),
      updated_at timestamptz NOT NULL DEFAULT now()
    );""")

def load():
    result=sql("SELECT json_build_object('settings',config,'updated_at',updated_at) FROM studio_settings WHERE profile='default';")
    return json.loads(result) if result else {"settings":{},"updated_at":None}

def validate_provider(provider,base):
    if provider not in PROVIDERS: raise ValueError("Unknown provider")
    default=PROVIDERS[provider][1]
    if not isinstance(base,str) or len(base)>1024:raise ValueError("Invalid API base URL")
    base=(base or default).rstrip("/")
    u=urlsplit(base)
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password or u.query or u.fragment:raise ValueError("Invalid API base URL")
    if provider not in ("compatible","ollama") and base!=default:raise ValueError("Official provider endpoint cannot be overridden")
    return base

def sanitize(raw):
    if not isinstance(raw,dict):raise ValueError("Expected settings object")
    provider=raw.get("provider")
    base=validate_provider(provider,raw.get("base",""))
    out={"provider":provider,"base":base}
    for k,limit in FIELDS.items():
        if k in raw:
            v=raw[k]
            if not isinstance(v,str) or len(v)>limit:raise ValueError("Invalid "+k)
            out[k]=v
    for k,values in {"fps":(24,25,30,60),"orientation":("vertical","landscape"),"engine":("auto","ltx","h3"),"workflow":("staged",),"routing_version":(2,)}.items():
        if k in raw:
            if type(raw[k]) is bool or raw[k] not in values:raise ValueError("Invalid "+k)
            out[k]=raw[k]
    if "duration_seconds" in raw:
        n=raw["duration_seconds"]
        if type(n) not in (int,float) or not 3<=n<=3600:raise ValueError("Invalid duration")
        out["duration_seconds"]=n
    if "auto_video" in raw:
        if type(raw["auto_video"]) is not bool:raise ValueError("Invalid auto_video")
        out["auto_video"]=raw["auto_video"]
    prefs={}
    raw_prefs=raw.get("provider_preferences",{})
    if not isinstance(raw_prefs,dict) or len(raw_prefs)>len(PROVIDERS):raise ValueError("Invalid provider preferences")
    for k,v in raw_prefs.items():
        if not isinstance(v,dict):raise ValueError("Invalid provider preferences")
        model=v.get("model","")
        if not isinstance(model,str) or len(model)>300:raise ValueError("Invalid model")
        prefs[k]={"base":validate_provider(k,v.get("base","")),"model":model}
    prefs[provider]={"base":base,"model":out.get("model","")}
    out["provider_preferences"]=prefs
    return out

def save(raw):
    clean=sanitize(raw)
    # Topic is owned by the independent autosave endpoint, not a stale settings form.
    latest=latest_topic()
    if latest["topic"] is not None:clean["topic"]=latest["topic"]
    # Base64 alphabet cannot introduce SQL syntax. JSON is decoded inside PostgreSQL.
    encoded=base64.b64encode(json.dumps(clean,ensure_ascii=False,allow_nan=False).encode()).decode()
    return json.loads(sql("INSERT INTO studio_settings(profile,config) VALUES ('default',convert_from(decode('"+encoded+"','base64'),'UTF8')::jsonb) ON CONFLICT(profile) DO UPDATE SET config=excluded.config,updated_at=now() RETURNING json_build_object('settings',config,'updated_at',updated_at);"))

def credential_path(provider):
    if provider not in PROVIDERS:raise ValueError("Unknown provider")
    return CONFIG/"credentials"/(provider+".json")

def save_credential(provider,base,key):
    base=validate_provider(provider,base)
    if not isinstance(key,str) or not key or len(key)>8192 or any(c in key for c in "\r\n\0"):raise ValueError("Invalid credential")
    path=credential_path(provider);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True);path.parent.chmod(0o700)
    fd,tmp=tempfile.mkstemp(prefix=".credential-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:json.dump({"base":base,"key":key},f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path);path.chmod(0o600)
    finally:Path(tmp).unlink(missing_ok=True)

def get_credential(provider,base):
    base=validate_provider(provider,base)
    path=credential_path(provider)
    try:
        if path.stat().st_mode & 0o077:return ""
        d=json.loads(path.read_text())
        return d["key"] if d.get("base")==base and isinstance(d.get("key"),str) else ""
    except (OSError,ValueError,KeyError):return ""

def has_credential(provider,base):
    return bool(get_credential(provider,base))

def encode_json(value):
    return "convert_from(decode('"+base64.b64encode(json.dumps(value,ensure_ascii=False,allow_nan=False).encode()).decode()+"','base64'),'UTF8')::jsonb"

def migrate_cinematic():
    sql("""CREATE TABLE IF NOT EXISTS studio_topic (
      profile text PRIMARY KEY, topic text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now()
    );
    INSERT INTO studio_topic(profile,topic)
    SELECT 'default',config->>'topic' FROM studio_settings WHERE profile='default' AND config ? 'topic'
    ON CONFLICT DO NOTHING;
    CREATE TABLE IF NOT EXISTS cinematic_prompt_history (
      production_id text NOT NULL, revision text NOT NULL, scene_id text NOT NULL,
      payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(production_id,revision,scene_id)
    );""")

def latest_topic():
    migrate_cinematic()
    row=sql("SELECT json_build_object('topic',topic,'updated_at',updated_at) FROM studio_topic WHERE profile='default';")
    return json.loads(row) if row else {"topic":None,"updated_at":None}

def save_topic(topic):
    if not isinstance(topic,str) or len(topic)>4000:raise ValueError("Topic must be text of at most 4000 characters")
    migrate_cinematic()
    val=encode_json(topic)
    return json.loads(sql("INSERT INTO studio_topic(profile,topic) VALUES ('default',("+val+")#>>'{}') ON CONFLICT(profile) DO UPDATE SET topic=excluded.topic,updated_at=now() RETURNING json_build_object('topic',topic,'updated_at',updated_at);"))

def persist_prompts(pid,revision,scenes,engine,bible):
    if not re.fullmatch(r"[a-f0-9]{32}",pid) or not re.fullmatch(r"[a-f0-9]{64}",revision):raise ValueError("Invalid prompt revision")
    migrate_cinematic()
    rows=[{"production_id":pid,"revision":revision,"scene_id":s["id"],"payload":{"engine":s.get("video_engine",engine),"scene":s,"continuity_bible":bible}} for s in scenes]
    sql("INSERT INTO cinematic_prompt_history(production_id,revision,scene_id,payload) SELECT production_id,revision,scene_id,payload FROM jsonb_to_recordset("+encode_json(rows)+") AS r(production_id text,revision text,scene_id text,payload jsonb) ON CONFLICT DO NOTHING;")

def prompt_history(pid):
    if not re.fullmatch(r"[a-f0-9]{32}",pid):raise ValueError("Invalid production ID")
    migrate_cinematic()
    return json.loads(sql("SELECT coalesce(json_agg(r ORDER BY created_at,scene_id),'[]'::json) FROM (SELECT revision,scene_id,payload,created_at FROM cinematic_prompt_history WHERE production_id='"+pid+"') r;"))
