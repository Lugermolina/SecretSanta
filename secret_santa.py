import base64
import csv
import getpass
import hashlib
import html
import imaplib
import json
import re
import secrets
import smtplib
import time
import zlib
from collections import Counter
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
PARTICIPANTS_FILE = FOLDER / "participants.csv"
HISTORY_FILE = FOLDER / "history.json"
PENDING_FILE = FOLDER / "pending.dat"

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
IMAP_HOST = "imap.gmail.com"

# Chance multiplier for a pair that already happened, by how many years ago.
# Pairs older than 3 years, or never drawn, keep a multiplier of 1.
REPEAT_WEIGHTS = {1: 0.25, 2: 0.5, 3: 0.75}

EMAIL_PATTERN = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")

rng = secrets.SystemRandom()


# ---------- Participants ----------

def load_participants():
    if not PARTICIPANTS_FILE.exists():
        raise SystemExit(f"participants.csv was not found in {FOLDER}")
    people = []
    with open(PARTICIPANTS_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise SystemExit("participants.csv is empty.")
        reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]
        if "name" not in reader.fieldnames or "email" not in reader.fieldnames:
            raise SystemExit("The first line of participants.csv must be: name,email")
        for line_number, row in enumerate(reader, start=2):
            name = (row.get("name") or "").strip()
            email = (row.get("email") or "").strip().lower()
            if not name and not email:
                continue
            if not name or not EMAIL_PATTERN.match(email):
                raise SystemExit(f"participants.csv, line {line_number}: check the name and the email.")
            people.append({"name": name, "email": email})
    if len(people) < 3:
        raise SystemExit("At least 3 participants are needed.")
    if len({p["email"] for p in people}) != len(people):
        raise SystemExit("participants.csv has the same email twice.")
    if len({p["name"].lower() for p in people}) != len(people):
        raise SystemExit("participants.csv has the same name twice. Add a last name or initial.")
    return people


# ---------- Draw logic ----------

def pair_hash(salt, giver, receiver):
    return hashlib.sha256(f"{salt}|{giver}|{receiver}".encode("utf-8")).hexdigest()


def new_history():
    return {"salt": secrets.token_hex(16), "draws": []}


def years_since_pairs(history, year):
    gaps = {}
    for draw in history["draws"]:
        gap = year - draw["year"]
        if gap <= 0:
            continue
        for h in draw["pairs"]:
            if h not in gaps or gap < gaps[h]:
                gaps[h] = gap
    return gaps


def record_draw(history, year, assignment):
    pairs = [pair_hash(history["salt"], g, r) for g, r in assignment.items()]
    rng.shuffle(pairs)
    history["draws"] = [d for d in history["draws"] if d["year"] != year]
    history["draws"].append({"year": year, "pairs": pairs})


def random_derangement(ids):
    receivers = list(ids)
    while True:
        rng.shuffle(receivers)
        if all(g != r for g, r in zip(ids, receivers)):
            return dict(zip(ids, receivers))


def weighted_draw(ids, history, year):
    # Uniform derangement, accepted with probability equal to its weight:
    # the result follows the weights exactly and no arrangement is ever impossible.
    gaps = years_since_pairs(history, year)
    salt = history["salt"]
    for _ in range(1_000_000):
        candidate = random_derangement(ids)
        weight = 1.0
        for giver, receiver in candidate.items():
            weight *= REPEAT_WEIGHTS.get(gaps.get(pair_hash(salt, giver, receiver)), 1.0)
        if rng.random() < weight:
            return candidate
    return random_derangement(ids)


def validate(assignment, ids):
    if sorted(assignment.keys()) != sorted(ids):
        raise RuntimeError("Validation failed: someone is not giving exactly once.")
    if sorted(assignment.values()) != sorted(ids):
        raise RuntimeError("Validation failed: someone is not receiving exactly once.")
    if any(g == r for g, r in assignment.items()):
        raise RuntimeError("Validation failed: someone drew themselves.")


