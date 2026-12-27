import asyncio, logging, os, re, tempfile, time, uuid
from pathlib import Path
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K, InputFile
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from profiles import DEFAULTS, validate
from encoder import convert, probe
from storage import Store

logging.basicConfig(level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO))
store = None
batches, active, editing = {}, {}, {}
lock = asyncio.Semaphore(1)
DEBOUNCE = 2.5
MODES = ("abr","vbr","cbr")


def build_application():
    """Use the self-hosted Local Bot API for both API calls and file transfers."""
    base = os.getenv("TELEGRAM_BOT_API_BASE_URL", "http://127.0.0.1:8081").rstrip("/")
    return (
        Application.builder()
        .token(os.environ["TELEGRAM_BOT_TOKEN"])
        .base_url(f"{base}/bot")
        .base_file_url(f"{base}/file/bot")
        .local_mode(True)
        .build()
    )


def keyboard(rows): return K([[B(label, callback_data=data) for label,data in row] for row in rows])
def key(u): return (u.effective_chat.id,u.effective_user.id)
def allowed(k):
    ids = {int(x) for x in os.getenv("ALLOWED_USER_IDS","").split(",") if x.strip().isdigit()}
    return not ids or k[1] in ids
def mode(k): return store.get(["mode",*k],"abr")
def values(k,m): return store.get(["levels",*k,m],DEFAULTS[m])
def menu(k,token,cut=False):
    m=mode(k); vals=values(k,m)
    rows=[[(str(v),f"pick:{token}:{m}:{v}") for v in vals[i:i+3]] for i in range(0,len(vals),3)]
    rows.append([("🎙 Opus",f"pick:{token}:opus:0"),("🎵 M4A",f"pick:{token}:m4a:0")])
    if not cut: rows.append([("✂️ Duration",f"duration:{token}")])
    rows.append([("❌ Cancel",f"cancel:{token}")])
    return keyboard(rows)
async def show(k,ctx,token):
    await asyncio.sleep(DEBOUNCE)
    b=batches.get(k)
    if not b or b["token"]!=token or b.get("shown") or time.monotonic()-b["last"]<DEBOUNCE: return
    b["shown"]=True
    files=b["files"]
    await ctx.bot.send_message(k[0],f"{len(files)} files | {sum(f['size'] for f in files)/1048576:.2f} MB | {mode(k).upper()} — choose level",reply_markup=menu(k,token))
async def receive(u,ctx):
    k=key(u); msg=u.effective_message
    if not allowed(k): return
    f=msg.document or msg.audio or msg.video or msg.voice or msg.video_note
    if not f: return
    if k not in batches or batches[k].get("shown"):
        batches[k]={"files":[],"token":uuid.uuid4().hex[:12]}
    name=getattr(f,"file_name",None) or f"media_{msg.message_id}"
    name=Path(name.replace("\\","/")).name
    item=dict(id=f.file_id,name=name,size=f.file_size or 0,caption=msg.caption,source=msg.message_id)
    b=batches[k]; b["files"].append(item); b["last"]=time.monotonic()
    ctx.application.create_task(show(k,ctx,b["token"]))
async def process(k,ctx,files,m,v,cut=None):
    results=[]
    async with lock:
        with tempfile.TemporaryDirectory() as td:
            for i,f in enumerate(files):
                try:
                    src=Path(td)/("input_"+str(i)+Path(f["name"]).suffix)
                    ext={"opus":".opus","m4a":".m4a"}.get(m,".mp3")
                    name=Path(f["name"]).stem+ext
                    dest=Path(td)/("output_"+str(i)+ext)
                    obj=await ctx.bot.get_file(f["id"])
                    await obj.download_to_drive(src)
                    a,b=await convert(src,dest,m,v,*(cut or (None,None)))
                    with dest.open("rb") as stream:
                        doc=InputFile(stream,filename=name); doc.mimetype="application/octet-stream"
                        sent=await ctx.bot.send_document(k[0],doc,caption=f["caption"])
                    store.put(["original",*k,sent.message_id],f)
                    await ctx.bot.send_message(k[0],f"/again {sent.message_id}")
                    results.append(f"OK {f['name']} | {f['size']/1048576:.2f} MB | {a:.2f}s → {name} | {dest.stat().st_size/1048576:.2f} MB | {b:.2f}s")
                except Exception as e:
                    logging.exception("conversion failed")
                    results.append(f"FAIL {f['name']}: {str(e)[:160]}")
    for i in range(0,len(results),5):
        await ctx.bot.send_message(k[0],"\n".join(results[i:i+5]))
    await ctx.bot.send_message(k[0],f"Success {sum(x.startswith('OK ') for x in results)}/{len(results)}")
