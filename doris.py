"""
Doris — AI Secretary / Intercom Agent for Pocket Server

Manages call state, contact lookup, intercom commands, and the
conversational flow between the user ("Mr. Knight") and callers.

Architecture:
  Browser mic → Web Speech API (or whisper.cpp) → /api/intercom/command
    → Doris agent processes intent
      → response text → Web Speech Synthesis (or Piper TTS)
      → call actions (dial, hold, connect, hangup)

For SIP calling, this module manages call state and delegates to
baresip or Twilio REST API for actual telephony.
"""

import json
import os
import re
import subprocess
import time
import threading
from datetime import datetime
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

class CallState(str, Enum):
    IDLE = "idle"
    DIALING = "dialing"
    RINGING = "ringing"
    HOLDING = "holding"
    CONNECTED = "connected"
    ENDED = "ended"
    MISSED = "missed"


@dataclass
class Contact:
    name: str
    phone: str
    company: str = ""
    title: str = ""

    def display(self):
        parts = [self.name]
        if self.title:
            parts.append(self.title)
        if self.company:
            parts.append(f"at {self.company}")
        return ", ".join(parts)


@dataclass
class CallRecord:
    id: str
    contact: Contact
    direction: str  # "inbound" or "outbound"
    state: CallState = CallState.IDLE
    started_at: str = ""
    connected_at: str = ""
    ended_at: str = ""
    hold_count: int = 0
    messages: list = field(default_factory=list)
    transcript: list = field(default_factory=list)

    def duration_str(self):
        if not self.connected_at:
            return "0:00"
        start = datetime.fromisoformat(self.connected_at)
        end = datetime.fromisoformat(self.ended_at) if self.ended_at else datetime.now()
        secs = int((end - start).total_seconds())
        return f"{secs // 60}:{secs % 60:02d}"

    def to_dict(self):
        d = asdict(self)
        d["state"] = self.state.value
        d["duration"] = self.duration_str()
        return d


# ---------------------------------------------------------------------------
# Contact Book
# ---------------------------------------------------------------------------

class ContactBook:
    """Contact book backed by real Android contacts via Termux:API."""

    TERMUX_CONTACT_LIST = "/data/data/com.termux/files/usr/bin/termux-contact-list"

    def __init__(self, load_android=True):
        self.contacts: list[Contact] = []
        self._android_loaded = False
        if load_android:
            self._android_loaded = self.load_from_termux()
        # Fallback demo contacts only if Android contacts failed
        if not self.contacts:
            self.contacts = [
                Contact("Johnson", "+1-555-867-5309", "Acme Corp", "VP Sales"),
                Contact("Singh", "+1-555-420-1337", "Globex Industries", "CTO"),
                Contact("Martinez", "+1-555-222-3344", "Initech", "Director"),
                Contact("Chen", "+1-555-999-8877", "Umbrella Corp", "CEO"),
                Contact("O'Brien", "+1-555-111-2233", "Stark Industries", "CFO"),
            ]

    def search(self, query: str) -> list[Contact]:
        """Fuzzy search contacts by name or company."""
        q = query.lower().strip()
        results = []
        for c in self.contacts:
            if (q in c.name.lower() or
                q in c.company.lower() or
                q in c.phone.replace("-", "")):
                results.append(c)
        return results

    def find(self, name: str) -> Optional[Contact]:
        """Find first matching contact by name."""
        matches = self.search(name)
        return matches[0] if matches else None

    def add(self, contact: Contact):
        self.contacts.append(contact)

    def load_from_termux(self):
        """Load contacts from Android via Termux:API."""
        try:
            if not os.path.exists(self.TERMUX_CONTACT_LIST):
                return False
            result = subprocess.run(
                [self.TERMUX_CONTACT_LIST],
                capture_output=True, text=True, timeout=15
            )
            if result.returncode == 0 and result.stdout.strip():
                data = json.loads(result.stdout)
                seen = set()  # dedupe by number
                for entry in data:
                    name = entry.get("name", "").strip()
                    number = entry.get("number", "").strip()
                    if name and number and number not in seen:
                        seen.add(number)
                        self.contacts.append(Contact(name, number))
                return len(self.contacts) > 0
        except Exception as e:
            print(f"[Doris] Failed to load Android contacts: {e}")
        return False

    def reload(self):
        """Reload contacts from Android."""
        self.contacts.clear()
        self._android_loaded = self.load_from_termux()
        return self._android_loaded

    def to_list(self):
        return [asdict(c) for c in self.contacts]


