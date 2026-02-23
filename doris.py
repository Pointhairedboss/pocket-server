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
    """Simple in-memory contact book. Can be extended to use Termux contacts."""

    def __init__(self):
        self.contacts: list[Contact] = [
            # Demo contacts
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
        """Try to load contacts from Android via Termux:API."""
        try:
            api = "/data/data/com.termux/files/usr/bin/termux-contact-list"
            if os.path.exists(api):
                result = subprocess.run([api], capture_output=True, text=True, timeout=10)
                if result.returncode == 0:
                    data = json.loads(result.stdout)
                    for entry in data:
                        name = entry.get("name", "")
                        number = entry.get("number", "")
                        if name and number:
                            self.contacts.append(Contact(name, number))
                    return True
        except Exception:
            pass
        return False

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

    def __init__(self, boss_name="Mr. Knight"):
        self.boss_name = boss_name
        self.contacts = ContactBook()
        self.calls: list[CallRecord] = []
        self.active_call: Optional[CallRecord] = None
        self.held_calls: list[CallRecord] = []
        self.messages: list[dict] = []
        self.dnd = False
        self.status = "available"  # available, busy, dnd, away
        self.call_counter = 0
        self.event_log: list[dict] = []
        self._tts_engine = "browser"  # "browser", "termux", "piper"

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

    # --- TTS Bridge ---

    def speak(self, text: str):
        """Speak text using available TTS engine."""
        if self._tts_engine == "termux":
            try:
                api = "/data/data/com.termux/files/usr/bin/termux-tts-speak"
                if os.path.exists(api):
                    subprocess.Popen([api, text], env={"PATH": "/usr/bin"})
                    return True
            except Exception:
                pass
        elif self._tts_engine == "piper":
            try:
                piper_bin = "/root/projects/pocket-server/bin/piper"
                if os.path.exists(piper_bin):
                    # Piper outputs WAV to stdout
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
