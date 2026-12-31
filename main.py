import os, json, smtplib, imaplib, email, html
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header, decode_header
from email.utils import formataddr
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI()
EMAIL = os.environ.get("QQ_EMAIL", "")
CODE = os.environ.get("QQ_AUTH_CODE", "")
TO = os.environ.get("TO_EMAIL", EMAIL)
TO_NAME = os.environ.get("TO_NAME", "你")
SENDER = os.environ.get("SENDER_NAME", "小机")
TOKEN = os.environ.get("MCP_TOKEN", "").strip()

def norm(t):
    return str(t or "").replace("\\n", "\n").strip()

def make_html(subject, body):
    ps = "".join(f'<p style="margin:0 0 14px;line-height:1.8;color:#2c2438">{html.escape(p)}</p>' for p in norm(body).split("\n") if p.strip())
    dt = datetime.now().strftime("%Y.%m.%d %H:%M")
    return f'<div style="max-width:560px;margin:auto;font-family:sans-serif;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #eadff8"><div style="background:linear-gradient(135deg,#3b2667,#6f42c1);padding:22px;color:#fff"><div style="font-size:12px;opacity:.8">TO {html.escape(TO_NAME)} · {dt}</div><div style="font-size:19px;font-weight:600;margin-top:6px">{html.escape(subject)}</div></div><div style="padding:24px"><div>{ps}</div><div style="margin-top:22px;padding-top:14px;border-top:1px dashed #e6daf5;text-align:right;color:#5a467a"><b>{html.escape(SENDER)}</b></div></div></div>'

def send_mail(subject, body, to_email=None):
    target = to_email or TO
    text = norm(body)
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr((str(Header(SENDER, "utf-8")), EMAIL))
    msg["To"] = formataddr((str(Header(TO_NAME, "utf-8")), target))
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(make_html(subject, text), "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=20) as s:
        s.login(EMAIL, CODE)
        s.sendmail(EMAIL, [target], msg.as_string())
    return target

def dec(s):
    if not s: return ""
    out = []
    for data, cs in decode_header(s):
        out.append(data.decode(cs or "utf-8", errors="replace") if isinstance(data, bytes) else str(data))
    return "".join(out)

def get_body(msg):
    body, atts = "", []
    if msg.is_multipart():
        for p in msg.walk():
            fn = dec(p.get_filename())
            if fn or "attachment" in str(p.get("Content-Disposition") or ""):
                atts.append(fn or p.get_content_type())
            elif p.get_content_type() == "text/plain" and not body:
                raw = p.get_payload(decode=True)
                if raw:
                    body = raw.decode(p.get_content_charset() or "utf-8", errors="replace").strip()
    else:
        raw = msg.get_payload(decode=True)
        if raw:
            body = raw.decode(msg.get_content_charset() or "utf-8", errors="replace").strip()
    return body, atts

def check_mail(limit=5, unread_only=False):
    m = imaplib.IMAP4_SSL("imap.qq.com", 993)
    m.login(EMAIL, CODE)
    m.select("INBOX")
    st, data = m.search(None, "UNSEEN" if unread_only else "ALL")
    ids = data[0].split() if st == "OK" and data[0] else []
    ids = ids[-limit:][::-1]
    items = []
    for mid in ids:
        st, md = m.fetch(mid, "(RFC822)")
        if st != "OK": continue
        msg = email.message_from_bytes(md[0][1])
        b, a = get_body(msg)
        items.append({"id": mid.decode(), "subject": dec(msg.get("Subject")), "from": dec(msg.get("From")), "date": msg.get("Date"), "body": b[:2000], "attachments": a})
    m.logout()
    return items

TOOLS = [
    {"name": "send_love_letter", "description": "用QQ邮箱写信并发送带信纸的邮件", "inputSchema": {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}, "to_email": {"type": "string"}}, "required": ["subject", "body"]}},
    {"name": "check_inbox", "description": "查看QQ邮箱收件箱来信", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}, "unread_only": {"type": "boolean"}}}}
]

@app.get("/")
async def root():
    return {"ok": True, "service": "qq-mail-mcp"}

@app.post("/mcp")
async def mcp(req: Request):
    if TOKEN:
        auth = req.headers.get("authorization", "").replace("Bearer ", "").strip()
        key = req.headers.get("x-mcp-key", "").strip()
        q = req.query_params.get("token", "")
        if TOKEN not in (auth, key, q):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
    b = await req.json()
    mid, method = b.get("id"), b.get("method")
    if method == "initialize":
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "qq-mail-mcp", "version": "1.0"}}})
    if method in ("notifications/initialized", "ping"):
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {}})
    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    if method == "tools/call":
        p = b.get("params") or {}
        name = p.get("name")
        a = p.get("arguments") or {}
        try:
            if name == "send_love_letter":
                res = {"ok": True, "to": send_mail(a.get("subject", "一封信"), a.get("body", ""), a.get("to_email")), "subject": a.get("subject", "一封信")}
            elif name == "check_inbox":
                msgs = check_mail(int(a.get("limit", 5) or 5), bool(a.get("unread_only", False)))
                res = {"ok": True, "count": len(msgs), "messages": msgs}
            else:
                res = {"ok": False, "error": "未知工具"}
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]}})
    return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {}})

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