# ---------- Files ----------

def load_history():
    if not HISTORY_FILE.exists():
        return new_history()
    return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))


def save_history(history):
    HISTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")


def load_pending():
    if not PENDING_FILE.exists():
        return []
    return json.loads(zlib.decompress(base64.b64decode(PENDING_FILE.read_bytes())).decode("utf-8"))


def save_pending(pending):
    if not pending:
        PENDING_FILE.unlink(missing_ok=True)
        return
    raw = json.dumps(pending, ensure_ascii=False).encode("utf-8")
    PENDING_FILE.write_bytes(base64.b64encode(zlib.compress(raw)))


# ---------- Messages ----------

PREVIEW_SHIELD = (
    "This message contains a secret: open it when nobody is looking.\n"
    "Ce message contient un secret : ouvre-le quand personne ne regarde.\n"
)

IMAGE_NAMES = ("santa.jpg", "santa.jpeg", "santa.png", "santa.gif")

# Festive font where the email program supports it (Apple Mail, iPhone), script fonts elsewhere.
FONT_LINK = "<link href='https://fonts.googleapis.com/css2?family=Mountains+of+Christmas:wght@700&display=swap' rel='stylesheet'>"
SCRIPT_FONT = "'Mountains of Christmas','Segoe Script','Brush Script MT','Snell Roundhand',cursive"
RED, GREEN, GOLD, CREAM = "#b3202a", "#1f6b3a", "#d4a017", "#fff8e7"

SEPARATOR = (
    "<p style='text-align:center;color:#c9c9c9;font-size:14px;letter-spacing:10px;margin:22px 0'>"
    "&#10052; &#10022; &#10052;</p>"
)

image_reported = False


def find_image():
    global image_reported
    found = None
    for name in IMAGE_NAMES:
        path = FOLDER / name
        if path.exists():
            found = path
            break
    if not image_reported:
        print(f"Picture: {found.name}" if found else "Picture: none found (save it as santa.jpg in this folder)")
        image_reported = True
    return found


def card(title, inner_html, footer):
    # Table layout with inline styles: the format email programs display reliably.
    stripes = f"background:{RED};background-image:repeating-linear-gradient(45deg,{RED} 0 14px,#ffffff 14px 28px)"
    return (
        f"<html><head><meta charset='utf-8'>{FONT_LINK}</head>"
        "<body style='margin:0;padding:0;background:#0f2a44'>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#0f2a44'>"
        "<tr><td align='center' style='padding:24px 12px'>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        "style='max-width:560px;background:#ffffff;border-radius:14px;overflow:hidden;"
        "font-family:Georgia,serif;color:#2b2b2b'>"
        f"<tr><td style='height:12px;line-height:12px;font-size:0;{stripes}'>&nbsp;</td></tr>"
        f"<tr><td style='background:{RED};color:#ffffff;text-align:center;padding:18px 16px 14px;"
        f"font-family:{SCRIPT_FONT};font-size:30px;font-weight:bold'>"
        f"&#10024; {html.escape(title)} &#10024;</td></tr>"
        "<tr><td style='padding:0'>{IMAGE}</td></tr>"
        f"<tr><td style='padding:22px 28px;font-size:16px;line-height:1.6;text-align:center'>{inner_html}</td></tr>"
        f"<tr><td style='background:{GREEN};color:#ffffff;text-align:center;padding:16px 12px'>"
        "<div style='font-size:22px;letter-spacing:6px'>&#127876; &#10052; &#129420; &#10052; &#127876;</div>"
        f"<div style='font-family:{SCRIPT_FONT};font-size:22px;font-weight:bold;margin-top:6px'>{footer}</div></td></tr>"
        f"<tr><td style='height:12px;line-height:12px;font-size:0;{stripes}'>&nbsp;</td></tr>"
        "</table></td></tr></table></body></html>"
    )


