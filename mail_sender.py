"""
mail_sender.py

Sends the per-import-batch email report to whoever is configured as the
viewer for that JSON process: an HTML table summarizing the batch
(process, date, client value, execution time) plus the screenshot taken
right after that batch's "OK" confirmation click, embedded inline.

Configuration lives in two places in the JSON:

  1. Global SMTP settings, top-level reserved key "smtp_config":

        "smtp_config": {
          "host": "smtp.yourcompany.com",
          "port": 587,
          "use_tls": true,
          "username": "automation@yourcompany.com",
          "password": "REPLACE_ME",
          "from_email": "automation@yourcompany.com"
        }

  2. Per-process mail settings, inside each process block's "mail" key
     (each process can notify a different viewer):

        "mail": {
          "to": "viewer_for_process_01@yourcompany.com",
          "cc": "",
          "subject": "Import Report - Process_01"
        }

If either `smtp_config` (global) or a given process's `mail` block is
missing/incomplete, sending is silently skipped and logged - mail stays
fully optional, per process.
"""

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage

from logger_config import setup_logger

logger = setup_logger()


def send_batch_report_email(smtp_config, mail_config, table_rows, screenshot_path=None,
                             default_subject="Import Batch Report"):
    """
    table_rows: list of (label, value) tuples rendered as an HTML table, e.g.
        [("Process", "Process_01"),
         ("Date", "22Jun2026"),
         ("Client Value", "Client Master (CLN_MSTR_*.csv)"),
         ("Execution Time", "14:32:05")]
    """
    if not smtp_config:
        logger.info("No 'smtp_config' defined at the top level of the JSON; skipping email send.")
        return
    if not mail_config or not mail_config.get("to"):
        logger.info("No 'mail' block (or no 'to' address) defined for this process; skipping email send.")
        return

    subject = mail_config.get("subject") or default_subject
    to_addr = mail_config["to"]
    cc_addr = mail_config.get("cc", "")
    from_addr = smtp_config.get("from_email") or smtp_config.get("username")

    msg = MIMEMultipart("related")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    if cc_addr:
        msg["Cc"] = cc_addr

    rows_html = "".join(
        f"<tr>"
        f"<td style='padding:6px 12px;border:1px solid #ccc;font-weight:bold;background:#f5f5f5;'>{label}</td>"
        f"<td style='padding:6px 12px;border:1px solid #ccc;'>{value}</td>"
        f"</tr>"
        for label, value in table_rows
    )

    screenshot_html = ""
    if screenshot_path and os.path.exists(screenshot_path):
        screenshot_html = (
            "<p><b>Screenshot at confirmation:</b></p>"
            "<img src='cid:batch_screenshot' style='max-width:800px;border:1px solid #ccc;'/>"
        )

    html_body = f"""
    <html>
      <body style="font-family:Arial, sans-serif;">
        <p>The following import batch has completed:</p>
        <table style="border-collapse:collapse;">
          {rows_html}
        </table>
        {screenshot_html}
      </body>
    </html>
    """

    msg.attach(MIMEText(html_body, "html"))

    if screenshot_path and os.path.exists(screenshot_path):
        with open(screenshot_path, "rb") as f:
            img = MIMEImage(f.read())
        img.add_header("Content-ID", "<batch_screenshot>")
        img.add_header("Content-Disposition", "inline", filename=os.path.basename(screenshot_path))
        msg.attach(img)

    recipients = [to_addr] + ([cc_addr] if cc_addr else [])

    try:
        with smtplib.SMTP(smtp_config["host"], smtp_config.get("port", 587), timeout=30) as server:
            if smtp_config.get("use_tls", True):
                server.starttls()
            if smtp_config.get("username"):
                server.login(smtp_config["username"], smtp_config.get("password", ""))
            server.sendmail(from_addr, recipients, msg.as_string())
        logger.info(f"Batch report email sent to '{to_addr}'" + (f", cc '{cc_addr}'" if cc_addr else ""))
    except Exception as e:
        logger.error(f"Failed to send batch report email: {e}", exc_info=True)