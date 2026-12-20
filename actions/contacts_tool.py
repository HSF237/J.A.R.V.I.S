"""contacts — let the user teach Jarvis who people are ("save Fahad's number ...").

Email and WhatsApp refuse to guess a recipient, so this is how a name becomes
reachable. Phone numbers and addresses come only from what the user says.
"""
from core import contacts as book
from core import outcome


def contacts_action(parameters: dict, player=None) -> str:
    p = parameters or {}
    mode = str(p.get("mode") or "add").lower().strip()
    name = str(p.get("name") or "").strip()
    try:
        if mode == "list":
            people = book.all_contacts()
            if not people:
                return "The address book is empty."
            lines = [f"{c.get('name')}: "
                     + ", ".join(x for x in (c.get("phone") and "+" + c["phone"],
                                             c.get("email")) if x)
                     for c in people]
            if player:
                player.show_content("CONTACTS", "\n".join(lines))
            return f"{len(people)} contacts, shown on screen."
        if not name:
            return outcome.failed("contacts", "no name was given")
        if mode == "find":
            rec = book.find(name)
            if not rec:
                return f"No contact called {name}."
            return (f"{rec.get('name')}: phone "
                    f"{('+' + rec['phone']) if rec.get('phone') else 'not saved'}, "
                    f"email {rec.get('email') or 'not saved'}.")
        if mode == "remove":
            return (outcome.done("contacts", removed=name) if book.remove(name)
                    else f"No contact called {name}.")
        phone, email = str(p.get("phone") or ""), str(p.get("email") or "")
        alias = str(p.get("alias") or "")
        if not (phone or email or alias):
            return outcome.failed("contacts", "give a phone number or an email to save")
        rec = book.upsert(name, phone=phone, email=email, alias=alias)
        if player:
            player.write_log(f"[contacts] saved {rec.get('name')}")
        return outcome.done("contacts", saved=rec.get("name"),
                            phone=bool(rec.get("phone")), email=bool(rec.get("email")))
    except Exception as e:
        return outcome.failed("contacts", str(e))


TOOL = {
    "name": "contacts",
    "description": (
        "The user's address book used by email and send_message. mode='add' saves "
        "or updates a person's phone number and/or email (only values the user "
        "actually said or spelled); mode='find' looks one up; mode='list' shows all; "
        "mode='remove' deletes one. Use it when the user says things like 'save "
        "Fahad's number', or when email/send_message reports an unknown recipient "
        "and the user then gives the number or address."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode":  {"type": "STRING", "description": "add | find | list | remove"},
            "name":  {"type": "STRING", "description": "Person's name as the user calls them"},
            "phone": {"type": "STRING", "description": "Phone number with country code if given"},
            "email": {"type": "STRING", "description": "Email address"},
            "alias": {"type": "STRING", "description": "Another name for the same person, e.g. 'dad'"},
        },
        "required": ["mode"],
    },
    "handler": contacts_action,
}