def greeting(text):
    return (
        f"<div style='font-family:{SCRIPT_FONT};font-size:28px;font-weight:bold;color:{GREEN};"
        f"margin-bottom:6px'>{text}</div>"
    )


def gift_tag(name):
    return (
        "<table role='presentation' align='center' cellpadding='0' cellspacing='0' style='margin:12px auto'>"
        f"<tr><td style='background:{CREAM};border:3px dashed {GOLD};border-radius:12px;padding:14px 22px;"
        f"text-align:center;font-size:26px;font-weight:bold;letter-spacing:3px;color:{RED}'>"
        f"&#127873; {name} &#127873;</td></tr></table>"
    )


def santa_message(giver, receiver, year):
    subject = f"Secret Santa / Père Noël secret {year}"
    upper = receiver.upper()
    text = (
        f"{PREVIEW_SHIELD}\n"
        f"Hi {giver}!\nYou are a Secret Santa to: {upper}\nKeep it a secret!\n\n"
        f"Bonjour {giver} !\nTu es le père Noël secret de : {upper}\nGarde le secret !\n\n"
        "Merry Christmas! Joyeux Noël !\n\n"
        "Keep this email until the gift exchange.\n"
        "Garde ce courriel jusqu'à l'échange de cadeaux.\n\n"
        "Sent automatically: nobody else knows the result, not even the organizer.\n"
        "Message envoyé automatiquement : personne d'autre ne connaît le résultat, pas même l'organisateur.\n"
    )
    g, tag = html.escape(giver), gift_tag(html.escape(upper))
    shield = "<br>".join(html.escape(line) for line in PREVIEW_SHIELD.strip().split("\n"))
    secret = "font-style:italic;color:#555"
    inner = (
        f"<p style='color:#999;font-size:12px;margin-top:0'>{shield}</p>{SEPARATOR}"
        f"{greeting(f'Hi {g}!')}You are a Secret Santa to:{tag}"
        f"<div style='{secret}'>&#129323; Keep it a secret!</div>{SEPARATOR}"
        f"{greeting(f'Bonjour {g} !')}Tu es le père Noël secret de :{tag}"
        f"<div style='{secret}'>&#129323; Garde le secret !</div>{SEPARATOR}"
        f"<p style='background:{CREAM};border-left:5px solid {GREEN};padding:10px 14px;text-align:left;font-size:15px'>"
        "&#128233; Keep this email until the gift exchange.<br>"
        "&#128233; Garde ce courriel jusqu'à l'échange de cadeaux.</p>"
        "<p style='color:#999;font-size:12px;margin-bottom:0'>"
        "Sent automatically: nobody else knows the result, not even the organizer.<br>"
        "Message envoyé automatiquement : personne d'autre ne connaît le résultat, pas même l'organisateur.</p>"
    )
    footer = "Merry Christmas! · Joyeux Noël !"
    return subject, text, card(f"Secret Santa {year}", inner, footer)


def check_message(name):
    subject = "Test: Secret Santa / Père Noël secret"
    text = (
        f"Hi {name}! This is a Secret Santa test. It contains no result. "
        "If you got it, please let the organizer know. If it landed in spam, mark it as \"not spam\".\n\n"
        f"Bonjour {name} ! Ceci est un test du père Noël secret. Il ne contient aucun résultat. "
        "Si tu l'as reçu, préviens l'organisateur. S'il est arrivé dans les pourriels, indique qu'il n'est pas un pourriel.\n"
    )
    n = html.escape(name)
    paragraphs = text.strip().split("\n\n")
    heads = [f"Hi {n}!", f"Bonjour {n} !"]
    blocks = []
    for head, paragraph in zip(heads, paragraphs):
        body = html.escape(paragraph.split("! ", 1)[1] if "! " in paragraph else paragraph)
        blocks.append(f"{greeting(head)}<p style='margin-top:0'>{body}</p>")
    return subject, text, card("Test", SEPARATOR.join(blocks), "Thank you! · Merci !")


