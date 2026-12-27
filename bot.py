import asyncio, os, logging, tempfile, time
from pathlib import Path
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K, Update
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from profiles import DEFAULTS, DEFAULT_LEVEL, validate
from encoder import convert

logging.basicConfig(level=logging.INFO)
MODE = os.getenv("DEFAULT_MODE","abr")
batches, jobs, originals, levels, editing = {}, {}, {}, {}, {}
lock = asyncio.Semaphore(1)
DEBOUNCE = 2.5
def keyboard(rows): return K([[B(label, callback_data=data) for label,data in row] for row in rows])
def key(u): return (u.effective_chat.id,u.effective_user.id)
def mode(k): return levels.get((k,"mode"),MODE)
def values(k,m): return levels.get((k,m),DEFAULTS[m])
def menu(k):
    m=mode(k)
    rows=[[(str(v),f"pick:{m}:{v}") for v in values(k,m)[i:i+3]] for i in range(0,len(values(k,m)),3)]
    rows += [[("✂️ Duration","duration"),("🎙 Opus","pick:opus:0"),("🎵 m4a","pick:m4a:0")],[("❌ Cancel","cancel")]]
    return keyboard(rows)
async def show(k,ctx):
    await asyncio.sleep(DEBOUNCE)
    batch=batches.get(k)
    if not batch or time.monotonic()-batch["last"] < DEBOUNCE: return
    if batch.get("shown"): return
    batch["shown"]=True
    files=batch["files"]
    await ctx.bot.send_message(k[0],f"{len(files)} files | {sum(f['size'] for f in files)/1048576:.2f} MB | {mode(k).upper()} — choose level",reply_markup=menu(k))
async def receive(u,ctx):
    k=key(u); msg=u.effective_message
    f=msg.document or msg.audio or msg.video or msg.voice or msg.video_note
    if not f: return
    if k not in batches or batches[k].get("shown"): batches[k]={"files":[]}
    name=getattr(f,"file_name",None) or f"media_{msg.message_id}"
    item=dict(id=f.file_id,name=name,size=f.file_size or 0,caption=msg.caption,source=msg.message_id)
    batches[k]["files"].append(item); batches[k]["last"]=time.monotonic()
    ctx.application.create_task(show(k,ctx))
async def process(k,ctx,files,m,v):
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
                    a,b=await convert(src,dest,m,v)
                    with dest.open("rb") as stream:
                        sent=await ctx.bot.send_document(k[0],stream,filename=name,caption=f["caption"])
                    originals[(k,sent.message_id)]=f
                    await ctx.bot.send_message(k[0],f"/again {sent.message_id}")
                    results.append(f"OK {f['name']} | {f['size']/1048576:.2f} MB | {a:.2f}s → {name} | {dest.stat().st_size/1048576:.2f} MB | {b:.2f}s")
                except Exception as e:
                    logging.exception("conversion failed")
                    results.append(f"FAIL {f['name']}: {str(e)[:160]}")
    for i in range(0,len(results),10):
        await ctx.bot.send_message(k[0],"\n".join(results[i:i+10]))
    await ctx.bot.send_message(k[0],f"Success {sum(x.startswith('OK ') for x in results)}/{len(results)}")
async def again(u,ctx):
    k=key(u)
    if not ctx.args or not ctx.args[0].isdigit(): return
    f=originals.get((k,int(ctx.args[0])))
    if not f: return await u.effective_message.reply_text("Source unavailable; resend original.")
    batches[k]={"files":[f],"last":time.monotonic()}
    await ctx.bot.send_document(k[0],f["id"],caption=f["caption"])
    ctx.application.create_task(show(k,ctx))
async def options(u,ctx):
    k=key(u)
    await u.effective_message.reply_text("Options",reply_markup=keyboard([[("Mode: "+mode(k).upper(),"modes"),("Levels editor","edit")],[("❌ Close","close")]]))
async def cb(u,ctx):
    q=u.callback_query; await q.answer(); k=key(u); d=q.data
    if d=="close": return await q.delete_message()
    if d=="modes":
        return await q.edit_message_text("Encoding mode",reply_markup=keyboard([[(m.upper(),"mode:"+m) for m in DEFAULTS],[("Close","close")]]))
    if d.startswith("mode:"):
        levels[(k,"mode")]=d.split(":")[1]
        return await q.edit_message_text("Mode saved.")
    if d=="edit":
        m=mode(k)
        return await q.edit_message_text("Choose level to edit",reply_markup=keyboard([[(str(v),f"edit:{m}:{v}") for v in values(k,m)[i:i+3]] for i in range(0,len(values(k,m)),3)]))
    if d.startswith("edit:"):
        _,m,v=d.split(":"); editing[k]=(m,int(v))
        return await q.edit_message_text("Send the new numeric value.")
    if d=="cancel":
        batches.pop(k,None); return await q.delete_message()
    if d.startswith("pick:"):
        _,m,v=d.split(":"); batch=batches.pop(k,None)
        if not batch: return await q.edit_message_text("Batch expired.")
        await q.edit_message_text("Processing…")
        ctx.application.create_task(process(k,ctx,batch["files"],m,int(v)))
    if d=="duration":
        await q.edit_message_text("Duration: choose a bitrate",reply_markup=menu(k))
async def text(u,ctx):
    k=key(u)
    if k not in editing: return
    m,old=editing[k]
    try: n=validate(m,u.effective_message.text.strip())
    except (ValueError,TypeError): return await u.effective_message.reply_text("Invalid value.")
    vals=list(values(k,m)); vals[vals.index(old)]=n; levels[(k,m)]=vals
    editing.pop(k); await u.effective_message.reply_text("Level updated.")
async def start(u,ctx):
    await u.effective_message.reply_text("Send audio or video files as documents or media. /options — settings")
def main():
    app=Application.builder().token(os.environ["TELEGRAM_BOT_TOKEN"]).build()
    app.add_handler(CommandHandler("start",start))
    app.add_handler(CommandHandler("options",options))
    app.add_handler(CommandHandler("again",again))
    app.add_handler(CallbackQueryHandler(cb))
    app.add_handler(MessageHandler(filters.Document.ALL|filters.AUDIO|filters.VIDEO|filters.VOICE|filters.VIDEO_NOTE,receive))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text))
    app.run_polling()
if __name__=="__main__": main()