# ---------------------------------------------------------------------------
# Doris — The Secretary Agent
# ---------------------------------------------------------------------------

class Doris:
    """
    AI Secretary that handles intercom commands and call management.

    Doris processes natural language commands and manages call state:
    - "Get me Johnson" → looks up contact, initiates call
    - "Hold all calls" → sets DND
    - "What messages do I have?" → reads back message log
    - "Hang up" → ends current call
    - "Put them through" → connects held caller
    """

    GREETINGS = {
        "morning": "Good morning, {company}. This is Mr. Knight's office. How may I help you?",
        "afternoon": "Good afternoon, {company}. This is Mr. Knight's office. How may I help you?",
        "evening": "Good evening, {company}. This is Mr. Knight's office. How may I help you?",
        "default": "Mr. Knight's office, how may I help you?",
    }

    HOLD_MSG = "One moment please, I'll connect you with Mr. Knight."
    BUSY_MSG = "I'm sorry, Mr. Knight is currently unavailable. May I take a message?"
    CONNECT_MSG = "I have {name} on the line now, sir. Connecting."
    DIAL_MSG = "Calling {name}{company} now, sir."
    HANGUP_MSG = "Call ended."
    DND_MSG = "I'll hold all calls for you, sir."
    DND_OFF_MSG = "Calls are coming through again, sir."
    NO_CONTACT_MSG = "I don't have a contact by that name, sir. Could you clarify?"
    MESSAGE_TAKEN = "I'll make sure Mr. Knight gets your message. Thank you for calling."
    SMS_SENT_MSG = "Text message sent to {name}, sir."
    SMS_FAIL_MSG = "I couldn't send that text, sir. There was an error."

    TERMUX_CALL = "/data/data/com.termux/files/usr/bin/termux-telephony-call"
    TERMUX_SMS = "/data/data/com.termux/files/usr/bin/termux-sms-send"
    TERMUX_TTS = "/data/data/com.termux/files/usr/bin/termux-tts-speak"
    TERMUX_SMS_LIST = "/data/data/com.termux/files/usr/bin/termux-sms-list"
    TERMUX_CALL_LOG = "/data/data/com.termux/files/usr/bin/termux-call-log"
    TERMUX_SHARE = "/data/data/com.termux/files/usr/bin/termux-share"
    TERMUX_MEDIA_SCAN = "/data/data/com.termux/files/usr/bin/termux-media-scan"

    def __init__(self, boss_name="Mr. Knight"):
        self.boss_name = boss_name
        self.contacts = ContactBook(load_android=True)
        self.calls: list[CallRecord] = []
        self.active_call: Optional[CallRecord] = None
        self.held_calls: list[CallRecord] = []
        self.messages: list[dict] = []
        self.dnd = False
        self.status = "available"  # available, busy, dnd, away
        self.call_counter = 0
        self.event_log: list[dict] = []
        self._tts_engine = "termux"  # "browser", "termux", "piper"
        self._real_telephony = os.path.exists(self.TERMUX_CALL)
        self._real_sms = os.path.exists(self.TERMUX_SMS)
        self._has_call_log = os.path.exists(self.TERMUX_CALL_LOG)
        self._can_share = os.path.exists(self.TERMUX_SHARE)
        self._can_media_scan = os.path.exists(self.TERMUX_MEDIA_SCAN)
        # Call monitoring state
        self._last_seen_call = None  # (phone_number, date) of last processed call
        self._pending_events: list[dict] = []  # new call events for the UI to pick up
        self._init_call_baseline()
        # Log what we loaded
        src = "Android" if self.contacts._android_loaded else "demo"
        self._log("init", f"Loaded {len(self.contacts.contacts)} contacts ({src}). "
                  f"Telephony: {self._real_telephony}, SMS: {self._real_sms}, "
                  f"Share: {self._can_share}, CallLog: {self._has_call_log}")

    def _log(self, event: str, detail: str = ""):
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "timestamp": datetime.now().isoformat(),
            "event": event,
            "detail": detail,
        }
        self.event_log.append(entry)
        # Keep last 100 events
        if len(self.event_log) > 100:
            self.event_log = self.event_log[-100:]
        return entry

    def _new_call_id(self):
        self.call_counter += 1
        return f"call-{self.call_counter:04d}"

    def _time_greeting(self):
        hour = datetime.now().hour
        if hour < 12:
            return "morning"
        elif hour < 17:
            return "afternoon"
        else:
            return "evening"

    # --- Command Processing ---

    def process_command(self, text: str) -> dict:
        """
        Process a natural language intercom command from the boss.
        Returns: {"speech": str, "action": str, "data": dict}
        """
        text = text.strip().lower()

        # SMS / Text someone
        # Match with separator: "text gavin saying hello"
        sms_match = re.search(
            r'(?:text|sms|message|send\s+(?:a\s+)?(?:text|sms|message)\s+to)\s+(.+?)\s+(?:saying|that says|say|with message|with|:)\s+(.+)$',
            text
        )
        if sms_match:
            return self._cmd_sms(sms_match.group(1).strip(), sms_match.group(2).strip())

        # Match without separator: "text gavin knight hello mate" or just "text gavin knight"
        sms_match2 = re.search(
            r'(?:text|sms|send\s+(?:a\s+)?(?:text|sms|message)\s+to)\s+(.+)$',
            text
        )
        if sms_match2:
            raw = sms_match2.group(1).strip()
            # Try to split: find the contact name, rest is message
            # Try progressively shorter name matches
            words = raw.split()
            for i in range(len(words), 0, -1):
                name_guess = " ".join(words[:i])
                contact = self.contacts.find(name_guess)
                if contact:
                    message = " ".join(words[i:]) if i < len(words) else ""
                    if not message:
                        return self._response(
                            f"What would you like me to say to {contact.name}, sir?",
                            "sms_needs_message", {"contact": asdict(contact)}
                        )
                    return self._cmd_sms(name_guess, message)
            # No contact found
            return self._response(self.NO_CONTACT_MSG, "not_found", {"query": raw})

        # Dial / Call someone
        dial_match = re.search(
            r'(?:get|call|dial|ring|phone|connect)\s+(?:me\s+)?(.+?)(?:\s+(?:on the phone|at|please).*)?$',
            text
        )
        if dial_match:
            return self._cmd_dial(dial_match.group(1).strip())

        # Hang up
        if any(w in text for w in ["hang up", "end call", "disconnect", "drop"]):
            return self._cmd_hangup()

        # Put through / connect
        if any(w in text for w in ["put them through", "connect", "patch them",
                                     "put him through", "put her through",
                                     "i'll take it", "take the call"]):
            return self._cmd_connect()

        # Hold
        if "hold" in text and ("all" in text or "calls" in text):
            return self._cmd_dnd(True)

        if "hold" in text:
            return self._cmd_hold()

        # Resume calls
        if any(w in text for w in ["resume calls", "accept calls", "stop holding",
                                     "take calls again", "dnd off"]):
            return self._cmd_dnd(False)

        # Messages
        if any(w in text for w in ["messages", "any calls", "what did i miss",
                                     "voicemail", "who called"]):
            return self._cmd_messages()

        # Status
        if any(w in text for w in ["status", "who's on", "lines", "active"]):
            return self._cmd_status()

        # Contacts
        if any(w in text for w in ["contacts", "phone book", "directory"]):
            return self._cmd_contacts()

        # Set availability
        if "i'm busy" in text or "in a meeting" in text:
            self.status = "busy"
            return self._response(self.BUSY_MSG.replace("Mr. Knight is", "You're set as"), "status_change")

        if "i'm available" in text or "i'm free" in text or "i'm back" in text:
            self.status = "available"
            return self._response("Welcome back, sir. You're set as available.", "status_change")

        # Fallback
        return self._response(
            "I didn't catch that, sir. You can say things like 'get me Johnson' or 'hold all calls'.",
            "unknown"
        )

    def _response(self, speech: str, action: str, data: dict = None):
        return {
            "speech": speech,
            "action": action,
            "data": data or {},
            "timestamp": datetime.now().isoformat(),
        }

    def _cmd_dial(self, query: str):
        """Find a contact and initiate an outbound call."""
        # Clean up the query
        query = re.sub(r'\b(mr|mrs|ms|dr|sir)\b\.?\s*', '', query).strip()

        contact = self.contacts.find(query)
        if not contact:
            self._log("lookup_failed", query)
            return self._response(self.NO_CONTACT_MSG, "not_found", {"query": query})

        # Create call record
        call = CallRecord(
            id=self._new_call_id(),
            contact=contact,
            direction="outbound",
            state=CallState.DIALING,
            started_at=datetime.now().isoformat(),
        )
        self.calls.append(call)
        self.active_call = call

        company_str = f" at {contact.company}" if contact.company else ""
        speech = self.DIAL_MSG.format(name=contact.name, company=company_str)
        self._log("dial", f"{contact.name} {contact.phone}")

        # Announce the call via TTS
        self.speak(speech)

        # Place real call via Termux:API if available
        if self._real_telephony:
            def _place_real_call():
                try:
                    # Small delay so the TTS announcement finishes first
                    import time
                    time.sleep(3)
                    # Clean number for dialing
                    clean_num = contact.phone.strip()
                    subprocess.run(
                        [self.TERMUX_CALL, clean_num],
                        capture_output=True, text=True, timeout=10
                    )
                    call.state = CallState.CONNECTED
                    call.connected_at = datetime.now().isoformat()
                    self._log("real_call", f"Placed real call to {contact.name} ({clean_num})")
                except Exception as e:
                    self._log("call_error", f"Failed to call {contact.name}: {e}")

            threading.Thread(target=_place_real_call, daemon=True).start()
        else:
            # Simulate ringing after a moment
            def _simulate_answer():
                time.sleep(3)
                if call.state == CallState.DIALING:
                    call.state = CallState.HOLDING
                    self._log("answered", f"{contact.name} picked up, holding for you")

            threading.Thread(target=_simulate_answer, daemon=True).start()

        return self._response(speech, "dial", {
            "call": call.to_dict(),
            "contact": asdict(contact),
        })

    def _cmd_connect(self):
        """Connect a held call to the boss."""
        if self.active_call and self.active_call.state == CallState.HOLDING:
            self.active_call.state = CallState.CONNECTED
            self.active_call.connected_at = datetime.now().isoformat()
            name = self.active_call.contact.name
            speech = self.CONNECT_MSG.format(name=name)
            self._log("connected", name)
            return self._response(speech, "connect", {"call": self.active_call.to_dict()})

        if self.held_calls:
            call = self.held_calls.pop(0)
            call.state = CallState.CONNECTED
            call.connected_at = datetime.now().isoformat()
            self.active_call = call
            name = call.contact.name
            speech = self.CONNECT_MSG.format(name=name)
            self._log("connected", name)
            return self._response(speech, "connect", {"call": call.to_dict()})

        return self._response("There are no calls on hold, sir.", "no_calls")

    def _cmd_hold(self):
        """Put the active call on hold."""
        if self.active_call and self.active_call.state == CallState.CONNECTED:
            self.active_call.state = CallState.HOLDING
            self.active_call.hold_count += 1
            self.held_calls.append(self.active_call)
            name = self.active_call.contact.name
            self.active_call = None
            self._log("held", name)
            return self._response(f"{name} is on hold, sir.", "hold")

        return self._response("No active call to hold, sir.", "no_calls")

    def _cmd_hangup(self):
        """End the active call."""
        if self.active_call:
            self.active_call.state = CallState.ENDED
            self.active_call.ended_at = datetime.now().isoformat()
            name = self.active_call.contact.name
            duration = self.active_call.duration_str()
            self._log("hangup", f"{name} ({duration})")
            self.active_call = None
            return self._response(
                f"Call with {name} ended. Duration: {duration}.",
                "hangup"
            )
        return self._response("No active call, sir.", "no_calls")

    def _cmd_dnd(self, enable: bool):
        """Toggle do-not-disturb / hold all calls."""
        self.dnd = enable
        self.status = "dnd" if enable else "available"
        speech = self.DND_MSG if enable else self.DND_OFF_MSG
        self._log("dnd", "on" if enable else "off")
        return self._response(speech, "dnd", {"dnd": enable})

    def _cmd_messages(self):
        """Read back any messages."""
        if not self.messages:
            return self._response("No messages, sir. All clear.", "messages", {"messages": []})

        count = len(self.messages)
        latest = self.messages[-1]
        speech = f"You have {count} message{'s' if count > 1 else ''}. "
        speech += f"Most recent: {latest['from']} called at {latest['time']}."
        if latest.get('text'):
            speech += f" They said: {latest['text']}"

        return self._response(speech, "messages", {"messages": self.messages})

    def _cmd_status(self):
        """Report current call status."""
        lines = []
        if self.active_call:
            c = self.active_call
            lines.append(f"Active: {c.contact.name} ({c.state.value})")
        if self.held_calls:
            for c in self.held_calls:
                lines.append(f"On hold: {c.contact.name}")
        if not lines:
            lines.append("All lines clear")

        lines.append(f"Status: {self.status}")
        lines.append(f"DND: {'on' if self.dnd else 'off'}")

        speech = ". ".join(lines) + "."
        return self._response(speech, "status", {
            "active_call": self.active_call.to_dict() if self.active_call else None,
            "held_calls": [c.to_dict() for c in self.held_calls],
            "status": self.status,
            "dnd": self.dnd,
        })

    def _cmd_contacts(self):
        """List contacts."""
        return self._response(
            f"You have {len(self.contacts.contacts)} contacts in the directory, sir.",
            "contacts",
            {"contacts": self.contacts.to_list()}
        )

    # --- Inbound Call Handling ---

    def handle_inbound(self, caller_number: str, caller_name: str = "") -> dict:
        """Handle an incoming call. Returns Doris's greeting + action."""
        # Try to identify caller
        contact = self.contacts.find(caller_name) if caller_name else None
        if not contact:
            matches = self.contacts.search(caller_number.replace("+1-", "").replace("-", ""))
            contact = matches[0] if matches else Contact(caller_name or "Unknown", caller_number)

        call = CallRecord(
            id=self._new_call_id(),
            contact=contact,
            direction="inbound",
            state=CallState.RINGING,
            started_at=datetime.now().isoformat(),
        )
        self.calls.append(call)

        # If DND, take message
        if self.dnd or self.status in ("busy", "dnd"):
            call.state = CallState.HOLDING
            self._log("inbound_held", f"{contact.name} (DND active)")
            return self._response(
                self.BUSY_MSG,
                "inbound_hold",
                {"call": call.to_dict()}
            )

        # Otherwise, announce
        self.active_call = call
        call.state = CallState.HOLDING
        company = contact.company or "the caller"
        greeting = self.GREETINGS.get(self._time_greeting(), self.GREETINGS["default"])
        self._log("inbound", f"{contact.name} from {company}")

        return self._response(
            greeting.format(company=company),
            "inbound",
            {"call": call.to_dict()}
        )

    def take_message(self, call_id: str, message_text: str) -> dict:
        """Record a message from a caller."""
        call = next((c for c in self.calls if c.id == call_id), None)
        if call:
            msg = {
                "from": call.contact.name,
                "company": call.contact.company,
                "phone": call.contact.phone,
                "text": message_text,
                "time": datetime.now().strftime("%H:%M"),
                "timestamp": datetime.now().isoformat(),
            }
            self.messages.append(msg)
            call.messages.append(msg)
            call.state = CallState.ENDED
            call.ended_at = datetime.now().isoformat()
            self._log("message", f"From {call.contact.name}: {message_text[:50]}")
            return self._response(self.MESSAGE_TAKEN, "message_taken", {"message": msg})

        return self._response("I couldn't record that message.", "error")

    # --- SMS ---

    def _cmd_sms(self, query: str, message: str):
        """Send an SMS to a contact."""
        query = re.sub(r'\b(mr|mrs|ms|dr|sir)\b\.?\s*', '', query).strip()

        contact = self.contacts.find(query)
        if not contact:
            self._log("sms_lookup_failed", query)
            return self._response(self.NO_CONTACT_MSG, "not_found", {"query": query})

        if not self._real_sms:
            self._log("sms_unavailable", "termux-sms-send not found")
            return self._response("SMS sending is not available on this device, sir.", "error")

        try:
            clean_num = contact.phone.strip()
            result = subprocess.run(
                [self.TERMUX_SMS, "-n", clean_num, message],
                capture_output=True, text=True, timeout=15
            )
            if result.returncode == 0 and "error" not in result.stdout.lower():
                self._log("sms_sent", f"To {contact.name} ({clean_num}): {message[:50]}")
                return self._response(
                    self.SMS_SENT_MSG.format(name=contact.name), "sms_sent",
                    {"contact": asdict(contact), "message": message}
                )
            else:
                error = result.stdout.strip() or result.stderr.strip()
                self._log("sms_error", f"Failed: {error}")
                return self._response(self.SMS_FAIL_MSG, "error", {"error": error})
        except Exception as e:
            self._log("sms_error", str(e))
            return self._response(self.SMS_FAIL_MSG, "error", {"error": str(e)})

    def send_sms(self, number: str, message: str) -> dict:
        """Direct SMS send (for API use)."""
        if not self._real_sms:
            return {"success": False, "error": "SMS not available"}
        try:
            result = subprocess.run(
                [self.TERMUX_SMS, "-n", number, message],
                capture_output=True, text=True, timeout=15
            )
            success = result.returncode == 0 and "error" not in result.stdout.lower()
            self._log("sms_direct", f"To {number}: {message[:50]} ({'ok' if success else 'fail'})")
            return {"success": success, "error": result.stdout.strip() if not success else ""}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def share_qr_image(self, image_path: str, title: str = "Pocket Server QR") -> dict:
        """
        Launch Android's share flow for a QR image.

        This is the closest available path to MMS from Termux without directly
        integrating with a carrier-specific Android messaging API.
        """
        if not self._can_share:
            return {"success": False, "error": "Android share is not available"}

        try:
            if self._can_media_scan:
                subprocess.run(
                    [self.TERMUX_MEDIA_SCAN, image_path],
                    capture_output=True, text=True, timeout=15
                )

            result = subprocess.run(
                [self.TERMUX_SHARE, "-a", "send", "-c", "image/png", "-t", title, image_path],
                capture_output=True, text=True, timeout=20
            )
            success = result.returncode == 0
            self._log("qr_share", f"{image_path} ({'ok' if success else 'fail'})")
            return {
                "success": success,
                "error": result.stdout.strip() or result.stderr.strip() if not success else "",
            }
        except Exception as e:
            self._log("qr_share_error", str(e))
            return {"success": False, "error": str(e)}

    def read_sms(self, count: int = 10, sms_type: str = "inbox") -> list:
        """Read SMS messages from the phone."""
        try:
            if not os.path.exists(self.TERMUX_SMS_LIST):
                return []
            result = subprocess.run(
                [self.TERMUX_SMS_LIST, "-l", str(count), "-t", sms_type],
                capture_output=True, text=True, timeout=15
            )
            if result.returncode == 0 and result.stdout.strip():
                return json.loads(result.stdout)
        except Exception as e:
            self._log("sms_read_error", str(e))
        return []

    # --- Call Log Monitor ---

    def _init_call_baseline(self):
        """Snapshot the latest call log entry so we don't re-announce old calls."""
        if not self._has_call_log:
            return
        try:
            result = subprocess.run(
                [self.TERMUX_CALL_LOG, "-l", "1"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0 and result.stdout.strip():
                entries = json.loads(result.stdout)
                if entries:
                    e = entries[0]
                    self._last_seen_call = (e.get("phone_number", ""), e.get("date", ""))
        except Exception:
            pass

    def _read_call_log(self, limit=5):
        """Read recent call log entries."""
        if not self._has_call_log:
            return []
        try:
            result = subprocess.run(
                [self.TERMUX_CALL_LOG, "-l", str(limit)],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0 and result.stdout.strip():
                return json.loads(result.stdout)
        except Exception:
            pass
        return []

    def check_call_log(self) -> list[dict]:
        """Poll the call log for new entries. Returns list of new call events."""
        entries = self._read_call_log(5)
        if not entries:
            return []

        new_events = []
        for entry in entries:
            key = (entry.get("phone_number", ""), entry.get("date", ""))
            if self._last_seen_call and key == self._last_seen_call:
                break  # We've seen this one and everything before it
            if entry.get("type") in ("INCOMING", "MISSED"):
                # Look up the caller in contacts
                caller_name = entry.get("name", "").strip()
                caller_number = entry.get("phone_number", "").strip()
                contact = None
                if caller_name:
                    contact = self.contacts.find(caller_name)
                if not contact and caller_number:
                    matches = self.contacts.search(caller_number.replace("+61", "0").replace("+", ""))
                    contact = matches[0] if matches else None
                display_name = contact.name if contact else (caller_name or caller_number)
                company = contact.company if contact else ""

                event = {
                    "type": entry.get("type").lower(),  # "incoming" or "missed"
                    "name": display_name,
                    "number": caller_number,
                    "company": company,
                    "duration": entry.get("duration", "00:00"),
                    "date": entry.get("date", ""),
                    "contact": asdict(contact) if contact else {"name": display_name, "phone": caller_number, "company": company},
                }
                new_events.append(event)

        # Update baseline to the latest entry
        if entries:
            self._last_seen_call = (entries[0].get("phone_number", ""), entries[0].get("date", ""))

        # Store pending events for the UI
        if new_events:
            self._pending_events.extend(new_events)

        return new_events

    def get_pending_events(self) -> list[dict]:
        """Return and clear any pending call events for the UI."""
        events = self._pending_events[:]
        self._pending_events.clear()
        return events

    def get_latest_call(self) -> dict | None:
        """Get the most recent call log entry (for the 'incoming call' button)."""
        entries = self._read_call_log(1)
        if not entries:
            return None
        e = entries[0]
        caller_name = e.get("name", "").strip()
        caller_number = e.get("phone_number", "").strip()
        contact = None
        if caller_name:
            contact = self.contacts.find(caller_name)
        if not contact and caller_number:
            matches = self.contacts.search(caller_number.replace("+61", "0").replace("+", ""))
            contact = matches[0] if matches else None
        return {
            "type": e.get("type", "").lower(),
            "name": contact.name if contact else (caller_name or caller_number),
            "number": caller_number,
            "company": (contact.company if contact else "") or "",
            "duration": e.get("duration", "00:00"),
            "date": e.get("date", ""),
        }

    # --- TTS Bridge ---

    def speak(self, text: str):
        """Speak text using available TTS engine."""
        if self._tts_engine == "termux":
            try:
                if os.path.exists(self.TERMUX_TTS):
                    subprocess.Popen([
                        self.TERMUX_TTS,
                        "-p", "0.75", "-r", "0.9",
                        "-l", "en", "-n", "GB",
                        text,
                    ])
                    self._log("tts", f"Speaking: {text[:50]}")
                    return True
            except Exception:
                pass
        elif self._tts_engine == "piper":
            try:
                piper_bin = "/root/projects/pocket-server/bin/piper"
                if os.path.exists(piper_bin):
                    proc = subprocess.run(
                        [piper_bin, "--model", "/root/projects/pocket-server/models/en_US-lessac-medium.onnx",
                         "--output_file", "/tmp/doris_speech.wav"],
                        input=text, capture_output=True, text=True, timeout=10
                    )
                    return proc.returncode == 0
            except Exception:
                pass
        # Fallback: browser handles TTS via Web Speech API
        return False

    # --- State Export ---

    def get_state(self) -> dict:
        """Full state snapshot for the dashboard."""
        return {
            "status": self.status,
            "dnd": self.dnd,
            "boss_name": self.boss_name,
            "active_call": self.active_call.to_dict() if self.active_call else None,
            "held_calls": [c.to_dict() for c in self.held_calls],
            "recent_calls": [c.to_dict() for c in reversed(self.calls[-20:])],
            "messages": self.messages[-10:],
            "event_log": self.event_log[-30:],
            "contacts_count": len(self.contacts.contacts),
        }