def build_email(sender, to_email, subject, text, html_body):
    msg = EmailMessage()
    msg["From"] = formataddr(("Secret Santa", sender))
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[1])
    image = find_image() if "{IMAGE}" in html_body else None
    image_cid = make_msgid(domain="secretsanta.local")
    if image:
        tag = f"<img src='cid:{image_cid[1:-1]}' alt='' width='560' style='display:block;width:100%;max-width:560px;height:auto'>"
        html_body = html_body.replace("{IMAGE}", tag)
    else:
        html_body = html_body.replace("{IMAGE}", "")
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    if image:
        subtype = "jpeg" if image.suffix.lower() in (".jpg", ".jpeg") else image.suffix.lower()[1:]
        msg.get_payload()[1].add_related(image.read_bytes(), maintype="image", subtype=subtype, cid=image_cid)
    return msg


# ---------- Gmail ----------

def ask_credentials():
    sender = input("Sending Gmail address: ").strip().lower()
    app_password = getpass.getpass("App Password (hidden while you type, press Enter at the end): ").replace(" ", "")
    return sender, app_password


def connect_smtp(sender, app_password):
    try:
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30)
        server.login(sender, app_password)
        return server
    except smtplib.SMTPAuthenticationError:
        raise SystemExit("Gmail refused the login. Check the address and the App Password. Nothing was drawn or sent.")
    except OSError as error:
        raise SystemExit(f"Could not reach Gmail ({error}). Check the internet connection. Nothing was drawn or sent.")


def find_mailbox(imap, flag):
    typ, data = imap.list()
    for line in data or []:
        text = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
        match = re.match(r'\((?P<flags>[^)]*)\) "[^"]*" (?P<name>.+)$', text)
        if match and flag in match.group("flags"):
            name = match.group("name").strip()
            return name if name.startswith('"') else f'"{name}"'
    return None


def search_ids(imap, message_ids):
    found = []
    for mid in message_ids:
        typ, data = imap.uid("SEARCH", "X-GM-RAW", f'"rfc822msgid:{mid.strip("<>")}"')
        if typ == "OK" and data and data[0]:
            found.extend(data[0].decode().split())
    return found


def delete_sent_copies(sender, app_password, message_ids, subject):
    if not message_ids:
        return
    print("\nDeleting the sent copies from the sending account...")
    try:
        imap = imaplib.IMAP4_SSL(IMAP_HOST)
        imap.login(sender, app_password)
        sent_box = find_mailbox(imap, "\\Sent")
        trash_box = find_mailbox(imap, "\\Trash")
        if not sent_box or not trash_box:
            raise RuntimeError("Sent or Trash folder not found")
        uids = []
        for _ in range(8):
            time.sleep(5)
            imap.select(sent_box)
            uids = search_ids(imap, message_ids)
            if len(uids) >= len(message_ids):
                break
        if uids:
            imap.uid("STORE", ",".join(uids), "+X-GM-LABELS", "\\Trash")
        time.sleep(3)
        imap.select(trash_box)
        trash_uids = search_ids(imap, message_ids)
        if trash_uids:
            imap.uid("STORE", ",".join(trash_uids), "+FLAGS", "\\Deleted")
            imap.expunge()
        imap.logout()
        if len(trash_uids) < len(message_ids):
            raise RuntimeError("not every copy was found")
        print("Sent copies deleted permanently.")
    except Exception as error:
        print(f"Could not delete every sent copy automatically ({error}).")
        print(f"In Gmail ({sender}), search for: subject:\"{subject}\"")
        print("Tick the checkbox to select them all WITHOUT opening any, delete them, then empty them from the Trash.")
        print("The first lines of each message are neutral, so the list preview does not show any result.")


