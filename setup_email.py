"""
One-time email setup for JARVIS.  Run:  python setup_email.py

Gmail: turn on 2-Step Verification, then create an App Password at
https://myaccount.google.com/apppasswords and paste the 16 letters here.
The password is stored only in config/api_keys.json (git-ignored).
"""
import getpass
import imaplib
import sys

from memory.config_manager import get_plugin_config, save_plugin_config


def main() -> int:
    cur = get_plugin_config("email") or {}
    print("=== JARVIS email setup ===\n")
    addr = input(f"Email address [{cur.get('address', '')}]: ").strip() or cur.get("address", "")
    if not addr:
        print("No address given — nothing saved.")
        return 1
    gmail = addr.lower().endswith(("@gmail.com", "@googlemail.com"))
    if gmail:
        print("\nGmail needs an App Password (not your normal password):")
        print("  https://myaccount.google.com/apppasswords\n")
        imap_host, smtp_host, smtp_port = "imap.gmail.com", "smtp.gmail.com", 465
    else:
        imap_host = input("IMAP host (e.g. outlook.office365.com): ").strip()
        smtp_host = input("SMTP host (e.g. smtp.office365.com): ").strip()
        smtp_port = int(input("SMTP port [465 or 587]: ").strip() or "465")
    pw = getpass.getpass("App password (hidden): ").replace(" ", "").strip()
    if not pw:
        print("No password given — nothing saved.")
        return 1

    print("\nChecking the login...")
    try:
        m = imaplib.IMAP4_SSL(imap_host, timeout=20)
        m.login(addr, pw)
        m.logout()
    except Exception as e:
        print(f"Login failed: {e}\nNothing saved. Check the address and App Password.")
        input("\nPress Enter to close.")
        return 1

    save_plugin_config("email", {"address": addr, "app_password": pw,
                                 "imap_host": imap_host, "smtp_host": smtp_host,
                                 "smtp_port": smtp_port})
    print("Saved. JARVIS can now read and send email.")
    input("\nPress Enter to close.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
