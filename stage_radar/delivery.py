"""投递通道：飞书 webhook（单向）+ 邮件 SMTP（SKILL.md §13）。"""
import requests
import smtplib
from email.mime.text import MIMEText


def feishu(webhook: str, text: str) -> None:
    resp = requests.post(webhook, json={"msg_type": "text", "content": {"text": text}}, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    code = data.get("code", data.get("StatusCode", 0))
    if code not in (0, 200):
        raise RuntimeError(f"飞书返回异常：{data}")


def email(config, text: str, subject: str) -> None:
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = config.email_user
    msg["To"] = config.email_to or config.email_user
    if config.email_smtp_port == 465:
        smtp_cls = smtplib.SMTP_SSL
    else:
        smtp_cls = smtplib.SMTP
    with smtp_cls(config.email_smtp_host, config.email_smtp_port) as s:
        s.login(config.email_user, config.email_auth)
        # **必须检查 `send_message` 的返回值**：收件人被拒时它**返回字典而不抛异常**。
        # 只写 `s.send_message(msg)` 就把"部分/全部被拒"当成了成功——
        # 那正是"没发出去却被记为已推送"（SKILL §13.1：推送必须检验成功）。
        refused = s.send_message(msg)
        if refused:
            raise RuntimeError("邮件有收件人被拒：%s" % (list(refused.keys()),))


def local_file(path, text: str) -> str:
    """**本地通道**：把成品写到本机文件，不外发任何东西（SKILL §13.1 规则 2 的第三种通道）。

    为什么必须有：它是"具体课题绝对不外传"的落地方式——
    不想把课题信息交给任何第三方服务的用户，必须有这条可用路径。
    原来的实现只有飞书与邮件，这类用户**一个通道都配不出来**，
    于是 §14.8 的"一个通道都没配 → 不推进游标"会让他的课题**永远推不动**。
    返回写出的路径。
    """
    from pathlib import Path
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return str(p)