def send_pending(server, sender, pending):
    message_ids = []
    for item in list(pending):
        subject, text, html_body = santa_message(item["giver"], item["receiver"], item["year"])
        msg = build_email(sender, item["email"], subject, text, html_body)
        try:
            server.send_message(msg)
            message_ids.append(msg["Message-ID"])
            pending.remove(item)
            save_pending(pending)
            print(f"  OK      {item['email']}")
        except (smtplib.SMTPException, OSError) as error:
            print(f"  FAILED  {item['email']} ({error})")
    return message_ids


# ---------- Modes ----------

def self_test():
    print("\nSelf test with fake participants. No email is sent and no real data is used.\n")

    errors = 0
    total = 0
    for size in range(3, 9):
        ids = [chr(65 + i) for i in range(size)]
        for _ in range(3000):
            total += 1
            try:
                validate(weighted_draw(ids, new_history(), 1), ids)
            except RuntimeError:
                errors += 1
    print(f"1. Validity: {total:,} draws with 3 to 8 people. Errors: {errors}")

    ids = ["A", "B", "C", "D"]
    counts = Counter()
    runs = 36000
    for _ in range(runs):
        a = weighted_draw(ids, new_history(), 1)
        counts[" ".join(f"{g}>{a[g]}" for g in ids)] += 1
    print(f"\n2. Randomness: {runs:,} first year draws with 4 people (A>B means A gives to B).")
    print(f"   Different arrangements found: {len(counts)} (expected 9, each near 11.1%)")
    for arrangement, n in sorted(counts.items()):
        print(f"   {arrangement}   {100 * n / runs:5.1f}%")

    groups, years = 2000, 10
    same_santa = checks = same_as_last = same_as_two_ago = last_checks = two_checks = 0
    growth_errors = 0
    for _ in range(groups):
        history = new_history()
        previous = []
        for year in range(1, years + 1):
            a = weighted_draw(ids, history, year)
            validate(a, ids)
            if previous:
                last = previous[-1]
                for g, r in a.items():
                    checks += 1
                    same_santa += last[g] == r
                last_checks += 1
                same_as_last += a == last
            if len(previous) >= 2:
                two_checks += 1
                same_as_two_ago += a == previous[-2]
            record_draw(history, year, a)
            previous.append(a)
        bigger = ids + ["E"]
        try:
            validate(weighted_draw(bigger, history, years + 1), bigger)
        except RuntimeError:
            growth_errors += 1

    print(f"\n3. Variety over the years: {groups:,} fake groups of 4, {years} years each.")
    print(f"   Someone has the same Santa as last year:   {100 * same_santa / checks:5.1f}%  (pure chance: 33.3%)")
    print(f"   Whole draw identical to last year:         {100 * same_as_last / last_checks:5.1f}%  (pure chance: 11.1%)")
    print(f"   Whole draw identical to two years before:  {100 * same_as_two_ago / two_checks:5.1f}%  (pure chance: 11.1%)")
    print(f"   A new player E joins in year {years + 1}. Errors: {growth_errors}")

    history = new_history()
    santas = []
    for year in range(1, 9):
        a = weighted_draw(ids, history, year)
        record_draw(history, year, a)
        santas.append(next(g for g, r in a.items() if r == "A"))
    print(f"\n4. Example of one fake group: A's Santa in years 1 to 8 was {', '.join(santas)}")

    if errors == 0 and growth_errors == 0:
        print("\nSelf test passed.")
    else:
        print("\nSelf test FAILED. Do not use the real draw.")


def email_check():
    people = load_participants()
    print(f"\nA neutral test message (no result inside) will go to these {len(people)} people:")
    for p in people:
        print(f"  {p['name']}  <{p['email']}>")
    if input("Type YES to send: ").strip() != "YES":
        return
    sender, app_password = ask_credentials()
    server = connect_smtp(sender, app_password)
    for p in people:
        subject, text, html_body = check_message(p["name"])
        try:
            server.send_message(build_email(sender, p["email"], subject, text, html_body))
            print(f"  OK      {p['email']}")
        except (smtplib.SMTPException, OSError) as error:
            print(f"  FAILED  {p['email']} ({error})")
    server.quit()
    print("\nAsk everyone to confirm they got it. Wait a few minutes and check the sending")
    print("account's inbox: a \"delivery failed\" message means an email in the list is wrong.")