async def again(u,ctx):
    k=key(u)
    if not allowed(k): return
    mid=ctx.args[0] if ctx.args else (str(u.effective_message.reply_to_message.message_id) if u.effective_message.reply_to_message else "")
    if not mid.isdigit(): return await u.effective_message.reply_text("Use /again <output message ID>.")
    f=store.get(["original",*k,int(mid)])
    if not f: return await u.effective_message.reply_text("Source unavailable; resend original.")
    b={"files":[f],"last":time.monotonic(),"token":uuid.uuid4().hex[:12]}
    batches[k]=b
    await ctx.bot.send_document(k[0],f["id"],caption=f["caption"])
    ctx.application.create_task(show(k,ctx,b["token"]))
def options_keyboard(k):
    return keyboard([[("Mode: "+mode(k).upper(),"modes")],[("Levels Editor","edit")],[("Help","help"),("❌ Close","close")]])
async def options(u,ctx):
    k=key(u)
    if allowed(k): await u.effective_message.reply_text("AnyMP3 Options",reply_markup=options_keyboard(k))
def parse_time(s):
    parts=s.split(":")
    if len(parts)>3 or not all(re.fullmatch(r"\d+(?:\.\d+)?",p) for p in parts): raise ValueError()
    n=0
    for p in parts: n=n*60+float(p)
    return n
async def cb(u,ctx):
    q=u.callback_query; k=key(u)
    if not allowed(k): return await q.answer("Access denied",show_alert=True)
    await q.answer(); d=q.data
    if d=="close":
        editing.pop(k,None)
        return await q.delete_message()
    if d=="back":
        editing.pop(k,None)
        return await q.edit_message_text("AnyMP3 Options",reply_markup=options_keyboard(k))
    if d=="help": return await q.edit_message_text("Send files, wait for the batch menu, then choose a format. /again <output ID> reuses the source. Duration accepts start-end (seconds or HH:MM:SS).",reply_markup=keyboard([[("⬅ Back","back")]]))
    if d=="modes": return await q.edit_message_text("Encoding mode",reply_markup=keyboard([[(( "✓ " if mode(k)==m else "")+m.upper(),"mode:"+m) for m in MODES],[("⬅ Back","back")]]))
    if d.startswith("mode:"):
        store.put(["mode",*k],d.split(":")[1])
        return await q.edit_message_text("Mode saved.",reply_markup=options_keyboard(k))
    if d=="edit":
        m=mode(k); vals=values(k,m)
        return await q.edit_message_text("Choose level to edit",reply_markup=keyboard([[(str(v),f"edit:{m}:{i}") for i,v in enumerate(vals) if i//3==j] for j in range((len(vals)+2)//3)]+[[("⬅ Back","back")]]))
    if d.startswith("edit:"):
        _,m,i=d.split(":"); editing[k]=("level",m,int(i))
        return await q.edit_message_text("Send the new numeric value.",reply_markup=keyboard([[("❌ Cancel","back")]]))
    parts=d.split(":")
    if len(parts)<2: return
    b=batches.get(k)
    if not b or b["token"]!=parts[1]: return await q.edit_message_text("Batch expired.")
    if parts[0]=="cancel":
        batches.pop(k,None); return await q.delete_message()
    if parts[0]=="duration":
        editing[k]=("duration",b["token"])
        return await q.edit_message_text("Send start-end (seconds or HH:MM:SS), e.g. 10-45.")
    if parts[0]=="pick":
        _,token,m,v=parts
        cut=b.get("cut"); batches.pop(k,None)
        await q.edit_message_text("Processing…")
        ctx.application.create_task(process(k,ctx,b["files"],m,int(v),cut))
async def text(u,ctx):
    k=key(u)
    if not allowed(k) or k not in editing: return
    e=editing[k]; s=u.effective_message.text.strip()
    try:
        if e[0]=="level":
            _,m,i=e; n=validate(m,s); vals=list(values(k,m)); vals[i]=n
            store.put(["levels",*k,m],vals); editing.pop(k)
            return await u.effective_message.reply_text("Level updated.",reply_markup=options_keyboard(k))
        _,token=e; b=batches.get(k)
        if not b or b["token"]!=token: editing.pop(k); return await u.effective_message.reply_text("Batch expired.")
        a,z=map(parse_time,s.split("-"))
        if a>=z: raise ValueError()
        b["cut"]=(a,z); editing.pop(k)
        await u.effective_message.reply_text("Choose format for selected duration.",reply_markup=menu(k,token,True))
    except (ValueError,TypeError,IndexError):
        await u.effective_message.reply_text("Invalid value. Try again.")
async def start(u,ctx):
    if allowed(key(u)): await u.effective_message.reply_text("Send audio or video files. /options — settings")
def main():
    global store
    store=Store()
    app=build_application()
    for cmd,fn in [("start",start),("options",options),("again",again)]: app.add_handler(CommandHandler(cmd,fn))
    app.add_handler(CallbackQueryHandler(cb))
    app.add_handler(MessageHandler(filters.Document.ALL|filters.AUDIO|filters.VIDEO|filters.VOICE|filters.VIDEO_NOTE,receive))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text))
    app.run_polling()
if __name__=="__main__": main()
