import html
import logging
import os
import smtplib
from email.message import EmailMessage

from business_logic.exceptions import BusinessRuleError

logger = logging.getLogger("battlehub.mailer")


def is_smtp_configured() -> bool:
    return bool((os.getenv("SMTP_HOST") or "").strip())


def _build_otp_html(username: str, code: str, expire_minutes: int) -> str:
    safe_user = html.escape(username)
    safe_code = html.escape(code)
    return f"""\
<!doctype html>
<html lang="id">
  <body style="margin:0;padding:24px;background-color:#0B0D14;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#F4F6F8;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:480px;margin:0 auto;background-color:#12151C;border:1px solid rgba(255,255,255,0.12);border-radius:16px;overflow:hidden;">
      <tr>
        <td style="padding:28px 28px 20px 28px;border-bottom:1px solid rgba(255,255,255,0.08);">
          <div style="font-size:18px;font-weight:700;letter-spacing:-0.02em;color:#FFFFFF;">BattleHub</div>
          <div style="margin-top:4px;font-size:12px;color:#9A9FA8;">Verifikasi Alamat Email</div>
        </td>
      </tr>
      <tr>
        <td style="padding:24px 28px;">
          <p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:#CBD2DC;">
            Halo <strong style="color:#FFFFFF;">{safe_user}</strong>,
          </p>
          <p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:#9A9FA8;">
            Gunakan kode OTP berikut untuk memverifikasi alamat email akun BattleHub kamu:
          </p>
          <div style="margin:0 0 20px 0;padding:16px;text-align:center;background-color:#0B0D14;border:1px solid rgba(165,180,252,0.35);border-radius:12px;">
            <span style="font-family:'JetBrains Mono',Consolas,monospace;font-size:28px;font-weight:700;letter-spacing:0.25em;color:#FFFFFF;">{safe_code}</span>
          </div>
          <p style="margin:0 0 8px 0;font-size:12px;line-height:1.6;color:#9A9FA8;">
            Kode ini berlaku selama <strong style="color:#F4F6F8;">{expire_minutes} menit</strong>.
          </p>
          <p style="margin:0;font-size:12px;line-height:1.6;color:#636A75;">
            Jika kamu tidak merasa meminta kode ini, abaikan email ini dan jangan bagikan kode kepada siapa pun.
          </p>
        </td>
      </tr>
    </table>
  </body>
</html>
"""


def send_otp_email(
    to_email: str,
    username: str,
    code: str,
    expire_minutes: int = 15,
) -> None:
    smtp_host = (os.getenv("SMTP_HOST") or "").strip()
    if not smtp_host:
        raise BusinessRuleError("Konfigurasi SMTP belum diisi di .env")

    smtp_port = int((os.getenv("SMTP_PORT") or "587").strip())
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    # Gmail App Password sering disalin dengan spasi (xxxx xxxx xxxx xxxx)
    smtp_pass = (os.getenv("SMTP_PASSWORD") or "").replace(" ", "").strip()
    default_from = f"BattleHub <{smtp_user}>" if smtp_user else "noreply@battlehub.local"
    smtp_from = (os.getenv("SMTP_FROM") or default_from).strip()
    use_ssl = smtp_port == 465 or os.getenv("SMTP_USE_SSL", "false").lower() in (
        "1",
        "true",
        "yes",
    )

    msg = EmailMessage()
    msg["Subject"] = f"Kode Verifikasi Email BattleHub: {code}"
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(
        f"Halo {username},\n\n"
        f"Kode verifikasi email BattleHub kamu adalah: {code}\n"
        f"Kode ini berlaku selama {expire_minutes} menit.\n\n"
        f"Jika kamu tidak merasa meminta kode ini, abaikan email ini.\n"
    )
    msg.add_alternative(_build_otp_html(username, code, expire_minutes), subtype="html")

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                if smtp_user:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                if smtp_user:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        logger.exception("SMTP authentication gagal saat mengirim OTP ke %s", to_email)
        raise BusinessRuleError(
            "Gagal login ke server email (SMTP). Pastikan SMTP_USER dan Gmail App Password 16 karakter sudah benar."
        ) from exc
    except Exception as exc:
        logger.exception("Gagal mengirim email OTP ke %s", to_email)
        raise BusinessRuleError(
            "Gagal mengirim email verifikasi. Periksa koneksi internet dan konfigurasi SMTP di .env."
        ) from exc