def rehearsal():
    people = load_participants()
    my_email = input("\nYour own email, where every rehearsal message will arrive: ").strip().lower()
    if not EMAIL_PATTERN.match(my_email):
        print("That email does not look valid.")
        return
    print("This draw is only a rehearsal: it is shown to you, then discarded and never saved.")
    if input("Type YES to send: ").strip() != "YES":
        return
    sender, app_password = ask_credentials()
    server = connect_smtp(sender, app_password)
    emails = [p["email"] for p in people]
    names = {p["email"]: p["name"] for p in people}
    year = datetime.now().year
    assignment = weighted_draw(emails, new_history(), year)
    validate(assignment, emails)
    for g, r in assignment.items():
        subject, text, html_body = santa_message(names[g], names[r], year)
        subject = f"[REHEARSAL, would go to {names[g]} <{g}>] {subject}"
        server.send_message(build_email(sender, my_email, subject, text, html_body))
        print(f"  OK      rehearsal message for {names[g]}")
    lines = [f"{names[g]} -> {names[r]}" for g, r in assignment.items()]
    summary = (
        "REHEARSAL SUMMARY (this draw was discarded and is not the real one)\n\n"
        + "\n".join(lines)
        + "\n\nChecks: everyone gives once, everyone receives once, nobody drew themselves."
    )
    body = "<p>" + "<br>".join(html.escape(line) for line in summary.split("\n")) + "</p>"
    server.send_message(build_email(sender, my_email, "[REHEARSAL] Summary", summary, f"<html><body>{body}</body></html>"))
    server.quit()
    print(f"  OK      summary\n\n{len(people) + 1} messages sent to {my_email}.")


def real_draw():
    people = load_participants()
    if PENDING_FILE.exists():
        print("\nSome messages from the last draw were never sent. Use option 5 first.")
        return
    year = datetime.now().year
    history = load_history()
    if any(d["year"] == year for d in history["draws"]):
        print(f"\nA real draw for {year} was already made and sent.")
        print("A new draw would send everyone a second, different result.")
        if input("Type NEW DRAW to replace it anyway: ").strip() != "NEW DRAW":
            return
    print(f"\nReal draw for {year} with {len(people)} participants. The result is never shown or saved readably.")
    if input("Type YES to start: ").strip() != "YES":
        return
    sender, app_password = ask_credentials()
    server = connect_smtp(sender, app_password)

    emails = [p["email"] for p in people]
    names = {p["email"]: p["name"] for p in people}
    assignment = weighted_draw(emails, history, year)
    validate(assignment, emails)
    print("Draw checked: everyone gives once, everyone receives once, nobody drew themselves.")

    pending = [{"year": year, "email": g, "giver": names[g], "receiver": names[r]} for g, r in assignment.items()]
    rng.shuffle(pending)
    record_draw(history, year, assignment)
    save_history(history)
    save_pending(pending)
    assignment = None

    message_ids = send_pending(server, sender, pending)
    server.quit()
    print(f"\n{len(message_ids)} of {len(people)} emails sent.")
    if pending:
        print("Fix the problem (for example a wrong email in participants.csv), then use option 5.")
    delete_sent_copies(sender, app_password, message_ids, santa_message("", "", year)[0])


def resend():
    pending = load_pending()
    if not pending:
        print("\nNothing left to send.")
        return
    current = {p["name"].lower(): p["email"] for p in load_participants()}
    for item in pending:
        item["email"] = current.get(item["giver"].lower(), item["email"])
    print(f"\n{len(pending)} message(s) from the {pending[0]['year']} draw still need to be sent, to:")
    for item in pending:
        print(f"  {item['email']}")
    if input("Type YES to send: ").strip() != "YES":
        return
    sender, app_password = ask_credentials()
    server = connect_smtp(sender, app_password)
    year = pending[0]["year"]
    message_ids = send_pending(server, sender, pending)
    server.quit()
    print(f"\n{len(message_ids)} sent, {len(pending)} still pending.")
    delete_sent_copies(sender, app_password, message_ids, santa_message("", "", year)[0])


def latest_draw(history):
    return max(history["draws"], key=lambda d: d["year"], default=None)


def recover_assignment(history, draw, emails):
    # Rebuilds the draw from its scrambled codes by testing every possible pair.
    pairs = set(draw["pairs"])
    assignment = {}
    for giver in emails:
        for receiver in emails:
            if pair_hash(history["salt"], giver, receiver) in pairs:
                assignment[giver] = receiver
    return assignment


def verify_draw():
    people = load_participants()
    history = load_history()
    draw = latest_draw(history)
    if draw is None:
        print("\nNo real draw has been made yet.")
        return
    emails = [p["email"] for p in people]
    assignment = recover_assignment(history, draw, emails)
    if len(draw["pairs"]) != len(emails) or len(assignment) != len(emails):
        print(f"\nThe participants list changed after the {draw['year']} draw (an email was edited, added or removed),")
        print("so the draw cannot be checked against it. Restore the list as it was at the draw and try again.")
        return
    try:
        validate(assignment, emails)
    except RuntimeError as error:
        print(f"\n{error}")
        return
    print(f"\nThe {draw['year']} draw is valid: each of the {len(emails)} participants gives exactly once,")
    print("receives exactly once, and nobody drew themselves. Two people cannot have the same person.")


def resend_my_result():
    people = load_participants()
    history = load_history()
    draw = latest_draw(history)
    if draw is None:
        print("\nNo real draw has been made yet.")
        return
    emails = [p["email"] for p in people]
    names = {p["email"]: p["name"] for p in people}
    assignment = recover_assignment(history, draw, emails)
    print(f"\nWho lost their {draw['year']} email? The result goes only to that person's own address.")
    for number, p in enumerate(people, start=1):
        print(f"  {number}. {p['name']}  <{p['email']}>")
    choice = input("Number: ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(people):
        print("That is not a number from the list.")
        return
    person = people[int(choice) - 1]
    receiver = assignment.get(person["email"])
    if receiver is None:
        print("This person's email changed after the draw, so their result cannot be found.")
        return
    if input(f"Type YES to resend {person['name']}'s result to {person['email']}: ").strip() != "YES":
        return
    sender, app_password = ask_credentials()
    server = connect_smtp(sender, app_password)
    subject, text, html_body = santa_message(person["name"], names[receiver], draw["year"])
    msg = build_email(sender, person["email"], subject, text, html_body)
    server.send_message(msg)
    server.quit()
    print(f"  OK      {person['email']}")
    delete_sent_copies(sender, app_password, [msg["Message-ID"]], subject)


def main():
    options = {
        "1": ("Self test (fake data, no email)", self_test),
        "2": ("Email check (neutral message to everyone, no result)", email_check),
        "3": ("Rehearsal (fake draw, everything sent to you only)", rehearsal),
        "4": ("REAL DRAW (nobody sees the result)", real_draw),
        "5": ("Resend messages that failed in the real draw", resend),
        "6": ("Verify the last real draw (shows nothing secret)", verify_draw),
        "7": ("Resend one person's lost result to their own email", resend_my_result),
    }
    print("\n=== Secret Santa / Père Noël secret ===\n")
    for key, (label, _) in options.items():
        print(f"  {key}. {label}")
    print("  0. Exit\n")
    choice = input("Choose an option: ").strip()
    if choice in options:
        options[choice][1]()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
